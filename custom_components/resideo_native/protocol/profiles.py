"""Local schedule snapshots. Only a freshly validated active routine can be applied."""

from copy import deepcopy
from urllib.parse import quote

from .errors import CommandError, InvalidResponse
from .profile_identity import (
    _digest,
    active_mode,
    binding,
    fingerprint,
    inactive_preserved,
    live_fingerprint,
    schedule_evidence,
)
from .schedule_na import PERIOD_TYPES
from .schedule_rules import (
    DAYS,
    _sleep_edit_days,
    geofence_settings,
    heat_value,
    sleep_profile,
)
from .schedule_target import ScheduleTarget, ScheduleWrite
from .schedules import (
    _hot_water_errors,
    merge_days,
    present,
    schedule_days,
    time_value,
    timed_body,
)

_INVALID = "Invalid or incompatible saved schedule profile"
_BAD_DATA = (TypeError, ValueError, AttributeError, KeyError, IndexError, OverflowError)


class RecheckProfile(Exception):
    """A definite rejection or intervening refresh requires a new preflight read."""

    def __init__(self, unauthorized=False):
        self.unauthorized = unauthorized


class ProfileWrite(ScheduleWrite):
    """Dispatch evidence stays outside the serialized cloud body."""

    def __init__(self, body, target, client, renewed):
        super().__init__(body, target)
        self.token = getattr(client.auth, "token", None)
        self.generation = client.location_generation
        self.renewed = renewed


def profile_fingerprint(snapshot):
    """Return the comparison key or None for damaged or future-format storage."""
    try:
        record = dict(snapshot)
        checksum = record.pop("checksum")
        if checksum != _digest(record) or record["version"] != 1:
            return None
        raw = record["routine"]
        return fingerprint(
            [record["target"], record["reported"]],
            raw,
            record["hot_water"],
            schedule_days(raw),
        )
    except (CommandError, InvalidResponse, *_BAD_DATA):
        return None


def profiles_match(first, second):
    key = profile_fingerprint(first)
    return key is not None and key == profile_fingerprint(second)


def _stored(snapshot, target):
    if profile_fingerprint(snapshot) is None:
        raise CommandError(_INVALID)
    if snapshot["hot_water"] is not target.hot_water or snapshot["target"] != binding(
        target
    ):
        raise CommandError(
            "This profile belongs to another thermostat, zone or temperature configuration"
        )
    return snapshot["routine"]


def _validate_week(raw, device, water):
    """Validate *every* day against current limits, including unedited saved rows.

    Rebuild against the profile itself to keep its exact native row identities.
    Using the live schedule as the source could attach another period's options.
    """
    days = schedule_days(raw)
    if water and _hot_water_errors(days):
        raise CommandError("Hot-water On and Off must alternate across the week")
    week = {day: [] for day in DAYS}
    for day in days:
        for row in sorted(day["periods"], key=lambda p: time_value(p.get("startTime"))):
            when = time_value(row.get("startTime"))
            item = {"time": when, "source_time": when}
            if water:
                item["state"] = row.get("dhwState")
            else:
                item["temperature"] = device._temperature_from_wire(heat_value(row))
            week[day["day"]].append(item)
    if water:
        if any(week.values()):
            days = merge_days(raw, week, device, True)
        else:
            existing = {day["day"]: day for day in days}
            days = [deepcopy(existing.get(d, {"day": d, "periods": []})) for d in DAYS]
    else:
        days = timed_body(raw, week, device)["timedSchedule"]["days"]
    return {"scheduleType": "Timed", "timedSchedule": {"days": days}}


def _validate_sleep(geo, previous, device):
    sleep = geo.get("sleepMode")
    if sleep == previous:
        return
    for settings in (previous, sleep):
        if settings is None:
            continue
        if not isinstance(settings, dict) or _sleep_edit_days(settings) is None:
            raise CommandError(
                "This legacy Sleep rule can only be kept unchanged in a profile"
            )
    if sleep is not None:
        profile = sleep_profile(geo, device, display=False)
        if not profile or profile["start_time"] == profile["end_time"]:
            raise CommandError("Invalid Sleep settings in the saved profile")
        old = sleep_profile({"sleepMode": previous}, device, display=False) or {}
        for field in ("start_time", "end_time"):
            if profile[field] != old.get(field):
                _check_step(profile[field], device.schedule_time_step)


def _check_step(clock, step):
    if step and (int(clock[:2]) * 60 + int(clock[3:5])) % step:
        raise CommandError(f"New profile times must use {step}-minute increments")


