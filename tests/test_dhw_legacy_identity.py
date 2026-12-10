"""DHW uses a device-scoped endpoint, including legacy unassigned metadata.

The response shapes below are synthetic compatibility cases, not a capture of
issue #19's failing response. v0.3.1 and v0.4.1 used the same parent-device URL
and did not require a separate schedule assignment to read or verify a week.
"""

from copy import deepcopy

import pytest
import test_schedules
from test_schedule_scope_and_copy import DEVICE, ZONE, _water
from test_schedule_wire_verification import _serve, _unconfirmed

from custom_components.resideo_native.protocol.errors import CommandError, InvalidResponse
from custom_components.resideo_native.protocol.schedule_target import ScheduleTarget

client = test_schedules.client
raw = test_schedules.raw


@pytest.fixture
def device(client):
    device = client.devices[DEVICE]
    device.raw["deviceInternalID"] = 42
    device.raw["dhwZone"]["deviceInternalId"] = 101
    client.capabilities.apply_modes(device)
    return device


LEGACY_METADATA = [
    {"deviceIDs": []},
    {"deviceID": ""},
    {"deviceId": "  "},
    {"deviceID": 0},
    {"deviceID": "0"},
    {"locationID": 0},
    {"LocationId": ""},
    {"deviceInternalID": 0},
    {"deviceInternalId": " "},
    {"deviceIDs": [0, ""]},
    {"deviceID": 42},
    {"deviceId": "101"},
    {"deviceIds": [101]},
    {"deviceIds": [DEVICE, 101]},
    {"deviceIDs": [], "deviceID": 0, "locationID": "0"},
]


def legacy_week():
    week = _water()
    del week["scheduleType"], week["scheduleSubType"]
    return week


def add_metadata(week, metadata, nested=False):
    (week["timedSchedule"] if nested else week).update(deepcopy(metadata))
    return week


@pytest.mark.parametrize("metadata", LEGACY_METADATA)
@pytest.mark.parametrize("nested", [False, True])
async def test_legacy_dhw_get_edit_and_readback(client, device, metadata, nested):
    week = legacy_week()
    # Use the same Sunday-only modification and unchanged other days as the
    # v0.3.1 hardware test. Keep metadata out of the transmitted payload.
    week["timedSchedule"]["days"].append(
        {**deepcopy(week["timedSchedule"]["days"][0]), "day": "Sunday"}
    )
    add_metadata(week, metadata, nested)
    writes = _serve(client, week, lambda observed: add_metadata(observed, metadata, nested))
    loaded = await client.get_schedule(DEVICE, hot_water=True)
    assert loaded["write_supported"]
    result = await client.set_schedule(
        DEVICE,
        {"Sunday": [{"time": "07:10", "state": "On"}, {"time": "08:00", "state": "Off"}]},
        loaded["revision"], hot_water=True,
    )
    assert result["verification_status"] == "verified"
    assert result["days"]["Monday"] == loaded["days"]["Monday"]
    assert result["days"]["Sunday"][0]["time"] == "07:10:00"
    assert len(writes) == 1
    assert set(writes[0]) == {"timedSchedule"}
    assert set(writes[0]["timedSchedule"]) == {"days"}
    assert [call.args[0] for call in client._request.call_args_list] == ["GET", "GET", "PUT", "GET"]
    assert all(call.args[1] == f"api/v3/locations/{device.location_id}/devices/{DEVICE}/dhw/schedule"
               for call in client._request.call_args_list)


