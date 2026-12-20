"""Retain explicit thermostat capabilities across incomplete location responses."""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from typing import Any

from .device import (
    COOLING_MODES,
    FAHRENHEIT_WIRE_MODELS,
    FLYCATCHER_MODEL_NAMES,
    GENERIC_DEVICE_TYPES,
    OTHER_SCHEDULE_MODELS,
    Thermostat,
)
from .rooms import discover_group_ids
from .schedule_target import ScheduleTargetChanged, internal_hash

# Older snapshots already contain hashed identity fields. Ignore generic
# placeholders on either side of identity comparisons, including on upgrade.
_GENERIC_HASHES = {sha256(value.encode()).hexdigest() for value in GENERIC_DEVICE_TYPES}
_FLYCATCHER_HASHES = {
    sha256(value.encode()).hexdigest() for value in FLYCATCHER_MODEL_NAMES | {"flycatcher"}
}
_FAHRENHEIT_HASHES = {
    sha256(value.encode()).hexdigest() for value in FAHRENHEIT_WIRE_MODELS
}
_JASPER_HASH = sha256(b"jasper").hexdigest()
_OTHER_MODEL_HASHES = (_FAHRENHEIT_HASHES - {_JASPER_HASH}) | {
    sha256(value.encode()).hexdigest() for value in OTHER_SCHEDULE_MODELS
}


def _dual_family_conflict(record: dict[str, Any]) -> bool:
    """Missing labels cannot undo a known contradiction or grant Jasper support."""
    identity = record.get("identity")
    return (
        not isinstance(identity, dict)
        or identity.get("type", _JASPER_HASH) != _JASPER_HASH
        or (isinstance(model := identity.get("model"), str) and model in _OTHER_MODEL_HASHES)
    )


def _note_group(record: dict[str, Any], group: int) -> None:
    """Remember ambiguity independently of which routes are currently valid."""
    if record.setdefault("first_group", group) != group:
        record["multiple_groups"] = True