def _check_timed_profile(raw, routine, device, water, *, creating_dual):
    """Check a validated snapshot against the live week it will replace."""
    na = routine.get("scheduleSubType") == "NA"

    def clock(day, row):
        # A legacy clock outside today's increment belongs to its named slot.
        slot = row.get("periodType") if na else None
        return day["day"], slot, time_value(row.get("startTime"))

    old = {
        clock(day, row): row for day in schedule_days(raw) for row in day["periods"]
    }
    for day in schedule_days(routine):
        # Profiles preserve the exact saved settings. Never fill missing slots
        # from a new location template that the user has not reviewed.
        if creating_dual and len(day["periods"]) != len(PERIOD_TYPES):
            raise CommandError(
                "To create a schedule, the profile needs all four named periods on each day"
            )
        for row in day["periods"]:
            key = clock(day, row)
            previous = old.get(key)
            if previous is None or (
                na and previous.get("isCancelled") and not row.get("isCancelled")
            ):
                _check_step(key[2], 10 if water else device.schedule_time_step)


def _initial_dual_week(raw, device, water):
    """Only explicit absence can be a candidate for the native creation path."""
    return not water and device.dual_schedule and raw.get("scheduleType") == "None"


def _routine(raw, device, water, days=None, geofence=None, *, template=None):
    creating_dual = days is not None and _initial_dual_week(raw, device, water)
    mode = "Timed" if creating_dual else active_mode(raw, water, device)
    # Reject contradictory aliases before merge_days or geofence_settings
    # can collapse them into a single, apparently valid setpoint.
    if not creating_dual and not (water and raw.get("timedSchedule") is None and days):
        fingerprint(None, raw, water, schedule_days(raw))
    if mode == "Geofence":
        if days is not None:
            raise CommandError("A Geofencing profile cannot contain timed edits")
        settings = geofence_settings(raw, device, geofence)
        _validate_sleep(
            settings, (raw.get("geoFenceSchedule") or {}).get("sleepMode"), device
        )
        return {"scheduleType": mode, "geoFenceSchedule": settings}
    if geofence is not None:
        raise CommandError("A timed profile cannot contain Geofencing edits")
    if creating_dual or raw.get("scheduleSubType") == "NA":
        # Validate all slots through the native writer, including cancelled
        # periods. The device assignment is added only at application time.
        body = timed_body(raw, days, device, template=template)
        return {
            key: body[key]
            for key in ("scheduleType", "scheduleSubType", "timedSchedule")
        }
    if days is not None:
        raw = {"timedSchedule": {"days": merge_days(raw, days, device, water)}}
    return _validate_week(raw, device, water)


def _snapshot(target, routine, reported):
    record = {
        "version": 1,
        "target": binding(target),
        "reported": reported,
        "hot_water": target.hot_water,
        "routine": routine,
    }
    record["checksum"] = _digest(record)
    return record


def _preview(snapshot, target, device):
    raw = _stored(snapshot, target)
    view = present(raw, device, target.hot_water, target=target)
    # A saved draft revision must never authorize an ordinary live save.
    view["revision"] = snapshot["checksum"]
    view["profile_fingerprint"] = profile_fingerprint(snapshot)
    view["schedule_following"] = None
    view["schedule_enabled"] = None
    return view


