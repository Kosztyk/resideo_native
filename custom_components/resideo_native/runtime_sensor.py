"""Optional historical HVAC runtime, independent of the account poll."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from hashlib import sha256
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from homeassistant.helpers.start import async_at_started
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
from .runtime_recovery import (
    WARN_AFTER,
    ResetRecoveryBatch,
    ResetRecoveryJobs,
    retry_delay,
)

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
        self.pending_recovery: dict[str, dict[str, Any]] = {}
        self.reset_reader = _account_reset_reader(coordinator)
        self.last_success: dict[str, datetime] = {}
        self.last_report_date = None
        self._due: dict[str, datetime] = {}
        self._retry_at: datetime | None = None
        self._clock: tuple[tuple[str, ...], str] | None = None
        self._resolved_clock = None
        self._timer: Callable[[], None] | None = None
        self._task: asyncio.Task | None = None
        self._history_task: asyncio.Task[None] | None = None
        self._pending_history: (
            tuple[RuntimePage, date, tzinfo, set[str], str] | None
        ) = None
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

    def waiting_for_daily_report(self, key: str) -> bool:
        """A usable daily page may lack today's observation for just one mode."""
        if (
            not key.endswith("_today")
            or key not in self.active
            or self.report is None
            or "month" not in self.pages
            or key in self.pending_recovery
            or key in self.incomplete
        ):
            return False
        mode = key.split("_", 2)[1]
        return self.report.periods[mode]["today"].hours is None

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
        self._pending_history = None
        if self._history_task:
            self._history_task.cancel()
            self._history_task = None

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
                self._pending_history = (
                    page,
                    dt_util.now(self.zone).date(),
                    self.zone,
                    # An enabled entity can still be restoring when a sibling
                    # starts the shared request. History checks current registry
                    # ownership, enablement and Recorder inclusion for each mode.
                    {key.split("_", 2)[1] for key in self.supported if key != _LATEST},
                    self.coordinator.data[self.device_id].name,
                )
                if self._history_task is None:
                    self._history_task = (
                        self.coordinator.config_entry.async_create_background_task(
                            self.coordinator.hass,
                            self._sync_history(),
                            "Resideo daily runtime history",
                            eager_start=False,
                        )
                    )
            return
        self._due[interval] = dt_util.utcnow() + _REFRESH

    async def _sync_history(self) -> None:
        """Keep chart reads off the polling path. Coalesce overlapping updates."""
        task = asyncio.current_task()
        try:
            while self._history_task is task and self._pending_history is not None:
                report, self._pending_history = self._pending_history, None
                await self.history.async_sync(*report)
        finally:
            if self._history_task is task:
                self._history_task = None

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
class _PendingReset(ExtraStoredData):
    """Carry an unresolved Recorder lookup across reload without inventing a reset."""

    entity: str
    cycle: _Cycle | None = None

    def as_dict(self) -> dict[str, Any]:
        data = self.cycle.as_dict() if self.cycle else {"entity": self.entity}
        return {**data, "pending_reset": True}


@dataclass(frozen=True)
class _Cycle(ExtraStoredData):
    """Remember the reset and required dates, never restore an old reading."""

    entity: str
    device: str
    start: date
    reset: datetime
    covered: frozenset[date]
    annual_points: frozenset[date] = frozenset()
    recovering_coverage: bool = False
    recorder_absent: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "entity": self.entity,
            "device": self.device,
            "start": self.start.isoformat(),
            "reset": self.reset.isoformat(),
            "covered": [day.toordinal() for day in sorted(self.covered)],
            "annual_points": [day.toordinal() for day in sorted(self.annual_points)],
            "recovering_coverage": self.recovering_coverage,
            "recorder_absent": self.recorder_absent,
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
                raw.get("recovering_coverage") is True,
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


