"""Read-only FlyCatcher/T9/T10 wireless room accessory models.

Shapes come from Resideo Android 6.21.2's ComfortRoom/AccessoryValue
classes and the legacy priority endpoint. No API write operation is defined.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .device_types import safe_number
from .errors import InvalidResponse

ROOM_PRIORITY_HOLDS = ("TemporaryHold", "PermanentHold", "HoldUntil", "VacationHold")


@dataclass(slots=True)
class RoomAccessory:
    """A wireless sensor, identified independently of its room assignment."""

    key: str
    accessory_id: str
    group_id: int
    room_id: str
    room_name: str
    name: str
    model: str
    temperature: float | None
    humidity: float | None
    motion: bool | None
    occupancy: bool | None
    battery_status: str | None
    rssi: int | None
    status: str | None
    exclude_temp: bool | None
    exclude_motion: bool | None

    @property
    def online(self) -> bool:
        return (self.status or "").strip().casefold() not in {
            "offline", "disconnected", "unavailable", "lost", "notconnected",
            "not_connected", "not connected",
        }


def _id(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int) and value >= 0:
        return str(value)
    if isinstance(value, str) and value.strip() and len(value.strip()) <= 96:
        return value.strip()
    return None


def _value_str(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()[:128]
    return None


def _as_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _humidity(value: Any) -> float | None:
    n = safe_number(value)
    return n if n is not None and 0 <= n <= 100 else None


def _rssi(value: Any) -> int | None:
    n = safe_number(value)
    # RSSI is in dBm; 0 can indicate no radio sample, so omit it.
    return int(n) if n is not None and n != 0 and -200 <= n <= 0 else None


_GROUP_FIELDS = ("groupId", "groupID", "comfortGroupId")


def _group_id(value: Any) -> int | None:
    if isinstance(value, str) and len(value) <= 5 and value.isascii() and value.isdecimal():
        value = int(value)
    return value if type(value) is int and 0 <= value <= 65535 else None


def _matches_group(data: dict[str, Any], group: int) -> bool:
    """An explicit conflicting scope overrides even a unique accessory ID."""
    return all(
        _group_id(data[key]) == group
        for key in _GROUP_FIELDS
        if data.get(key) is not None
    )


def room_group_hints(payload: Any) -> set[int]:
    """Explicit scopes in optional responses can veto later unscoped readings."""
    scopes = []
    rooms = payload
    if isinstance(payload, dict):
        scopes.append(payload)
        current = payload.get("currentPriority")
        if isinstance(current, dict):
            scopes.append(current)
        rooms = scopes[-1].get("rooms")
    if isinstance(rooms, list):
        for room in rooms:
            if isinstance(room, dict):
                scopes.append(room)
                if isinstance(accessories := room.get("accessories"), list):
                    scopes.extend(item for item in accessories if isinstance(item, dict))
    return {
        group
        for scope in scopes
        for key in _GROUP_FIELDS
        if (group := _group_id(scope.get(key))) is not None
    }


def discover_group_ids(raw: dict[str, Any]) -> tuple[int, ...]:
    """Return explicitly reported group IDs, leaving the app fallback to the caller.

    Do not scan arbitrary group IDs or make requests against unrelated devices.
    """
    ids: set[int] = set()
    thermostat = raw.get("thermostat")
    containers = (raw, thermostat if isinstance(thermostat, dict) else {})
    for container in containers:
        for field in _GROUP_FIELDS:
            val = _group_id(container.get(field))
            if val is not None:
                ids.add(val)
        for field in ("groups", "comfortGroups", "roomGroups"):
            groups = container.get(field)
            if not isinstance(groups, list):
                continue
            for group in groups:
                if not isinstance(group, dict):
                    continue
                fields = [key for key in _GROUP_FIELDS if group.get(key) is not None]
                for key in fields or ["id"]:
                    if (val := _group_id(group.get(key))) is not None:
                        ids.add(val)
    return tuple(sorted(ids))


def parse_room_response(
    payload: Any, *, group_id: int, convert_temperature: Callable[[Any], float | None]
) -> dict[str, RoomAccessory]:
    """Interpret native /group/{id}/rooms and /priority responses.

    Individual accessory measurements come only from that accessory's values.
    Room-level aggregates must not masquerade as wireless sensor readings.
    """
    if isinstance(payload, dict):
        root = payload.get("currentPriority")
        if not isinstance(root, dict):
            root = payload
        if not _matches_group(payload, group_id) or not _matches_group(root, group_id):
            return {}
        rooms = root.get("rooms")
    elif isinstance(payload, list):
        rooms = payload
    else:
        raise InvalidResponse("Invalid FlyCatcher room response")
    if not isinstance(rooms, list):
        raise InvalidResponse("FlyCatcher room response has no rooms list")
    result: dict[str, RoomAccessory] = {}
    ambiguous: set[str] = set()
    for room in rooms:
        if not isinstance(room, dict) or not _matches_group(room, group_id):
            continue
        room_id = _id(room.get("id", room.get("roomId")))
        if room_id is None:
            continue
        room_name = _value_str(room.get("name")) or _value_str(room.get("roomName")) or f"Room {room_id}"
        accessories = room.get("accessories")
        if not isinstance(accessories, list):
            continue
        for accessory in accessories:
            if not isinstance(accessory, dict) or not _matches_group(accessory, group_id):
                continue
            attrs = accessory.get("accessoryAttribute")
            values = accessory.get("accessoryValue")
            attrs = attrs if isinstance(attrs, dict) else {}
            values = values if isinstance(values, dict) else accessory
            sensor_type = (_value_str(attrs.get("type")) or _value_str(accessory.get("type")) or "").casefold()
            # Ignore the thermostat's built-in sensor. A type-less accessory
            # is accepted only if it has a remote accessory value structure.
            if sensor_type == "thermostat" or (sensor_type and sensor_type != "indoorairsensor"):
                continue
            if not sensor_type and not attrs and not isinstance(accessory.get("accessoryValue"), dict):
                continue
            accessory_id = _id(accessory.get("accessoryId", accessory.get("id")))
            if accessory_id is None:
                continue

            temperature = convert_temperature(values.get("indoorTemperature", values.get("temperature")))
            humidity = _humidity(values.get("indoorHumidity"))
            # Never substitute avgTemperature/avgHumidity/overallMotion from
            # the room: they can include the thermostat or other sources.
            # Preserve None for absent individual values, and False for a
            # genuine motionDet=False reading (issue #11).
            motion = _as_bool(values.get("motionDet", values.get("detectMotion")))
            occupancy = _as_bool(values.get("occupancyDet"))
            battery = _value_str(values.get("batteryStatus")) or _value_str(attrs.get("batteryStatus"))
            status = _value_str(values.get("status")) or _value_str(attrs.get("status"))
            rssi = _rssi(values.get("rssiAverage", attrs.get("rssiAverage")))
            key = f"{group_id}:{accessory_id}"
            # A repeated identifier cannot safely be assigned to either room.
            # Keep other unambiguous accessories, including on the first poll.
            if key in result or key in ambiguous:
                result.pop(key, None)
                ambiguous.add(key)
                continue
            result[key] = RoomAccessory(
                key=key, accessory_id=accessory_id, group_id=group_id,
                room_id=room_id, room_name=room_name,
                name=_value_str(attrs.get("name")) or f"{room_name} Indoor Air Sensor",
                model=_value_str(attrs.get("model")) or "Honeywell Smart Room Sensor",
                temperature=temperature, humidity=humidity,
                motion=motion, occupancy=occupancy, battery_status=battery,
                rssi=rssi, status=status,
                exclude_temp=_as_bool(values.get("excludeTemp", accessory.get("excludeTemp"))),
                exclude_motion=_as_bool(values.get("excludeMotion", accessory.get("excludeMotion"))),
            )
    return result


@dataclass(slots=True, frozen=True)
class RoomPriority:
    """The current native room-priority selection, not an inferred schedule."""

    priority_type: str
    selected_rooms: tuple[int, ...]
    room_names: tuple[tuple[int, str], ...]
    hold_status: str | None = None
    hold_until: str | None = None


def parse_room_priority(payload: Any) -> RoomPriority | None:
    """Parse the APK's /priority response; reject unrecognized modes."""
    if not isinstance(payload, dict):
        return None
    priority = payload.get("currentPriority")
    if not isinstance(priority, dict):
        return None
    mode = priority.get("priorityType")
    if mode not in ("WholeHouse", "FollowMe", "PickARoom"):
        return None
    raw_selected = priority.get("selectedRooms")
    raw_rooms = priority.get("rooms")
    if not isinstance(raw_rooms, list):
        return None
    if raw_selected is None and mode in ("FollowMe", "WholeHouse"):
        raw_selected = []
    if not isinstance(raw_selected, list):
        return None
    selected = []
    names = []
    for item in raw_rooms:
        if not isinstance(item, dict):
            continue
        rid = item.get("id")
        if type(rid) is int and 0 <= rid <= 999:
            name = _value_str(item.get("roomName")) or _value_str(item.get("name")) or f"Room {rid}"
            names.append((rid, name))
    room_ids = {rid for rid, _ in names}
    for rid in raw_selected:
        if type(rid) is not int or rid not in room_ids or rid in selected:
            return None
        selected.append(rid)
    if mode == "PickARoom" and not selected:
        return None
    # The /priority endpoint reports its own hold status. It need not
    # match thermostat.changeableValues. Preserve *only* recognized enums.
    status = payload.get("status")
    if not isinstance(status, str) or status not in ("NoHold", *ROOM_PRIORITY_HOLDS):
        status = None
    until = payload.get("holdUntil")
    if not isinstance(until, str) or not until.strip():
        until = None
    return RoomPriority(mode, tuple(selected), tuple(names), status, until)
