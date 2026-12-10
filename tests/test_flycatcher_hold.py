"""Issue #20: functional permanent hold, guarded payload, and native-state matching."""

from copy import deepcopy
import json
from unittest.mock import AsyncMock, Mock

import pytest
from test_protocol import locations

from custom_components.resideo_native.protocol import CommandError, NativeClient, RateLimited
from custom_components.resideo_native.protocol.control import (
    active_setpoints, normalized_mode, temperature_matches,
)
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.protocol.thermostat_hold import HoldPlan, native_hold_matches

DEVICE = "T10-test"


def flycatcher_locations(mode="Auto", unit="Fahrenheit", hold="TemporaryHold"):
    data = locations()
    raw = data[0]["devices"][1]
    raw.update(deviceID=DEVICE, deviceType="FlyCatcher", deviceModel="FlyCatcher",
               deviceInternalID=1001, scheduleStatus="Resume", vacationHold={"enabled": False},
               scheduleType={"scheduleType": "Timed"})
    t = raw["thermostat"]
    t.update(units=unit, allowedModes=["Off", "Heat", "Cool", "Auto", "EmergencyHeat"],
             minCoolSetpoint=50, maxCoolSetpoint=100, deadband=3)
    t["changeableValues"].update(mode=mode, heatSetpoint=63, coolSetpoint=85,
                                 thermostatSetpointStatus=hold, nextPeriodTime="08:00:00",
                                 autoChangeoverActive=mode in ("Auto", "AutoHeat", "AutoCool"))
    return data


def response(status, data=None):
    r = AsyncMock(status=status, headers={})
    r.__aenter__.return_value = r
    r.text.return_value = json.dumps(data)
    return r


class Cloud:
    def __init__(self, mode="Auto", unit="Fahrenheit", hold="TemporaryHold"):
        self.payload = flycatcher_locations(mode, unit, hold)
        self.session = Mock()
        self.auth = Mock(token=object())
        self.auth.access_token = AsyncMock(return_value="token")
        self.client = NativeClient(self.session, self.auth)
        self.client._initialized = True
        self.client.devices = parse_locations(deepcopy(self.payload))
        for device in self.client.devices.values():
            self.client.capabilities.apply_modes(device)
        self.writes = []
        self.reads = []
        self.write_status = 204
        self.session.request.side_effect = self.request

    @property
    def raw(self):
        return self.payload[0]["devices"][1]

    @property
    def values(self):
        return self.raw["thermostat"]["changeableValues"]

    def request(self, method, url, **kwargs):
        if method == "GET":
            self.reads.append(url)
            assert url.endswith("/locations")
            return response(200, deepcopy(self.payload))
        assert type(kwargs["json"]) is dict
        self.writes.append((method, url, deepcopy(kwargs["json"])))
        return response(self.write_status)


@pytest.mark.parametrize("mode", ["Auto", "AutoHeat", "AutoCool", "Heat", "Cool", "EmergencyHeat", "Off"])
@pytest.mark.parametrize("unit", ["Celsius", "Fahrenheit"])
async def test_permanent_hold_uses_apk_hold_only_route(mode, unit):
    cloud = Cloud(mode, unit)
    await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert len(cloud.reads) == len(cloud.writes) == 1
    method, url, body = cloud.writes[0]
    assert method == "PUT" and url.endswith("/hold")
    assert f"/devices/{DEVICE}/" in url
    assert body == {"Status": "PermanentHold"}
    assert cloud.client.devices[DEVICE].values["thermostatSetpointStatus"] == "TemporaryHold"


async def test_already_permanent_skips_duplicate_write_but_reads_live_state():
    cloud = Cloud(hold="PermanentHold")
    await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert len(cloud.reads) == 1 and not cloud.writes


@pytest.mark.parametrize("status", ["NoHold", "TemporaryHold", "PermanentHold"])
async def test_jasper_hold_payload_unchanged(status):
    cloud = Cloud()
    cloud.raw.update(deviceType="Jasper", deviceModel="Jasper")
    cloud.client.devices = parse_locations(deepcopy(cloud.payload))
    cloud.client.capabilities = type(cloud.client.capabilities)()
    await cloud.client.set_hold(DEVICE, status)
    assert not cloud.reads
    method, url, body = cloud.writes[0]
    assert method == "PUT" and url.endswith("/hold")
    assert body == ({"Status": status, "HoldUntil": "08:00:00"} if status == "TemporaryHold" else {"Status": status})


