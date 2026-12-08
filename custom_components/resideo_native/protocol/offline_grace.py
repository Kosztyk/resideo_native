"""Bounded, in-memory display snapshots; never change live protocol state."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic

from .device import Thermostat
from .errors import ResideoError
from .schedule_target import ScheduleTarget

TargetKey = tuple[str, bool]


@dataclass(slots=True)
class _Snapshot:
    device: Thermostat
    identity: ScheduleTarget
    last_success: str
    failed_at: float | None = None
    reason: str | None = None


class OfflineGrace:
    """Retain only a previously observed online target for a fixed outage window.

    This is a presentation cache, never a source of command/read-back evidence.
    Each thermostat and its nested DHW zone has a separate deadline. Identity
    conflicts, disappearance and terminal errors discard retained data. No
    snapshot or timer survives an entry reload or HA restart.
    """

    def __init__(
        self, seconds: int, *, clock: Callable[[], float] = monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.seconds = seconds
        self._clock = clock
        self._wall_clock = wall_clock
        self._records: dict[TargetKey, _Snapshot] = {}

    @staticmethod
    def _online(device: Thermostat, water: bool) -> bool:
        if water:
            zone = device.hot_water
            return bool(zone and zone.online)
        return bool(device.online and device.unit)

    @staticmethod
    def _same_target(record: _Snapshot, device: Thermostat, water: bool) -> bool:
        # An offline response can omit measurement units but must not contradict
        # known identity or encoding. Pin new identity evidence across partial
        # offline observations; never alter the cached Thermostat itself.
        try:
            record.identity.check_device(device, status_only=True)
        except ResideoError:
            return False
        old = record.device
        if old.model_identifiers and device.model_identifiers and not (
            set(old.model_identifiers) & set(device.model_identifiers)
        ):
            return False
        if not water and (
            (device.unit is not None and device.unit != old.unit)
            or (device.wire_unit is not None and device.wire_unit != old.wire_unit)
        ):
            return False
        return True

    @staticmethod
    def _mark(record: _Snapshot, now: float, reason: str) -> None:
        if record.failed_at is None:
            record.failed_at = now
        record.reason = reason

    def observe(self, devices: Mapping[str, Thermostat]) -> None:
        """Process a complete, successful, account-owned locations observation."""
        if not self.seconds:
            return
        now = self._clock()
        wall = self._wall_clock().isoformat()
        records: dict[TargetKey, _Snapshot] = {}
        for device_id, device in devices.items():
            snapshot = None
            for water in (False, True):
                key = (device_id, water)
                zone = device.hot_water if water else None
                if water and zone is None:
                    # No valid zone in a successful poll is not evidence that
                    # the old zone still exists. Do not mask removal.
                    continue
                if self._online(device, water):
                    try:
                        identity = ScheduleTarget(device, water)
                    except ResideoError:
                        # Preserve normal live behavior, but never retain an
                        # ambiguous hardware identity for offline presentation.
                        continue
                    if snapshot is None:
                        snapshot = deepcopy(device)
                    records[key] = _Snapshot(snapshot, identity, wall)
                else:
                    # An online thermostat with invalid units isn't an offline
                    # observation and must not be hidden by an earlier value.
                    if not water and device.online:
                        continue
                    record = self._records.get(key)
                    if record and self._same_target(record, device, water):
                        self._mark(record, now, "device_offline")
                        records[key] = record
        # Explicit disappearance/replacement is immediate, not a transient
        # connection failure. Expired records never acquire a new deadline.
        self._records = records

    def fail(self, reason: str) -> None:
        """Mark a transient account failure without refreshing old deadlines."""
        if self.seconds:
            now = self._clock()
            for record in self._records.values():
                self._mark(record, now, reason)

    def clear(self) -> None:
        """Discard on authentication, terminal errors, unload or reconfiguration."""
        self._records.clear()

    def _active(self, record: _Snapshot, now: float) -> bool:
        return (
            record.failed_at is not None
            and now < record.failed_at + self.seconds
        )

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
        }
