"""Jasper timed-week rules and the app's geofence temperature profile."""

import re
from copy import deepcopy
from math import floor

from .device import number
from .errors import CommandError

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
SLEEP_DAYS = ("Sunday", *DAYS[:6])
WEEK_COVERAGE_ERROR = (
    "Keep at least one weekday (Monday–Friday) and one weekend day "
    "(Saturday or Sunday) with a period. Turn the Heating schedule switch Off to disable scheduling."
)


def time_value(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:[01]\d|2[0-3]):[0-5]\d(?::00)?", value
    ):
        raise CommandError(
            "Use local wall-clock times HH:MM, with optional :00 seconds"
        )
    return value[:5] + ":00"


def _match_unordered(expected, actual, matches):
    """Assign distinct returned rows, even when some have additional fields."""
    if not isinstance(actual, list) or len(expected) != len(actual):
        return False
    candidates = [
        [i for i, row in enumerate(actual) if matches(item, row)]
        for item in expected
    ]
    assigned = {}

    def assign(item, seen):
        # A less specific row may have taken the only valid match for this
        # item. Try moving it to another compatible row before failing.
        for index in candidates[item]:
            if index in seen:
                continue
            seen.add(index)
            if index not in assigned or assign(assigned[index], seen):
                assigned[index] = item
                return True
        return False

    return all(assign(item, set()) for item in range(len(expected)))


def _same_rooms(expected, actual):
    return _match_unordered(expected, actual, _contains_settings)


def _contains_settings(expected, actual):
    """Require every transmitted option, allowing additional cloud fields."""
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(expected) == len(actual)
            and all(_contains_settings(a, b) for a, b in zip(expected, actual))
        )
    if not isinstance(expected, dict):
        return isinstance(expected, bool) == isinstance(actual, bool) and expected == actual
    if not isinstance(actual, dict):
        return False
    for key, value in expected.items():
        compare = _same_rooms if key == "selectedRooms" and isinstance(value, list) else _contains_settings
        if key not in actual or not compare(value, actual[key]):
            return False
    return True


def _normalized_times(row):
    result = dict(row)
    for key in ("startTime", "endTime"):
        if isinstance(result.get(key), str) and re.fullmatch(r"\d{2}:\d{2}", result[key]):
            result[key] += ":00"
    return result


def _normalized_period(period):
    """Compare heating wire values directly, without display conversion or rounding."""
    result = _normalized_times(period)
    for name, alias in (("heatSetPoint", "heatSetpoint"), ("coolSetPoint", "coolSetpoint")):
        if alias in result:
            value = result.pop(alias)
            if name in result and number(result[name]) != number(value):
                raise ValueError("Conflicting setpoint aliases")
            result.setdefault(name, value)
        if name in result and (value := number(result[name])) is not None:
            result[name] = value
    triggers = result.get("triggers")
    if isinstance(triggers, list) and all(isinstance(t, dict) for t in triggers):
        result["triggers"] = [_normalized_times(t) for t in triggers]
        for trigger in result["triggers"]:
            days = trigger.get("days")
            if isinstance(days, list) and all(isinstance(d, str) for d in days):
                trigger["days"] = sorted(days)
    return result


def retained_settings_match(expected, actual, *, hot_water=False):
    """Check every sent period field, allowing extra read-only cloud fields."""
    if not isinstance(expected, dict):
        return True
    if not isinstance(actual, dict):
        return False
    normalize = _normalized_times if hot_water else _normalized_period
    try:
        sent, observed = normalize(expected), normalize(actual)
        # Heating-only responses can omit the unused zero cooling default.
        # Do not invent a constraint when the request omitted cooling.
        if not hot_water and sent.get("coolSetPoint") == 0:
            observed.setdefault("coolSetPoint", 0)
        return _contains_settings(sent, observed)
    except ValueError:
        return False


def _room_selection(value):
    """Ignore descriptive room metadata added or omitted by the cloud."""
    if not isinstance(value, list):
        return value
    result = []
    for room in value:
        if isinstance(room, dict):
            room = next((room[k] for k in ("id", "roomId", "roomID") if k in room), room)
        if type(room) is int or isinstance(room, str):
            room = str(room).strip()
        result.append(room)
    return result