class DeviceCapabilities:
    """Account-local declarations, without account identifiers or readings."""

    def __init__(self, stored: object = None) -> None:
        self._records: dict[str, dict[str, Any]] = (
            deepcopy(stored) if isinstance(stored, dict) else {}
        )

    def note_registered_groups(self, device_id: str, groups: set[int]) -> None:
        """Older releases saved entity IDs but no capabilities or hardware identity.

        This evidence can veto unscoped readings. It must never create routes
        or grant access to another thermostat.
        """
        key = sha256(device_id.encode()).hexdigest()
        if not groups:
            return
        record = self._records.setdefault(key, {"identity": {}})
        # Older versions could erase group history when a generic label
        # replaced the family. Recover the ambiguity veto on upgrade.
        if isinstance(record, dict):
            for group in sorted(groups):
                _note_group(record, group)

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return deepcopy(self._records)

    def internal_hash(self, device_id: str) -> str | None:
        """Return only the previously observed identity. Never learn from a command."""
        record = self._records.get(sha256(device_id.encode()).hexdigest())
        identity = record.get("identity") if isinstance(record, dict) else None
        value = identity.get("internal") if isinstance(identity, dict) else None
        return value if isinstance(value, str) and value else None

    def zone_internal_hash(self, device_id: str, zone_id: str | None) -> str | None:
        """A replacement zone cannot inherit the previous zone's internal ID."""
        record = self._records.get(sha256(device_id.encode()).hexdigest())
        if not isinstance(record, dict) or not zone_id:
            return None
        if record.get("zone") != sha256(zone_id.encode()).hexdigest():
            return None
        value = record.get("zone_internal")
        return value if isinstance(value, str) and value else None

    def _record(self, device: Thermostat) -> dict[str, Any]:
        key = sha256(device.device_id.encode()).hexdigest()
        # Compare individual known fields. A partial response can omit the
        # model or internal ID, and the display model has a fallback value.
        # Neither omission should erase evidence of multiple room groups.
        fields = {
            "location": device.location_id,
            "type": device.raw.get("deviceType"),
            "model": device.raw.get("deviceModel"),
        }
        observed = {
            name: sha256(value.encode()).hexdigest()
            for name, raw in fields.items()
            if raw is not None
            and (name not in ("type", "model") or isinstance(raw, str))
            and (value := str(raw).strip().casefold())
        }
        try:
            parent = internal_hash(device.raw)
        except ScheduleTargetChanged:
            # Keep other devices available. Commands validate conflicting
            # aliases independently and cannot use this malformed observation.
            parent = None
        if parent:
            observed["internal"] = parent
        record = self._records.get(key)
        known = record.get("identity") if isinstance(record, dict) else None
        for identity in (observed, known):
            if isinstance(identity, dict):
                for field in ("type", "model"):
                    value = identity.get(field)
                    if not isinstance(value, str) or value in _GENERIC_HASHES:
                        identity.pop(field, None)
        if not isinstance(known, dict):
            known = {}
            record = self._records[key] = {"identity": known}
        changed = {
            name
            for name, value in observed.items()
            if name in known and known[name] != value
        }
        if not changed.isdisjoint({"location", "internal"}):
            # A different device or location must start without inherited data.
            known = {}
            record = self._records[key] = {"identity": known}
        else:
            # Upgrade older identity snapshots before changed labels replace
            # their hashes. This can only veto a legacy write, never grant one.
            if any(known.get(field) in _FLYCATCHER_HASHES for field in ("type", "model")):
                record["requires_flycatcher_controls"] = True
            # Import even a single historical group before replacing the
            # routes or discarding permissions after a model label change.
            for field in ("groups", "registered_groups"):
                if isinstance(groups := record.get(field), list):
                    for group in groups:
                        if type(group) is int and 0 <= group <= 65535:
                            _note_group(record, group)
            record.pop("registered_groups", None)
            # Migrate legacy hashed family evidence *before* changing labels.
            if any(
                known.get(field) in _FAHRENHEIT_HASHES for field in ("type", "model")
            ):
                record["fahrenheit_wire"] = True
            if changed:
                # A label change invalidates cached permissions, but cannot
                # prove that rooms or cooling were removed. Keep the physical
                # identity even if this particular response omits the ID.
                record.pop("complete_modes", None)
                modes = record.pop("modes", ())
                if isinstance(modes, list) and any(
                    mode in modes for mode in COOLING_MODES
                ):
                    record["observed_cooling"] = True
                record.pop("groups", None)
                if record.pop("fahrenheit_wire", False):
                    # Only the previously verified ID can resolve an ambiguous
                    # label change. A newly observed ID cannot prove continuity.
                    record["pending_wire_internal"] = known.get("internal")
                known.pop("type", None)
                known.pop("model", None)
        known.update(observed)
        device.retained_dual_conflict = _dual_family_conflict(record)
        if device.has_flycatcher_evidence:
            record["requires_flycatcher_controls"] = True
        if record.get("requires_flycatcher_controls") is True:
            device.retained_control_family = "flycatcher"
        else:
            has_label = known.get("type") or known.get("model")
            device.retained_control_family = "legacy" if has_label else None
        if zone := device.hot_water:
            zone_id = (zone.raw.get("deviceId") or zone.raw["deviceID"]).strip()
            digest = sha256(zone_id.encode()).hexdigest()
            if record.get("zone") != digest:
                record["zone"] = digest
                record.pop("zone_internal", None)
            try:
                zone_internal = internal_hash(zone.raw)
            except ScheduleTargetChanged:
                zone_internal = None
            if zone_internal:
                record["zone_internal"] = zone_internal
        # A Fahrenheit display preference alone does not identify the protocol.
        if device.reports_fahrenheit_family or (
            observed.get("internal")
            and observed["internal"] == record.get("pending_wire_internal")
        ):
            record["fahrenheit_wire"] = True
            record.pop("pending_wire_internal", None)
        device.retained_fahrenheit_wire = record.get("fahrenheit_wire") is True
        device.uncertain_wire = "pending_wire_internal" in record
        # Remember explicit groups even when the thermostat is offline and
        # the optional room endpoints are skipped for this poll.
        if declared := discover_group_ids(device.raw):
            record["groups"] = list(declared)
            for group in declared:
                _note_group(record, group)
        return record

    def apply_modes(self, device: Thermostat) -> None:
        record = self._record(device)
        # Pin identity on this snapshot before a newer poll changes the cache.
        device.retained_internal_hash = self.internal_hash(device.device_id)
        device.retained_zone_internal_hash = record.get("zone_internal") if device.hot_water else None
        if declared := device.declared_modes:
            record["modes"] = list(declared)
            record["complete_modes"] = True
            record.pop("observed_cooling", None)
        elif device.malformed_modes:
            record.pop("complete_modes", None)
        if device.cooling_evidence:
            # Remember this contradiction across Off and reload. It can veto
            # heat-only scheduling, but it never grants a writable mode.
            record["observed_cooling"] = True
        # Older releases filtered malformed lists before saving. Those
        # snapshots still support manual controls, but cannot authorize
        # heat-only writes until a complete declaration has been observed.
        device.trusted_retained_modes = record.get("complete_modes") is True
        device.observed_cooling = record.get("observed_cooling") is True
        modes = record.get("modes")
        device.retained_modes = (
            tuple(modes)
            if isinstance(modes, list) and all(isinstance(mode, str) for mode in modes)
            else ()
        )

    def permits_heating_schedule(self, device: Thermostat) -> bool:
        """A newer location read can veto a still-published older snapshot."""
        return device.heating_only and self._schedule_modes_match(device, dual=False)

    def permits_dual_schedule(self, device: Thermostat) -> bool:
        """Only explicit Heat and Cool declarations qualify a Jasper thermostat."""
        return device.dual_schedule and self._schedule_modes_match(device, dual=True)

    def _schedule_modes_match(self, device: Thermostat, *, dual: bool) -> bool:
        record = self._records.get(sha256(device.device_id.encode()).hexdigest())
        if record is None:
            return True
        return (
            isinstance(record, dict)
            and record.get("complete_modes") is True
            and isinstance(modes := record.get("modes"), list)
            and all(isinstance(mode, str) for mode in modes)
            and set(modes) == set(device.effective_modes)
            and not record.get("requires_flycatcher_controls" if dual else "observed_cooling")
            and (not dual or not _dual_family_conflict(record))
        )

    def note_room_group(self, device: Thermostat, group: int) -> None:
        """Remember group evidence without creating a new polling route."""
        # An older request may finish after another location poll. Never
        # replay its model or capability declarations over that newer poll.
        record = self._records.get(sha256(device.device_id.encode()).hexdigest())
        if isinstance(record, dict):
            _note_group(record, group)

    def allows_room_fallback(self, device: Thermostat, group: int) -> bool:
        """Check again after I/O in case a concurrent poll found another group."""
        record = self._records.get(sha256(device.device_id.encode()).hexdigest())
        return (
            isinstance(record, dict)
            and not record.get("multiple_groups")
            and record.get("first_group", group) == group
        )

    def room_groups(self, device: Thermostat) -> tuple[tuple[int, ...], bool]:
        """Reuse known group routes. Priority itself has no group identity."""
        record = self._record(device)
        groups = record.get("groups")
        if not isinstance(groups, list) or not all(
            type(group) is int and 0 <= group <= 65535 for group in groups
        ):
            groups = []
        # Group zero is the app's default only when no group was ever reported.
        # A response listing just one group after several does not prove that
        # unscoped priority readings belong to that group.
        routes = tuple(groups) or (0,)
        return routes, len(routes) == 1 and self.allows_room_fallback(device, routes[0])
