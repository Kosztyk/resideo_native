"""Keep ordinary commands bound to the hardware and settings used to build them."""

from .errors import CommandError
from .schedule_target import ScheduleTarget, ScheduleTargetChanged


def _settings(device, kind):
    """Compare only fields used to authorize or encode this operation."""
    if kind == "water":
        zone = device.hot_water
        return bool(zone and zone.online and zone.can_control)
    if kind == "fan":
        return device.fan_family, frozenset(device.allowed_fan_modes)
    if kind == "priority":
        return (
            device.supports_rooms,
            device.schedule_enabled,
            device.values.get("thermostatSetpointStatus"),
            device.values.get("holdUntil"),
        )
    if kind == "hold":
        return device.values.get("nextPeriodTime")
    modes = frozenset(device.allowed_modes)
    if kind == "mode":
        return modes
    return (
        modes,
        device.in_auto_mode,
        device.supports_temperature_range,
        device.temperature_limits("heat"),
        device.temperature_limits("cool"),
        device.thermostat.get("deadband"),
    )


_CHANGED = "Thermostat information changed. Refresh before retrying"


class ControlTarget:
    """Pin before waiting for a lock, recheck after every token wait."""

    def __init__(self, device, kind):
        self.kind = kind
        self.device_id = device.device_id
        try:
            self.target = ScheduleTarget(device, kind == "water")
        except ScheduleTargetChanged as err:
            raise CommandError(_CHANGED) from err
        self.settings = _settings(device, kind)
        self.priority = device.room_priority

    def check(self, published, observed, capabilities):
        # Only full discovery contains room metadata. A command read alone
        # cannot grant new room permissions or replace published room IDs.
        if self.kind == "priority" and self.priority != published.room_priority:
            raise CommandError(_CHANGED)
        for device in (published, observed):
            try:
                self.target.check_device(
                    device,
                    status_only=self.kind != "temperature",
                    capabilities=capabilities,
                )
            except (ScheduleTargetChanged, CommandError) as err:
                raise CommandError(_CHANGED) from err
            if self.settings != _settings(device, self.kind):
                raise CommandError(_CHANGED)


class ControlWrite(dict):
    """Keep dispatch metadata outside the serialized request body."""

    def __init__(self, payload, target):
        super().__init__(payload)
        self.target = target
