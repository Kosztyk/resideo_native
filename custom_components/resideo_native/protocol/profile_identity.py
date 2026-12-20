"""Compare the active routine without exposing native room or device identifiers."""

import json
from copy import deepcopy
from hashlib import sha256

from .errors import CommandError, InvalidResponse
from .schedule_rules import DAYS, _normalized_period, _normalized_times


def _digest(data):
    return sha256(
        json.dumps(data, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def binding(target):
    """Bind stored profiles to hardware and units independently of the live revision."""
    return target.revision({})


def schedule_evidence(target):
    # Some devices identify themselves only in the schedule response.
    reported = set(target.reported) if not target.parent_internal and not target.zone_internal else set()
    if target.dhw_response_id is not None:
        # Bind a saved routine to the same opaque endpoint metadata without
        # treating it as hardware identity or exposing the original value.
        reported.add(_digest(["legacy_dhw_response_id", target.dhw_response_id]))
    return sorted(reported)


def active_mode(raw, water, device=None):
    mode = raw.get("scheduleType")
    subtype = raw.get("scheduleSubType")
    if subtype == "NA":
        if water or mode != "Timed":
            raise CommandError("North American profiles require a timed thermostat schedule")
    elif subtype not in (None, "None", "EMEA"):
        raise CommandError("Profiles require a supported schedule format")
    if not water and device is not None and device.dual_schedule != (subtype == "NA"):
        raise CommandError("The schedule format does not match this thermostat")
    if mode == "Timed" and raw.get("timedSchedule") is None:
        raise CommandError(
            "The active timed routine is missing. Reload it before using profiles"
        )
    if water:
        if (
            mode not in (None, "None", "Timed")
            or raw.get("geoFenceSchedule") is not None
        ):
            raise CommandError("Profiles require a timed hot-water schedule")
        return "Water"
    if mode not in ("Timed", "Geofence"):
        raise CommandError(
            "Choose Timed or Geofencing in the scheduler before using profiles"
        )
    return mode


def _room(room):
    """Normalize ID spelling but keep group identity and unknown native options."""
    if type(room) is int or isinstance(room, str):
        return str(room).strip()
    if not isinstance(room, dict):
        return room
    ids = [key for key in ("id", "roomId", "roomID") if key in room]
    if len(ids) != 1:
        return room
    fields = dict(room)
    identity = fields.pop(ids[0])
    if type(identity) is not int and not isinstance(identity, str):
        return room
    for key in ("name", "roomName"):
        fields.pop(key, None)
    identity = str(identity).strip()
    return {"id": identity, **fields} if fields else identity


def _canonical(value):
    if isinstance(value, dict):
        result = {k: _canonical(v) for k, v in value.items()}
        if isinstance(rooms := result.get("selectedRooms"), list):
            result["selectedRooms"] = sorted(map(_room, rooms), key=_digest)
        return result
    if isinstance(value, list):
        return [_canonical(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _period(row, water, *, geofence=False, na=False):
    if water:
        return _normalized_times(row)
    row = _normalized_period(row)
    if na:
        # The app treats omitted and null flags as enabled periods.
        if row.get("isCancelled") is None:
            row["isCancelled"] = False
    elif not geofence:
        for key in ("periodType", "isCancelled"):
            row.pop(key, None)
    if not na and type(row.get("coolSetPoint")) in (int, float) and row["coolSetPoint"] == 0:
        row.pop("coolSetPoint")
    for key in ("fanSwitch", "priority", "schedSysSwitch"):
        if row.get(key) is None:
            row.pop(key, None)
    return row


def fingerprint(scope, raw, water, days):
    """Ignore omitted empty days, order, display rounding, inactive routines and holds."""
    mode = active_mode(raw, water)
    if water and raw.get("timedSchedule") is None and raw.get("scheduleType") != "None":
        raise CommandError("Missing hot-water data does not confirm an empty routine")
    if mode == "Geofence":
        geo = raw.get("geoFenceSchedule")
        if not isinstance(geo, dict) or not {"homePeriod", "awayPeriod"} <= geo.keys():
            raise CommandError("Load a complete Geofencing schedule")
        routine = {
            k: _period(v, False, geofence=True) for k, v in geo.items() if v is not None
        }
    else:
        # NA slots retain their identity and cancellation state, including
        # the periods that the ordinary weekly editor omits from display.
        na = raw.get("scheduleSubType") == "NA"
        if na:
            if len(days) != len(DAYS):
                raise CommandError("North American profiles require a complete week")
            mode = (mode, "NA")
        routine = {day: {"periods": []} for day in DAYS}
        for day in days:
            values = deepcopy(day)
            rows = [
                _canonical(_period(row, water, na=na))
                for row in values["periods"]
            ]
            values["periods"] = sorted(rows, key=_digest)
            routine[values.pop("day")] = values
    return _digest([scope, mode, _canonical(routine)])


def live_fingerprint(target, raw, days):
    """Matching must never prevent the ordinary editor reading an unsupported routine."""
    try:
        return fingerprint(
            [binding(target), schedule_evidence(target)], raw, target.hot_water, days
        )
    except (
        CommandError,
        InvalidResponse,
        TypeError,
        ValueError,
        AttributeError,
        OverflowError,
    ):
        return None


def inactive_preserved(previous, observed, water, previous_days, observed_days):
    """Do not confirm loss of a secondary routine that was visible before the PUT."""
    if water:
        return True
    if previous.get("scheduleType") == "Geofence":
        if not any(d["periods"] for d in previous_days):
            return True
        mode = "Timed"
    else:
        if not previous.get("geoFenceSchedule"):
            return True
        mode = "Geofence"
    try:
        before = fingerprint(
            None, {**previous, "scheduleType": mode}, False, previous_days
        )
        after = fingerprint(
            None, {**observed, "scheduleType": mode}, False, observed_days
        )
        return before == after
    except (CommandError, TypeError, ValueError, AttributeError):
        # Opaque legacy settings can still be checked byte-for-byte.
        field = "geoFenceSchedule" if mode == "Geofence" else "timedSchedule"
        return previous.get(field) == observed.get(field)
