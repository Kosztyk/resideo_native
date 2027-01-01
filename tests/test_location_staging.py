"""Check command safety across delayed device discovery and status readback."""

import asyncio
from copy import deepcopy
from unittest.mock import Mock

import pytest
import test_schedules
from test_account_limits import _response
from test_protocol import locations

from custom_components.resideo_native.protocol import NativeClient, ResideoError
from custom_components.resideo_native.protocol.capabilities import DeviceCapabilities

raw = test_schedules.raw
DEVICE = "T6-test"


class Cloud:
    """Pause a single locations GET or room request while other requests proceed."""

    def __init__(self, schedule):
        self.schedule = schedule
        self.locations = locations()
        self.parent = self.locations[0]["devices"][1]
        self.parent["deviceInternalID"] = 123
        self.puts = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.block = None
        self.status_delay = 0

    async def request(self, method, path, body=None, *, poll=None):
        if method == "PUT":
            self.puts.append(path)
            if path.endswith("/Schedule/Status"):
                self.parent["scheduleStatus"] = "Resume"
                self.parent["thermostat"]["allowedModes"].reverse()
            else:
                self.schedule = deepcopy(body)
            return None
        if path.endswith("/locations"):
            result = deepcopy(self.locations)
            if self.puts and self.status_delay:
                self.status_delay -= 1
                result[0]["devices"][1]["scheduleStatus"] = "Pause"
        elif path.endswith("/rooms"):
            result = []
        elif path.endswith("/priority"):
            result = {"currentPriority": {"priorityType": "FollowMe", "rooms": []}}
        else:
            assert path.endswith("/Schedule")
            result = deepcopy(self.schedule)
        if self.block and path.endswith(self.block):
            self.block = None
            self.entered.set()
            await self.release.wait()
        return result

    def add_rooms(self, first):
        fly = deepcopy(locations()[0]["devices"][1])
        fly.update(
            deviceID="T9-test", deviceType="FlyCatcher", deviceModel="FlyCatcher"
        )
        self.locations[0]["devices"].insert(0 if first else 2, fly)


async def load(raw):
    api = NativeClient(None, None)
    api._initialized = True
    cloud = Cloud(raw)
    api._request = cloud.request
    await api.update()
    return api, cloud, (await api.get_schedule(DEVICE))["revision"]


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize(
    "change", ["cooling", "replacement", "offline", "units", "removed"]
)
async def test_all_devices_checked_before_optional_rooms(raw, first, change, monkeypatch):
    # The timeout below isolates the pending room read, not the recovery delay.
    monkeypatch.setattr("custom_components.resideo_native.protocol.client.POLL_RETRY_DELAY", 0)
    api, cloud, revision = await load(raw)
    stored = []
    api.persist_capabilities = lambda: stored.append(api.capabilities.snapshot())
    if change == "cooling":
        cloud.parent["thermostat"]["allowedModes"].append("Cool")
    elif change == "replacement":
        cloud.parent["deviceInternalID"] = 456
    elif change == "offline":
        cloud.parent["isAlive"] = False
    elif change == "units":
        cloud.parent["thermostat"]["units"] = "Fahrenheit"
    else:
        cloud.locations[0]["devices"].remove(cloud.parent)
    cloud.add_rooms(first)
    cloud.block = "/rooms"
    task = asyncio.create_task(api.update())
    try:
        await asyncio.wait_for(cloud.entered.wait(), 2)
        if change == "cooling":
            restored = DeviceCapabilities(stored[-1])
            assert not restored.permits_heating_schedule(api.devices[DEVICE])
        with pytest.raises(ResideoError):
            await api.set_schedule(
                DEVICE, {"Monday": [{"time": "08:00", "temperature": 22}]}, revision
            )
        with pytest.raises(ResideoError):
            await api.set_temperature(DEVICE, heat=22)
        assert not cloud.puts
    finally:
        cloud.release.set()
        await task