@pytest.mark.parametrize("status", ["NoHold", "TemporaryHold"])
async def test_other_flycatcher_presets_keep_existing_route(status):
    cloud = Cloud()
    await cloud.client.set_hold(DEVICE, status)
    assert len(cloud.reads) == 1
    method, url, body = cloud.writes[0]
    assert method == "PUT" and url.endswith("/hold")
    assert body == ({"Status": "HoldUntil", "HoldUntil": "08:00"} if status == "TemporaryHold" else {"Status": status})


@pytest.mark.parametrize("change", ["offline", "missing", "replacement", "family", "units", "mode", "setpoint", "hold", "vacation", "duplicate"])
async def test_changed_preflight_never_replays_previous_values(change):
    cloud = Cloud()
    if change == "offline": cloud.raw["isAlive"] = False
    elif change == "missing": cloud.payload[0]["devices"].pop(1)
    elif change == "replacement": cloud.raw["deviceInternalID"] = 2002
    elif change == "family": cloud.raw.update(deviceType="Jasper", deviceModel="Jasper")
    elif change == "units": cloud.raw["thermostat"]["units"] = "Celsius"
    elif change == "mode": cloud.values.update(mode="Heat", autoChangeoverActive=False)
    elif change == "setpoint": cloud.values["heatSetpoint"] = 66
    elif change == "hold": cloud.values["thermostatSetpointStatus"] = "NoHold"
    elif change == "vacation": cloud.raw["vacationHold"]["enabled"] = True
    elif change == "duplicate": cloud.payload[0]["devices"].append(deepcopy(cloud.raw))
    with pytest.raises(CommandError):
        await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert len(cloud.reads) == 1 and not cloud.writes


@pytest.mark.parametrize("invalid", ["missing_heat", "zero_cool", "vacation", "unknown_mode"])
async def test_invalid_current_setpoints_or_vacation_do_not_write(invalid):
    cloud = Cloud()
    if invalid == "missing_heat": cloud.values.pop("heatSetpoint")
    elif invalid == "zero_cool": cloud.values["coolSetpoint"] = 0
    elif invalid == "vacation": cloud.raw["vacationHold"]["enabled"] = True
    elif invalid == "unknown_mode": cloud.values.update(mode="Unknown", autoChangeoverActive=False)
    cloud.client.devices = parse_locations(deepcopy(cloud.payload))
    with pytest.raises(CommandError):
        await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert not cloud.writes


async def test_hold_only_does_not_resend_a_current_range_but_temperature_still_checks_deadband():
    cloud = Cloud()
    cloud.values["coolSetpoint"] = 64
    cloud.client.devices = parse_locations(deepcopy(cloud.payload))
    await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert cloud.writes[-1][2] == {"Status": "PermanentHold"}
    with pytest.raises(CommandError, match="deadband"):
        await cloud.client.set_temperature(DEVICE, heat=63, cool=64)
    assert len(cloud.writes) == 1


@pytest.mark.parametrize("mode", ["Auto", "Heat", "Cool"])
async def test_temperature_does_not_replace_existing_permanent_hold(mode):
    cloud = Cloud(mode, hold="PermanentHold")
    values = {"heat": 64, "cool": 86} if mode == "Auto" else {"heat" if mode == "Heat" else "cool": 65}
    await cloud.client.set_temperature(DEVICE, **values)
    assert cloud.writes[0][2]["thermostatSetpointStatus"] == "PermanentHold"
    assert not cloud.reads


async def test_401_after_preflight_does_not_replay_stale_setpoint_write():
    cloud = Cloud()
    cloud.write_status = 401
    async def token(rejected_token=None):
        if rejected_token:
            cloud.auth.token = object()
        return "token"
    cloud.auth.access_token.side_effect = token
    with pytest.raises(CommandError, match="Authorization renewed"):
        await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert len(cloud.writes) == 1


async def test_token_change_between_read_and_dispatch_stops_hold():
    cloud = Cloud()
    async def token(rejected_token=None):
        if cloud.reads:
            cloud.auth.token = object()
        return "token"
    cloud.auth.access_token.side_effect = token
    with pytest.raises(CommandError, match="changed"):
        await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert not cloud.writes


async def test_rate_limit_has_no_retry_write():
    cloud = Cloud()
    cloud.write_status = 429
    with pytest.raises(RateLimited):
        await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert len(cloud.writes) == 1
    with pytest.raises(RateLimited):
        await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert len(cloud.writes) == len(cloud.reads) == 1