@pytest.mark.parametrize("metadata", [
    {"deviceID": "other-thermostat"},
    {"locationID": "other-location"},
    {"deviceIDs": ["other-thermostat"]},
    {"deviceIDs": [101, "other-thermostat"]},
    {"deviceIDs": [0, "other-thermostat"]},
    {"deviceInternalID": 999},
    {"deviceID": 999},
    {"deviceID": False},
    {"locationID": False},
    {"deviceInternalID": False},
    {"deviceIDs": False},
    {"deviceIDs": [None]},
    {"deviceIDs": [False]},
    {"deviceIDs": ""},
    {"deviceID": {}},
    {"deviceIDs": [101, {}]},
    {"deviceID": 0, "locationID": "other-location"},
])
@pytest.mark.parametrize("nested", [False, True])
async def test_real_conflicts_and_malformed_dhw_metadata_still_block(client, device, metadata, nested):
    week = add_metadata(legacy_week(), {"deviceID": 0, "deviceIDs": []})
    client._request.return_value = week
    loaded = await client.get_schedule(DEVICE, hot_water=True)
    bad = add_metadata(deepcopy(week), metadata, nested)
    client._request.return_value = bad
    with pytest.raises(InvalidResponse):
        await client.get_schedule(DEVICE, hot_water=True)
    with pytest.raises(InvalidResponse):
        await client.set_schedule(DEVICE, {"Monday": []}, loaded["revision"], hot_water=True)
    assert all(c.args[0] == "GET" for c in client._request.call_args_list)
    client._request.reset_mock()
    writes = _serve(client, week, lambda observed: add_metadata(observed, metadata, nested))
    result = await client.set_schedule(DEVICE, {"Monday": []}, loaded["revision"], hot_water=True)
    _unconfirmed(result, writes)


@pytest.mark.parametrize("metadata", LEGACY_METADATA)
def test_heating_does_not_inherit_legacy_dhw_exception(device, raw, metadata):
    # Existing shared heating assignments can include the actual parent plus
    # other targets. Do not alter that valid behavior.
    if metadata == {"deviceIds": [DEVICE, 101]}:
        ScheduleTarget(device, False).check_response(add_metadata(raw, metadata))
        return
    with pytest.raises(InvalidResponse):
        ScheduleTarget(device, False).check_response(add_metadata(raw, metadata))


async def test_dhw_profile_capture_apply_and_verified_readback(client, device):
    week = add_metadata(legacy_week(), {"deviceIDs": [], "deviceID": 0, "locationID": "0"})
    client._request.return_value = week
    _, profile = await client.read_schedule_profile(DEVICE, hot_water=True)
    alternate = deepcopy(week)
    alternate["timedSchedule"]["days"][0]["periods"][0]["startTime"] = "07:10"
    writes = _serve(client, alternate, lambda observed: add_metadata(observed, {"deviceID": 101}))
    result = await client.apply_schedule_profile(DEVICE, profile, hot_water=True)
    assert result["verification_status"] == "verified"
    assert len(writes) == 1
    assert result["days"]["Monday"] == [
        {"time": "07:00:00", "state": "On"},
        {"time": "08:00:00", "state": "Off"},
    ]
    assert all(not day["periods"] for day in writes[0]["timedSchedule"]["days"] if day["day"] != "Monday")


async def test_legacy_dhw_review_cannot_write_after_zone_replacement(client, device):
    client._request.return_value = add_metadata(legacy_week(), {"deviceID": 0, "deviceIDs": []})
    loaded = await client.get_schedule(DEVICE, hot_water=True)
    device.raw["dhwZone"]["deviceId"] = "replacement-zone"
    with pytest.raises((CommandError, InvalidResponse)):
        await client.set_schedule(DEVICE, {"Monday": []}, loaded["revision"], hot_water=True)
    assert all(c.args[0] == "GET" for c in client._request.call_args_list)


async def test_internal_alias_requires_independent_discovery_evidence(client):
    week = add_metadata(legacy_week(), {"deviceID": 101, "deviceInternalID": 101})
    client._request.return_value = week
    with pytest.raises(InvalidResponse):
        await client.get_schedule(DEVICE, hot_water=True)
    assert all(c.args[0] == "GET" for c in client._request.call_args_list)


def test_legacy_defaults_do_not_hide_foreign_geofence_scope(device):
    week = add_metadata(legacy_week(), {"deviceIDs": []})
    week["geoFenceSchedule"] = {"deviceID": "other-thermostat"}
    with pytest.raises(InvalidResponse):
        ScheduleTarget(device, True).check_response(week)