def _old_option_remains(old, sent, observed):
    """Only check controllable settings that were dropped from the outgoing row."""
    if (
        old.get("fanSwitch") is not None
        and "fanSwitch" not in sent
        and observed.get("fanSwitch") == old["fanSwitch"]
    ):
        return True
    prior = old.get("priority")
    current = observed.get("priority")
    requested = sent.get("priority")
    if not isinstance(prior, dict) or not isinstance(current, dict):
        return prior is not None and "priority" not in sent and prior == current
    if not isinstance(requested, dict):
        requested = {}
    if (
        prior.get("priorityType") is not None
        and "priorityType" not in requested
        and prior["priorityType"] == current.get("priorityType")
    ):
        return True
    before = _room_selection(prior.get("selectedRooms"))
    after = _room_selection(current.get("selectedRooms"))
    if "selectedRooms" in requested or not before or not after:
        return False
    if not isinstance(before, list) or not isinstance(after, list):
        return before == after
    return any(_contains_settings(old_room, room) for old_room in before for room in after)


def retained_replacement_options(previous, expected, actual, fresh):
    """Detect an ignored replacement even when times and temperatures match.

    A new clock may replace a deleted clock. An untouched duplicate clock has
    no single destination, and is already checked by the unordered row matcher.
    """
    if not previous or (previous == expected and not fresh):
        return False

    def clock(row):
        return _normalized_times(row).get("startTime")

    # A cloud response may contain malformed rows. Avoid assuming a hashable
    # clock here. The ordinary row matcher rejects invalid returned values.
    sent_clocks = [clock(row) for row in expected]
    removed = [row for row in previous if clock(row) not in sent_clocks]
    for observed in actual:
        start = clock(observed)
        sent = [row for row in expected if clock(row) == start]
        if len(sent) != 1:
            continue
        candidates = [row for row in previous if clock(row) == start]
        if not candidates or start in fresh:
            candidates.extend(removed)
        if any(_old_option_remains(row, sent[0], observed) for row in candidates):
            return True
    return False


def day_readback_matches(expected, actual, *, hot_water):
    """Match each transmitted row once, including duplicates on untouched days."""
    sent = dict(expected)
    periods = sent.pop("periods", [])
    if not _contains_settings(sent, actual):
        return False
    for period in periods:
        start = period.get("startTime")
        if not isinstance(start, str) or not re.fullmatch(
            r"(?:[01]\d|2[0-3]):[0-5]\d(?::00)?", start
        ):
            return False
        if hot_water and period.get("dhwState") not in ("On", "Off"):
            return False
        if not hot_water and number(heat_value(period)) is None:
            return False
    return _match_unordered(
        periods,
        actual.get("periods", []),
        lambda row, observed: retained_settings_match(row, observed, hot_water=hot_water),
    )


def validate_heating_week(days):
    if not any(days.get(d) for d in DAYS[:5]) or not any(days.get(d) for d in DAYS[5:]):
        raise CommandError(WEEK_COVERAGE_ERROR)


def schedule_temperature(raw, device, *, display=True):
    """Use the APK's half-degree Celsius display without changing stored Fahrenheit."""
    value = device._temperature_from_wire(raw)
    if display and value is not None and device.unit == "Celsius" and device.wire_unit == "Fahrenheit":
        return floor(value * 2 + 0.5) / 2
    return value


def heat_value(period):
    return period.get("heatSetPoint", period.get("heatSetpoint"))


def copied_setpoints(days, device):
    """Recover exact native temperatures from this revision's portable week.

    One portable Celsius value can represent several Fahrenheit values. Never
    choose between them by day order. The row's own unchanged value always wins.
    """
    if device.unit != "Celsius" or device.wire_unit != "Fahrenheit":
        return {}
    candidates = {}
    for day in days:
        for period in day["periods"]:
            native = number(heat_value(period))
            portable = device._temperature_from_wire(native)
            if portable is not None:
                candidates.setdefault(portable, set()).add(native)
    return {
        portable: next(iter(values))
        for portable, values in candidates.items()
        if len(values) == 1
    }


