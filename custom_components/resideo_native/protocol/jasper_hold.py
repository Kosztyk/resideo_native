"""Heating-only Jasper timed overrides, following the Android 6.21.2 setpoint path."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, tzinfo

from .control import ControlTarget, temperature_matches
from .device import Thermostat
from .errors import CommandError
from .thermostat_hold import (
    HoldPlan,
    hold_time,
    native_hold_matches,
    schedule_kind,
    vacation_active,
    validated_status,
)


def utc_now() -> datetime:
    return datetime.now(UTC)


def _boost_end(now: datetime, duration: int, zone: tzinfo) -> datetime:
    """The device receives a clock only, with no day, seconds or UTC offset."""
    if type(duration) is not int or not 1 <= duration <= 1439:
        raise CommandError("Choose a whole number of minutes from 1 to 1439")
    end = now.replace(second=0, microsecond=0) + timedelta(minutes=duration)
    start_local = now.astimezone(zone)
    end_local = end.astimezone(zone)
    if start_local.utcoffset() != end_local.utcoffset() or any(
        local.replace(fold=0).utcoffset() != local.replace(fold=1).utcoffset()
        for local in (start_local, end_local)
    ):
        raise CommandError("Choose a boost outside a daylight saving time change")
    return end


class JasperHold(ControlTarget):
    """Pin the selected temperature, device identity and local expiry through dispatch."""

    def __init__(
        self,
        device: Thermostat,
        *,
        zone: tzinfo | None = None,
        temperature: float | None = None,
        duration: int | None = None,
    ) -> None:
        if (
            device.fan_family != "jasper"
            or not device.climate_family_confirmed
            or not device.heating_only
            or device.mode != "Heat"
            or device.heating_observation_reason is not None
        ):
            raise CommandError(
                "A heating-only Jasper thermostat in Heat mode is required"
            )
        status = validated_status(device)
        kind = schedule_kind(device)
        if device.raw.get("scheduleStatus") != "Resume" or kind not in ("Timed", None):
            raise CommandError(
                "A temporary heating hold requires an active timed schedule"
            )
        # Some Jasper locations omit the schedule type. Confirm it from the
        # device's schedule endpoint during preflight before authorizing a PUT.
        self.verify_schedule = kind is None
        super().__init__(device, "jasper_hold")
        now = utc_now()
        self.deadline: datetime | None = None
        if duration is None and temperature is None:
            self.heat = device.validate_temperature(device.setpoint("heat"), "heat")
            until = hold_time(device.values.get("nextPeriodTime"))
            if zone is not None:
                local = now.astimezone(zone)
                hour, minute = map(int, until.split(":"))
                if (hour, minute) == (local.hour, local.minute):
                    raise CommandError(
                        "The scheduled period is changing. Wait for a fresh update"
                    )
                end = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
                if end < local:
                    end += timedelta(days=1)
                if end.replace(fold=0).utcoffset() != end.replace(fold=1).utcoffset():
                    raise CommandError(
                        "Cannot safely resolve the next period during a clock change"
                    )
                self.deadline = end.astimezone(UTC)
        else:
            if zone is None:
                raise CommandError(
                    "Heating boost requires the Resideo location's time zone"
                )
            if status == "PermanentHold":
                raise CommandError(
                    "Resume the schedule before starting a heating boost"
                )
            self.heat = device.validate_temperature(temperature, "heat")
            step = 0.5 if device.unit == "Celsius" else 1.0
            if self.heat % step:
                raise CommandError("Use a heating target in 0.5 °C or 1 °F increments")
            self.deadline = _boost_end(now, duration, zone)
            until = self.deadline.astimezone(zone).strftime("%H:%M")
        self.plan = HoldPlan("HoldUntil", until)
        self.zones = device.location_time_zones

    def check(self, published, observed, capabilities):
        super().check(published, observed, capabilities)
        for device in (published, observed):
            if not capabilities.permits_heating_schedule(device):
                raise CommandError(
                    "Heating capabilities changed. Refresh before retrying"
                )

    def write_budget(self, maximum: float) -> float:
        """Bound connection setup so an expiring clock cannot roll into tomorrow."""
        if self.deadline is None:
            return maximum
        remaining = (self.deadline - utc_now()).total_seconds() - 5
        if remaining <= 0:
            raise CommandError(
                "The requested hold is about to expire. Choose a later time"
            )
        return min(maximum, remaining)

    def matches(self, device: Thermostat) -> bool:
        try:
            return (
                device.fan_family == "jasper"
                and device.climate_family_confirmed
                and device.heating_only
                and device.location_time_zones == self.zones
                and device.raw.get("scheduleStatus") == "Resume"
                and schedule_kind(device) in ("Timed", None)
                and not vacation_active(device)
                and (self.deadline is None or self.deadline > utc_now())
                and native_hold_matches(device, self.plan)
                and temperature_matches(device, mode="Heat", heat=self.heat)
            )
        except CommandError:
            return False
