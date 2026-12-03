"""Optional historical HVAC runtime, independent of the account poll."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import ResideoCoordinator
from .protocol import RateLimited, ResideoError, Thermostat
from .protocol.runtime_api import RuntimeHTTPError, fetch_runtime, valid_runtime_id
from .protocol.runtime_report import (
    RuntimePage,
    RuntimeReport,
    aggregate_runtime,
    prepare_runtime_page,
)
from .runtime_history import RuntimeHistory

_LOGGER = logging.getLogger(__name__)
_PERIODS = ("today", "yesterday", "week", "month", "previous_month", "year")
_REFRESH = timedelta(hours=1)
_LATEST = "runtime_latest_report"
_RETRY_KEY = "runtime_retry_until"
_MODES_KEY = "runtime_modes"


def _eligibility(device: Thermostat) -> str:
    family = str(device.raw.get("deviceType") or "").strip().casefold()
    if family in ("", "thermostat", "stat", "unknown", "lcc", "tcc"):
        family = str(device.raw.get("deviceModel") or "").strip().casefold()
    if family not in (
        "jasper",
        "focus pro",
        "focuspro",
        "houdini",
    ) and not family.startswith("flycatcher"):
        return "unsupported_model"
    value = device.raw.get("deviceInternalID")
    if value is None or value == "":
        return "missing_internal_id"
    return "eligible" if valid_runtime_id(value) else "invalid_internal_id"


def _thermal_modes(modes: set[str | None]) -> set[str]:
    if modes & {"Auto", "AutoCool", "AutoHeat"}:
        return {"heating", "cooling"}
    result = set()
    if modes & {"Heat", "EmergencyHeat"}:
        result.add("heating")
    if "Cool" in modes:
        result.add("cooling")
    return result


def _keys(coordinator: ResideoCoordinator, device: Thermostat) -> set[str]:
    """Keep historical report modes separate from current writable controls."""
    entry = coordinator.config_entry
    saved = entry.data.get(_MODES_KEY, {})
    if not isinstance(saved, dict):
        saved = {}
    key = sha256(device.device_id.encode()).hexdigest()
    identity = sha256(str(device.raw["deviceInternalID"]).encode()).hexdigest()
    record = saved.get(key)
    supported = _thermal_modes(set(device.effective_modes))
    if not device.declared_modes or not supported:
        # Off alone does not rule out either kind of historical report.
        if isinstance(record, dict) and record.get("identity") == identity:
            supported.update(
                mode for mode in ("heating", "cooling") if record.get(mode)
            )
        elif record is None:
            # On upgrade there is no saved report capability yet. Use this
            # entry's existing runtime entities until thermal modes return.
            registry = er.async_get(coordinator.hass)
            for mode in ("heating", "cooling"):
                entity = registry.async_get_entity_id(
                    "sensor", DOMAIN, f"{device.device_id}_runtime_{mode}_today"
                )
                if (
                    entity
                    and (row := registry.async_get(entity))
                    and row.config_entry_id == entry.entry_id
                ):
                    supported.add(mode)
        if not device.declared_modes or not supported:
            supported.update(_thermal_modes({device.mode}))
        if not supported:
            supported.add("heating")
    current = {
        "identity": identity,
        "heating": "heating" in supported,
        "cooling": "cooling" in supported,
    }
    if current != record:
        coordinator.hass.config_entries.async_update_entry(
            entry, data={**entry.data, _MODES_KEY: {**saved, key: current}}
        )
    return {_LATEST} | {
        f"runtime_{mode}_{period}" for mode in supported for period in _PERIODS
    }


@callback
def _enable_legacy_sensor(
    coordinator: ResideoCoordinator, device_id: str, key: str
) -> None:
    """Upgrade b1's integration default, preserving account and user choices."""
    entry = coordinator.config_entry
    if entry.pref_disable_new_entities:
        return
    registry = er.async_get(coordinator.hass)
    # HA also labels entities suppressed by an account preference as
    # integration-disabled. Last-month sensors first appeared after b1.
    # Check each mode separately. Cooling can appear after the heating
    # migration. Preserve ambiguous b2 account defaults and user choices.
    modes = ("heating", "cooling") if key == _LATEST else (key.split("_", 2)[1],)
    if any(
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"{device_id}_runtime_{mode}_previous_month"
        )
        for mode in modes
    ):
        return
    entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{device_id}_{key}")
    if (
        entity_id
        and (row := registry.async_get(entity_id))
        and (
            row.config_entry_id == entry.entry_id
            and row.disabled_by == er.RegistryEntryDisabler.INTEGRATION
        )
    ):
        registry.async_update_entity(entity_id, disabled_by=None)


