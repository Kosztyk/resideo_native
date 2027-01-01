"""Keep ordinary commands bound to the hardware and settings used to build them."""

from math import isclose

from .device import number
from .errors import CommandError
from .schedule_target import ScheduleTarget, ScheduleTargetChanged
from .thermostat_hold import vacation_active


def _schedule_evidence(device):
    # Use immutable scalar snapshots, not references to mutable response dicts.
    return tuple(
        (key, repr(device.raw.get(key, {}).get("scheduleType"))
         if isinstance(device.raw.get(key), dict) else repr(device.raw.get(key)))
        for key in ("scheduleType", "schedule")
    )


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
    temperature = (
        modes,
        device.in_auto_mode,
        device.supports_temperature_range,
        device.temperature_limits("heat"),
        device.temperature_limits("cool"),
        device.thermostat.get("deadband"),
    )
    if device.fan_family == "flycatcher" or kind in ("flycatcher_hold", "jasper_hold"):
        temperature += (
            device.fan_family, normalized_mode(device),
            device.values.get("mode"),
            device.values.get("thermostatSetpointStatus"),
            device.values.get("holdUntil"), device.values.get("nextPeriodTime"),
            device.raw.get("scheduleStatus"),
            # Pin the schedule type/alias and vacation state used by the plan.
            _schedule_evidence(device), vacation_active(device),
        )
    if kind == "jasper_hold":
        temperature += (device.location_time_zones, device.heating_only)
    if kind in ("flycatcher_hold", "jasper_hold") or (kind == "temperature" and device.in_auto_mode):
        # Hold-only changes must preserve targets. Auto writes carry both
        # limits, including a limit inherited by a one-sided direct call.
        temperature += (active_setpoints(device),)
    return temperature


def normalized_mode(device):
    return "Auto" if device.in_auto_mode else device.mode


def active_setpoints(device):
    """Use only setpoints belonging to the currently selected HVAC mode."""
    mode = normalized_mode(device)
    heat = device.setpoint("heat") if mode in ("Heat", "EmergencyHeat", "Auto") else None
    cool = device.setpoint("cool") if mode in ("Cool", "Auto") else None
    return heat, cool


def temperature_matches(device, *, mode, heat=None, cool=None):
    """Compare native-unit targets, not room temperature or equipment demand."""
    if normalized_mode(device) != mode:
        return False
    for kind, requested in (("heat", heat), ("cool", cool)):
        if requested is None:
            continue
        actual = device.setpoint(kind)
        wanted = number(requested)
        if actual is None or wanted is None or not isclose(actual, wanted, rel_tol=0, abs_tol=0.00001):
            return False
    return True


_CHANGED = "Thermostat information changed. Refresh before retrying"


class ControlTarget:
    """Pin before waiting for a lock, recheck after every token wait."""

    def __init__(self, device, kind):
        self.kind = kind
        self.device_id = device.device_id
        self.family = device.fan_family
        self.single_heating_write = (
            self.family == "jasper"
            and kind in ("jasper_hold", "hold", "temperature", "mode")
            and device.heating_only
        )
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
            if self.kind != "water" and device.heating_observation_reason is not None:
                raise CommandError(_CHANGED)
            if (
                self.kind in ("mode", "temperature", "hold", "flycatcher_hold", "jasper_hold", "fan")
                and (not device.climate_family_confirmed or device.fan_family != self.family)
            ):
                raise CommandError(_CHANGED)
            try:
                self.target.check_device(
                    device,
                    status_only=self.kind not in ("temperature", "flycatcher_hold", "jasper_hold"),
                    capabilities=capabilities,
                )
            except (ScheduleTargetChanged, CommandError) as err:
                raise CommandError(_CHANGED) from err
            if self.settings != _settings(device, self.kind):
                raise CommandError(_CHANGED)


class ControlWrite(dict):
    """Keep dispatch metadata outside the serialized request body."""

    def __init__(self, payload, target, *, generation=None, token=None):
        super().__init__(payload)
        self.target = target
        self.generation = generation
        self.token = token
