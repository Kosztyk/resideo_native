"""Bounded, in-memory display snapshots; never change live protocol state."""

from __future__ import annotations

import logging
from collections import Counter, deque
from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic

from .device import GENERIC_DEVICE_TYPES, DiscoveryEvidence, Thermostat
from .errors import ResideoError
from .schedule_target import ScheduleTarget, internal_hash

TargetKey = tuple[str, bool]
_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class _Snapshot:
    device: Thermostat
    identity: ScheduleTarget
    last_success: str
    slot: int
    failed_at: float | None = None
    reason: str | None = None


class OfflineGrace:
    """Retain only a previously observed online target for a fixed outage window.

    Display only, never command/read-back evidence. A missing full-poll record
    does not establish removal. Explicit contradictions invalidate immediately;
    an unresolved absence expires at the original deadline. No persistence.
    """

    def __init__(
        self, seconds: int, *, clock: Callable[[], float] = monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.seconds = seconds
        self._clock = clock
        self._wall_clock = wall_clock
        self._records: dict[TargetKey, _Snapshot] = {}
        self._next_slot = 0
        self._transitions: deque[dict] = deque(maxlen=32)
        self._counts: Counter[str] = Counter()

    @staticmethod
    def _online(device: Thermostat, water: bool) -> bool:
        if water:
            zone = device.hot_water
            return bool(zone and zone.online)
        return device.heating_observation_reason is None

    @staticmethod
    def _compatible_model(old: Thermostat, raw: Mapping) -> bool:
        # Compare known fields independently; a common family label must not
        # conceal a conflicting specific model. Missing labels are not conflicts.
        for field in ("deviceType", "deviceModel"):
            before, after = old.raw.get(field), raw.get(field)
            if after is not None and not isinstance(after, str):
                return False
            if isinstance(before, str) and isinstance(after, str):
                before, after = before.strip().casefold(), after.strip().casefold()
                if before not in GENERIC_DEVICE_TYPES and after not in GENERIC_DEVICE_TYPES and before != after:
                    return False
        return True

    @classmethod
    def _same_target(cls, record: _Snapshot, device: Thermostat, water: bool) -> bool:
        # Pin new identity evidence across partial observations, without
        # altering the cached Thermostat itself.
        if not cls._compatible_model(record.device, device.raw):
            return False
        old = record.device
        if old.model_identifiers and device.model_identifiers and not (
            set(old.model_identifiers) & set(device.model_identifiers)
        ):
            return False
        if not water and (
            (device.unit is not None and device.unit != old.unit)
            or (device.wire_unit is not None and device.wire_unit != old.wire_unit)
            or device.uncertain_wire
            or (device.thermostat.get("units") is not None and device.unit is None)
        ):
            return False
        try:
            record.identity.check_device(device, status_only=True)
        except ResideoError:
            return False
        return True

    @classmethod
    def _compatible_filtered(cls, record: _Snapshot, location: str | None, raw: dict, water: bool) -> bool:
        """Validate evidence in a record that the normal parser cannot publish.

        Only omitted fields are tolerated. For an omitted parent record the
        caller has no evidence to compare; for a present filtered record any
        explicit location, class, ID, model or unit contradiction is terminal.
        """
        kind = raw.get("deviceClass")
        thermostat = raw.get("thermostat")
        if (
            location is not None and location != record.identity.location
            or kind not in (None, "") and (not isinstance(kind, str) or kind.casefold() != "thermostat")
            or thermostat is not None and not isinstance(thermostat, dict)
            or (isinstance(thermostat, dict) and "changeableValues" in thermostat
                and thermostat["changeableValues"] is not None
                and not isinstance(thermostat["changeableValues"], dict))
            or not cls._compatible_model(record.device, raw)
        ):
            return False
        # This temporary object carries identity evidence only. If the nested
        # heating record is absent, use an empty mapping, not cached values.
        probe = Thermostat(location or record.identity.location, "", record.identity.parent,
                           {**raw, "thermostat": thermostat or {}})
        if water and "dhwZone" not in raw:
            # In a filtered parent, an omitted zone is unknown, not a confirmed
            # zone removal. Validate parent identity without fabricating a zone.
            try:
                parent = internal_hash(raw)
            except ResideoError:
                return False
            if parent and record.identity.parent_internal and parent != record.identity.parent_internal:
                return False
            if parent:
                record.identity.parent_internal = parent
            return True
        return cls._same_target(record, probe, water)

    def _event(self, key: TargetKey, record: _Snapshot, event: str, reason: str | None) -> None:
        row = {
            "target_slot": record.slot,
            "target": "hot_water" if key[1] else "heating",
            "event": event,
            "reason": reason,
            "at": self._wall_clock().isoformat(),
        }
        self._transitions.append(row)
        self._counts[event] += 1
        _LOGGER.debug("Resideo availability slot=%d target=%s event=%s reason=%s",
                      record.slot, row["target"], event, reason)

    def _mark(self, key: TargetKey, record: _Snapshot, now: float, reason: str) -> None:
        if record.failed_at is None:
            record.failed_at = now
            self._event(key, record, "grace_started", reason)
        elif record.reason != reason:
            self._event(key, record, "reason_changed", reason)
        record.reason = reason

    def expire(self) -> None:
        """Discard expired snapshots even if no later poll ever completes."""
        now = self._clock()
        for key, record in list(self._records.items()):
            if record.failed_at is not None and not self._active(record, now):
                self._event(key, record, "grace_expired", record.reason)
                del self._records[key]

    def observe(
        self, devices: Mapping[str, Thermostat], *,
        evidence: DiscoveryEvidence | None = None, blocked: AbstractSet[str] = frozenset(),
    ) -> None:
        """Process a successful, account-owned locations observation.

        Blocked (identity/ownership/newer-command evidence) is distinct from
        absent; never convert a deliberately excluded target into a grace hit.
        """
        if not self.seconds:
            return
        self.expire()
        now = self._clock()
        wall = self._wall_clock().isoformat()
        evidence = evidence or DiscoveryEvidence()
        blocked = blocked | evidence.conflicts
        # A readdressed device may still have an offline row at its old ID.
        # Check both omitted and incomplete rows before retaining a snapshot.
        observed_internal: dict[str, set[str]] = {}
        for device_id, raw in (
            [(key, device.raw) for key, device in devices.items()]
            + [(key, raw) for key, (_, raw) in evidence.rejected.items()]
        ):
            try:
                identity = internal_hash(raw)
            except ResideoError:
                continue
            if identity:
                observed_internal.setdefault(identity, set()).add(device_id)

        def readdressed(record: _Snapshot) -> bool:
            ids = observed_internal.get(record.identity.parent_internal, set())
            return bool(ids - {record.identity.parent})

        records: dict[TargetKey, _Snapshot] = {}
        for device_id, device in devices.items():
            if device_id in blocked:
                continue
            snapshot = None
            for water in (False, True):
                key = (device_id, water)
                previous = self._records.get(key)
                if water and device.hot_water is None:
                    # A published parent with no valid DHW zone is not a
                    # temporary parent omission. Preserve strict zone removal.
                    continue
                if self._online(device, water):
                    try:
                        identity = ScheduleTarget(device, water)
                    except ResideoError:
                        continue
                    if snapshot is None:
                        snapshot = deepcopy(device)
                    # A fully valid replacement can establish a NEW live state,
                    # never reuse an old device's cached values or deadline.
                    compatible = previous and self._same_target(previous, device, water)
                    if compatible:
                        # Keep identity learned from an earlier incomplete sample
                        # even when this complete response omits optional IDs.
                        identity.parent_internal = previous.identity.parent_internal
                        identity.zone_internal = previous.identity.zone_internal
                        slot = previous.slot
                        if previous.failed_at is not None:
                            self._event(key, previous, "recovered", previous.reason)
                    else:
                        self._next_slot += 1
                        slot = self._next_slot
                        if previous:
                            self._event(key, previous, "invalidated", "identity_changed")
                    records[key] = _Snapshot(snapshot, identity, wall, slot)
                elif (
                    previous and self._same_target(previous, device, water)
                    and not readdressed(previous)
                ):
                    if not device.online:
                        reason = ("device_offline" if device.raw.get("isAlive") is False
                                  else "connectivity_unconfirmed")
                    else:
                        reason = "device_offline" if water else device.heating_observation_reason
                    self._mark(key, previous, now, reason or "incomplete_device_data")
                    records[key] = previous
        for key, record in self._records.items():
            if key in records:
                continue
            device_id, water = key
            if device_id not in blocked and device_id not in devices:
                filtered = evidence.rejected.get(device_id)
                compatible = filtered is None or self._compatible_filtered(record, *filtered, water)
                if compatible and not readdressed(record):
                    self._mark(key, record, now,
                               "incomplete_device_data" if filtered else "device_missing_from_poll")
                    records[key] = record
                    continue
            self._event(key, record, "invalidated", "target_conflict_or_removed")
        self._records = records

    def fail(self, reason: str) -> None:
        """Mark a transient account failure without refreshing old deadlines."""
        if self.seconds:
            self.expire()
            now = self._clock()
            for key, record in self._records.items():
                self._mark(key, record, now, reason)

    def clear(self) -> None:
        """Discard on authentication, terminal errors, unload or reconfiguration."""
        for key, record in self._records.items():
            self._event(key, record, "invalidated", "terminal_error_or_unload")
        self._records.clear()

    def _active(self, record: _Snapshot, now: float) -> bool:
        return record.failed_at is not None and now < record.failed_at + self.seconds

    def device_ids(self) -> set[str]:
        return {key[0] for key in self._records}

    def fresh(self, device_id: str, water: bool = False) -> bool:
        record = self._records.get((device_id, water))
        return bool(record and record.failed_at is None)

    def cached(self, device_id: str, water: bool = False) -> Thermostat | None:
        record = self._records.get((device_id, water))
        return record.device if record and self._active(record, self._clock()) else None

    def next_deadline(self) -> float | None:
        now = self._clock()
        return min(
            (record.failed_at + self.seconds for record in self._records.values()
             if record.failed_at is not None and self._active(record, now)),
            default=None,
        )

    def attributes(self, device_id: str, water: bool, *, connected: bool) -> dict:
        """Whitelisted metadata; never expose stored identifiers or payloads."""
        if not self.seconds:
            return {}
        record = self._records.get((device_id, water))
        now = self._clock()
        stale = bool(record and self._active(record, now))
        return {
            "cloud_connected": connected and not stale,
            "data_stale": stale,
            "offline_grace_active": stale,
            "offline_grace_seconds": self.seconds,
            "offline_duration_seconds": (
                int(max(0, now - record.failed_at))
                if record and record.failed_at is not None else None
            ),
            "last_successful_update": record.last_success if record else None,
            "offline_reason": record.reason if record else None,
            "availability_target_slot": record.slot if record else None,
        }

    def diagnostics(self) -> dict:
        """Include absent targets and bounded history without account/device IDs."""
        return {
            "counts": dict(self._counts),
            "recent_transitions": [dict(row) for row in self._transitions],
            "targets": [
                {"target": "hot_water" if water else "heating",
                 **self.attributes(device_id, water, connected=self.fresh(device_id, water))}
                for device_id, water in self._records
            ],
        }
