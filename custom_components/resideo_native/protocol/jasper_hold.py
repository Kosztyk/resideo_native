"""Heating-only Jasper timed overrides, following the Android 6.21.2 setpoint path."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, tzinfo

from .control import ControlTarget, temperature_matches
from .device import Thermostat
from .errors import CommandError
from .jasper_clock import expiry_difference, jasper_clock
from .thermostat_hold import (
    HoldPlan,
    hold_time,
    schedule_kind,
    vacation_active,
    validated_status,
)


def utc_now() -> datetime:
    return datetime.now(UTC)


def _boost_step(device: Thermostat) -> int | None:
    """Use only the advertised step. The schedule editor has a separate default."""
    if device.raw.get("allowedTimeIncrements") is None:
        return None
    step = device.schedule_time_step
    if step is None:
        raise CommandError("The thermostat reported an invalid time increment")
    return step


def _boost_end(
    now: datetime, duration: int, zone: tzinfo, step: int | None
) -> tuple[datetime, int]:
    """Choose one representable expiry and pin it for both dispatch and readback."""
    if type(duration) is not int or not 1 <= duration <= 1439:
        raise CommandError("Choose a whole number of minutes from 1 to 1439")
    requested = now.replace(second=0, microsecond=0) + timedelta(minutes=duration)
    start_local = now.astimezone(zone)
    requested_local = requested.astimezone(zone)
    adjustment = 0
    if step is not None:
        # The Android Specific time picker (N9/c -> va/c) lists local minutes
        # from zero in allowedTimeIncrements. Select the nearest, earlier on ties.
        remainder = requested_local.minute % step
        adjustment = -remainder if 2 * remainder <= step else step - remainder
        if abs(adjustment) > min(5, duration // 4):
            raise CommandError(
                f"This thermostat uses {step}-minute steps. Choose a duration "
                "ending on a supported minute to avoid changing the boost too much"
            )
        if duration + adjustment >= 1440:
            raise CommandError("Choose a shorter boost ending less than 24 hours ahead")
    end = requested + timedelta(minutes=adjustment)
    # The wire clock has no date or UTC offset. Check both ends, including
    # a transition crossed only by rounding, before discarding that information.
    for local in (start_local, requested_local, end.astimezone(zone)):
        if (
            local.utcoffset() != start_local.utcoffset()
            or local.replace(fold=0).utcoffset() != local.replace(fold=1).utcoffset()
        ):
            raise CommandError("Choose a boost outside a daylight saving time change")
    return end, adjustment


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
        self.action = "temporary_hold" if duration is None else "boost_heating"
        self.delivery = "not_sent"
        self.duration = duration
        self.step: int | None = None
        self.adjustment = 0
        self.expiry_difference: int | None = None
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
            self.step = _boost_step(device)
            self.deadline, self.adjustment = _boost_end(now, duration, zone, self.step)
            until = self.deadline.astimezone(zone).strftime("%H:%M")
        self.plan = HoldPlan("HoldUntil", until)
        self.zones = device.location_time_zones

    def check(self, published, observed, capabilities):
        super().check(published, observed, capabilities)
        for device in (published, observed):
            if self.duration is not None and _boost_step(device) != self.step:
                raise CommandError(
                    "Thermostat time increment changed. Refresh before retrying"
                )
            if not capabilities.permits_heating_schedule(device):
                raise CommandError(
                    "Heating capabilities changed. Refresh before retrying"
                )

    def write_budget(self, maximum: float) -> float:
        """Bound connection setup so an expiring clock cannot roll into tomorrow."""
        if self.deadline is None:
            return maximum
        remaining = (self.deadline - utc_now()).total_seconds()
        if remaining <= 5:
            raise CommandError(
                "The requested hold is about to expire. Choose a later time"
            )
        if self.duration is not None and remaining < self.duration * 60 / 2:
            raise CommandError(
                "Less than half the boost remains. Choose a later expiry"
            )
        return min(maximum, remaining - 5)

    def time_remaining(self, maximum: float) -> float:
        """Stop verification if the requested hold has already ended."""
        if self.deadline is None:
            return maximum
        return min(maximum, max(0.0, (self.deadline - utc_now()).total_seconds()))

    def _evaluate(self, device: Thermostat) -> tuple[list[str], int | None]:
        """Compare state exactly. The signed difference is diagnostic only."""
        issues = []
        if (
            device.fan_family != "jasper"
            or not device.climate_family_confirmed
            or not device.heating_only
        ):
            issues.append("device_changed")
        if device.heating_observation_reason is not None:
            issues.append("device_unavailable")
        if device.location_time_zones != self.zones:
            issues.append("time_zone_changed")
        try:
            if device.raw.get("scheduleStatus") != "Resume" or schedule_kind(
                device
            ) not in ("Timed", None):
                issues.append("schedule_inactive")
        except CommandError:
            issues.append("schedule_unknown")
        if vacation_active(device):
            issues.append("vacation_hold")
        if device.mode != "Heat":
            issues.append("mode_mismatch")
        elif not temperature_matches(device, mode="Heat", heat=self.heat):
            issues.append("temperature_mismatch")
        # Android y9/w.k clears the expiry for TemporaryHold. A leftover
        # holdUntil or a matching nextPeriodTime does not prove a timed hold.
        status = device.values.get("thermostatSetpointStatus")
        if status != self.plan.status:
            issues.append(
                {
                    "TemporaryHold": "temporary_without_timer",
                    "NoHold": "no_hold",
                    "PermanentHold": "permanent_hold",
                }.get(status, "status_unknown")
                if isinstance(status, str)
                else "status_unknown"
            )
        raw = device.values.get("holdUntil")
        expiry = jasper_clock(raw)
        difference = None
        if expiry is None:
            issues.append("expiry_missing" if raw is None else "expiry_format")
        else:
            if status == self.plan.status:
                difference = expiry_difference(expiry, self.plan.until)
            if expiry != self.plan.until:
                issues.append("expiry_mismatch")
        if self.deadline is not None and self.deadline <= utc_now():
            issues.append("expired")
        return issues, difference

    def observe(self, device: Thermostat) -> list[str]:
        """Record a difference only from a fresh post-command observation."""
        issues, self.expiry_difference = self._evaluate(device)
        return issues

    def matches(self, device: Thermostat) -> bool:
        """Preflight must never populate the confirmation history."""
        issues, _ = self._evaluate(device)
        return not issues
