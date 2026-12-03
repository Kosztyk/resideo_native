"""Jasper timed-week rules and the app's geofence temperature profile."""

from copy import deepcopy
from math import floor
import re

from .errors import CommandError

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
SLEEP_DAYS = ("Sunday", *DAYS[:6])
WEEK_COVERAGE_ERROR = (
    "Keep at least one weekday (Monday–Friday) and one weekend day "
    "(Saturday or Sunday) with a period. Turn the Heating schedule switch Off to disable scheduling."
)


def _same_rooms(expected, actual):
    """Compare room selections without depending on the cloud's list order."""
    if not isinstance(actual, list) or len(expected) != len(actual):
        return False
    remaining = list(actual)
    for room in expected:
        for index, candidate in enumerate(remaining):
            if _contains_settings(room, candidate):
                remaining.pop(index)
                break
        else:
            return False
    return True


def _contains_settings(expected, actual):
    """Require every transmitted option, allowing additional cloud fields."""
    if not isinstance(expected, dict):
        return isinstance(expected, bool) == isinstance(actual, bool) and expected == actual
    if not isinstance(actual, dict):
        return False
    for key, value in expected.items():
        compare = _same_rooms if key == "selectedRooms" and isinstance(value, list) else _contains_settings
        if key not in actual or not compare(value, actual[key]):
            return False
    return True


def retained_settings_match(expected, actual):
    """Verify native options sent for this period without requiring cloud defaults."""
    if not isinstance(expected, dict):
        return True
    settings = {
        key: expected[key] for key in ("fanSwitch", "priority", "schedSysSwitch")
        if key in expected
    }
    return not settings or _contains_settings(settings, actual)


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


def update_heat(period, value, device, *, display_value=False):
    """Reuse the original wire value if the supplied value matches its representation."""
    original = heat_value(period)
    shown = schedule_temperature(original, device, display=display_value)
    if shown is not None and not isinstance(value, bool) and value == shown:
        device.validate_temperature(device._temperature_from_wire(original), "heat")
    else:
        original = device.temperature_to_wire(device.validate_temperature(value, "heat"))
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
    result = {}
    for field, key in (("homePeriod", "home_temperature"), ("awayPeriod", "away_temperature")):
        period = geo.get(field)
        if not isinstance(period, dict):
            return None
        try:
            result[key] = _profile_temperature(period, device, display)
        except CommandError:
            return None
    result["has_sleep"] = isinstance(geo.get("sleepMode"), dict)
    if result["has_sleep"]:
        result["sleep"] = sleep_profile(geo, device, display=display)
        days = _sleep_days(geo["sleepMode"])
        if days is not None:
            result["sleep_days"] = [d for d in DAYS if d in days]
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
    if "triggers" in settings:
        days = _sleep_days(settings)
        if days is None:
            raise CommandError("Cannot safely edit this Sleep trigger; use the Resideo app")
        trigger = settings["triggers"][0]
        # Android serializes enum order; preserve existing day membership.
        trigger["days"] = [day for day in SLEEP_DAYS if day in days]
    else:
        trigger = {"days": list(SLEEP_DAYS)}
        for key in ("startTime", "endTime"):
            if key in settings:
                trigger[key] = settings.pop(key)
        settings["triggers"] = [trigger]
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
        if profile is None:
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
