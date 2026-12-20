"""Legacy Jasper schedule API, verified against Android 6.21.2 (ef/c, Ce/c)."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from hashlib import sha256
from urllib.parse import quote

from .device import number
from .errors import CannotConnect, CommandError, InvalidResponse
from .profile_identity import inactive_preserved, live_fingerprint
from .schedule_na import (
    PERIOD_TYPES,
    location_template,
    minimum_gap,
    na_day_matches,
    na_timed_body,
    na_write_reason,
    portable_dual_period,
    template_days,
)
from .schedule_readback import verification_result, verify_readback
from .schedule_rules import (
    DAYS,
    copied_setpoints,
    day_readback_matches,
    encoded_setpoint,
    geofence_profile,
    heat_value,
    retained_replacement_options,
    time_value,
    update_heat,
    validate_heating_week,
)
from .schedule_target import ScheduleTarget, ScheduleTargetChanged, ScheduleWrite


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


def revision(raw, device, hot_water=False):
    """Calculate a revision for a standalone complete device snapshot."""
    return ScheduleTarget(device, hot_water).revision(raw)


def replacement_clocks(raw, changes):
    """Snapshot explicit replacements before dispatch. Never send these hints."""
    converting = raw.get("scheduleType") == "Geofence"
    return {
        day: tuple(
            time_value(row["time"])
            for row in rows
            if row.get("source_time", None if converting else row["time"]) is None
        )
        for day, rows in changes.items()
    }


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


def _retained_fields(period, device, hot_water, *, read_only=False, copied=None):
    """Settings that cannot be reconstructed from a portable edited period."""
    fields = dict(period)
    fields.pop("startTime", None)
    if hot_water:
        fields.pop("dhwState", None)
    elif not read_only:
        # Match the EMEA writer's aliases, defaults and discarded flags.
        for key in ("periodType", "isCancelled", "heatSetPoint", "heatSetpoint"):
            fields.pop(key, None)
        legacy_cool = fields.pop("coolSetpoint", 0)
        cool = fields.pop("coolSetPoint", legacy_cool)
        if cool != 0 or isinstance(cool, bool):
            fields["coolSetPoint"] = cool
        heat = heat_value(period)
        precise = device._temperature_from_wire(heat)
        if precise is not None:
            heat = number(heat)
        if precise is None or encoded_setpoint(precise, device, copied) != heat:
            # JSON can represent the same native setpoint as 69 or 69.0.
            # Keep genuinely different native values distinct.
            fields["heatSetPoint"] = (
                int(heat) if isinstance(heat, float) and heat.is_integer() else heat
            )
    # Room selection is unordered, as in retained_settings_match. Preserve
    # ordering for unknown vendor lists where order may matter.
    priority = fields.get("priority")
    if isinstance(priority, dict) and isinstance(priority.get("selectedRooms"), list):
        rooms = sorted(
            priority["selectedRooms"], key=lambda room: json.dumps(room, sort_keys=True)
        )
        fields["priority"] = {**priority, "selectedRooms": rooms}
    return fields


def present(raw, device, hot_water, *, target=None):
    """Portable periods in the thermostat unit. Round for display only in the UI."""
    days = {}
    grouping_keys = {}
    settings_keys = {}
    precision_keys = {}
    # Local labels reveal equality only. Never expose room IDs or include
    # these hints in portable periods, revisions, or cloud writes.
    labels = {"{}": ""}

    def label(fields):
        return labels.setdefault(json.dumps(fields, sort_keys=True), str(len(labels)))

    write_supported = hot_water or (
        raw.get("scheduleType") in ("Timed", "None", "Geofence")
        and raw.get("scheduleSubType") in ("EMEA", "None", None)
    )
    native_days = schedule_days(raw)
    dual = not hot_water and device.dual_schedule
    extra = {}
    if dual:
        reason = na_write_reason(raw, native_days, device)
        write_supported = reason is None
        extra = {
            "dual_setpoints": True,
            "cool_temperature_limits": list(device.temperature_limits("cool")),
            "minimum_setpoint_gap": minimum_gap(device),
            "period_types": list(PERIOD_TYPES),
        }
        if reason:
            extra["read_only_reason"] = reason
    copied = copied_setpoints(native_days, device) if not hot_water and write_supported and not dual else {}
    for day in native_days:
        periods = []
        keys = []
        precision = []
        rows = day["periods"]
        if dual:
            rows = sorted(rows, key=lambda row: str(row.get("startTime")))
        for p in rows:
            # Cancellation flags belong to the NA period schema. EMEA's
            # native period list is authoritative; its PUT forbids this flag.
            if (
                not hot_water
                and raw.get("scheduleSubType") == "NA"
                and p.get("isCancelled") is True
            ):
                continue
            if dual:
                periods.append(portable_dual_period(p, device))
                # The UI compares clocks, named slots and both targets. Group
                # only equal retained settings without exposing vendor values.
                keys.append(label({k: v for k, v in p.items() if k not in {
                    "startTime", "heatSetPoint", "heatSetpoint", "coolSetPoint",
                    "coolSetpoint", "periodType", "isCancelled",
                }}))
                precision.append("")
                continue
            item = {"time": p.get("startTime")}
            if hot_water:
                item["state"] = p.get("dhwState")
            else:
                item["temperature"] = device._temperature_from_wire(heat_value(p))
            periods.append(item)
            retained = _retained_fields(
                p, device, hot_water, read_only=not write_supported, copied=copied
            )
            key = label(retained)
            keys.append(key)
            # An ambiguous native setpoint stays tied to its original row.
            # After an edit, compare the remaining options in the same namespace.
            if not hot_water and write_supported and "heatSetPoint" in retained:
                precision.append(label({"heatSetPoint": retained.pop("heatSetPoint")}))
                settings_keys[key] = label(retained)
            else:
                precision.append("")
        days[day["day"]] = periods
        grouping_keys[day["day"]] = keys
        precision_keys[day["day"]] = precision
    target = target or ScheduleTarget(device, hot_water)
    if dual and target.template and raw.get("scheduleType") == "None":
        extra["template_days"] = template_days(target.template, device)
    return {
        **extra,
        "revision": target.revision(raw),
        "profile_fingerprint": (
            None if dual and not write_supported else live_fingerprint(target, raw, native_days)
        ),
        "temperature_unit": device.unit if not hot_water else None,
        "schedule_type": raw.get("scheduleType"),
        "native_schema": {
            "schedule_subtype": raw.get("scheduleSubType")
            if raw.get("scheduleSubType") in ("EMEA", "NA", "None")
            else None,
            "period_fields": sorted(
                {
                    key
                    for day in native_days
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
        "grouping_keys": grouping_keys,
        "settings_keys": settings_keys,
        "precision_keys": precision_keys,
        "schedule_kind": "hot_water" if hot_water else "heating",
        "requires_conversion": not hot_water and raw.get("scheduleType") == "Geofence",
        # Timed still identifies an existing routine when empty. Keep it
        # readable for repair; writes validate both minimum day groups below.
        "requires_full_week": (
            not any(days.values())
            and (hot_water or raw.get("scheduleType") != "Timed")
        )
        or (not hot_water and raw.get("scheduleType") == "Geofence"),
        "write_supported": write_supported,
        "temperature_limits": list(device.temperature_limits("heat"))
        if not hot_water
        else None,
        "max_periods_per_day": len(PERIOD_TYPES) if dual else 6,
        "time_basis": "thermostat_local",
        "minimum_weekday_days": 0 if hot_water or dual else 1,
        "minimum_weekend_days": 0 if hot_water or dual else 1,
        "geofence_settings": None if hot_water or dual else geofence_profile(raw, device),
        "schedule_enabled": None if hot_water else device.schedule_enabled,
        "time_step_minutes": 10 if hot_water else device.schedule_time_step,
        "schedule_controls_supported": not hot_water and not dual and write_supported,
        "schedule_following": None if hot_water else device.schedule_following(raw.get("scheduleType")),
    }


def _repair_sources(old, periods, clocks):
    """Resolve collisions only by explicit identity in the revision-checked day.

    Never guess a move from an unmatched clock during a repair. Unambiguous
    unchanged rows can still use the normal clock-only shorthand.
    """
    sources = []
    used = set()
    for period in periods:
        source = period.get("source_time", period["time"])
        if source is None and "source_index" not in period:
            sources.append({})
            continue
        clock = time_value(source)
        if "source_index" in period:
            index = period["source_index"]
            if (
                "source_time" not in period
                or type(index) is not int
                or not 0 <= index < len(old)
                or clocks[index] != clock
                or clocks.count(clock) < 2
            ):
                raise CommandError("Invalid original row or clock. Reload the day")
        elif clocks.count(clock) == 1:
            index = clocks.index(clock)
        else:
            raise CommandError(
                "For duplicate start times specify source_time and source_index "
                "for the original row, or source_time null for a new row"
            )
        if index in used:
            raise CommandError("The original row was referenced twice. Reload the day")
        used.add(index)
        sources.append(old[index])
    return sources


def _source_periods(old, periods, device, hot_water):
    """Use original clocks for normal edits and explicit row identity for collisions."""
    clocks = [time_value(period.get("startTime")) for period in old]
    if len(set(clocks)) != len(clocks):
        return _repair_sources(old, periods, clocks)
    if any("source_index" in period for period in periods):
        raise CommandError("source_index requires duplicate native start times")
    native = dict(zip(clocks, old, strict=True))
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
            if _retained_fields(period, device, hot_water):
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


def _copy_temperature(period, originals, device):
    """Read only the exact setpoint from the revision-checked original week."""
    hint = period["temperature_source"]
    if not isinstance(hint, dict) or set(hint) != {"day", "index"}:
        raise CommandError("A copied temperature requires its original day and row")
    day, index = hint["day"], hint["index"]
    if (
        day not in DAYS
        or day not in originals
        or type(index) is not int
        or not 0 <= index < len(originals[day])
    ):
        raise CommandError("Invalid copied temperature source. Reload the week")
    native = number(heat_value(originals[day][index]))
    if (
        native is None
        or not isinstance(period["temperature"], (int, float))
        or device._temperature_from_wire(native)
        != device.validate_temperature(period["temperature"], "heat")
    ):
        raise CommandError("Copied temperature no longer matches its source. Reload the week")
    return native


def merge_days(raw, changes, device, hot_water):
    """Validate a partial week and preserve untouched native days/period metadata."""
    converting = not hot_water and raw.get("scheduleType") == "Geofence"
    native_days = schedule_days(raw)
    existing = {d["day"]: deepcopy(d) for d in native_days}
    originals = {d["day"]: d["periods"] for d in native_days}
    copied = {} if hot_water else copied_setpoints(native_days, device)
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
        optional = {"source_time", "source_index"}
        if not hot_water:
            optional.add("temperature_source")
        for p in periods:
            if not isinstance(p, dict) or set(p) - optional != keys:
                raise CommandError(f"Each period requires {sorted(keys)} and optional {sorted(optional)}")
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
                event = (name, start, p["state"])
                # A clock alone cannot prove which of two colliding rows
                # caused an existing repeat. Require alternation for these.
                if "source_index" in p:
                    original_events[event] = None
                elif source and source.get("dhwState") == p["state"]:
                    original_events[event] = (name, original_time, p["state"])
                elif "source_time" in p:
                    # A new or repurposed transition cannot inherit a legacy
                    # duplicate exception just by reusing a deleted clock.
                    original_events[event] = None
            else:
                if "temperature_source" in p:
                    # Override only the temperature. Keep all destination settings.
                    item.pop("heatSetpoint", None)
                    if p["temperature_source"] is None:
                        item.pop("heatSetPoint", None)
                    else:
                        item["heatSetPoint"] = _copy_temperature(p, originals, device)
                update_heat(item, p["temperature"], device, copied=copied)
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
        previous_errors = _hot_water_errors(native_days)
        if any(original_events.get(event, event) not in previous_errors for event in _hot_water_errors(result)):
            raise CommandError("Hot-water On and Off must alternate across the week, including overnight windows")
    else:
        validate_heating_week({d["day"]: d["periods"] for d in result})
    return result


def timed_body(raw, changes, device, *, template=None):
    """Select the native format before processing any period or draft."""
    if device.dual_schedule:
        return na_timed_body(raw, schedule_days(raw), changes, device, template=template)
    # The EMEA writer excludes read-only period flags across every day.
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
        if not hot_water and self.capabilities.permits_dual_schedule(device):
            return device
        if str(device.raw.get("deviceType") or device.model).casefold() != "jasper":
            raise CommandError(
                "Schedule support is limited to legacy Jasper thermostats"
            )
        if not hot_water and not self.capabilities.permits_heating_schedule(device):
            raise CommandError("Heating schedules require a heating-only Jasper thermostat")
        return device

    def _dhw_metadata_allowed(self, identifier):
        """An opaque DHW response field cannot name another known target.

        Use account discovery and retained capabilities only as vetoes. A
        successful comparison does not establish a new hardware identifier.
        """
        normalized = identifier.casefold()
        try:
            digests = {sha256(value.encode()).hexdigest() for value in (identifier, normalized)}
        except UnicodeError:
            return False

        def matches(value):
            return (isinstance(value, str) or type(value) is int) and (
                str(value).strip().casefold() == normalized
            )

        def record_matches(raw):
            if not isinstance(raw, dict):
                return False
            return any(
                matches(value) for key, value in raw.items()
                if key.casefold() in ("deviceid", "deviceinternalid")
            )

        for collection in (self.devices, self._staged_devices or {}, {
            key: observation[1] for key, observation in self._command_observations.items()
        }):
            for key, device in collection.items():
                if matches(key):
                    return False
                if device is None:
                    continue
                if (
                    matches(device.location_id) or record_matches(device.raw)
                    or record_matches(device.raw.get("dhwZone"))
                    or device.retained_internal_hash in digests
                    or device.retained_zone_internal_hash in digests
                ):
                    return False
        for key, (location, raw) in self.discovery_evidence.rejected.items():
            if matches(key) or matches(location) or record_matches(raw) or record_matches(raw.get("dhwZone")):
                return False
        if any(matches(key) for key in self.discovery_evidence.conflicts):
            return False
        # A disappeared device or zone can still have retained identity evidence.
        for key, record in self.capabilities.snapshot().items():
            if key in digests:
                return False
            if not isinstance(record, dict):
                continue
            identity = record.get("identity")
            if isinstance(identity, dict) and any(
                isinstance(identity.get(field), str) and identity[field] in digests
                for field in ("internal", "location")
            ):
                return False
            if any(isinstance(record.get(field), str) and record[field] in digests
                   for field in ("zone", "zone_internal")):
                return False
        return True

    def _current_schedule_device(self, target):
        published = self._schedule_device(target.parent, target.hot_water)
        target.check_device(published, capabilities=self.capabilities)
        # A locations response can already have arrived while room requests
        # are still delaying publication of the complete device collection.
        latest = self.observed_device(target.parent)
        target.check_device(latest, capabilities=self.capabilities)
        if (
            target.dhw_response_id is not None and not target.zone_internal
            and not self._dhw_metadata_allowed(target.dhw_response_id)
        ):
            raise ScheduleTargetChanged("Hot-water schedule identity changed. Reload the schedule")
        # A status-only observation may omit both labels. The published
        # parent is already confirmed Jasper and wire units were checked.
        family = latest.raw.get("deviceType") or latest.raw.get("deviceModel")
        if target.dual:
            if not self.capabilities.permits_dual_schedule(latest):
                raise CommandError("Heating and cooling capabilities changed. Reload the schedule")
            return latest
        if str(family).casefold() != "jasper" and (
            family or target.parent not in self._command_observations
        ):
            raise CommandError("Schedule support requires a Jasper thermostat")
        if target.hot_water:
            zone = latest.hot_water
            if not zone or not zone.online or not zone.can_control:
                raise CommandError("The hot-water zone is not available for scheduling")
        elif not self.capabilities.permits_heating_schedule(latest):
            raise CommandError("Heating schedules require a heating-only Jasper thermostat")
        return latest

    async def _read_schedule(self, target):
        device = self._current_schedule_device(target)
        hot_water = target.hot_water
        path = (
            self._path(device, "dhw/schedule", "v3/")
            if hot_water
            else self._path(device, "Schedule", "v4/")
        )
        raw = await self._request("GET", path)
        native_days = schedule_days(raw)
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
        self._current_schedule_device(target)
        capture = hot_water and self.telemetry.dhw_identity_enabled
        try:
            target.check_response(
                raw, diagnostics=capture,
                dhw_metadata_allowed=self._dhw_metadata_allowed if hot_water and all(
                    period.get("dhwState") in ("On", "Off")
                    and isinstance(period.get("startTime"), str)
                    and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::00)?", period["startTime"])
                    for day in native_days for period in day["periods"]
                ) else None,
            )
        except ScheduleTargetChanged as err:
            if capture and err.identity_diagnostics is not None:
                self.telemetry.dhw_identity(err.identity_diagnostics)
            raise
        if capture:
            self.telemetry.dhw_identity()
        return raw

    async def _read_editor_schedule(self, target):
        """Fetch optional location defaults only for a new Jasper NA week."""
        raw = await self._read_schedule(target)
        target.template = None
        if target.dual and raw.get("scheduleType") == "None":
            device = self._current_schedule_device(target)
            if na_write_reason(raw, schedule_days(raw), device) is None:
                # Android y9/u.x. A failed template request must still allow
                # loading the device and entering a complete manual routine.
                path = f"api/v2/locations/{quote(device.location_id, safe='')}/DefaultScheduleTemplates"
                try:
                    defaults = await self._request("GET", path)
                except (CannotConnect, InvalidResponse, CommandError):
                    defaults = None
                device = self._current_schedule_device(target)
                target.template = location_template(defaults, device)
        return raw

    async def get_schedule(self, device_id, *, hot_water=False):
        target = ScheduleTarget(self._schedule_device(device_id, hot_water), hot_water)
        async with self._command_lock:
            try:
                raw = await self._read_editor_schedule(target)
                device = self._current_schedule_device(target)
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
            return present(raw, device, hot_water, target=target)

    async def set_schedule(
        self,
        device_id,
        days,
        expected_revision,
        *,
        hot_water=False,
        confirm_conversion=False,
    ):
        target = ScheduleTarget(self._schedule_device(device_id, hot_water), hot_water)
        async with self._command_lock:
            try:
                raw = await self._read_editor_schedule(target)
                device = self._current_schedule_device(target)
                target.check_revision(raw, expected_revision)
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
                    if target.dual and days is None:
                        raise CommandError("Provide the days to update")
                    body = timed_body(raw, days, device, template=target.template)
                    path = f"api/v3/locations/{quote(device.location_id, safe='')}/ThermostatSchedule"
            except CommandError as err:
                raise CommandError(f"{err}; no write was sent") from err
            fresh = {} if hot_water or target.dual else replacement_clocks(raw, days)
            await self._request("PUT", path, ScheduleWrite(body, target))
            return await self._verify_written_schedule(
                device, body, hot_water, target, previous=raw, fresh=fresh
            )

    async def _verify_written_schedule(self, device, body, hot_water, target, raw_matcher=None, *, previous, fresh=None):
        wanted = present(body, device, hot_water)

        expected_rows = {day["day"]: day for day in schedule_days(body)}
        previous_rows = {day["day"]: day for day in schedule_days(previous)}

        def differences(result):
            observed_rows = {day["day"]: day for day in schedule_days(result)}
            changed = []
            retained = []
            for day in DAYS:
                empty = {"day": day, "periods": []}
                expected = expected_rows.get(day, empty)
                actual = observed_rows.get(day, empty)
                if target.dual:
                    if day not in observed_rows or not na_day_matches(expected, actual):
                        changed.append(day)
                elif not hot_water and retained_replacement_options(
                    previous_rows.get(day, empty)["periods"],
                    expected["periods"],
                    actual["periods"],
                    (fresh or {}).get(day, ()),
                ):
                    retained.append(day)
                    changed.append(day)
                elif not day_readback_matches(expected, actual, hot_water=hot_water):
                    changed.append(day)
            return changed, retained

        clearing_water = (
            hot_water
            and any(day["periods"] for day in schedule_days(previous))
            and not any(day["periods"] for day in expected_rows.values())
        )

        def schema_matches(result):
            subtype = result.get("scheduleSubType")
            if hot_water:
                # DHW normally omits both schema labels. An explicit switch
                # away from the loaded schema must not confirm a timed write.
                old_subtype = previous.get("scheduleSubType")
                old_type = previous.get("scheduleType")
                current_type = result.get("scheduleType")
                # Removing the last window can remove the timed schema itself.
                # Require explicit null and the disabled type together. Missing
                # data, conflicting formats and nonempty writes stay protected.
                if clearing_water and current_type == "None" and result["timedSchedule"] is None:
                    return (
                        old_type in (None, "None", "Timed")
                        and old_subtype in (None, "None", "EMEA")
                        and result.get("geoFenceSchedule") is None
                        and subtype in (None, "None", "EMEA")
                    )
                if old_type in (None, "None"):
                    if current_type not in (None, "None", "Timed"):
                        return False
                elif current_type != old_type:
                    return False
                return subtype == old_subtype or (
                    old_subtype in (None, "None") and subtype in (None, "None", "EMEA")
                )
            if result.get("scheduleType") != body.get("scheduleType"):
                return False
            if target.dual:
                return subtype == "NA" and na_write_reason(result, schedule_days(result), device) is None
            if subtype not in ("EMEA", "None", None):
                return False
            # A Geofence response can omit the timed subtype. Also accept
            # legacy Timed installations that never supplied a subtype.
            return (
                body.get("scheduleType") != "Timed"
                or previous.get("scheduleSubType") != "EMEA"
                or subtype == "EMEA"
            )

        def matches(result):
            if not schema_matches(result):
                return False
            if raw_matcher is not None:
                return raw_matcher(result)
            if target.dual and not inactive_preserved(
                previous, result, False, schedule_days(previous), schedule_days(result)
            ):
                return False
            # A native null DHW week is also a valid readback after clearing
            # the last window. _read_schedule requires the field to be present.
            changed, _ = differences(result)
            return not changed

        observed, verified, attempts, error = await verify_readback(
            lambda: self._read_schedule(target), matches
        )
        actual = present(observed, device, hot_water, target=target) if observed is not None else None
        result = verification_result(actual, verified, attempts, error)
        if not verified and observed is not None and not schema_matches(observed):
            result["message"] += " The returned schedule type or schema did not match."
        if not verified and raw_matcher is None:
            result["requested_days"] = wanted["days"]
            changed, retained = differences(observed) if observed is not None else (list(DAYS), [])
            result["mismatched_days"] = changed
            if retained:
                result["retained_settings_days"] = retained
                result["message"] += (
                    " Resideo still reports earlier fan or room priority settings "
                    "on " + ", ".join(retained) + ". Check these periods in the app."
                )
        return result
