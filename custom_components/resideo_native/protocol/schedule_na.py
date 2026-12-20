"""North American Jasper timed schedules, Android 6.21.2 (y9/p, Y9/a, ga/a)."""

from copy import deepcopy

from .device import number
from .errors import CommandError
from .schedule_rules import (
    DAYS,
    day_readback_matches,
    time_value,
)

# Jasper edits fixed named periods. The app's other device families can add
# Custom1/Custom2 or use numbered EMEA periods. Those are different writers.
PERIOD_TYPES = ("Wake", "Away", "Home", "Sleep")
_ROW_FIELDS = {"period_type", "time", "temperature", "cool_temperature"}


def minimum_gap(device):
    """The app compares the deadband with temperature differences in display units."""
    # Manual changeover models may omit this field. Never assume a zero
    # deadband if the thermostat can switch from heating to cooling itself.
    auto = device.in_auto_mode or any(
        mode in ("Auto", "AutoHeat", "AutoCool") for mode in device.effective_modes
    )
    return number(device.thermostat.get("deadband", None if auto else 0))


def _pair(heat, cool, device):
    if type(heat) not in (int, float) or type(cool) not in (int, float):
        raise CommandError(
            "Each named period requires both heating and cooling temperatures"
        )
    heat = device.validate_temperature(heat, "heat")
    cool = device.validate_temperature(cool, "cool")
    gap = minimum_gap(device)
    if gap is None or gap < 0 or cool <= heat or cool - heat + 1e-6 < gap:
        raise CommandError(
            "Cooling must exceed heating and meet the thermostat's deadband"
        )
    return heat, cool


def _wire_value(row, kind):
    key, alias = kind + "SetPoint", kind + "Setpoint"
    value = row.get(key, row.get(alias))
    if (
        type(value) not in (float, int)
        or number(value) is None
        or (
            alias in row
            and (type(row[alias]) not in (float, int) or row[alias] != value)
        )
    ):
        raise CommandError("A native period has a missing or conflicting setpoint")
    return value


def _validate_wire_pair(row, device):
    _pair(
        device._temperature_from_wire(row["heatSetPoint"]),
        device._temperature_from_wire(row["coolSetPoint"]),
        device,
    )


def _named_day(rows, device):
    """Cloud order is not identity. Cancelled slots can share an active clock."""
    slots = {}
    clocks = set()
    for source in rows:
        kind = source.get("periodType")
        if kind not in PERIOD_TYPES or kind in slots:
            raise CommandError("Unknown or duplicate North American period name")
        cancelled = source.get("isCancelled")
        if cancelled is not None and type(cancelled) is not bool:
            raise CommandError("Invalid period cancellation flag")
        start = time_value(source.get("startTime"))
        if not cancelled:
            if start in clocks:
                raise CommandError("Two active periods have the same start time")
            clocks.add(start)
        row = dict(source, startTime=start, isCancelled=bool(cancelled))
        for mode in ("heat", "cool"):
            row[mode + "SetPoint"] = _wire_value(source, mode)
            row.pop(mode + "Setpoint", None)
        _validate_wire_pair(row, device)
        slots[kind] = row
    return slots


def na_write_reason(raw, native_days, device):
    """Fail closed for other schemas, partial reads and ambiguous creation."""
    if not device.dual_schedule:
        return "This schedule requires a Jasper thermostat with heating and cooling."
    step = device.schedule_time_step
    if not step or step == 10:
        return "The device's time increment does not identify a North American Jasper schedule."
    subtype = raw.get("scheduleSubType")
    mode = raw.get("scheduleType")
    if mode == "None":
        if (
            subtype not in (None, "None", "NA")
            or native_days
            or raw.get("geoFenceSchedule") is not None
        ):
            return "The cloud returned conflicting schedule information. Check the Resideo app."
    elif mode != "Timed" or subtype != "NA":
        return "Only North American timed heat/cool schedules can be edited. Check the schedule type in the Resideo app."
    elif len(native_days) != len(DAYS):
        return "The cloud did not return a complete seven-day schedule."
    if not device.online:
        return "The thermostat is offline."
    for kind in ("heat", "cool"):
        low, high = device.temperature_limits(kind)
        if low is None or high is None or low >= high:
            return "Check heating and cooling limits in the Resideo app, then reload."
    gap = minimum_gap(device)
    if gap is None or gap < 0:
        return "The heating and cooling deadband is missing or invalid. Reload the schedule."
    try:
        for day in native_days:
            _named_day(day["periods"], device)
    except CommandError as err:
        return str(err)
    return None


def _edit_day(slots, changes, device):
    if not isinstance(changes, list) or len(changes) > len(PERIOD_TYPES):
        raise CommandError("Use up to four North American periods per day")
    active = set()
    previous = ""
    for item in changes:
        if not isinstance(item, dict) or set(item) != _ROW_FIELDS:
            raise CommandError(
                "Provide time, period_type, temperature and cool_temperature"
            )
        kind = item["period_type"]
        if kind not in PERIOD_TYPES or kind in active:
            raise CommandError(
                "Use each of Wake, Away, Home and Sleep at most once per day"
            )
        active.add(kind)
        start = time_value(item["time"])
        row = slots.setdefault(kind, {"periodType": kind})
        if start <= previous:
            raise CommandError("Use distinct active start times in ascending order")
        if (
            (row.get("isCancelled") or start != row.get("startTime"))
            and int(start[3:5]) % device.schedule_time_step
        ):
            raise CommandError(
                "Use the thermostat's time increment for new start times"
            )
        previous = start
        pair = _pair(item["temperature"], item["cool_temperature"], device)
        for key, value in zip(("heatSetPoint", "coolSetPoint"), pair, strict=True):
            # Preserve the exact wire value for an unchanged Celsius display.
            if device._temperature_from_wire(row.get(key)) != value:
                row[key] = device.temperature_to_wire(value)
        # A high-precision service edit can round two Celsius targets to
        # the same wire value. Check what the thermostat will receive.
        _validate_wire_pair(row, device)
        row.update(startTime=start, isCancelled=False)
    for name, row in slots.items():
        if name not in active:
            row["isCancelled"] = True


