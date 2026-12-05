"""Pin the thermostat and optional DHW zone throughout one schedule operation."""

import json
from hashlib import sha256

from .errors import CommandError, InvalidResponse


class ScheduleTargetChanged(InvalidResponse):
    """A response identifies a different device, zone or location."""


def _identifier(value):
    if isinstance(value, str):
        return value.strip() or None
    return str(value) if type(value) is int else None


def _alias(raw, key):
    values = {
        _identifier(value)
        for field, value in raw.items()
        if field.casefold() == key and value is not None
    }
    if None in values or len(values) > 1:
        raise ScheduleTargetChanged("Invalid or conflicting device identifiers")
    return next(iter(values), None)


def internal_id(raw):
    """Recognize deviceInternalID and deviceInternalId without guessing conflicts."""
    return _alias(raw, "deviceinternalid")


def _hash(value):
    return sha256(value.casefold().encode()).hexdigest() if value else None


def internal_hash(raw):
    """Use the same normalized identity as the persistent capability cache."""
    return _hash(internal_id(raw))


def _zone_id(zone):
    return _alias(zone.raw, "deviceid") if zone else None


class ScheduleTarget:
    """Keep known identity across partial polls, lock waits and cloud readbacks."""

    def __init__(self, device, hot_water):
        self.parent = device.device_id
        self.location = device.location_id
        self.hot_water = hot_water
        self.zone = _zone_id(device.hot_water) if hot_water else None
        self.units = (device.unit, device.wire_unit)
        self.parent_internal = self.zone_internal = None
        self.reported = set()
        self.check_device(device)

    @property
    def scope(self):
        """Fingerprint inputs must remain stable when optional fields disappear."""
        return (
            self.parent,
            self.location,
            self.parent_internal,
            self.hot_water,
            self.zone,
            self.zone_internal,
            None if self.hot_water else self.units,
        )

    def revision(self, raw):
        """Keep hardware identifiers private and bind review to the exact target."""
        data = json.dumps([self.scope, raw], sort_keys=True, separators=(",", ":"))
        return sha256(data.encode()).hexdigest()

    def check_revision(self, raw, expected):
        if not isinstance(expected, str) or expected != self.revision(raw):
            raise CommandError(
                "Schedule changed or revision is missing; fetch it again before saving"
            )

    def check_device(self, device, *, status_only=False, capabilities=None):
        """Recheck live identity after each await. Omitted IDs cannot erase evidence."""
        zone = device.hot_water if self.hot_water else None
        parent_id = internal_hash(device.raw) or device.retained_internal_hash
        zone_id = (
            internal_hash(zone.raw) or device.retained_zone_internal_hash
            if zone else None
        )
        if capabilities is not None:
            cached = capabilities.internal_hash(self.parent)
            cached_zone = (
                capabilities.zone_internal_hash(self.parent, self.zone)
                if self.hot_water
                else None
            )
            if (parent_id and cached and parent_id != cached) or (
                zone_id and cached_zone and zone_id != cached_zone
            ):
                raise ScheduleTargetChanged(
                    "Thermostat or hot-water zone changed. Reload the schedule"
                )
            parent_id = parent_id or cached
            zone_id = zone_id or cached_zone
        if (
            device.device_id != self.parent
            or device.location_id != self.location
            or _zone_id(zone) != self.zone
            or (
                parent_id and self.parent_internal and parent_id != self.parent_internal
            )
            or (zone_id and self.zone_internal and zone_id != self.zone_internal)
        ):
            raise ScheduleTargetChanged(
                "Thermostat or hot-water zone changed. Reload the schedule"
            )
        if (
            not self.hot_water
            and not status_only
            and (device.unit, device.wire_unit) != self.units
        ):
            raise CommandError(
                "Thermostat temperature units changed. Reload the schedule"
            )
        parent_id = parent_id or self.parent_internal
        zone_id = zone_id or self.zone_internal
        self._check_internal(self.reported, parent_id, zone_id)
        self.parent_internal, self.zone_internal = parent_id, zone_id

    @staticmethod
    def _check_internal(reported, parent_id, zone_id):
        known = {parent_id, zone_id} - {None}
        if (known and not reported <= known) or (not known and len(reported) > 1):
            raise ScheduleTargetChanged(
                "The returned schedule does not identify the requested device"
            )

    def check_response(self, raw):
        """Allow legacy omissions and a known DHW alias. Check every explicit scope."""
        targets = {self.parent, self.zone} - {None}
        reported = self.reported.copy()
        absent = (
            raw.get("scheduleType") in (None, "None")
            and raw.get("timedSchedule") is None
            and raw.get("geoFenceSchedule") is None
        )
        for container in (raw, raw.get("timedSchedule"), raw.get("geoFenceSchedule")):
            if not isinstance(container, dict):
                continue
            for field, value in container.items():
                if value is None:
                    continue
                key = field.casefold()
                if key == "deviceid":
                    matches = _identifier(value) in targets
                elif key == "deviceids":
                    ids = (
                        {_identifier(item) for item in value}
                        if isinstance(value, list)
                        else {None}
                    )
                    matches = (absent and not ids) or (
                        None not in ids and not targets.isdisjoint(ids)
                    )
                elif key == "locationid":
                    matches = _identifier(value) == self.location
                elif key == "deviceinternalid":
                    identifier = _identifier(value)
                    matches = identifier is not None
                    reported.add(_hash(identifier))
                else:
                    continue
                if not matches:
                    raise ScheduleTargetChanged(
                        "The returned schedule does not identify the requested device or location"
                    )
        self._check_internal(reported, self.parent_internal, self.zone_internal)
        self.reported = reported


class ScheduleWrite(dict):
    """Carry the target only as a local attribute until the HTTP send boundary."""

    __slots__ = ("reviewed_scope", "target")

    def __init__(self, payload, target):
        super().__init__(payload)
        self.target = target
        self.reviewed_scope = target.scope