@callback
def discover_runtime_sensors(coordinator: ResideoCoordinator) -> list[RuntimeSensor]:
    """Discover capability changes even when no report entity is enabled."""
    added = []
    for device in (coordinator.data or {}).values():
        if _eligibility(device) != "eligible":
            continue
        monitor = coordinator.runtime_reports.get(device.device_id)
        if monitor is None:
            monitor = RuntimeMonitor(coordinator, device.device_id)
            coordinator.runtime_reports[device.device_id] = monitor
            coordinator.config_entry.async_on_unload(monitor.close)
    for monitor in coordinator.runtime_reports.values():
        monitor.sync()
        for key in sorted(monitor.supported - monitor.discovered):
            monitor.discovered.add(key)
            _enable_legacy_sensor(coordinator, monitor.device_id, key)
            added.append(RuntimeSensor(monitor, key))
    return added


class RuntimeMonitor:
    """Share the daily and optional yearly pages among enabled sensors on one device."""

    def __init__(self, coordinator: ResideoCoordinator, device_id: str) -> None:
        self.coordinator = coordinator
        self.device_id = device_id
        self.history = RuntimeHistory(
            coordinator.hass, coordinator.config_entry.entry_id, device_id
        )
        self.discovered: set[str] = set()
        self.supported: set[str] = set()
        self.listeners: dict[str, Callable[[], None]] = {}
        self.active: set[str] = set()
        self.identity: tuple[str, str] | None = None
        self.zone = dt_util.DEFAULT_TIME_ZONE
        self.zone_source = "home_assistant"
        self.report: RuntimeReport | None = None
        self.report_day: date | None = None
        self.pages: dict[str, RuntimePage] = {}
        self.status: dict[str, str] = {}
        self.incomplete: dict[str, dict[str, Any]] = {}
        self.last_success: dict[str, datetime] = {}
        self.last_report_date = None
        self._due: dict[str, datetime] = {}
        self._retry_at: datetime | None = None
        self._clock: tuple[tuple[str, ...], str] | None = None
        self._resolved_clock = None
        self._timer: Callable[[], None] | None = None
        self._task: asyncio.Task | None = None
        self._closed = False

    @property
    def intervals(self) -> tuple[str, ...]:
        if not self.active:
            return ()
        return (
            ("month", "year")
            if any(key.endswith("_year") for key in self.active)
            else ("month",)
        )

    @callback
    def subscribe(self, key: str, listener: Callable[[], None]) -> Callable[[], None]:
        self.listeners[key] = listener
        self.sync()

        @callback
        def remove() -> None:
            self.listeners.pop(key, None)
            self.sync()

        return remove

    @callback
    def close(self) -> None:
        self._closed = True
        self.listeners.clear()
        self._stop()

    def _stop(self) -> None:
        if self._timer:
            self._timer()
            self._timer = None
        if self._task:
            self._task.cancel()
            self._task = None

    def _notify(self) -> None:
        for listener in tuple(self.listeners.values()):
            listener()

    @callback
    def sync(self) -> None:
        """Only account membership, availability, zone or subscription changes matter."""
        if self._closed:
            return
        device = (self.coordinator.data or {}).get(self.device_id)
        identity = None
        active = set()
        if device and _eligibility(device) == "eligible":
            identity = (device.location_id, str(device.raw["deviceInternalID"]))
            self.supported = _keys(self.coordinator, device)
            if self.coordinator.last_update_success and device.online:
                active = self.listeners.keys() & self.supported
        else:
            self.supported.clear()
        clock = (
            device.location_time_zones if device else (),
            self.coordinator.hass.config.time_zone,
        )
        if (identity, active, clock) == (self.identity, self.active, self._clock):
            return
        if identity != self.identity:
            self._stop()
            self.identity = identity
            self.report = None
            self.report_day = None
            self.pages.clear()
            self.status.clear()
            self.incomplete.clear()
            self.last_success.clear()
            self.last_report_date = None
            self._due.clear()
            self._retry_at = self._retry_deadline() if identity else None
        if not self.active or self._clock != clock:
            # Recalculate the calendar before exposing cached values after
            # downtime or a timezone change, including the statistics reset.
            self.report = None
        self.active = active
        self._clock = clock
        if self.active:
            self._start()
        else:
            self._stop()
        self._notify()

    @callback
    def _start(self, now: datetime | None = None) -> None:
        if self._timer:
            self._timer()
            self._timer = None
        if self._task is None and self.active and not self._closed:
            self._task = self.coordinator.config_entry.async_create_background_task(
                self.coordinator.hass,
                self._refresh(),
                "Resideo runtime report",
                eager_start=False,
            )

    @callback
    def _retry_deadline(self, new: datetime | None = None) -> datetime | None:
        """Keep server Retry-After deadlines through reloads, scoped to a report ID."""
        entry = self.coordinator.config_entry
        now = dt_util.utcnow().timestamp()
        stored = entry.data.get(_RETRY_KEY, {})
        deadlines = (
            {
                key: value
                for key, value in stored.items()
                if isinstance(value, (int, float)) and now < value <= now + 366 * 86400
            }
            if isinstance(stored, dict)
            else {}
        )
        key = sha256(self.identity[1].encode()).hexdigest()
        if new is not None:
            deadlines[key] = new.timestamp()
        if deadlines != stored:
            # Merge with the latest entry so token and capability updates survive.
            self.coordinator.hass.config_entries.async_update_entry(
                entry, data={**entry.data, _RETRY_KEY: deadlines}
            )
        return datetime.fromtimestamp(deadlines[key], UTC) if key in deadlines else None

    def _next_fetch(self, interval: str, now: datetime) -> datetime:
        return max(self._due.get(interval, now), self._retry_at or now)

    async def _read(self, interval: str) -> None:
        try:
            page = await fetch_runtime(
                self.coordinator.client, self.identity[1], interval
            )
            await self._resolve_zone()
            page = prepare_runtime_page(
                page, dt_util.now(self.zone).date(), monthly=interval == "year"
            )
        except Exception as err:  # noqa: BLE001
            # This optional task must never interrupt account updates or log
            # arbitrary response text. Cancellation propagates to the caller.
            if self._task is not asyncio.current_task():
                return
            self.pages.pop(interval, None)
            if isinstance(err, RuntimeHTTPError):
                self.status[interval] = (
                    f"http_{err.status}"
                    if err.status in (401, 403, 404)
                    else "http_error"
                )
            else:
                self.status[interval] = (
                    type(err).__name__
                    if isinstance(err, ResideoError)
                    else "report_error"
                )
            if isinstance(err, RateLimited):
                self._retry_at = self._retry_deadline(
                    dt_util.utcnow()
                    + timedelta(seconds=min(err.retry_after, 86400 * 365))
                )
        else:
            if self._task is not asyncio.current_task():
                return
            self.pages[interval] = page
            self.last_success[interval] = dt_util.utcnow()
            self.status[interval] = "empty" if page.empty else "ok"
            self._due[interval] = dt_util.utcnow() + _REFRESH
            if interval == "month" and not page.empty:
                await self.history.async_sync(
                    page,
                    dt_util.now(self.zone).date(),
                    self.zone,
                    # An enabled entity can still be restoring when a sibling
                    # starts the shared request. History checks current registry
                    # ownership, enablement and Recorder inclusion for each mode.
                    {key.split("_", 2)[1] for key in self.supported if key != _LATEST},
                    self.coordinator.data[self.device_id].name,
                )
            return
        self._due[interval] = dt_util.utcnow() + _REFRESH

    def _publish(self, today: date) -> None:
        self.report_day = today
        self.report = (
            aggregate_runtime(self.pages.get("month"), self.pages.get("year"), today)
            if self.pages
            else None
        )
        if self.report and self.report.latest_date:
            self.last_report_date = self.report.latest_date
        self._notify()

    async def _resolve_zone(self) -> None:
        # The location can change while a network request or a timezone
        # lookup is in flight. Always bucket with the most recent clock.
        while (
            self._resolved_clock != self._clock and self._task is asyncio.current_task()
        ):
            clock = self._clock
            location_zones, home_zone = clock
            zone = None
            for name in location_zones:
                if re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", name):
                    zone = await dt_util.async_get_time_zone(name)
                    if zone:
                        break
            resolved = (
                zone
                or await dt_util.async_get_time_zone(home_zone)
                or dt_util.DEFAULT_TIME_ZONE
            )
            if self._task is asyncio.current_task():
                self.zone = resolved
                self.zone_source = "resideo_location" if zone else "home_assistant"
                self._resolved_clock = clock

    async def _refresh(self) -> None:
        try:
            await self._resolve_zone()
            if self._task is not asyncio.current_task():
                return
            for interval in self.intervals:
                now = dt_util.utcnow()
                if interval not in self.intervals:
                    continue
                if self._next_fetch(interval, now) <= now:
                    await self._read(interval)
                elif self._due.get(interval, now) <= now:
                    # Another page hit a device-wide Retry-After. An expired
                    # annual report must not look fresh while that wait runs.
                    self.pages.pop(interval, None)
                    self.status[interval] = "RateLimited"
                if self._task is not asyncio.current_task():
                    return
            await self._resolve_zone()
            if self._task is asyncio.current_task():
                self._publish(dt_util.now(self.zone).date())
        finally:
            if self._task is asyncio.current_task():
                self._task = None
                now = dt_util.utcnow()
                tomorrow = now.astimezone(self.zone).date() + timedelta(days=1)
                midnight = datetime.combine(tomorrow, time.min, self.zone).astimezone(
                    UTC
                )
                # During Retry-After a second page can expire slightly later.
                # Wake to invalidate it without issuing another request.
                wake = min(
                    midnight,
                    *(self._next_fetch(interval, now) for interval in self.intervals),
                    *(self._due[i] for i in self.intervals if i in self.pages),
                )
                self._timer = async_track_point_in_utc_time(
                    self.coordinator.hass, self._start, wake
                )