def encoded_setpoint(value, device, copied):
    """Use the same decision for draft grouping and the eventual write."""
    if copied and value in copied:
        return copied[value]
    return device.temperature_to_wire(value)


def update_heat(period, value, device, *, display_value=False, copied=None):
    """Reuse the original wire value if the supplied value matches its representation."""
    original = heat_value(period)
    shown = schedule_temperature(original, device, display=display_value)
    if shown is not None and not isinstance(value, bool) and value == shown:
        device.validate_temperature(device._temperature_from_wire(original), "heat")
    else:
        original = encoded_setpoint(device.validate_temperature(value, "heat"), device, copied)
    period["heatSetPoint"] = original
    period.pop("heatSetpoint", None)
    if "coolSetpoint" in period:
        period.setdefault("coolSetPoint", period.pop("coolSetpoint"))
    period.setdefault("coolSetPoint", 0)


def _profile_temperature(period, device, display):
    raw = heat_value(period)
    precise = device.validate_temperature(device._temperature_from_wire(raw), "heat")
    return schedule_temperature(raw, device) if display else precise


def sleep_profile(geo, device, *, display=True):
    sleep = geo.get("sleepMode") if isinstance(geo, dict) else None
    if not isinstance(sleep, dict):
        return None
    times = sleep
    if isinstance(sleep.get("triggers"), list) and len(sleep["triggers"]) == 1:
        times = sleep["triggers"][0]
    try:
        return {
            "start_time": sleep_time(times.get("startTime")),
            "end_time": sleep_time(times.get("endTime")),
            "temperature": _profile_temperature(sleep, device, display),
        }
    except (CommandError, AttributeError, TypeError):
        return None


def sleep_time(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::00)?", value):
        raise CommandError("Sleep times must use HH:MM with optional :00 seconds")
    return value[:5] + ":00"


def _sleep_days(sleep):
    if not isinstance(sleep, dict):
        return None
    triggers = sleep.get("triggers")
    if not isinstance(triggers, list) or len(triggers) != 1 or not isinstance(triggers[0], dict):
        return None
    days = triggers[0].get("days")
    if not isinstance(days, list) or not days or any(not isinstance(d, str) or d not in DAYS for d in days):
        return None
    if len(days) != len(set(days)):
        return None
    return frozenset(days)


def _sleep_edit_days(sleep):
    """The app creates an all-week trigger only when there is no trigger field."""
    return _sleep_days(sleep) if "triggers" in sleep else frozenset(DAYS)


def sleep_readback_matches(expected, actual, device):
    """Compare sleep values and day coverage, preserving opaque profiles exactly."""
    expected_sleep = expected.get("sleepMode") if isinstance(expected, dict) else None
    actual_sleep = actual.get("sleepMode") if isinstance(actual, dict) else None
    if expected_sleep == actual_sleep:
        return True
    profile = sleep_profile(expected, device, display=False)
    days = _sleep_days(expected_sleep)
    return (
        profile is not None
        and days is not None
        and profile == sleep_profile(actual, device, display=False)
        and days == _sleep_days(actual_sleep)
    )


def geofence_profile(raw, device, *, display=True):
    """Expose only the thermostat's temperatures and weekly sleep coverage."""
    geo = raw.get("geoFenceSchedule")
    if not isinstance(geo, dict):
        return None
    result = {"has_sleep": isinstance(geo.get("sleepMode"), dict)}
    for field, key in (("homePeriod", "home_temperature"), ("awayPeriod", "away_temperature")):
        period = geo.get(field)
        try:
            result[key] = (
                _profile_temperature(period, device, display)
                if isinstance(period, dict)
                else None
            )
        except CommandError:
            result[key] = None
        # An absent temperature must not hide an existing Sleep rule from
        # review. Keep the full-profile requirement for native comparison.
        if result[key] is None and not (display and result["has_sleep"]):
            return None
    if result["has_sleep"]:
        result["sleep"] = sleep_profile(geo, device, display=display)
        days = _sleep_days(geo["sleepMode"])
        if days is not None:
            result["sleep_days"] = [d for d in DAYS if d in days]
        if display:
            # Keep proposed coverage separate from the last observed coverage.
            # A null proposal permits preserving or removing Sleep, not editing it.
            proposed = _sleep_edit_days(geo["sleepMode"])
            result["sleep_edit_days"] = (
                [day for day in DAYS if day in proposed] if proposed else None
            )
    return result


