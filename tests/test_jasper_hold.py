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


def boost(cloud, temperature=22, duration=120):
    return JasperHold(
        cloud.client.devices[DEVICE],
        zone=LONDON,
        temperature=temperature,
        duration=duration,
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
