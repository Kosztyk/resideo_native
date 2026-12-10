"""FlyCatcher hold semantics traced from Android 6.21.2.

Preset changes: y9/u.E -> updateAdHocOverride -> Dd/d.f.
Temperature changes: y9/u.o -> y9/w.a,d,f,g,i; SetpointWithStatus /
AutoSetpointWithStatus. Explicit HA permanent preference remains an override.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .device import Thermostat
from .errors import CommandError


@dataclass(frozen=True, slots=True)
class HoldPlan:
    status: str
    until: str | None = None

    def fields(self, *, temperature: bool) -> dict[str, str]:
        result = {"thermostatSetpointStatus" if temperature else "Status": self.status}
        if self.until is not None:
            result["holdUntil" if temperature else "HoldUntil"] = self.until
        return result


def hold_time(value: object) -> str:
    """Native local HH:mm. Never fabricate midnight or an expiry."""
    match = re.fullmatch(r"([01]?[0-9]|2[0-3]):([0-5][0-9])(?::00)?",
                         value if isinstance(value, str) else "")
    if not match:
        raise CommandError("Resideo did not provide a usable thermostat hold expiration")
    return f"{int(match[1]):02d}:{match[2]}"


def schedule_kind(device: Thermostat) -> str | None:
    result = None
    for key in ("scheduleType", "schedule"):
        schedule = device.raw.get(key)
        if schedule is None:
            continue
        kind = schedule.get("scheduleType") if isinstance(schedule, dict) else None
        if kind not in ("Timed", "Geofence", "None") or (result and kind != result):
            raise CommandError("Cannot determine the thermostat schedule for this hold change")
        result = kind
    return result


def vacation_active(device: Thermostat) -> bool:
    vacation = device.raw.get("vacationHold")
    return device.values.get("thermostatSetpointStatus") == "VacationHold" or (
        vacation is not None and (not isinstance(vacation, dict) or vacation.get("enabled") is not False)
    )


def _validated_status(device: Thermostat) -> str:
    if vacation_active(device):
        raise CommandError("Cannot change a thermostat hold during an active or unknown vacation hold")
    current = device.values.get("thermostatSetpointStatus")
    if current not in ("NoHold", "TemporaryHold", "HoldUntil", "PermanentHold"):
        raise CommandError("Cannot determine the current thermostat hold")
    return current


def flycatcher_hold(device: Thermostat, requested: str, *, temperature: bool) -> HoldPlan:
    if requested not in ("NoHold", "TemporaryHold", "PermanentHold") or (temperature and requested == "NoHold"):
        raise CommandError("Unsupported hold status")
    if requested in ("NoHold", "PermanentHold"):
        _validated_status(device)
        return HoldPlan(requested)
    return schedule_hold(device, explicit_temporary=not temperature)


def schedule_hold(device: Thermostat, *, explicit_temporary: bool = False) -> HoldPlan:
    """Fan and temperature changes share Android's implicit schedule policy."""
    current = _validated_status(device)
    kind = schedule_kind(device)
    state = device.raw.get("scheduleStatus")
    if state not in (None, "Resume", "Pause"):
        raise CommandError("Cannot determine whether the thermostat schedule is enabled")
    if state == "Pause" or kind == "None":
        if not explicit_temporary:
            return HoldPlan("PermanentHold")
        # There is no next period to which a temporary preset could expire.
        raise CommandError("Temporary hold requires an active thermostat schedule")
    if state != "Resume" or kind is None:
        raise CommandError("The active thermostat schedule is unknown")
    if kind == "Geofence":
        return HoldPlan("TemporaryHold")
    if not explicit_temporary and current == "PermanentHold":
        return HoldPlan("PermanentHold")
    field = "holdUntil" if current == "HoldUntil" else "nextPeriodTime"
    return HoldPlan("HoldUntil", hold_time(device.values.get(field)))


def native_hold_matches(device: Thermostat, plan: HoldPlan) -> bool:
    if device.values.get("thermostatSetpointStatus") != plan.status:
        return False
    if plan.until is None:
        return True
    try:
        return hold_time(device.values.get("holdUntil")) == plan.until
    except CommandError:
        return False


def auto_setpoint_mode(device: Thermostat) -> str:
    """Use the raw automatic direction, not HA's normalized Auto mode."""
    mode = device.values.get("mode")
    if mode in ("AutoHeat", "Heat"):
        return "Heat"
    if mode in ("AutoCool", "Cool"):
        return "Cool"
    return "Auto"