@dataclass(frozen=True)
class _RecordedReset:
    """Recorder can contain newer observations than HA's periodic restore file."""

    reset: datetime
    source: str | None = None
    days: frozenset[date] = frozenset()
    expected: int | None = None
    reported: int | None = None
    through: date | None = None
    start: date | None = None
    annual_points: frozenset[date] = frozenset()


def _last_recorded_reset(hass: HomeAssistant, entity_id: str) -> _RecordedReset | None:
    """Check recent observations before falling back to compiled statistics."""
    from homeassistant.components.recorder import statistics
    from homeassistant.components.recorder.db_schema import (
        StateAttributes,
        States,
        StatesMeta,
    )
    from homeassistant.components.recorder.util import session_scope
    from sqlalchemy import select

    # Read one indexed observation, even after multiple unavailable/removal
    # events. The public history helper limits rows *before* filtering those
    # events. The statistics compiler may still be several minutes behind.
    stmt = (
        select(StateAttributes.shared_attrs)
        .select_from(States)
        .join(StatesMeta, States.metadata_id == StatesMeta.metadata_id)
        .join(StateAttributes, States.attributes_id == StateAttributes.attributes_id)
        .where(
            StatesMeta.entity_id == entity_id,
            States.state.not_in(("unknown", "unavailable")),
        )
        .order_by(States.last_updated_ts.desc())
        .limit(1)
    )
    with session_scope(hass=hass, read_only=True) as session:
        raw = session.scalar(stmt)
    if raw:
        attrs = json.loads(raw)
        if (
            attrs.get("unit_of_measurement") == UnitOfTime.HOURS
            and "reported_buckets" in attrs
            and attrs.get("last_reset")
        ):
            reset = datetime.fromisoformat(attrs["last_reset"])
            if reset.tzinfo is not None:
                start = (
                    date.fromisoformat(attrs["runtime_period_start"])
                    if attrs.get("runtime_period_start")
                    else None
                )
                days = frozenset(
                    date.fromisoformat(day) for day in attrs.get("covered_dates", ())
                )
                if start and attrs.get("annual_through"):
                    end = date.fromisoformat(attrs["annual_through"])
                    if start <= end and start.year == end.year:
                        days = frozenset(
                            start + timedelta(days=i)
                            for i in range((end - start).days + 1)
                        )
                return _RecordedReset(
                    reset=reset,
                    source=attrs.get("runtime_source"),
                    days=days,
                    expected=attrs.get("expected_buckets"),
                    reported=attrs.get("reported_buckets"),
                    through=date.fromisoformat(attrs["reported_through"])
                    if attrs.get("reported_through")
                    else None,
                    start=start,
                    annual_points=frozenset(
                        date.fromisoformat(day)
                        for day in attrs.get("annual_report_dates", ())
                    ),
                )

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
            return (
                _RecordedReset(datetime.fromtimestamp(stamp, UTC))
                if stamp is not None
                else None
            )
    return None


@callback
def _account_reset_reader(coordinator: ResideoCoordinator) -> ResetRecoveryBatch:
    """Share recovery per account and retain running jobs across entry reloads."""
    if (reader := getattr(coordinator, "_runtime_reset_reader", None)) is not None:
        return reader
    hass = coordinator.hass
    entry = coordinator.config_entry

    async def flush() -> None:
        from homeassistant.components import recorder

        await recorder.get_instance(hass).async_block_till_done()

    async def read_one(entity_id: str) -> _RecordedReset | None:
        from homeassistant.components import recorder

        return await recorder.get_instance(hass).async_add_executor_job(
            _last_recorded_reset, hass, entity_id
        )

    def start_task(coro):
        return entry.async_create_background_task(
            hass, coro, "Resideo shared Recorder recovery", eager_start=False
        )

    def start_owned_task(coro):
        return hass.async_create_background_task(
            coro, "Resideo Recorder operation", eager_start=False
        )

    # The entry lifetime is shorter than that of a running executor thread.
    # Use one HA-lifetime guard for all entries, including overlapping reloads.
    domain_data = hass.data.setdefault(DOMAIN, {})
    jobs = domain_data.get("runtime_reset_jobs")
    if jobs is None:
        jobs = domain_data["runtime_reset_jobs"] = ResetRecoveryJobs(start_owned_task)
    reader = ResetRecoveryBatch(flush, read_one, start_task, jobs)
    coordinator._runtime_reset_reader = reader
    entry.async_on_unload(reader.close)
    return reader