@pytest.mark.parametrize("delay", [0, 1])
async def test_mode_order_is_irrelevant_even_during_delayed_status(raw, delay):
    api, cloud, revision = await load(raw)
    cloud.status_delay = delay
    result = await api.set_schedule_enabled(DEVICE, True, revision)
    assert result["verification_status"] == "verified"
    assert result["schedule_content_refreshed"] is True
    assert result["write_supported"] is True
    assert (await api.get_schedule(DEVICE))["write_supported"] is True
    assert len(cloud.puts) == 1


@pytest.mark.parametrize("pause", ["/locations", "/rooms"])
async def test_late_poll_never_reinstates_superseded_snapshot(raw, pause):
    api, cloud, _ = await load(raw)
    cloud.add_rooms(True)
    cloud.block = pause
    older = asyncio.create_task(api.update())
    try:
        await asyncio.wait_for(cloud.entered.wait(), 2)
        cloud.parent["thermostat"]["allowedModes"].append("Cool")
        latest = await asyncio.wait_for(api.update(), 2)
        assert not latest[DEVICE].heating_only
    finally:
        cloud.release.set()
        returned = await older
    assert api.devices is returned is latest
    assert not api.capabilities.permits_heating_schedule(api.devices[DEVICE])
    await _assert_emea_cannot_be_overwritten(api, cloud, DEVICE)


async def _assert_emea_cannot_be_overwritten(api, cloud, key):
    """A dual Jasper can inspect the cloud but cannot use the heating-only writer."""
    result = await api.get_schedule(key)
    assert result["dual_setpoints"] and not result["write_supported"]
    before = list(cloud.puts)
    with pytest.raises(ResideoError):
        await api.set_schedule(
            key, {"Monday": [{"time": "08:00", "temperature": 22}]}, result["revision"]
        )
    assert cloud.puts == before


async def test_late_poll_cannot_erase_newer_status_cooling_evidence(raw):
    api, cloud, revision = await load(raw)
    cloud.block = "/locations"
    older = asyncio.create_task(api.update())
    try:
        await asyncio.wait_for(cloud.entered.wait(), 2)
        cloud.parent["thermostat"]["allowedModes"].append("Cool")
        await api.set_schedule_enabled(DEVICE, True, revision)
        assert not api.capabilities.permits_heating_schedule(api.devices[DEVICE])
    finally:
        cloud.release.set()
        await older
    assert not api.capabilities.permits_heating_schedule(api.devices[DEVICE])


@pytest.mark.parametrize("reported", [True, False])
async def test_status_read_only_supersedes_devices_it_identifies(raw, reported):
    """One thermostat's toggle must not erase another's cooling evidence."""
    api = NativeClient(None, None)
    api._initialized = True
    cloud = Cloud(raw)
    other = deepcopy(cloud.parent)
    other.update(deviceID="other", deviceInternalID=456)
    cloud.locations[0]["devices"].append(other)
    api._request = cloud.request
    await api.update()
    revision = (await api.get_schedule(DEVICE))["revision"]
    if not reported:
        # The older full snapshot is the only response containing this change.
        other["thermostat"]["allowedModes"].append("Cool")
    cloud.block = "/locations"
    older = asyncio.create_task(api.update())
    try:
        await asyncio.wait_for(cloud.entered.wait(), 2)
        if reported:
            other["thermostat"]["allowedModes"].append("Cool")
        else:
            cloud.locations[0]["devices"].remove(other)
        result = await api.set_schedule_enabled(DEVICE, True, revision)
        assert result["verification_status"] == "verified"
        if reported:
            with pytest.raises(ResideoError):
                await api.get_schedule("other")
    finally:
        cloud.release.set()
        await older
    if reported:
        with pytest.raises(ResideoError):
            await api.get_schedule("other")
    else:
        await _assert_emea_cannot_be_overwritten(api, cloud, "other")