@pytest.mark.parametrize("status", ["PermanentHold", "TemporaryHold", "HoldUntil", "NoHold"])
def test_only_actual_permanent_hold_confirms_request(status):
    d = parse_locations(flycatcher_locations(hold=status))[DEVICE]
    assert native_hold_matches(d, HoldPlan("PermanentHold")) == (status == "PermanentHold")
    assert native_hold_matches(d, HoldPlan("TemporaryHold")) == (status == "TemporaryHold")
    assert temperature_matches(d, mode="Auto", heat=63, cool=85)
    assert not temperature_matches(d, mode="Auto", heat=64, cool=85)
    assert not temperature_matches(d, mode="Auto", heat=63, cool=86)
    assert not temperature_matches(d, mode="Heat", heat=63)


def test_directional_auto_readback_and_celsius_rounding():
    d = parse_locations(flycatcher_locations("AutoCool", "Celsius", "PermanentHold"))[DEVICE]
    assert normalized_mode(d) == "Auto"
    h, c = active_setpoints(d)
    assert temperature_matches(d, mode="Auto", heat=h, cool=c)
    assert native_hold_matches(d, HoldPlan("PermanentHold"))


class DelayedCloud(Cloud):
    """Simulate acknowledged mutations that appear only on later locations GETs."""

    def __init__(self, *, mode="Cool", delay=2):
        super().__init__(mode)
        self.values.update(heatSetpoint=68, coolSetpoint=80)
        self.delay = delay
        self.pending = []
        self.ignored = set()
        self.read_status = 200
        self.after_write = None
        self.client.devices = parse_locations(deepcopy(self.payload))

    def request(self, method, url, **kwargs):
        if method == "GET":
            if url.endswith("/session"):
                return response(200, {"user": {"userID": "test-account"}})
            if url.endswith("/locations"):
                self.reads.append(url)
                if self.read_status != 200:
                    return response(self.read_status)
                ready = [row for row in self.pending if row[0] <= len(self.reads)]
                self.pending = [row for row in self.pending if row not in ready]
                for _, raw, changes in ready:
                    raw["thermostat"]["changeableValues"].update(changes)
                return response(200, deepcopy(self.payload))
            if url.endswith("/rooms"):
                return response(200, [])
            if url.endswith("/priority"):
                return response(200, {"currentPriority": {"priorityType": "FollowMe", "rooms": []}})
            return response(404)
        body = deepcopy(kwargs["json"])
        self.writes.append((method, url, body))
        device_id = url.split("/devices/", 1)[1].split("/", 1)[0]
        raw = next(d for d in self.payload[0]["devices"] if d.get("deviceID") == device_id)
        if "thermostatMode" in body:
            kind = "mode"
            mode = body["thermostatMode"]
            changes = {"mode": mode, "autoChangeoverActive": mode == "Auto"}
        elif "thermostatSetpointStatus" in body:
            status = body["thermostatSetpointStatus"]
            kind = "permanent" if status == "PermanentHold" else "temperature"
            changes = {"thermostatSetpointStatus": status, "holdUntil": body.get("holdUntil")}
            if "heatSetPoint" in body:
                changes.update(heatSetpoint=body["heatSetPoint"], coolSetpoint=body["coolSetPoint"])
            else:
                changes["coolSetpoint" if url.endswith("/Coolsetpoint") else "heatSetpoint"] = body["thermostatSetpoint"]
        else:
            status = body.get("Status")
            kind = "permanent" if status == "PermanentHold" else "hold"
            changes = {"thermostatSetpointStatus": status, "holdUntil": body.get("HoldUntil")}
        if (device_id, kind) not in self.ignored and kind not in self.ignored:
            self.pending.append((len(self.reads) + self.delay, raw, changes))
        if self.after_write:
            self.after_write(kind, raw)
        return response(204)


async def test_unrelated_indoor_temperature_change_does_not_prevent_hold():
    cloud = Cloud()
    cloud.raw["thermostat"]["indoorTemperature"] = 73
    await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert len(cloud.writes) == 1


async def test_setpoint_changes_during_authorization_wait_prevent_hold_dispatch():
    cloud = Cloud()
    async def token(rejected_token=None):
        if cloud.reads:
            # A newer full poll changes setpoints while authorization yields.
            newer = deepcopy(cloud.payload)
            newer[0]["devices"][1]["thermostat"]["changeableValues"]["heatSetpoint"] = 65
            cloud.client.location_generation += 1
            cloud.client.devices = parse_locations(newer)
        return "token"
    cloud.auth.access_token.side_effect = token
    with pytest.raises(CommandError, match="changed"):
        await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert not cloud.writes
