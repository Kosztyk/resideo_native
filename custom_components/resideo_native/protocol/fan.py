"""FlyCatcher fan overrides from Resideo Android 6.21.2 (y9/u.c and y9/w)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .device import Thermostat
from .errors import CommandError
from .schedule_target import internal_hash


@dataclass(frozen=True, slots=True)
class PendingFan:
    """An accepted selection awaiting a matching cloud observation."""

    mode: str
    expires: float


@dataclass(slots=True)
class FanTarget:
    """Pin the selected physical fan across lock waits and fresh observations."""

    location: str
    device_id: str
    mode: str
    identity: str | None = None

    def check(self, device: Thermostat | None, cached: str | None) -> Thermostat:
        if (
            device is None
            or device.raw.get("isAlive", True) is not True
            or device.location_id != self.location
            or device.device_id != self.device_id
            or device.fan_family != "flycatcher"
            or self.mode not in device.allowed_fan_modes
        ):
            raise CommandError("The thermostat or its fan capabilities changed")
        identities = {
            self.identity, cached, internal_hash(device.raw), device.retained_internal_hash
        } - {None}
        if len(identities) > 1:
            raise CommandError("The thermostat identity changed. Refresh before retrying")
        if identities:
            self.identity = identities.pop()
        return device


class RecheckFan(Exception):
    """The preflight expired before delivery or the server rejected its token."""

    def __init__(self, *, unauthorized: bool = False) -> None:
        super().__init__()
        self.unauthorized = unauthorized


class FanWrite(dict):
    """Only the dictionary payload is transmitted. The guard stays local."""

    def __init__(
        self,
        payload: dict[str, str],
        target: FanTarget,
        generation: int,
        token: object,
        renewed: bool,
    ) -> None:
        super().__init__(payload)
        self.target = target
        self.generation = generation
        self.token = token
        self.renewed = renewed


def _schedule_type(device: Thermostat) -> str | None:
    # StatDeviceResponse accepts either spelling for the nested schedule object.
    result = None
    for key in ("scheduleType", "schedule"):
        schedule = device.raw.get(key)
        if schedule is None:
            continue
        kind = schedule.get("scheduleType") if isinstance(schedule, dict) else None
        if kind not in ("Timed", "Geofence", "None") or (result and kind != result):
            raise CommandError("Cannot determine the thermostat schedule for this fan change")
        result = kind
    return result


def _hold_time(value: object) -> str:
    """Keep the thermostat's local wall time, including an explicit midnight."""
    match = re.fullmatch(
        r"([01]?[0-9]|2[0-3]):([0-5][0-9])(?::00)?",
        value if isinstance(value, str) else "",
    )
    if not match:
        raise CommandError("Resideo did not provide a usable fan hold expiration")
    return f"{int(match[1]):02d}:{match[2]}"


def flycatcher_fan_hold(device: Thermostat) -> dict[str, str]:
    """Apply the app's hold transitions without editing schedules or vacations."""
    values = device.values
    hold = values.get("thermostatSetpointStatus")
    vacation = device.raw.get("vacationHold")
    if hold == "VacationHold" or (
        vacation is not None
        and (not isinstance(vacation, dict) or vacation.get("enabled") is not False)
    ):
        # The app uses a separate vacation write. Never replace vacation settings.
        raise CommandError("Fan changes require a confirmed non-vacation state")
    if hold not in ("NoHold", "TemporaryHold", "HoldUntil", "PermanentHold"):
        raise CommandError("Cannot determine the current thermostat hold for this fan change")

    kind = _schedule_type(device)
    status = device.raw.get("scheduleStatus")
    if status not in (None, "Pause", "Resume"):
        raise CommandError("Cannot determine whether the thermostat schedule is enabled")
    if status == "Pause" or kind == "None":
        return {"HoldStatus": "PermanentHold"}
    if status != "Resume" or kind is None:
        raise CommandError("The active thermostat schedule is unknown")
    if kind == "Geofence":
        return {"HoldStatus": "TemporaryHold"}
    if hold == "PermanentHold":
        return {"HoldStatus": "PermanentHold"}

    # Preserve a timed override exactly. For a new override use the thermostat's
    # next transition. Never guess from a cached weekly plan or default to 00:00.
    field = "holdUntil" if hold == "HoldUntil" else "nextPeriodTime"
    return {"HoldStatus": "HoldUntil", "HoldUntil": _hold_time(values.get(field))}
