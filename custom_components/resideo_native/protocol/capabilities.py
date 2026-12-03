"""Retain explicit thermostat capabilities across incomplete location responses."""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from typing import Any

from .device import Thermostat
from .rooms import discover_group_ids


class DeviceCapabilities:
    """Account-local declarations, without account identifiers or readings."""

    def __init__(self, stored: object = None) -> None:
        self._records: dict[str, dict[str, Any]] = (
            deepcopy(stored) if isinstance(stored, dict) else {}
        )

    def note_registered_groups(self, device_id: str, groups: set[int]) -> None:
        """Older releases saved entity IDs but no capabilities or hardware identity.

        This evidence can veto unscoped readings. It must never create routes
        or override information already tracked for an identified device.
        """
        key = sha256(device_id.encode()).hexdigest()
        if key not in self._records and groups:
            self._records[key] = {
                "identity": {},
                "registered_groups": sorted(groups),
            }

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return deepcopy(self._records)

    def _record(self, device: Thermostat) -> dict[str, Any]:
        key = sha256(device.device_id.encode()).hexdigest()
        # Compare individual known fields. A partial response can omit the
        # model or internal ID, and the display model has a fallback value.
        # Neither omission should erase evidence of multiple room groups.
        fields = {
            "location": device.location_id,
            "internal": device.raw.get("deviceInternalID"),
            "type": device.raw.get("deviceType"),
            "model": device.raw.get("deviceModel"),
        }
        observed = {
            name: sha256(value.encode()).hexdigest()
            for name, raw in fields.items()
            if raw is not None and (value := str(raw).strip().casefold())
        }
        record = self._records.get(key)
        known = record.get("identity") if isinstance(record, dict) else None
        if not isinstance(known, dict) or any(
            name in known and known[name] != value for name, value in observed.items()
        ):
            known = {}
            record = self._records[key] = {"identity": known}
        known.update(observed)
        # Remember explicit groups even when the thermostat is offline and
        # the optional room endpoints are skipped for this poll.
        if declared := discover_group_ids(device.raw):
            record["groups"] = list(declared)
            if len(declared) > 1:
                record["multiple_groups"] = True
        return record

    def apply_modes(self, device: Thermostat) -> None:
        record = self._record(device)
        if declared := device.declared_modes:
            record["modes"] = list(declared)
            record.pop("observed_cooling", None)
        elif record.get("modes") and device.mode in ("Cool", "Auto", "AutoHeat", "AutoCool"):
            # Remember this contradiction across Off and reload. It can veto
            # heat-only scheduling, but it never grants a writable mode.
            record["observed_cooling"] = True
        device.observed_cooling = record.get("observed_cooling") is True
        modes = record.get("modes")
        device.retained_modes = (
            tuple(modes)
            if isinstance(modes, list) and all(isinstance(mode, str) for mode in modes)
            else ()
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
        registered = record.get("registered_groups")
        return routes, (
            len(routes) == 1
            and not record.get("multiple_groups")
            and (not registered or registered == list(routes))
        )
