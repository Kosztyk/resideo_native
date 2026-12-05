"""Reconcile late daily HVAC reports into separate Recorder chart series."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from hashlib import sha256
from typing import TYPE_CHECKING

from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_conversion import DurationConverter

from .const import DOMAIN
from .protocol.runtime_report import RuntimePage

if TYPE_CHECKING:
    from homeassistant.components.recorder.models import StatisticData
    from homeassistant.components.recorder.statistics import StatisticsRow

_LOGGER = logging.getLogger(__name__)
# The app requests two monthly reports, each containing at most 31 dates.
_WINDOW = timedelta(days=62)
_DAY = timedelta(days=1)
_READ_TIMEOUT = 30


def _stored_points(
    existing: list[StatisticsRow],
) -> tuple[dict[date, tuple[datetime, float | None]], set[date]]:
    """Recover report dates independently of the thermostat's current zone.

    Beta 2 placed local noon at a whole UTC hour. With offsets from UTC−12
    through UTC+14, that falls between 22:00 the previous UTC day and 00:00
    the next. At either edge two dates are possible. Keep both candidates
    untouched, as well as any dates already represented more than once.
    """
    known = {}
    ambiguous = set()
    for row in existing:
        start = datetime.fromtimestamp(row["start"], UTC)
        day = start.date()
        if start.hour == 0:
            ambiguous.update((day - _DAY, day))
        elif start.hour >= 22:
            ambiguous.update((day, day + _DAY))
        elif day in known:
            ambiguous.add(day)
        else:
            known[day] = (start, row["mean"])
    return known, ambiguous


def _report_stamp(day: date, zone: tzinfo) -> datetime:
    """Keep the report date in both UTC and local time, near local noon.

    Reserve 01:00–21:00 UTC for unambiguous dates, including after a restart
    or a location timezone correction. Recorder requires whole UTC hours.
    """
    noon = datetime.combine(day, time(12), zone).astimezone(UTC)
    midnight = datetime.combine(day, time.min, UTC)
    hour = (noon - midnight) // timedelta(hours=1)
    return midnight + timedelta(hours=max(1, min(hour, 21)))


def _changed_points(
    reported: dict[date, float],
    known: dict[date, tuple[datetime, float | None]],
    ambiguous: set[date],
    zone: tzinfo,
) -> list[StatisticData]:
    """Reuse a stored timestamp for corrections. Leave absent dates untouched."""
    changes: list[StatisticData] = []
    for day, hours in sorted(reported.items()):
        if day in ambiguous:
            continue
        if day in known:
            start, previous = known[day]
            if previous == hours:
                continue
        else:
            start = _report_stamp(day, zone)
        changes.append({"start": start, "mean": hours, "min": hours, "max": hours})
    return changes


class RuntimeHistory:
    """Import completed daily observations when an enabled sensor is recorded."""

    def __init__(self, hass: HomeAssistant, entry_id: str, device_id: str) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.device_id = device_id
        # Use the same hardware identity as the HA device registry. Renaming a
        # sensor or re-adding the account keeps its history and hides the raw ID.
        self._key = sha256(device_id.encode()).hexdigest()[:20]
        self._warned_ambiguous = False

    def statistic_id(self, mode: str) -> str | None:
        """Check current registry ownership and Recorder inclusion before import."""
        if (
            mode not in ("heating", "cooling")
            or "recorder" not in self.hass.config.components
        ):
            return None
        # Recorder is optional. Its dependencies may be absent when disabled.
        from homeassistant.components import recorder

        try:
            instance = recorder.get_instance(self.hass)
        except KeyError:
            return None
        if not instance.enabled:
            return None
        registry = er.async_get(self.hass)
        for period in ("today", "yesterday", "week", "month", "previous_month", "year"):
            unique_id = f"{self.device_id}_runtime_{mode}_{period}"
            entity_id = registry.async_get_entity_id("sensor", DOMAIN, unique_id)
            entry = registry.async_get(entity_id) if entity_id else None
            if (
                entry
                and entry.config_entry_id == self.entry_id
                and entry.disabled_by is None
                and recorder.is_entity_recorded(self.hass, entry.entity_id)
            ):
                return f"{DOMAIN}:daily_{mode}_{self._key}"
        return None

    async def async_sync(
        self, page: RuntimePage, today: date, zone: tzinfo, modes: set[str], name: str
    ) -> None:
        """Read at most two months once for all eligible modes, then queue changes."""
        try:
            first = today - _WINDOW
            targets = {}
            for mode in modes:
                series = self.statistic_id(mode)
                if not series:
                    continue
                completed = {
                    day: hours
                    for day, hours in page.values.get(mode, {}).items()
                    if first <= day < today
                }
                if completed:
                    targets[series] = (mode, completed)
            if not targets:
                return
            from homeassistant.components import recorder
            from homeassistant.components.recorder.models import (
                StatisticMeanType,
                StatisticMetaData,
            )
            from homeassistant.components.recorder.statistics import (
                async_add_external_statistics,
                statistics_during_period,
            )

            instance = recorder.get_instance(self.hass)
            # Include beta 2 points either side of the report-date window.
            async with asyncio.timeout(_READ_TIMEOUT):
                existing = await instance.async_add_executor_job(
                    statistics_during_period,
                    self.hass,
                    datetime.combine(first - _DAY, time.min, UTC),
                    datetime.combine(today + _DAY, time.min, UTC),
                    set(targets),
                    "hour",
                    {DurationConverter.UNIT_CLASS: UnitOfTime.HOURS},
                    {"mean"},
                )
            for series, (mode, completed) in targets.items():
                # A sensor or Recorder may have been disabled during the read.
                if self.statistic_id(mode) != series:
                    continue
                known, ambiguous = _stored_points(existing.get(series, []))
                if not self._warned_ambiguous and ambiguous.intersection(completed):
                    _LOGGER.warning(
                        "Some existing daily runtime statistics have ambiguous report "
                        "dates. Those dates were left untouched to preserve history"
                    )
                    self._warned_ambiguous = True
                changes = _changed_points(completed, known, ambiguous, zone)
                if changes:
                    metadata = StatisticMetaData(
                        statistic_id=series,
                        source=DOMAIN,
                        name=f"{name} daily {mode} runtime",
                        unit_of_measurement=UnitOfTime.HOURS,
                        unit_class=DurationConverter.UNIT_CLASS,
                        mean_type=StatisticMeanType.ARITHMETIC,
                        has_sum=False,
                    )
                    async_add_external_statistics(self.hass, metadata, changes)
        except Exception as err:  # noqa: BLE001 - isolate optional Recorder failures
            # A Recorder outage must not interrupt device polling. A fresh read
            # on the next report retries missing writes, including after restart.
            _LOGGER.warning(
                "Could not update daily runtime statistics (%s)", type(err).__name__
            )
