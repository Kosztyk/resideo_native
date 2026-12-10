"""FlyCatcher fan overrides from Resideo Android 6.21.2 (y9/u.c and y9/w)."""

from __future__ import annotations

from dataclasses import dataclass

from .device import Thermostat
from .errors import CommandError
from .schedule_target import internal_hash
from .thermostat_hold import schedule_hold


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
            or not device.online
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


def flycatcher_fan_hold(device: Thermostat) -> dict[str, str]:
    """Encode the shared implicit hold using the fan endpoint's wire fields."""
    plan = schedule_hold(device)
    result = {"HoldStatus": plan.status}
    if plan.until is not None:
        result["HoldUntil"] = plan.until
    return result