@dataclass(frozen=True)
class _Cycle(ExtraStoredData):
    """Remember only the reset and dates counted, never restore an old reading."""

    entity: str
    device: str
    start: date
    reset: datetime
    covered: frozenset[date]
    annual_points: frozenset[date] = frozenset()

    def as_dict(self) -> dict[str, Any]:
        return {
            "entity": self.entity,
            "device": self.device,
            "start": self.start.isoformat(),
            "reset": self.reset.isoformat(),
            "covered": [day.toordinal() for day in sorted(self.covered)],
            "annual_points": [day.toordinal() for day in sorted(self.annual_points)],
        }

    @classmethod
    def restore(cls, data: ExtraStoredData, entity: str) -> _Cycle | None:
        raw = data.as_dict()
        try:
            if raw["entity"] != entity:
                return None
            reset = datetime.fromisoformat(raw["reset"])
            if reset.tzinfo is None:
                return None
            return cls(
                entity,
                raw["device"],
                date.fromisoformat(raw["start"]),
                reset,
                frozenset(date.fromordinal(day) for day in raw["covered"]),
                frozenset(
                    date.fromordinal(day) for day in raw.get("annual_points", ())
                ),
            )
        except (KeyError, ValueError, TypeError, OverflowError):
            return None


def _period_start(day: date, period: str) -> date:
    if period == "week":
        return day - timedelta(days=day.weekday())
    if period == "month":
        return day.replace(day=1)
    if period == "year":
        return day.replace(month=1, day=1)
    return day