class ScheduleProfilesMixin:
    def _profile_target(self, device_id, hot_water):
        target = ScheduleTarget(self._schedule_device(device_id, hot_water), hot_water)
        self._current_schedule_device(target)
        return target

    def present_schedule_profile(self, device_id, profile, *, hot_water=False):
        target = self._profile_target(device_id, hot_water)
        return _preview(profile, target, self._current_schedule_device(target))

    async def read_schedule_profile(self, device_id, *, hot_water=False):
        target = self._profile_target(device_id, hot_water)
        async with self._command_lock:
            raw = await self._read_schedule(target)
            device = self._current_schedule_device(target)
            try:
                routine = _routine(raw, device, hot_water)
                snapshot = _snapshot(target, routine, schedule_evidence(target))
                return present(raw, device, hot_water, target=target), snapshot
            except _BAD_DATA as err:
                raise CommandError(_INVALID) from err

    async def save_schedule_profile(
        self,
        device_id,
        expected_revision,
        *,
        hot_water=False,
        days=None,
        geofence=None,
        base=None,
    ):
        """Build a local copy from the reviewed native source. Never write to Resideo."""
        target = self._profile_target(device_id, hot_water)
        async with self._command_lock:
            if base is None:
                raw = await self._read_editor_schedule(target)
                target.check_revision(raw, expected_revision)
                reported = schedule_evidence(target)
            else:
                self._current_schedule_device(target)
                raw = _stored(base, target)
                if expected_revision != base["checksum"]:
                    raise CommandError(
                        "The saved profile changed. Open it again before editing"
                    )
                reported = base["reported"]
            device = self._current_schedule_device(target)
            try:
                routine = _routine(raw, device, hot_water, days, geofence, template=target.template)
                live = (
                    present(raw, device, hot_water, target=target)
                    if base is None
                    else None
                )
                return _snapshot(target, routine, reported), live
            except _BAD_DATA as err:
                raise CommandError(_INVALID) from err

    async def apply_schedule_profile(
        self, device_id, profile, *, hot_water=False, expected_revision=None
    ):
        """Read, validate and compare under the same lock as ordinary schedule writes."""
        target = self._profile_target(device_id, hot_water)
        profile = deepcopy(profile)
        async with self._command_lock:
            renewed = False
            reviewed = None
            for _ in range(3):
                raw = await self._read_editor_schedule(target)
                device = self._current_schedule_device(target)
                saved = _stored(profile, target)
                if profile["reported"] != schedule_evidence(target):
                    raise CommandError(
                        "The reported device identity changed. Reload the schedule"
                    )
                creating_dual = _initial_dual_week(raw, device, hot_water)
                mode = "Timed" if creating_dual else active_mode(raw, hot_water, device)
                if mode != active_mode(saved, hot_water):
                    raise CommandError(
                        "Applying a profile cannot switch between Timed and Geofencing"
                    )
                if expected_revision is not None:
                    target.check_revision(raw, expected_revision)
                try:
                    routine = _routine(saved, device, hot_water)
                    expected = profile_fingerprint(profile)
                    if (
                        live_fingerprint(target, routine, schedule_days(routine))
                        != expected
                    ):
                        raise CommandError(_INVALID)
                    current = present(raw, device, hot_water, target=target)
                    if not current["write_supported"]:
                        raise CommandError(
                            "The live schedule cannot safely be replaced"
                        )
                    creating_water = (
                        hot_water
                        and raw.get("timedSchedule") is None
                        and any(day["periods"] for day in schedule_days(routine))
                    )
                    if current["profile_fingerprint"] is None and not (
                        creating_dual or creating_water
                    ):
                        raise CommandError(
                            "The current routine is incomplete or contradictory. Reload it before applying a profile"
                        )
                    if current["profile_fingerprint"] == expected:
                        return dict(
                            current,
                            write_skipped=True,
                            write_accepted=False,
                            verification_status="verified",
                            verification_attempts=0,
                        )
                    if reviewed is not None:
                        target.check_revision(raw, reviewed)
                    reviewed = current["revision"]
                    if mode == "Geofence":
                        previous = geofence_settings(raw, device)
                        _validate_sleep(
                            routine["geoFenceSchedule"],
                            previous.get("sleepMode"),
                            device,
                        )
                    else:
                        _check_timed_profile(
                            raw, routine, device, hot_water, creating_dual=creating_dual
                        )
                except _BAD_DATA as err:
                    raise CommandError(_INVALID) from err
                if hot_water:
                    body = {"timedSchedule": routine["timedSchedule"]}
                    path = self._path(device, "dhw/schedule", "v3/")
                else:
                    body = {**routine, "deviceIDs": [device_id]}
                    if mode == "Timed":
                        body.setdefault("scheduleSubType", "EMEA")
                    path = f"api/v3/locations/{quote(device.location_id, safe='')}/ThermostatSchedule"
                try:
                    await self._request(
                        "PUT", path, ProfileWrite(body, target, self, renewed)
                    )
                except RecheckProfile as retry:
                    renewed |= retry.unauthorized
                    continue

                inactive_changed = False

                def matches(observed, expected=expected, previous=raw):
                    nonlocal inactive_changed
                    days = schedule_days(observed)
                    inactive_changed = not inactive_preserved(
                        previous, observed, hot_water, schedule_days(previous), days
                    )
                    return (
                        not inactive_changed
                        and live_fingerprint(target, observed, days) == expected
                    )

                result = await self._verify_written_schedule(
                    device, body, hot_water, target, matches, previous=raw
                )
                if inactive_changed:
                    result["message"] += (
                        " The previously visible inactive routine could not be confirmed. Check it in the app."
                    )
                result["write_skipped"] = False
                return result
            raise CommandError(
                "The account kept changing. Reload before applying the profile"
            )
