"""Issue #24. Verify timed Jasper writes and refusal paths without a live account."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from test_flycatcher_hold import Cloud, response
from test_protocol import locations

from custom_components.resideo_native.protocol import CommandError, InvalidResponse
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.protocol.jasper_hold import JasperHold

DEVICE = "T6-test"
LONDON = ZoneInfo("Europe/London")
CLOCK = "custom_components.resideo_native.protocol.jasper_hold.utc_now"
NOW = datetime(2027, 1, 15, 18, 15, 20, tzinfo=UTC)


def jasper(*, unit="Celsius", status="NoHold", kind="Timed"):
    cloud = Cloud()
    cloud.payload = locations()
    cloud.payload[0]["ianaTimeZone"] = "Europe/London"
    cloud.raw.update(
        deviceInternalID=1001, scheduleStatus="Resume", vacationHold={"enabled": False}
    )
    if kind is not None:
        cloud.raw["scheduleType"] = {"scheduleType": kind}
    cloud.raw["thermostat"]["units"] = unit
    cloud.values.update(
        heatSetpoint=68, nextPeriodTime="8:00:00", thermostatSetpointStatus=status
    )
    if status == "HoldUntil":
        cloud.values["holdUntil"] = "08:00:00"
    cloud.client.devices = parse_locations(deepcopy(cloud.payload))
    cloud.client.capabilities = type(cloud.client.capabilities)()
    cloud.client.capabilities.apply_modes(cloud.client.devices[DEVICE])
    return cloud


@pytest.fixture(autouse=True)
def freeze_clock(monkeypatch):
    monkeypatch.setattr(CLOCK, lambda: NOW)


def boost(cloud, temperature=22, duration=120, *, rounding="nearest"):
    return JasperHold(
        cloud.client.devices[DEVICE],
        zone=LONDON,
        temperature=temperature,
        duration=duration,
        rounding=rounding,
    )


@pytest.mark.parametrize("status", ["NoHold", "TemporaryHold", "PermanentHold"])
async def test_temporary_preset_uses_current_target_and_normalized_next_period(status):
    cloud = jasper(status=status)
    await cloud.client.set_hold(DEVICE, "TemporaryHold")
    assert len(cloud.writes) == len(cloud.reads) == 1
    method, path, body = cloud.writes[0]
    assert method == "PUT" and path.endswith("/thermostat/HeatSetpoint")
    assert body == {
        "thermostatSetpoint": 68,
        "unit": "Celsius",
        "thermostatSetpointStatus": "HoldUntil",
        "holdUntil": "08:00",
    }


async def test_exact_native_hold_already_set_skips_second_write():
    cloud = jasper(status="HoldUntil")
    await cloud.client.set_hold(DEVICE, "TemporaryHold")
    assert len(cloud.reads) == 1 and not cloud.writes


@pytest.mark.parametrize(
    ("unit", "target", "wire"), [("Fahrenheit", 72, 72), ("Celsius", 22.5, 72.5)]
)
async def test_heat_unit_and_payload(unit, target, wire):
    cloud = jasper(unit=unit)
    await cloud.client.set_heating_hold(boost(cloud, target))
    assert cloud.writes[0][2] == {
        "thermostatSetpoint": wire,
        "unit": unit,
        "thermostatSetpointStatus": "HoldUntil",
        "holdUntil": "20:15",
    }


@pytest.mark.parametrize(
    ("unit", "target"),
    [
        ("Fahrenheit", 72.5),
        ("Celsius", 22.1),
        ("Celsius", float("nan")),
        ("Celsius", 99),
        ("Celsius", False),
    ],
)
def test_bad_boost_setpoints_rejected(unit, target):
    with pytest.raises(CommandError):
        boost(jasper(unit=unit), target)


@pytest.mark.parametrize("kind", ["None", "Geofence", "unknown"])
def test_only_timed_schedules_allow_boost(kind):
    with pytest.raises(CommandError):
        boost(jasper(kind=kind))


@pytest.mark.parametrize("kind", ["Timed", "None", "Geofence", "wrong_device"])
async def test_missing_schedule_type_requires_live_schedule_evidence(kind):
    cloud = jasper(kind=None)
    raw = {"scheduleType": kind, "timedSchedule": {"days": []}}
    if kind == "wrong_device":
        raw.update(scheduleType="Timed", deviceID="T6-other")

    def reply(method, url, **kwargs):
        if method == "GET" and url.endswith("/Schedule"):
            cloud.reads.append(url)
            return response(200, raw)
        return cloud.request(method, url, **kwargs)

    cloud.session.request.side_effect = reply
    if kind == "Timed":
        await cloud.client.set_heating_hold(boost(cloud))
        assert len(cloud.writes) == 1
    else:
        with pytest.raises((CommandError, InvalidResponse)):
            await cloud.client.set_heating_hold(boost(cloud))
        assert not cloud.writes
    assert len(cloud.reads) == 2 and cloud.reads[-1].endswith(
        "/devices/T6-test/Schedule"
    )


@pytest.mark.parametrize(
    "change",
    [
        "device",
        "period",
        "temperature",
        "mode",
        "zone",
        "vacation",
        "schedule",
        "offline",
    ],
)
async def test_preflight_refuses_changed_thermostat(change):
    cloud = jasper()
    plan = boost(cloud)
    if change == "device":
        cloud.raw["deviceInternalID"] = 2002
    elif change == "period":
        cloud.values["nextPeriodTime"] = "09:00"
    elif change == "temperature":
        cloud.values["heatSetpoint"] = 70
    elif change == "mode":
        cloud.raw["thermostat"]["allowedModes"].append("Cool")
    elif change == "zone":
        cloud.payload[0]["ianaTimeZone"] = "Asia/Kolkata"
    elif change == "vacation":
        cloud.raw["vacationHold"]["enabled"] = True
    elif change == "schedule":
        cloud.raw["scheduleType"]["scheduleType"] = "Geofence"
    else:
        cloud.raw["isAlive"] = False
    with pytest.raises(CommandError):
        await cloud.client.set_heating_hold(plan)
    assert len(cloud.reads) == 1 and not cloud.writes


@pytest.mark.parametrize(
    "instant",
    [
        "2027-03-28T00:15:00+00:00",  # spring forward during boost
        "2027-10-30T22:30:00+00:00",  # repeated end clock
        "2027-10-31T01:15:00+00:00",  # repeated start clock
    ],
)
def test_dst_transition_or_ambiguous_wall_time(monkeypatch, instant):
    monkeypatch.setattr(CLOCK, lambda: datetime.fromisoformat(instant))
    with pytest.raises(CommandError, match="daylight"):
        boost(jasper())


async def test_one_minute_boost_bounds_transport_to_remaining_time():
    cloud = jasper()
    await cloud.client.set_heating_hold(boost(cloud, duration=1))
    assert cloud.writes[0][2]["holdUntil"] == "18:16"
    assert cloud.session.request.call_args.kwargs["timeout"].total == 35


async def test_token_wait_cannot_send_expired_hold(monkeypatch):
    cloud = jasper()

    async def token():
        if cloud.reads:
            monkeypatch.setattr(CLOCK, lambda: NOW + timedelta(seconds=36))
        return "token"

    cloud.auth.access_token.side_effect = token
    with pytest.raises(CommandError, match="expire"):
        await cloud.client.set_heating_hold(boost(cloud, duration=1))
    assert not cloud.writes


async def test_401_does_not_replay_timed_heating_write():
    cloud = jasper()
    cloud.write_status = 401

    async def token(rejected_token=None):
        if rejected_token:
            cloud.auth.token = object()
        return "token"

    cloud.auth.access_token.side_effect = token
    with pytest.raises(CommandError, match="Authorization renewed"):
        await cloud.client.set_heating_hold(boost(cloud))
    assert len(cloud.writes) == 1


def stepped_cloud(step):
    cloud = jasper()
    cloud.raw["allowedTimeIncrements"] = step
    cloud.client.devices = parse_locations(deepcopy(cloud.payload))
    return cloud


@pytest.mark.parametrize(
    ("clock", "duration", "step", "until", "adjustment"),
    [
        ("19:42:49", 10, 10, "19:50", -2),
        ("19:44:49", 10, 10, "19:50", -4),
        ("19:45:49", 10, 10, "20:00", 5),
        ("19:46:49", 10, 10, "20:00", 4),
        ("19:46:49", 5, 10, "19:50", -1),
        ("19:04:49", 4, 10, "19:10", 2),
        ("19:42:49", 10, 5, "19:50", -2),
        ("19:48:49", 10, 10, "20:00", 2),
        ("19:40:49", 10, 10, "19:50", 0),
        ("19:42:49", 10, None, "19:52", 0),
        ("19:42:49", 10, 1, "19:52", 0),
        ("19:15:00", 20, 10, "19:30", -5),
        ("23:38:00", 20, 10, "00:00", 2),
        ("23:42:49", 20, 15, "00:00", -2),
        ("23:42:49", 120, 10, "01:40", -2),
    ],
)
async def test_boost_uses_nearest_supported_end(
    monkeypatch, clock, duration, step, until, adjustment
):
    now = datetime.fromisoformat(f"2027-01-01T{clock}+00:00")
    monkeypatch.setattr(CLOCK, lambda: now)
    cloud = stepped_cloud(step)
    plan = boost(cloud, 22.5, duration)
    assert plan.adjustment == adjustment
    assert plan.deadline == now.replace(second=0) + timedelta(
        minutes=duration + adjustment
    )
    await cloud.client.set_heating_hold(plan)
    assert len(cloud.writes) == 1
    assert cloud.writes[0][2]["holdUntil"] == until


async def test_local_grid_in_fractional_time_zone(monkeypatch):
    # 19:42 local in Kathmandu, even though UTC is 13:57.
    instant = datetime(2027, 1, 1, 13, 57, tzinfo=UTC)
    monkeypatch.setattr(CLOCK, lambda: instant)
    cloud = stepped_cloud(10)
    cloud.payload[0]["ianaTimeZone"] = "Asia/Kathmandu"
    cloud.client.devices = parse_locations(deepcopy(cloud.payload))
    plan = JasperHold(
        cloud.client.devices[DEVICE],
        zone=ZoneInfo("Asia/Kathmandu"),
        temperature=22,
        duration=10,
    )
    await cloud.client.set_heating_hold(plan)
    assert plan.deadline == instant + timedelta(minutes=8)
    assert cloud.writes[0][2]["holdUntil"] == "19:50"


@pytest.mark.parametrize("step", [True, False, 0, 7, 61, -10, 10.0, "10", [], {}])
async def test_invalid_increment_cannot_authorize_boost(step):
    cloud = stepped_cloud(step)
    with pytest.raises(CommandError, match="invalid time increment"):
        await cloud.client.set_heating_hold(boost(cloud))
    assert not cloud.writes


@pytest.mark.parametrize(
    ("minute", "duration", "step"),
    [(44, 8, 15), (48, 5, 10), (21, 60, 15), (0, 1, 10), (0, 1439, 10)],
)
async def test_unsafe_adjustment_or_24_hour_expiry_never_sent(
    monkeypatch, minute, duration, step
):
    monkeypatch.setattr(CLOCK, lambda: NOW.replace(minute=minute))
    cloud = stepped_cloud(step)
    with pytest.raises(CommandError, match="steps|24 hours"):
        await cloud.client.set_heating_hold(boost(cloud, duration=duration))
    assert not cloud.writes


@pytest.mark.parametrize(
    ("original", "changed"), [(10, 5), (10, None), (None, 15), (1, True), (10, "10")]
)
async def test_preflight_rechecks_explicit_step_even_if_expiry_still_aligns(
    original, changed
):
    cloud = stepped_cloud(original)
    plan = boost(cloud, duration=125)
    cloud.raw["allowedTimeIncrements"] = changed
    with pytest.raises(CommandError, match="time increment"):
        await cloud.client.set_heating_hold(plan)
    assert len(cloud.reads) == 1 and not cloud.writes


@pytest.mark.parametrize("cause", ["latency", "published_step", "observed_step"])
async def test_final_token_wait_rechecks_step_and_remaining_duration(
    monkeypatch, cause
):
    cloud = stepped_cloud(10)
    plan = boost(cloud, duration=15)

    async def token():
        if cloud.reads:
            if cause == "latency":
                monkeypatch.setattr(CLOCK, lambda: NOW + timedelta(minutes=8))
            elif cause == "published_step":
                cloud.client.devices[DEVICE].raw["allowedTimeIncrements"] = 5
            else:
                cloud.client.observed_device(DEVICE).raw["allowedTimeIncrements"] = 5
        return "token"

    cloud.auth.access_token.side_effect = token
    with pytest.raises(CommandError, match="half the boost|time increment"):
        await cloud.client.set_heating_hold(plan)
    assert not cloud.writes


@pytest.mark.parametrize(
    "start",
    ["2027-03-28T00:38:00+00:00", "2027-10-30T23:38:00+00:00"],
)
def test_rounding_into_clock_change_is_unsafe(monkeypatch, start):
    monkeypatch.setattr(CLOCK, lambda: datetime.fromisoformat(start))
    with pytest.raises(CommandError, match="daylight"):
        boost(stepped_cloud(10), duration=20)


async def test_next_period_preset_does_not_round_to_boost_increment():
    cloud = stepped_cloud(10)
    cloud.values["nextPeriodTime"] = "20:13:00"
    cloud.client.devices = parse_locations(deepcopy(cloud.payload))
    await cloud.client.set_hold(DEVICE, "TemporaryHold")
    assert cloud.writes[0][2]["holdUntil"] == "20:13"


@pytest.mark.parametrize("rounding", ["nearest", "next"])
def test_ten_minute_boost_at_every_start_minute(monkeypatch, rounding):
    """Cover both clock boundaries, including the five previously refused minutes."""
    cloud = stepped_cloud(10)
    midnight = NOW.replace(hour=0, minute=0, second=59)
    for minute in range(1440):
        start = midnight + timedelta(minutes=minute)
        monkeypatch.setattr(CLOCK, lambda start=start: start)
        plan = boost(cloud, duration=10, rounding=rounding)
        target = minute + 10
        expected = ((target + (5 if rounding == "nearest" else 9)) // 10) * 10
        assert plan.plan.until == f"{expected // 60 % 24:02d}:{expected % 60:02d}"
        assert plan.deadline == midnight.replace(second=0) + timedelta(minutes=expected)
        assert plan.adjustment == expected - target
        assert plan.write_budget(45) > 0


@pytest.mark.parametrize(
    ("clock", "duration", "step", "expected", "delta"),
    [
        ("20:10", 10, 10, "20:20", 0),
        ("20:11", 10, 10, "20:30", 9),
        ("20:12", 10, 10, "20:30", 8),
        ("20:12", 10, None, "20:22", 0),
        ("20:15", 20, 10, "20:40", 5),
        ("20:16", 20, 10, "20:40", 4),
        ("20:16", 10, 10, "20:30", 4),
        ("20:35", 30, 15, "21:15", 10),
        ("23:44", 10, 10, "00:00", 6),
    ],
)
async def test_round_up_does_not_add_a_step_to_aligned_end(
    monkeypatch, clock, duration, step, expected, delta
):
    now = datetime.fromisoformat(f"2027-01-01T{clock}:58+00:00")
    monkeypatch.setattr(CLOCK, lambda: now)
    cloud = stepped_cloud(step)
    plan = boost(cloud, duration=duration, rounding="next")
    await cloud.client.set_heating_hold(plan)
    assert plan.adjustment == delta
    assert len(cloud.writes) == 1
    assert cloud.writes[0][2]["holdUntil"] == expected
    assert "rounding" not in cloud.writes[0][2]


@pytest.mark.parametrize(
    ("minute", "duration", "step", "rounding", "suggestions"),
    [
        (2, 4, 10, "next", [8]),  # Adding four minutes would double this request.
        (4, 30, 15, "next", [26, 41]),  # Eleven extra minutes.
        (0, 1439, 10, "next", [1430]),  # Never suggest a 24-hour clock wrap.
        (0, 1, 10, "nearest", [10]),
        (4, 3, 10, "nearest", [6]),
        (21, 60, 15, "nearest", [54, 69]),
    ],
)
async def test_blocked_boost_suggests_only_compatible_durations(
    monkeypatch, minute, duration, step, rounding, suggestions
):
    monkeypatch.setattr(CLOCK, lambda: NOW.replace(minute=minute))
    cloud = stepped_cloud(step)
    with pytest.raises(CommandError) as err:
        await cloud.client.set_heating_hold(
            boost(cloud, duration=duration, rounding=rounding)
        )
    assert "try " + " or ".join(map(str, suggestions)) + " minutes" in str(err.value)
    for choice in suggestions:
        assert boost(cloud, duration=choice, rounding=rounding).adjustment == 0
    assert not cloud.reads and not cloud.writes


async def test_round_up_fails_closed_at_spring_clock_change(monkeypatch):
    now = datetime(2027, 3, 28, 0, 41, tzinfo=UTC)
    monkeypatch.setattr(CLOCK, lambda: now)
    cloud = stepped_cloud(10)
    with pytest.raises(CommandError, match="daylight"):
        await cloud.client.set_heating_hold(boost(cloud, duration=10, rounding="next"))
    assert not cloud.writes


async def test_no_daylight_crossing_suggestion(monkeypatch):
    now = datetime(2027, 3, 28, 0, 23, tzinfo=UTC)
    monkeypatch.setattr(CLOCK, lambda: now)
    cloud = stepped_cloud(15)
    with pytest.raises(CommandError, match="try 22 minutes") as err:
        await cloud.client.set_heating_hold(boost(cloud, duration=30))
    assert "37" not in str(err.value)
    assert not cloud.writes


async def test_late_dispatch_suggests_aligned_duration_without_sending(monkeypatch):
    monkeypatch.setattr(CLOCK, lambda: NOW.replace(minute=12, second=59))
    cloud = stepped_cloud(2)
    with pytest.raises(
        CommandError, match="half the boost remains.*try 2 or 4 minutes"
    ):
        await cloud.client.set_heating_hold(boost(cloud, duration=3))
    assert not cloud.writes


@pytest.mark.parametrize("rounding", [None, "other", False, []])
async def test_invalid_rounding_rejected_even_without_step(rounding):
    cloud = jasper()
    with pytest.raises(CommandError, match="nearest or next"):
        await cloud.client.set_heating_hold(boost(cloud, rounding=rounding))
    assert not cloud.reads and not cloud.writes
