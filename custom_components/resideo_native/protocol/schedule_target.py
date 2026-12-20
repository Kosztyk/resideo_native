"""Pin the thermostat and optional DHW zone throughout one schedule operation."""

import json
from hashlib import sha256

from .errors import CommandError, InvalidResponse
from .schedule_na import minimum_gap


class ScheduleTargetChanged(InvalidResponse):
    """A response identifies a different device, zone or location."""

    identity_diagnostics = None


def _identifier(value):
    if isinstance(value, str):
        return value.strip() or None
    return str(value) if type(value) is int else None


def _unset_dhw_identifier(value):
    """Legacy DHW DTO defaults supply no additional assignment evidence."""
    return (type(value) is int and value == 0) or (
        isinstance(value, str) and value.strip() in ("", "0")
    )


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
        self.dual = not hot_water and device.dual_schedule
        self._dual_limits = self._limits(device)
        self.template = None
        self.zone = _zone_id(device.hot_water) if hot_water else None
        self.units = (device.unit, device.wire_unit)
        self.parent_internal = self.zone_internal = None
        self.reported = set()
        # Legacy DHW response metadata is not a discovered hardware identity.
        # Keep it only for the lifetime of this reviewed schedule operation.
        self.dhw_response_id = None
        self.check_device(device)

    def _limits(self, device):
        if not self.dual:
            return None
        return (
            device.temperature_limits("heat"), device.temperature_limits("cool"),
            minimum_gap(device), device.schedule_time_step,
        )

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
        ) + (("dual",) if self.dual else ())

    def revision(self, raw):
        """Keep hardware identifiers private and bind review to the exact target."""
        review = [self.scope, raw]
        if self.template and raw.get("scheduleType") == "None":
            # Any defaults used to seed cancelled slots are part of the review,
            # never part of a persistent device binding or the live schedule.
            review.append(self.template)
        data = json.dumps(review, sort_keys=True, separators=(",", ":"))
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
        if not self.hot_water and not status_only:
            if self.dual != device.dual_schedule:
                raise CommandError("The heating-only or dual schedule capability changed. Reload the schedule")
            if self._dual_limits != self._limits(device):
                raise CommandError("Thermostat limits or time increment changed. Reload the schedule")
        parent_id = parent_id or self.parent_internal
        zone_id = zone_id or self.zone_internal
        self._check_internal(self.reported, parent_id, zone_id)
        if self.dhw_response_id is not None and zone_id and _hash(self.dhw_response_id) != zone_id:
            raise ScheduleTargetChanged(
                "Hot-water zone identity changed. Reload the schedule"
            )
        self.parent_internal, self.zone_internal = parent_id, zone_id

    @staticmethod
    def _check_internal(reported, parent_id, zone_id):
        known = {parent_id, zone_id} - {None}
        if (known and not reported <= known) or (not known and len(reported) > 1):
            raise ScheduleTargetChanged(
                "The returned schedule does not identify the requested device"
            )

    def _identity_evidence(self, container, key, value, absent):
        """Describe a rejected field without echoing any identifier or payload.

        This is observational only: none of these matches authorizes a request.
        Acceptance is decided separately by the existing legacy DHW rules.
        """
        fields = {
            "deviceid": "deviceID",
            "deviceids": "deviceIDs",
            "locationid": "locationID",
            "deviceinternalid": "deviceInternalID",
        }
        types = {
            str: "string", int: "integer", float: "number", bool: "boolean",
            list: "list", dict: "object", type(None): "null",
        }
        items = value if isinstance(value, list) else (value,)
        evidence = {
            "response_container": container,
            "rejected_field": fields[key],
            "value_type": types.get(type(value), "other"),
            "value_count": len(items),
            "invalid_identifier_count": 0,
            "blank_string_count": 0,
            "zero_identifier_count": 0,
            "matches_parent": False,
            "matches_dhw_zone": False,
            "matches_location": False,
            "matches_parent_internal_id": False,
            "matches_dhw_internal_id": False,
            "matches_known_internal_id": False,
            "known_dhw_zone_id": self.zone is not None,
            "known_parent_internal_id": self.parent_internal is not None,
            "known_dhw_internal_id": self.zone_internal is not None,
            "schedule_absent": absent,
            "reason": "field_mismatch",
        }
        for item in items:
            if isinstance(item, str) and not item.strip():
                evidence["blank_string_count"] += 1
            try:
                identifier = _identifier(item)
            except (ValueError, UnicodeError):
                identifier = None
            if identifier is None:
                evidence["invalid_identifier_count"] += 1
                continue
            if identifier == "0":
                evidence["zero_identifier_count"] += 1
            evidence["matches_parent"] |= identifier == self.parent
            evidence["matches_dhw_zone"] |= identifier == self.zone
            evidence["matches_location"] |= identifier == self.location
            try:
                hashed = _hash(identifier)
            except UnicodeError:
                # Malformed JSON strings must not change the original rejection.
                continue
            evidence["matches_parent_internal_id"] |= hashed == self.parent_internal
            evidence["matches_dhw_internal_id"] |= hashed == self.zone_internal
        evidence["matches_known_internal_id"] = (
            evidence["matches_parent_internal_id"] or evidence["matches_dhw_internal_id"]
        )
        return evidence

    def check_response(self, raw, *, diagnostics=False, dhw_metadata_allowed=None):
        """Allow legacy omissions and a known DHW alias. Check every explicit scope."""
        targets = {self.parent, self.zone} - {None}
        # The legacy DHW GET is already scoped to a live, checked parent and
        # zone (unlike the shared heating assignment endpoint). Its optional
        # assignment metadata need not be populated, even for a nonempty week.
        # Never treat a non-default unknown identifier as an omission.
        legacy_dhw = (
            self.hot_water
            and "timedSchedule" in raw
            and raw.get("geoFenceSchedule") is None
        )
        known_internal = {self.parent_internal, self.zone_internal} - {None}

        def matches_dhw_id(value):
            identifier = _identifier(value)
            if _unset_dhw_identifier(value) or identifier in targets:
                return True
            try:
                return _hash(identifier) in known_internal
            except UnicodeError:
                return False

        # Legacy Jasper returns device-scoped DHW routines. Its root deviceID
        # may be an opaque service identifier, rather than a discovery ID.
        # Only the actual scoped GET path may opt into this compatibility rule.
        # It must never authorize a different command address or become a
        # discovered internal identity. All other response fields stay strict.
        root_ids = [value for key, value in raw.items() if key.casefold() == "deviceid"]
        root_id = _identifier(root_ids[0]) if len(root_ids) == 1 else None
        supported_dhw = (
            legacy_dhw
            and raw.get("scheduleType") in (None, "None", "Timed")
            and raw.get("scheduleSubType") in (None, "None", "EMEA")
        )
        opaque_root = None
        if (
            supported_dhw and self.zone and self.parent_internal
            and not self.zone_internal and dhw_metadata_allowed is not None
            and len(root_ids) == 1 and isinstance(root_ids[0], str)
            and root_id and root_id != "0" and not matches_dhw_id(root_ids[0])
            and (isinstance(raw.get("timedSchedule"), dict) or raw.get("scheduleType") == "None")
            and dhw_metadata_allowed(root_id)
        ):
            opaque_root = root_id
        capture = self.hot_water and diagnostics
        if self.dhw_response_id is not None and (
            not supported_dhw or root_id != self.dhw_response_id
            or (opaque_root is None and _hash(root_id) != self.zone_internal)
        ):
            error = ScheduleTargetChanged(
                "The returned hot-water schedule identity changed. Reload the schedule"
            )
            if capture:
                error.identity_diagnostics = self._identity_evidence(
                    "root", "deviceid", root_ids[0] if len(root_ids) == 1 else root_ids, False
                )
                error.identity_diagnostics["reason"] = "dhw_response_id_changed"
            raise error

        reported = self.reported.copy()
        absent = (
            raw.get("scheduleType") in (None, "None")
            and raw.get("timedSchedule") is None
            and raw.get("geoFenceSchedule") is None
        )
        internal_candidate = None
        for container_name, container in (
            ("root", raw),
            ("timedSchedule", raw.get("timedSchedule")),
            ("geoFenceSchedule", raw.get("geoFenceSchedule")),
        ):
            if not isinstance(container, dict):
                continue
            for field, value in container.items():
                if value is None:
                    continue
                key = field.casefold()
                if key == "deviceid":
                    matches = _identifier(value) in targets or (
                        legacy_dhw and matches_dhw_id(value)
                    ) or (
                        container_name in ("root", "timedSchedule") and opaque_root is not None
                        and isinstance(value, str) and _identifier(value) == opaque_root
                    )
                elif key == "deviceids":
                    ids = (
                        {_identifier(item) for item in value}
                        if isinstance(value, list)
                        else {None}
                    )
                    matches = (absent and not ids) or (
                        None not in ids and not targets.isdisjoint(ids)
                    )
                    if legacy_dhw and isinstance(value, list):
                        # An empty list, defaults, or aliases of the pinned
                        # parent/zone are compatible with the legacy URL.
                        # The fallback must not accept a foreign list member.
                        compatible = all(
                            matches_dhw_id(item) or (
                                opaque_root is not None and isinstance(item, str)
                                and _identifier(item) == opaque_root
                            ) for item in value
                        )
                        # Do not let a mixed assignment list independently
                        # contradict an opaque root compatibility observation.
                        matches = compatible if opaque_root is not None else matches or compatible
                elif key == "locationid":
                    matches = _identifier(value) == self.location or (
                        legacy_dhw and _unset_dhw_identifier(value)
                    )
                elif key == "deviceinternalid":
                    if legacy_dhw and _unset_dhw_identifier(value):
                        continue
                    identifier = _identifier(value)
                    matches = identifier is not None
                    hashed = _hash(identifier)
                    reported.add(hashed)
                    if capture and matches and internal_candidate is None and (
                        not known_internal or hashed not in known_internal
                    ):
                        internal_candidate = (container_name, key, value)
                else:
                    continue
                if not matches:
                    error = ScheduleTargetChanged(
                        "The returned schedule does not identify the requested device or location"
                    )
                    if capture:
                        error.identity_diagnostics = self._identity_evidence(
                            container_name, key, value, absent
                        )
                    raise error
        try:
            self._check_internal(reported, self.parent_internal, self.zone_internal)
        except ScheduleTargetChanged as error:
            if capture:
                evidence = (
                    self._identity_evidence(*internal_candidate, absent)
                    if internal_candidate is not None
                    else {
                        "response_container": "prior_response",
                        "rejected_field": "deviceInternalID",
                        "known_parent_internal_id": self.parent_internal is not None,
                        "known_dhw_internal_id": self.zone_internal is not None,
                    }
                )
                evidence["reason"] = (
                    "internal_id_mismatch" if known_internal else "conflicting_internal_ids"
                )
                evidence["distinct_internal_id_count"] = len(reported - {None})
                error.identity_diagnostics = evidence
            raise
        self.reported = reported
        if opaque_root is not None:
            self.dhw_response_id = opaque_root


class ScheduleWrite(dict):
    """Carry the target only as a local attribute until the HTTP send boundary."""

    __slots__ = ("reviewed_scope", "target")

    def __init__(self, payload, target):
        super().__init__(payload)
        self.target = target
        self.reviewed_scope = target.scope