def _legacy_boundary(reset: datetime, period: str) -> date | None:
    """Infer a local midnight only when its calendar identity is unambiguous."""
    candidates = []
    for offset in (-1, 0, 1):
        day = reset.date() + timedelta(days=offset)
        delta = datetime.combine(day, time.min, UTC) - reset
        if not timedelta(hours=-12) <= delta <= timedelta(hours=14):
            continue
        if day == _period_start(day, period):
            candidates.append(day)
    return candidates[0] if len(candidates) == 1 else None


def _last_recorded_reset(hass: HomeAssistant, entity_id: str) -> datetime | None:
    """Read only the latest compiled reset for the same native duration series."""
    from homeassistant.components.recorder import statistics

    metadata = statistics.get_metadata(
        hass,
        statistic_ids={entity_id},
    )
    if (
        entity_id not in metadata
        or metadata[entity_id][1].get("source") != "recorder"
        or not metadata[entity_id][1].get("has_sum")
        or metadata[entity_id][1].get("unit_of_measurement") != UnitOfTime.HOURS
    ):
        return None
    for read in (
        statistics.get_last_short_term_statistics,
        statistics.get_last_statistics,
    ):
        if rows := read(hass, 1, entity_id, False, {"last_reset"}).get(entity_id):
            stamp = rows[0].get("last_reset")
            return datetime.fromtimestamp(stamp, UTC) if stamp is not None else None
    return None


