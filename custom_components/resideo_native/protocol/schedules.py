"""Legacy Jasper schedule API, verified against Android 6.21.2 (ef/c, Ce/c)."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import re
from urllib.parse import quote

from .errors import CommandError, InvalidResponse
from .schedule_rules import DAYS, geofence_profile, heat_value, retained_settings_match, update_heat, validate_heating_week
from .schedule_readback import verification_result, verify_readback


def response_structure(raw):
    """Report expected field names/types only; never response values or arbitrary keys."""
    known = {
        "deviceID",
        "deviceId",
        "scheduleType",
        "scheduleSubType",
        "timedSchedule",
        "geoFenceSchedule",
        "days",
        "periods",
        "data",
        "schedule",
        "schedules",
        "message",
        "error",
        "errors",
        "status",
        "code",
    }
    if not isinstance(raw, dict):
        return {"type": type(raw).__name__}
    return {
        "type": "object",
        "fields": {k: type(v).__name__ for k, v in raw.items() if k in known},
        "other_field_count": len(set(raw) - known),
    }


def revision(raw):
    return hashlib.sha256(
        json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def time_value(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:[01]\d|2[0-3]):[0-5]\d(?::00)?", value
    ):
        raise CommandError(
            "Use local wall-clock times HH:MM, with optional :00 seconds"
        )
    return value[:5] + ":00"


def schedule_days(raw):
    if not isinstance(raw, dict):
        raise InvalidResponse("Unexpected schedule response; no write was sent")
    timed = raw.get("timedSchedule")
    if timed is None:
        return []
    if not isinstance(timed, dict) or not isinstance(timed.get("days"), list):
        raise InvalidResponse("Unexpected timedSchedule shape; no write was sent")
    days = timed["days"]
    seen = set()
    for day in days:
        if (
            not isinstance(day, dict)
            or day.get("day") not in DAYS
            or day["day"] in seen
            or not isinstance(day.get("periods"), list)
            or any(not isinstance(p, dict) for p in day["periods"])
        ):
            raise InvalidResponse(
                "Unexpected schedule day structure; no write was sent"
            )
        seen.add(day["day"])
    return days


def present(raw, device, hot_water):
    """Portable periods in the thermostat unit. Round for display only in the UI."""
    days = {}
    for day in schedule_days(raw):
        periods = []
        for p in day["periods"]:
            # Cancellation flags belong to the NA period schema. EMEA's
            # native period list is authoritative; its PUT forbids this flag.
            if (
                not hot_water
                and raw.get("scheduleSubType") == "NA"
                and p.get("isCancelled") is True
            ):
                continue
            item = {"time": p.get("startTime")}
            if hot_water:
                item["state"] = p.get("dhwState")
            else:
                item["temperature"] = device._temperature_from_wire(heat_value(p))
            periods.append(item)
        days[day["day"]] = periods
    return {
        "revision": revision(raw),
        "temperature_unit": device.unit if not hot_water else None,
        "schedule_type": raw.get("scheduleType"),
        "native_schema": {
            "schedule_subtype": raw.get("scheduleSubType")
            if raw.get("scheduleSubType") in ("EMEA", "NA", "None")
            else None,
            "period_fields": sorted(
                {
                    key
                    for day in schedule_days(raw)
                    for period in day["periods"]
                    for key in period
                    if key
                    in {
                        "startTime",
                        "heatSetPoint",
                        "heatSetpoint",
                        "coolSetPoint",
                        "coolSetpoint",
                        "isCancelled",
                        "periodType",
                        "periodName",
                        "fanSwitch",
                        "schedSysSwitch",
                        "priority",
                        "dhwState",
                    }
                }
            ),
        },
        "days": days,
        "schedule_kind": "hot_water" if hot_water else "heating",
        "requires_conversion": not hot_water and raw.get("scheduleType") == "Geofence",
        # Timed still identifies an existing routine when empty. Keep it
        # readable for repair; writes validate both minimum day groups below.
        "requires_full_week": (
            not any(days.values())
            and (hot_water or raw.get("scheduleType") != "Timed")
        )
        or (not hot_water and raw.get("scheduleType") == "Geofence"),
        "write_supported": hot_water
        or (
            raw.get("scheduleType") in ("Timed", "None", "Geofence")
            and raw.get("scheduleSubType") in ("EMEA", "None", None)
        ),
        "temperature_limits": list(device.temperature_limits("heat"))
        if not hot_water
        else None,
        "max_periods_per_day": 6,
        "time_basis": "thermostat_local",
        "minimum_weekday_days": 0 if hot_water else 1,
        "minimum_weekend_days": 0 if hot_water else 1,
        "geofence_settings": None if hot_water else geofence_profile(raw, device),
        "schedule_enabled": None if hot_water else device.schedule_enabled,
        "time_step_minutes": 10 if hot_water else device.schedule_time_step,
        "schedule_controls_supported": not hot_water
        and raw.get("scheduleType") in ("Timed", "Geofence", "None")
        and raw.get("scheduleSubType") in ("EMEA", "None", None),
        "schedule_following": None if hot_water else device.schedule_following(raw.get("scheduleType")),
    }


def _source_periods(old, periods, device, hot_water):
    """Match native rows by their original wall-clock time, never by row number."""
    native = {}
    for period in old:
        start = time_value(period.get("startTime"))
        if start in native:
            raise CommandError("Cannot safely identify native periods with duplicate start times")
        native[start] = period
    sources = {}
    for index, period in enumerate(periods):
        if "source_time" not in period:
            continue
        if period["source_time"] is None:  # explicitly added, even if reusing a freed time
            sources[index] = {}
            continue
        source = native.pop(time_value(period["source_time"]), None)
        if source is None:
            raise CommandError("The original period is missing or referenced twice; reload the day")
        sources[index] = source
    for index, period in enumerate(periods):
        time = time_value(period["time"])
        if index not in sources and time in native:
            sources[index] = native.pop(time)
    remaining = [index for index in range(len(periods)) if index not in sources]
    if len(remaining) == len(native) == 1:
        sources[remaining[0]] = next(iter(native.values()))
    elif remaining and native:
        # Legacy callers do not identify moved rows. Independent replacements
        # are safe only when no per-period metadata or wire precision can be lost.
        for period in native.values():
            if hot_water:
                opaque = set(period) - {"startTime", "dhwState"}
            else:
                opaque = set(period) - {"startTime", "heatSetPoint", "heatSetpoint", "coolSetPoint", "coolSetpoint", "periodType", "isCancelled"}
                cool = period.get("coolSetPoint", period.get("coolSetpoint", 0))
                heat = heat_value(period)
                precise = device._temperature_from_wire(heat)
                if cool != 0 or precise is None or device.temperature_to_wire(precise) != heat:
                    opaque = True
            if opaque:
                raise CommandError("Several native periods could match this edit; specify source_time for moved periods or null for new periods")
    return [sources.get(i, {}) for i in range(len(periods))]


def _hot_water_errors(days):
    """Find redundant transitions on a cyclic week, even across empty days."""
    # GET payloads can list days and individual transitions out of order.
    # Check wall-clock order without rewriting any untouched vendor records.
    by_day = {record["day"]: record["periods"] for record in days}
    events = []
    for day in DAYS:
        periods = [(day, time_value(p.get("startTime")), p.get("dhwState")) for p in by_day.get(day, [])]
        events.extend(sorted(periods, key=lambda event: event[1]))
    return {
        (day, time, state)
        for i, (day, time, state) in enumerate(events)
        if state in ("On", "Off") and events[i - 1][2] == state
    }


def merge_days(raw, changes, device, hot_water):
    """Validate a partial week and preserve untouched native days/period metadata."""
    converting = not hot_water and raw.get("scheduleType") == "Geofence"
    existing = {d["day"]: deepcopy(d) for d in schedule_days(raw)}
    if not isinstance(changes, dict) or not changes or set(changes) - set(DAYS):
        raise CommandError("days must map Monday through Sunday to period lists")
    creating = not any(d["periods"] for d in existing.values()) and (
        hot_water or raw.get("scheduleType") != "Timed"
    )
    if (creating or converting) and set(changes) != set(DAYS):
        raise CommandError("Creating a schedule requires all seven days")
    # An explicit empty list clears this day of an existing routine. Keep the
    # day in the PUT so removal is distinguished from an untouched/omitted day.
    # New routines and geofence conversions retain their full-week validation.
    original_events = {}
    for name, periods in changes.items():
        if not isinstance(periods, list) or len(periods) > 6:
            raise CommandError(
                f"{name}: provide 0–6 ordered periods for this edited day"
            )
        original = existing.get(name, {"day": name, "periods": []})
        old = original["periods"]
        keys = {"time", "state"} if hot_water else {"time", "temperature"}
        for p in periods:
            if not isinstance(p, dict) or set(p) - {"source_time"} != keys:
                raise CommandError(f"Each period requires {sorted(keys)} and optional source_time")
        # A portable backup has no row identity. It may reuse a legacy clock
        # on this day without inheriting settings from the inactive row.
        inactive_times = [row.get("startTime") for row in old] if converting else []
        identities = periods
        if converting:
            # Inactive times can coincide with an unrelated replacement week.
            # Only an explicitly retained row may bring its native settings.
            identities = [{"source_time": None, **p} for p in periods]
            if not any(p["source_time"] is not None for p in identities):
                old = []
                original = {"day": name, "periods": []}
        sources = _source_periods(old, identities, device, hot_water)
        new = []
        previous = ""
        for p, source in zip(periods, sources, strict=True):
            start = time_value(p["time"])
            original_time = time_value(source["startTime"]) if source else None
            step = 10 if hot_water else device.schedule_time_step
            same_clock = "source_time" not in p and (
                start in inactive_times or start[:5] in inactive_times
            )
            if step and start != original_time and not same_clock and (int(start[:2]) * 60 + int(start[3:5])) % step:
                raise CommandError(f"{name}: times must use {step}-minute increments")
            if start <= previous:
                raise CommandError("Periods must have unique increasing times")
            previous = start
            item = deepcopy(source)
            item["startTime"] = start
            if hot_water:
                if p["state"] not in ("On", "Off"):
                    raise CommandError("Hot-water state must be On or Off")
                item["dhwState"] = p["state"]
                if source and source.get("dhwState") == p["state"]:
                    original_events[name, start, p["state"]] = (name, original_time, p["state"])
            else:
                update_heat(item, p["temperature"], device)
            new.append(item)
        original["periods"] = new
        existing[name] = original
    result = [existing[d] for d in DAYS if d in existing]
    if hot_water:
        if creating and not any(day["periods"] for day in result):
            raise CommandError("Add at least one hot-water On/Off window to the week")
        for day in result:
            if day["day"] in changes and sum(p.get("dhwState") == "On" for p in day["periods"]) > 3:
                raise CommandError(f"{day['day']}: hot water allows three On windows per day")
        previous_errors = _hot_water_errors(schedule_days(raw))
        if any(original_events.get(event, event) not in previous_errors for event in _hot_water_errors(result)):
            raise CommandError("Hot-water On and Off must alternate across the week, including overnight windows")
    else:
        validate_heating_week({d["day"]: d["periods"] for d in result})
    return result


def timed_body(raw, changes, device):
    """The EMEA writer excludes read-only period flags across every day."""
    if raw.get("scheduleSubType") not in ("EMEA", "None", None):
        raise CommandError("Only EMEA heating schedules are supported")
    days = merge_days(raw, changes, device, False)
    for day in days:
        for period in day["periods"]:
            period.pop("periodType", None)
            period.pop("isCancelled", None)
    return {
        "scheduleType": "Timed", "scheduleSubType": "EMEA",
        "deviceIDs": [device.device_id], "timedSchedule": {"days": days},
    }


class ScheduleClientMixin:
    def _schedule_device(self, device_id, hot_water):
        device = (
            self._hot_water_device(device_id) if hot_water else self._device(device_id)
        )
        if str(device.raw.get("deviceType") or device.model).casefold() != "jasper":
            raise CommandError(
                "Schedule support is limited to legacy Jasper thermostats"
            )
        if not hot_water and not device.heating_only:
            raise CommandError("Heating schedules require a heating-only Jasper thermostat")
        return device

    async def _read_schedule(self, device, hot_water):
        path = (
            self._path(device, "dhw/schedule", "v3/")
            if hot_water
            else self._path(device, "Schedule", "v4/")
        )
        raw = await self._request("GET", path)
        schedule_days(raw)
        recognized_geofence = (
            not hot_water
            and raw.get("scheduleType") == "Geofence"
            and isinstance(raw.get("geoFenceSchedule"), dict)
        )
        if (
            "timedSchedule" not in raw
            and not recognized_geofence
            and (hot_water or raw.get("scheduleType") != "None")
        ):
            raise InvalidResponse(
                "Schedule response has no recognized schedule field; no write was sent. Structure: "
                + json.dumps(response_structure(raw), sort_keys=True)
            )
        return raw

    async def get_schedule(self, device_id, *, hot_water=False):
        device = self._schedule_device(device_id, hot_water)
        async with self._command_lock:
            try:
                raw = await self._read_schedule(device, hot_water)
            except InvalidResponse as err:
                if "Structure: " not in str(err):
                    raise
                return {
                    "status": "unrecognized_response",
                    "write_supported": False,
                    "response_structure": json.loads(
                        str(err).split("Structure: ", 1)[1]
                    ),
                    "message": "No recognized schedule data returned. This does not establish that no schedule exists. No write was sent.",
                }
            return present(raw, device, hot_water)

    async def set_schedule(
        self,
        device_id,
        days,
        expected_revision,
        *,
        hot_water=False,
        confirm_conversion=False,
    ):
        device = self._schedule_device(device_id, hot_water)
        async with self._command_lock:
            raw = await self._read_schedule(device, hot_water)
            try:
                if not isinstance(
                    expected_revision, str
                ) or expected_revision != revision(raw):
                    raise CommandError(
                        "Schedule changed or revision is missing; fetch it again before saving"
                    )
                if type(confirm_conversion) is not bool:
                    raise CommandError("confirm_conversion must be a boolean")
                converting = not hot_water and raw.get("scheduleType") == "Geofence"
                if converting:
                    if not confirm_conversion:
                        raise CommandError(
                            "Geofence conversion requires explicit confirm_conversion: true"
                        )
                    if not isinstance(days, dict) or set(days) != set(DAYS):
                        raise CommandError(
                            "Converting geofence to timed requires all seven days"
                        )
                elif not hot_water and raw.get("scheduleType") not in ("Timed", "None"):
                    raise CommandError("Partner/unknown schedules cannot be replaced")
                if hot_water:
                    days = merge_days(raw, days, device, True)
                    body = {"timedSchedule": {"days": days}}
                    path = self._path(device, "dhw/schedule", "v3/")
                else:
                    body = timed_body(raw, days, device)
                    path = f"api/v3/locations/{quote(device.location_id, safe='')}/ThermostatSchedule"
            except CommandError as err:
                raise CommandError(f"{err}; no write was sent") from err
            await self._request("PUT", path, body)
            return await self._verify_written_schedule(device, body, hot_water)

    async def _verify_written_schedule(self, device, body, hot_water, raw_matcher=None):
        wanted = present(body, device, hot_water)

        expected_rows = {day["day"]: day["periods"] for day in schedule_days(body)}

        def differences(result):
            observed_rows = {day["day"]: day["periods"] for day in schedule_days(result)}
            actual = present(result, device, hot_water)
            def comparable(items):
                return sorted([
                    (time_value(p["time"]), p["state"] if hot_water else round(p["temperature"], 3))
                    for p in items
                ])
            changed = []
            for d in DAYS:
                try:
                    equal = comparable(actual["days"].get(d, [])) == comparable(wanted["days"].get(d, []))
                    if equal and not hot_water:
                        by_time = {time_value(p.get("startTime")): p for p in observed_rows.get(d, [])}
                        equal = all(
                            retained_settings_match(p, by_time.get(time_value(p.get("startTime"))))
                            for p in expected_rows.get(d, [])
                        )
                except (CommandError, TypeError, ValueError):
                    equal = False
                if not equal:
                    changed.append(d)
            return changed

        def matches(result):
            if raw_matcher is not None:
                return raw_matcher(result)
            if not hot_water and result.get("scheduleType") != body.get("scheduleType"):
                return False
            return not differences(result)

        observed, verified, attempts, error = await verify_readback(
            lambda: self._read_schedule(device, hot_water), matches
        )
        actual = present(observed, device, hot_water) if observed is not None else None
        result = verification_result(actual, verified, attempts, error)
        if not verified and raw_matcher is None:
            result["requested_days"] = wanted["days"]
            result["mismatched_days"] = differences(observed) if observed is not None else list(DAYS)
        return result