def _edited_sleep(original, sleep, device):
    if not isinstance(sleep, dict) or set(sleep) != {"start_time", "end_time", "temperature"}:
        raise CommandError("Sleep requires start_time, end_time and temperature")
    start, end = sleep_time(sleep["start_time"]), sleep_time(sleep["end_time"])
    if start == end:
        raise CommandError("Sleep start and end must be different")
    if original is not None and not isinstance(original, dict):
        raise CommandError("Unrecognized geofence sleep profile; use the Resideo app")
    settings = deepcopy(original or {})
    days = _sleep_edit_days(settings)
    if days is None:
        raise CommandError("Cannot safely edit this Sleep trigger; use the Resideo app")
    if "triggers" in settings:
        trigger = settings["triggers"][0]
    else:
        trigger = {}
        for key in ("startTime", "endTime"):
            if key in settings:
                trigger[key] = settings.pop(key)
        settings["triggers"] = [trigger]
    # Android serializes enum order. Preserve any existing day membership.
    trigger["days"] = [day for day in SLEEP_DAYS if day in days]
    step = device.schedule_time_step
    for field, time in (("startTime", start), ("endTime", end)):
        existing = trigger.get(field)
        if (not isinstance(existing, str) or time[:5] != existing[:5]) and step and (int(time[:2]) * 60 + int(time[3:5])) % step:
            raise CommandError(f"Sleep times must use {step}-minute increments")
        trigger[field] = time
    update_heat(settings, sleep["temperature"], device, display_value=True)
    return settings


def geofence_settings(raw, device, changes=None):
    """Use the legacy V3 write shape, retaining unedited native metadata."""
    original = raw.get("geoFenceSchedule")
    settings = deepcopy(original) if isinstance(original, dict) else {}
    if set(settings) - {"homePeriod", "awayPeriod", "sleepMode"}:
        raise CommandError("Unrecognized geofence fields; configure this profile in the Resideo app")
    if changes is None:
        profile = geofence_profile(raw, device)
        if profile is None or any(
            profile[key] is None for key in ("home_temperature", "away_temperature")
        ):
            raise CommandError("Enter both Home and Away temperatures before selecting Geofence")
        changes = {k: profile[k] for k in ("home_temperature", "away_temperature")}
    if not isinstance(changes, dict) or not {"home_temperature", "away_temperature"} <= set(changes) or set(changes) - {"home_temperature", "away_temperature", "sleep"}:
        raise CommandError("Geofence requires Home/Away temperatures and optional sleep settings")
    for field, key in (("homePeriod", "home_temperature"), ("awayPeriod", "away_temperature")):
        period = settings.setdefault(field, {})
        if not isinstance(period, dict) or set(period) - {"heatSetPoint", "heatSetpoint", "coolSetPoint", "coolSetpoint", "fanSwitch", "priority", "schedSysSwitch"}:
            raise CommandError("Unrecognized geofence period fields; use the Resideo app")
        update_heat(period, changes[key], device, display_value=True)
    if "sleep" in changes:
        sleep = changes["sleep"]
        if sleep is None:
            settings.pop("sleepMode", None)
        else:
            settings["sleepMode"] = _edited_sleep(settings.get("sleepMode"), sleep, device)
    if settings.get("sleepMode") is None:
        settings.pop("sleepMode", None)
    elif not isinstance(settings["sleepMode"], dict):
        raise CommandError("Unrecognized geofence sleep profile; use the Resideo app")
    return settings