async def test_identical_command_observation_does_not_discard_room_poll(raw):
    api, cloud, revision = await load(raw)
    cloud.add_rooms(False)
    cloud.block = "/rooms"
    older = asyncio.create_task(api.update())
    try:
        await asyncio.wait_for(cloud.entered.wait(), 2)
        await api.set_schedule_enabled(DEVICE, True, revision)
    finally:
        cloud.release.set()
        await older
    assert api.devices["T9-test"].room_priority.priority_type == "FollowMe"


@pytest.mark.parametrize("retry", [False, True])
@pytest.mark.parametrize("change", ["replacement", "units", "limits", "reading"])
@pytest.mark.parametrize("dual", [False, True])
async def test_setpoint_rechecked_after_every_token_wait(raw, retry, change, dual):
    api, cloud, _ = await load(raw)
    if dual:
        cloud.parent["thermostat"]["allowedModes"].append("Cool")
        await api.update()
    api.session = Mock()
    api.auth = Mock()
    calls = []

    def request(method, url, **kwargs):
        if method == "GET":
            return _response(200, cloud.locations)
        assert method == "PUT"
        assert type(kwargs["json"]) is dict
        calls.append(kwargs["json"])
        return _response(401 if retry and len(calls) == 1 else 200, {})

    changed = False

    async def access_token(rejected_token=None):
        nonlocal changed
        if not changed and (not retry or rejected_token):
            changed = True
            thermostat = cloud.parent["thermostat"]
            if change == "replacement":
                cloud.parent["deviceInternalID"] = 456
            elif change == "units":
                thermostat["units"] = "Fahrenheit"
            elif change == "limits":
                thermostat["maxHeatSetpoint"] = 65
            else:
                thermostat["indoorTemperature"] += 1
            await api.update()
        return "token"

    del api._request
    api.auth.access_token = access_token
    api.session.request.side_effect = request
    if retry and not dual and change == "reading":
        # A renewal still rechecks the target, but does not resubmit a Jasper
        # heating command even when an unrelated reading was the sole change.
        with pytest.raises(ResideoError, match="Authorization renewed"):
            await api.set_temperature(DEVICE, heat=22)
    elif change == "reading":
        await api.set_temperature(DEVICE, heat=22)
    else:
        with pytest.raises(ResideoError, match="changed"):
            await api.set_temperature(DEVICE, heat=22)
    if dual:
        assert len(calls) == int(retry) + int(change == "reading")
    else:
        assert len(calls) == int(retry or change == "reading")


async def test_partial_identity_before_staged_replacement(raw):
    api, cloud, revision = await load(raw)
    del cloud.parent["deviceInternalID"]
    await api.update()
    cloud.parent["deviceInternalID"] = 456
    cloud.add_rooms(False)
    cloud.block = "/rooms"
    poll = asyncio.create_task(api.update())
    try:
        await asyncio.wait_for(cloud.entered.wait(), 2)
        with pytest.raises(ResideoError):
            await api.set_mode(DEVICE, "Heat")
        with pytest.raises(ResideoError):
            await api.set_schedule_enabled(DEVICE, True, revision)
        assert not cloud.puts
    finally:
        cloud.release.set()
        await poll


@pytest.mark.parametrize("kind", ["hold", "mode", "temperature", "water"])
async def test_command_waiting_for_lock_rejects_replacement(raw, kind):
    api, cloud, _ = await load(raw)
    cloud.parent["dhwZone"] = {"deviceId": "zone", "deviceInternalID": 45, "dhw": {}}
    await api.update()
    commands = {
        "hold": lambda: api.set_hold(DEVICE, "NoHold"),
        "mode": lambda: api.set_mode(DEVICE, "Heat"),
        "temperature": lambda: api.set_temperature(DEVICE, heat=22),
        "water": lambda: api.boost_hot_water(DEVICE),
    }
    async with api._command_lock:
        pending = asyncio.create_task(commands[kind]())
        await asyncio.sleep(0)
        assert not pending.done()
        changed = cloud.parent["dhwZone"] if kind == "water" else cloud.parent
        changed["deviceInternalID"] = 999
        await api.update()
    with pytest.raises(ResideoError, match="changed"):
        await pending
    assert not cloud.puts