def na_timed_body(raw, native_days, changes, device, *, template=None):
    """Merge by period name, keeping inactive rows and each day's own settings."""
    reason = na_write_reason(raw, native_days, device)
    if reason:
        raise CommandError(reason)
    creating = raw["scheduleType"] == "None"
    if changes is None:
        # Only the profile path may request revalidation of a native snapshot.
        changes = {}
    elif not isinstance(changes, dict) or not changes or set(changes) - set(DAYS):
        raise CommandError("days must map Monday through Sunday to period lists")
    if creating and set(changes) != set(DAYS):
        raise CommandError("Creating a schedule requires all seven days")
    if creating and template:
        native_days = template
    days = {day["day"]: deepcopy(day) for day in native_days}
    active = {}
    for name in DAYS:
        day = days.setdefault(name, {"day": name, "periods": []})
        slots = _named_day(day["periods"], device)
        if name in changes:
            _edit_day(slots, changes[name], device)
        if creating and len(slots) != len(PERIOD_TYPES):
            raise CommandError(
                "No complete location template is available. Provide all four named periods on each day for the first schedule"
            )
        day["periods"] = list(slots.values())
        active[name] = any(not row["isCancelled"] for row in day["periods"])
    if not any(active.values()):
        raise CommandError(
            "Keep at least one active period. To delete the schedule, use the Resideo app"
        )
    return {
        "scheduleType": "Timed",
        "scheduleSubType": "NA",
        "deviceIDs": [device.device_id],
        "timedSchedule": {"days": [days[name] for name in DAYS]},
    }


def na_day_matches(expected, actual):
    """The Android reader treats missing or null isCancelled as false."""
    rows = [
        dict(row, isCancelled=False) if row.get("isCancelled") is None else row
        for row in actual["periods"]
    ]
    return day_readback_matches(expected, {**actual, "periods": rows}, hot_water=False)


def location_template(templates, device):
    """Expand verified weekday/weekend defaults, including disabled periods."""
    if not isinstance(templates, list):
        return None
    for template in templates:
        if not isinstance(template, dict) or template.get("scheduleType") != "Timed":
            continue
        if template.get("scheduleSubType") not in ("NA", None):
            continue
        timed = template.get("timedSchedule")
        rows = timed.get("days") if isinstance(timed, dict) else None
        if not isinstance(rows, list) or len(rows) not in (1, 2, 7):
            continue
        try:
            groups = []
            for row in rows:
                periods = row.get("periods") if isinstance(row, dict) else None
                if not isinstance(periods, list) or not all(
                    isinstance(p, dict) for p in periods
                ):
                    raise CommandError("Invalid template")
                slots = _named_day(periods, device)
                if len(slots) != len(PERIOD_TYPES):
                    raise CommandError("Incomplete location template")
                # Only standard named-slot fields belong to the new thermostat.
                # Never copy location defaults for rooms, fan, IDs or options.
                fields = (
                    "periodType",
                    "startTime",
                    "heatSetPoint",
                    "coolSetPoint",
                    "isCancelled",
                )
                group = [{k: slots[kind][k] for k in fields} for kind in PERIOD_TYPES]
                if any(
                    int(p["startTime"][3:5]) % device.schedule_time_step for p in group
                ):
                    raise CommandError("Invalid template time increment")
                groups.append(group)
            if len(groups) == 7:
                result = {
                    row.get("day"): g for row, g in zip(rows, groups, strict=True)
                }
                if set(result) != set(DAYS):
                    continue
            else:
                result = {
                    day: groups[-1 if i >= 5 else 0] for i, day in enumerate(DAYS)
                }
            if any(not p["isCancelled"] for g in groups for p in g):
                return [{"day": day, "periods": deepcopy(result[day])} for day in DAYS]
        except (CommandError, TypeError):
            continue
    return None


def portable_dual_period(row, device):
    """Expose the two display values and slot without private native settings."""
    name = row.get("periodType")
    return {
        "time": row.get("startTime"),
        "period_type": name if name in PERIOD_TYPES else None,
        "temperature": device._temperature_from_wire(
            row.get("heatSetPoint", row.get("heatSetpoint"))
        ),
        "cool_temperature": device._temperature_from_wire(
            row.get("coolSetPoint", row.get("coolSetpoint"))
        ),
    }


def template_days(template, device):
    """Only active slots are shown in the draft. The template retains the others."""
    return {
        day["day"]: [
            portable_dual_period(row, device)
            for row in sorted(day["periods"], key=lambda p: p["startTime"])
            if not row["isCancelled"]
        ]
        for day in template
    }