class RuntimeSensor(SensorEntity, RestoreEntity):
    """Current calendar totals support corrections. Historical snapshots have no reset."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, monitor: RuntimeMonitor, key: str) -> None:
        self._cycle: _Cycle | None = None
        self._restoring = False
        self.monitor = monitor
        self._attr_translation_key = key
        self._attr_unique_id = f"{monitor.device_id}_{key}"
        # A newly registered entity may reuse an unrelated old statistic ID.
        self._previous_entity_id = er.async_get(
            monitor.coordinator.hass
        ).async_get_entity_id("sensor", DOMAIN, self._attr_unique_id)
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, monitor.device_id)})
        if key == _LATEST:
            self._attr_device_class = SensorDeviceClass.DATE
            self._attr_icon = "mdi:calendar-check"
        else:
            _, self.mode, self.period = key.split("_", 2)
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = UnitOfTime.HOURS
            if self.period not in ("yesterday", "previous_month"):
                self._attr_state_class = SensorStateClass.TOTAL
            self._attr_icon = (
                "mdi:radiator" if self.mode == "heating" else "mdi:snowflake"
            )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.state_class == SensorStateClass.TOTAL and (
            stored := await self.async_get_last_extra_data()
        ):
            self._cycle = _Cycle.restore(stored, self.unique_id)
        # Subscribe together so a slow optional lookup cannot split one device's
        # first report request or cause history discovery to miss a mode.
        self._restoring = True
        self.async_on_remove(
            self.monitor.subscribe(self.translation_key, self._updated)
        )
        if self.state_class == SensorStateClass.TOTAL and self._cycle is None:
            await self._restore_legacy_reset()
        self._restoring = False
        self._check_coverage()

    async def _restore_legacy_reset(self) -> None:
        """Beta 1 stored reset timestamps in Recorder but had no coverage snapshot."""
        identity = self.monitor.identity
        if (
            self._previous_entity_id != self.entity_id
            or not identity
            or "recorder" not in self.hass.config.components
        ):
            return
        try:
            from homeassistant.components import recorder

            instance = recorder.get_instance(self.hass)
            row = er.async_get(self.hass).async_get(self.entity_id)
            if (
                not instance.enabled
                or not row
                or row.platform != DOMAIN
                or row.unique_id != self.unique_id
                or row.config_entry_id != self.monitor.coordinator.config_entry.entry_id
                or not recorder.is_entity_recorded(self.hass, self.entity_id)
            ):
                return
            async with asyncio.timeout(3):
                reset = await instance.async_add_executor_job(
                    _last_recorded_reset, self.hass, self.entity_id
                )
            if (
                reset
                and identity == self.monitor.identity
                and (start := _legacy_boundary(reset, self.period))
            ):
                self._cycle = _Cycle(
                    self.unique_id,
                    sha256(identity[1].encode()).hexdigest(),
                    start,
                    reset,
                    frozenset(),
                )
        except Exception as err:  # noqa: BLE001 - isolate optional Recorder failures
            # Recorder can be disabled, still starting, or temporarily unavailable.
            _LOGGER.debug(
                "Could not recover a previous runtime reset (%s)", type(err).__name__
            )

    @property
    def extra_restore_state_data(self) -> ExtraStoredData | None:
        return self._cycle

    @callback
    def _updated(self) -> None:
        if self._restoring:
            return
        self._check_coverage()
        self.async_write_ha_state()

    def _check_coverage(self) -> None:
        """Allow signed corrections, but never book lost observations as negative hours."""
        monitor = self.monitor
        monitor.incomplete.pop(self.translation_key, None)
        if self.translation_key not in monitor.active or monitor.report is None:
            return
        if self.translation_key == _LATEST:
            return
        period = monitor.report.periods[self.mode][self.period]

        def withhold(reason: str, **details: Any) -> None:
            monitor.incomplete[self.translation_key] = {
                "reason": reason,
                "reported_buckets": period.reported,
                "expected_buckets": period.expected,
                "reported_through": period.through.isoformat()
                if period.through
                else None,
                **details,
            }

        if self.period == "previous_month" and not period.complete:
            withhold("incomplete_previous_month")
        if self.state_class != SensorStateClass.TOTAL:
            return
        device = sha256(monitor.identity[1].encode()).hexdigest()
        start = _period_start(monitor.report_day, self.period)
        if self._cycle and start < self._cycle.start:
            # A zone fallback near midnight can temporarily reopen a closed
            # period. Publishing it would signal a second reset to Recorder.
            withhold(
                "calendar_rollback",
                requested_start=start.isoformat(),
                retained_start=self._cycle.start.isoformat(),
            )
            return
        if self._cycle is None or self._cycle.start != start:
            # HA treats a changed timestamp as an entirely new meter cycle.
            # Keep the original timestamp even if the same period is later
            # resolved in a different timezone, including after an HA reload.
            reset = datetime.combine(start, time.min, monitor.zone).astimezone(UTC)
            self._cycle = _Cycle(self.unique_id, device, start, reset, frozenset())
        elif self._cycle.device != device:
            # A replacement report identity must not inherit coverage checks.
            self._cycle = _Cycle(
                self.unique_id, device, start, self._cycle.reset, frozenset()
            )
        points = self._cycle.annual_points
        if self.period == "year":
            if "year" not in monitor.pages:
                return
            # Even the very first reply (e.g. upgrading from b1) must cover
            # every elapsed month. Do not use a partial year as a meter.
            if not period.complete:
                missing = {
                    day.strftime("%Y-%m")
                    for i in range((monitor.report_day - start).days + 1)
                    if (day := start + timedelta(days=i)) not in period.covered_days
                }
                withhold("incomplete_year", incomplete_months=sorted(missing))
                return
            points, lost = period.reconcile_annual_points(points)
            if lost:
                withhold(
                    "lost_annual_points",
                    missing_dates=sorted(day.isoformat() for day in lost),
                )
                return
        elif "month" not in monitor.pages:
            return
        if not self._cycle.covered <= period.covered_days:
            withhold(
                "lost_days",
                missing_dates=sorted(
                    day.isoformat() for day in self._cycle.covered - period.covered_days
                ),
            )
            return
        self._cycle = _Cycle(
            self.unique_id,
            device,
            start,
            self._cycle.reset,
            period.covered_days,
            points,
        )

    @property
    def available(self) -> bool:
        interval = "year" if self.translation_key.endswith("_year") else "month"
        return (
            self.translation_key in self.monitor.active
            and self.monitor.report is not None
            and interval in self.monitor.pages
            and (
                self.state_class != SensorStateClass.TOTAL
                or self.translation_key not in self.monitor.incomplete
            )
        )

    @property
    def last_reset(self) -> datetime | None:
        return self._cycle.reset if self._cycle and self.available else None

    @property
    def native_value(self):
        if not self.available:
            return None
        if self.translation_key == _LATEST:
            return self.monitor.report.latest_date
        if self.translation_key in self.monitor.incomplete:
            return None
        return self.monitor.report.periods[self.mode][self.period].hours

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs = {
            "time_zone": str(self.monitor.zone),
            "time_zone_source": self.monitor.zone_source,
        }
        if self.available and self.translation_key != _LATEST:
            period = self.monitor.report.periods[self.mode][self.period]
            if series := self.monitor.history.statistic_id(self.mode):
                attrs["history_statistic_id"] = series
            if self.period == "week":
                previous = self.monitor.report.periods[self.mode]["previous_week"]
                attrs.update(
                    previous_week_hours=previous.hours if previous.complete else None,
                    previous_week_complete=previous.complete,
                    previous_week_start=(
                        self.monitor.report_day
                        - timedelta(days=self.monitor.report_day.weekday() + 7)
                    ).isoformat(),
                )
            if self.period == "previous_month":
                end = self.monitor.report_day.replace(day=1) - timedelta(days=1)
                attrs.update(
                    period_start=end.replace(day=1).isoformat(),
                    period_end=end.isoformat(),
                )
            attrs.update(
                coverage_complete=period.complete,
                reported_buckets=period.reported,
                expected_buckets=period.expected,
                bucket_unit="month" if self.period == "year" else "day",
                source=period.source,
                reported_through=period.through.isoformat() if period.through else None,
            )
        return attrs


def runtime_diagnostics(
    coordinator: ResideoCoordinator, device: Thermostat
) -> dict[str, Any]:
    """Report only local status labels and dates. Never include report payloads or IDs."""
    status = _eligibility(device)
    monitor = coordinator.runtime_reports.get(device.device_id)
    withheld = (
        {
            key: detail
            for key, detail in monitor.incomplete.items()
            if key in monitor.active
        }
        if monitor
        else {}
    )
    if status == "eligible":
        if not monitor or not monitor.listeners:
            status = "disabled"
        elif not monitor.active:
            status = "unavailable"
        elif not monitor.status:
            status = "pending"
        elif all(
            monitor.status.get(interval) == "empty" for interval in monitor.intervals
        ):
            status = "empty"
        elif any(
            monitor.status.get(interval) != "ok" for interval in monitor.intervals
        ):
            status = (
                "partial"
                if any(interval in monitor.pages for interval in monitor.intervals)
                else "error"
            )
        elif withheld:
            status = "partial"
        else:
            status = "ok"
    return {
        "status": status,
        "withheld_totals": sorted(withheld),
        "withheld_details": withheld,
        "enabled_sensors": len(monitor.listeners) if monitor else 0,
        "time_zone": str(monitor.zone)
        if monitor
        else coordinator.hass.config.time_zone,
        "time_zone_source": monitor.zone_source if monitor else "home_assistant",
        "pages": dict(monitor.status) if monitor else {},
        "retry_at": monitor._retry_at.isoformat()
        if monitor and monitor._retry_at and monitor._retry_at > dt_util.utcnow()
        else None,
        "last_success": {
            key: value.isoformat() for key, value in monitor.last_success.items()
        }
        if monitor
        else {},
        "latest_report_date": monitor.last_report_date.isoformat()
        if monitor and monitor.last_report_date
        else None,
    }