class RuntimeSensor(SensorEntity, RestoreEntity):
    """Current calendar totals support corrections. Historical snapshots have no reset."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, monitor: RuntimeMonitor, key: str) -> None:
        self._cycle: _Cycle | None = None
        self._restoring = False
        self._lookup_delay: int | None = None
        self._lookup_timer: Callable[[], None] | None = None
        self._lookup_task: asyncio.Task[None] | None = None
        self._lookup_since: datetime | None = None
        self._lookup_wait_since: datetime | None = None
        self._lookup_start_cancel: Callable[[], None] | None = None
        self._lookup_start_marker: object | None = None
        self._lookup_attempts = 0
        self._lookup_warning: asyncio.TimerHandle | None = None
        self._lookup_warned = False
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
        else:
            _, self.mode, self.period = key.split("_", 2)
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = UnitOfTime.HOURS
            if self.period not in ("yesterday", "previous_month"):
                self._attr_state_class = SensorStateClass.TOTAL

    @property
    def icon(self) -> str:
        if self.translation_key == _LATEST:
            return "mdi:calendar-check"
        if self.monitor.waiting_for_daily_report(self.translation_key):
            return "mdi:clock-outline"
        return "mdi:radiator" if self.mode == "heating" else "mdi:snowflake"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.state_class == SensorStateClass.TOTAL and (
            stored := await self.async_get_last_extra_data()
        ):
            data = stored.as_dict()
            if (
                isinstance(data, dict)
                and data.get("entity") == self.unique_id
                and (
                    data.get("pending_reset") is True
                    or (
                        data.get("recorder_absent") is True
                        and "recorder" in self.hass.config.components
                    )
                )
            ):
                self._cycle = (
                    _Cycle.restore(stored, self.unique_id)
                    if data.get("pending_reset") is True
                    else None
                )
                self._lookup_delay = 0
            elif self._lookup_delay is None:
                self._cycle = _Cycle.restore(stored, self.unique_id)
        # Subscribe together so a slow optional lookup cannot split one device's
        # first report request or cause history discovery to miss a mode.
        self._restoring = True
        self.async_on_remove(
            self.monitor.subscribe(self.translation_key, self._updated)
        )
        if self.state_class == SensorStateClass.TOTAL:
            self.async_on_remove(self._cancel_lookup)
            if self._previous_entity_id or self._lookup_delay is not None:
                # Recorder can take seconds per restored sensor. Never hold the
                # sensor platform setup open or publish a total before recovery.
                self._start_lookup()
                return
        self._restoring = False
        self._check_coverage()

    @callback
    def _cancel_lookup(self) -> None:
        if self._lookup_start_cancel is not None:
            self._lookup_start_cancel()
            self._lookup_start_cancel = None
        self._lookup_start_marker = None
        self._lookup_wait_since = None
        if self._lookup_timer:
            self._lookup_timer()
            self._lookup_timer = None
        if self._lookup_task:
            self._lookup_task.cancel()
            self._lookup_task = None
        self._clear_lookup_status()

    @callback
    def _clear_lookup_status(self) -> None:
        if self._lookup_warning:
            self._lookup_warning.cancel()
            self._lookup_warning = None
        self._lookup_since = None
        self._lookup_attempts = 0
        self._lookup_warned = False
        self.monitor.pending_recovery.pop(self.translation_key, None)

    @callback
    def _warn_lookup(self) -> None:
        self._lookup_warning = None
        if self._lookup_since is not None and not self._lookup_warned:
            self._lookup_warned = True
            _LOGGER.warning(
                "Recorder recovery is still pending for %s after %d seconds; "
                "the runtime total is withheld to protect historical statistics",
                self.translation_key, WARN_AFTER,
            )

    def _lookup_status(self, phase: str, **details: Any) -> None:
        self.monitor.pending_recovery[self.translation_key] = {
            "reason": "recorder_lookup_pending",
            "phase": phase,
            "attempts": self._lookup_attempts,
            "started_at": self._lookup_since.isoformat() if self._lookup_since else None,
            **details,
        }

    def _defer_lookup(self) -> None:
        """Do not create a partial coverage snapshot while prior totals are unknown."""
        self._lookup_delay = retry_delay(self._lookup_delay)
        self._lookup_status("retry_wait", retry_seconds=self._lookup_delay)
        self._lookup_timer = async_track_point_in_utc_time(
            self.hass,
            self._retry_lookup,
            dt_util.utcnow() + timedelta(seconds=self._lookup_delay),
        )

    @callback
    def _retry_lookup(self, now: datetime) -> None:
        if self._lookup_timer:
            self._lookup_timer()
            self._lookup_timer = None
            self._start_lookup()

    @callback
    def _start_lookup(self) -> None:
        if self._lookup_task is not None or self._lookup_start_cancel is not None:
            return
        if self.hass.is_stopping or self.hass.state is CoreState.stopped:
            return
        # Recorder does not process its event/commit queue until HA has
        # finished starting. Queueing a synchronization task before then
        # falsely counts unrelated Core startup as a slow database lookup.
        # Keep the total withheld and start the real 30-second warning clock
        # only when Recorder is eligible to process the barrier.
        if "recorder" in self.hass.config.components and self.hass.state is not CoreState.running:
            self._lookup_wait_since = dt_util.utcnow()
            self._lookup_status(
                "waiting_for_home_assistant_start",
                waiting_since=self._lookup_wait_since.isoformat(),
            )
            marker = self._lookup_start_marker = object()

            @callback
            def after_start(hass: HomeAssistant) -> None:
                # A retired attachment must not resurrect its recovery task.
                if self._lookup_start_marker is not marker:
                    return
                self._lookup_start_marker = None
                self._lookup_start_cancel = None
                self._lookup_wait_since = None
                self._start_lookup()

            self._lookup_start_cancel = async_at_started(self.hass, after_start)
            return
        if self._lookup_since is None:
            self._lookup_since = dt_util.utcnow()
            self._lookup_warning = asyncio.get_running_loop().call_later(
                WARN_AFTER, self._warn_lookup
            )
        self._lookup_attempts += 1
        self._lookup_status("reading")
        self._lookup_task = (
            self.monitor.coordinator.config_entry.async_create_background_task(
                self.hass,
                self._recover_lookup(),
                "Resideo runtime reset recovery",
                eager_start=False,
            )
        )

    async def _recover_lookup(self) -> None:
        try:
            await self._restore_recorded_reset()
            if self._lookup_task is asyncio.current_task():
                self._restoring = False
                if self._lookup_delay is None:
                    self._clear_lookup_status()
                self._updated()
        finally:
            if self._lookup_task is asyncio.current_task():
                self._lookup_task = None

    async def _restore_recorded_reset(self) -> None:
        """Check coverage once on attachment, and retry failed lookups locally."""
        identity = self.monitor.identity
        if not self._previous_entity_id and self._lookup_delay is None:
            return
        if "recorder" not in self.hass.config.components:
            if self._lookup_delay is not None:
                self._defer_lookup()
            return
        try:
            registry = er.async_get(self.hass)
            entity_id = self.entity_id
            row = registry.async_get(entity_id)
            if (
                not row
                or row.platform != DOMAIN
                or row.unique_id != self.unique_id
                or row.config_entry_id != self.monitor.coordinator.config_entry.entry_id
            ):
                self._defer_lookup()
                return
            # Totals can predate an exclusion. Chart writes remain gated separately.
            if not identity:
                self._defer_lookup()
                return
            # HA re-adds the same entity object on rename. Its Recorder metadata
            # can move during this lookup. Read the old name first, but never
            # borrow another registered entity's reset.
            previous = self._previous_entity_id
            ids = (
                (previous, entity_id)
                if previous and previous != entity_id and not registry.async_get(previous)
                else (entity_id,)
            )
            resets = await self.monitor.reset_reader.read(*ids)
            # Registry ownership and physical identity can change while queued.
            row = registry.async_get(entity_id)
            if (
                identity != self.monitor.identity
                or entity_id != self.entity_id
                or not row
                or row.platform != DOMAIN
                or row.unique_id != self.unique_id
                or row.config_entry_id != self.monitor.coordinator.config_entry.entry_id
            ):
                self._defer_lookup()
                return
            reset = resets[entity_id]
            prior = resets.get(previous) if previous != entity_id else None
            if not reset and prior and not registry.async_get(previous):
                reset = prior
            if reset:
                self._reconcile_reset(reset, sha256(identity[1].encode()).hexdigest())
            self._lookup_delay = None
        except Exception as err:  # noqa: BLE001 - isolate optional Recorder failures
            # Recorder can be disabled, still starting, or temporarily unavailable.
            _LOGGER.debug(
                "Could not recover a previous runtime reset (%s)", type(err).__name__
            )
            self._defer_lookup()

    def _source_key(self, device: str) -> str:
        """Scope continuity to the account and sensor without exposing device IDs."""
        entry = self.monitor.coordinator.config_entry.entry_id
        return sha256(f"{entry}:{self.unique_id}:{device}".encode()).hexdigest()

    def _reconcile_reset(self, row: _RecordedReset, device: str) -> None:
        """Prefer coverage recorded with the measurement to an older restore file."""
        old = self._cycle
        if old and old.reset > row.reset:
            return
        same = old if old and old.reset == row.reset else None
        # An identity change can advance the reset past local midnight.
        # Recorded calendar dates remain authoritative at the date line.
        if same:
            start = same.start
        elif row.start:
            start = row.start
        else:
            start = _legacy_boundary(row.reset, self.period)
        if start is None:
            return
        prior_device = same.device if same else device
        if row.source:
            # A different physical meter must start a distinct Recorder cycle.
            prior_device = device if row.source == self._source_key(device) else ""
        covered = row.days
        if (
            same
            and not covered
            and self.period in ("week", "month")
            and row.through
            and _period_start(row.through, self.period) == start
        ):
            # Only infer legacy dates with a matching local cycle. A reading
            # taken while Recorder was absent cannot establish coverage.
            # Pre-upgrade states identify the last reported day. A single
            # bucket pins it exactly. Otherwise require only dates through
            # that day, never a later date the cloud had not reported yet.
            first = row.through if row.reported == 1 else start
            covered = frozenset(
                first + timedelta(days=i) for i in range((row.through - first).days + 1)
            )
        annual_points = row.annual_points
        recovering = self.period in ("week", "month") and not covered
        if same and same.device == prior_device:
            if same.recovering_coverage and not covered:
                # Keep the original frozen recovery boundary through a reload.
                return
            covered |= same.covered
            if not row.source:
                annual_points = same.annual_points
        if recovering:
            # Older releases stored the number of possible days, not their
            # identities. Require all of those dates before publishing again.
            if type(row.expected) is int and 1 <= row.expected <= 31:
                covered |= frozenset(
                    start + timedelta(days=i) for i in range(row.expected)
                )
            else:
                covered = frozenset()
        self._cycle = _Cycle(
            self.unique_id,
            prior_device,
            start,
            row.reset,
            covered,
            annual_points,
            recovering_coverage=recovering,
        )

    @property
    def extra_restore_state_data(self) -> ExtraStoredData | None:
        if self._lookup_delay is not None or (
            self._restoring and self.state_class == SensorStateClass.TOTAL
        ):
            return _PendingReset(self.unique_id, self._cycle)
        if self._cycle and "recorder" not in self.hass.config.components:
            # Local coverage is useful while Recorder is absent. It cannot
            # establish which dates contributed to an older recorded total.
            return replace(self._cycle, recorder_absent=True)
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
        if self._lookup_delay is not None:
            withhold("recorder_lookup_pending", retry_seconds=self._lookup_delay)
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
            if self._cycle and reset <= self._cycle.reset:
                # Crossing the date line can give successive local dates the
                # same UTC midnight (or reverse their order). Recorder needs
                # a distinct reset to count the new day instead of a correction.
                reset = self._cycle.reset + timedelta(seconds=1)
            self._cycle = _Cycle(self.unique_id, device, start, reset, frozenset())
        elif self._cycle.device != device:
            # A replacement is a new meter even within the same calendar
            # period. Reusing last_reset books the change as a signed correction.
            self._cycle = _Cycle(
                self.unique_id,
                device,
                start,
                self._cycle.reset + timedelta(seconds=1),
                frozenset(),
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
        if self._cycle.recovering_coverage and not self._cycle.covered:
            # Recorder has an earlier total but no list of contributing dates.
            # Require every possible date through the first recovery report.
            # Freeze this boundary across reloads so a one-day reporting lag
            # cannot keep pushing it forward. A new cycle starts independently.
            self._cycle = replace(
                self._cycle,
                covered=frozenset(
                    start + timedelta(days=i)
                    for i in range((monitor.report_day - start).days + 1)
                ),
            )
        if not self._cycle.covered <= period.covered_days:
            withhold(
                "recovering_coverage"
                if self._cycle.recovering_coverage
                else "lost_days",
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
            not self._restoring
            and self.translation_key in self.monitor.active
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
            if self.period == "today":
                attrs["waiting_for_daily_report"] = self.monitor.waiting_for_daily_report(
                    self.translation_key
                )
            if series := self.monitor.history.statistic_id(self.mode):
                attrs["history_statistic_id"] = series
            if self._cycle and "recorder" in self.hass.config.components:
                # Store provenance alongside the value. HA's restore file is
                # independent and can lag Recorder after power loss.
                cycle = self._cycle
                attrs["runtime_source"] = self._source_key(cycle.device)
                attrs["runtime_period_start"] = cycle.start.isoformat()
                if self.period in ("week", "month"):
                    attrs["covered_dates"] = [
                        d.isoformat() for d in sorted(cycle.covered)
                    ]
                elif self.period == "year" and cycle.covered:
                    # A published year has contiguous coverage. Retain the
                    # individual report dates to detect lost monthly points.
                    attrs["annual_through"] = max(cycle.covered).isoformat()
                    attrs["annual_report_dates"] = [
                        d.isoformat() for d in sorted(cycle.annual_points)
                    ]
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
    pending_daily = (
        sorted(key for key in monitor.active if monitor.waiting_for_daily_report(key))
        if monitor
        else []
    )
    withheld = (
        {
            key: detail
            for key, detail in monitor.incomplete.items()
            if key in monitor.active
        }
        if monitor
        else {}
    )
    recovery = (
        {key: dict(detail) for key, detail in monitor.pending_recovery.items() if key in monitor.active}
        if monitor else {}
    )
    for key, detail in recovery.items():
        # Merge rather than discard coverage information from the report.
        withheld[key] = {**withheld.get(key, {}), **detail}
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
        "waiting_for_daily_report": bool(pending_daily),
        "pending_daily_sensors": pending_daily,
        "withheld_totals": sorted(withheld),
        "withheld_details": withheld,
        "pending_recorder_recovery": recovery,
        "recorder_recovery_timing": monitor.reset_reader.diagnostics() if monitor else {},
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
