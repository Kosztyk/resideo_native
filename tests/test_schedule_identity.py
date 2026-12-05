"""A schedule review belongs to one physical device and one loaded revision."""

import hashlib
import json
from copy import deepcopy
from unittest.mock import Mock

import pytest
import test_schedules
from test_account_limits import _response
from test_schedule_scope_and_copy import DEVICE, _water

from custom_components.resideo_native.protocol.capabilities import DeviceCapabilities
from custom_components.resideo_native.protocol.client import NativeClient
from custom_components.resideo_native.protocol.errors import (
    CommandError,
    InvalidResponse,
)

client = test_schedules.client
raw = test_schedules.raw


def replacement(client):
    device = deepcopy(client.devices[DEVICE])
    client.devices[DEVICE] = device
    return device


@pytest.mark.parametrize(
    "change", ["parent", "location", "zone", "zone_internal", "units"]
)
async def test_review_rejected_after_replacement_even_with_identical_cloud_week(
    client, raw, change
):
    water = change.startswith("zone")
    original = client.devices[DEVICE]
    original.raw["deviceInternalID"] = 42
    original.raw["dhwZone"]["deviceInternalId"] = 101
    client.capabilities.apply_modes(original)
    client._request.return_value = _water() if water else raw
    loaded = await client.get_schedule(DEVICE, hot_water=water)
    new = replacement(client)
    if change == "parent":
        new.raw["deviceInternalID"] = 43
    elif change == "location":
        new.location_id = "789"
    elif change == "zone":
        new.raw["dhwZone"]["deviceId"] = "replacement"
    elif change == "zone_internal":
        new.raw["dhwZone"]["deviceInternalId"] = 102
    else:
        new.thermostat["units"] = "Fahrenheit"
    client.capabilities.apply_modes(new)
    fresh = await client.get_schedule(DEVICE, hot_water=water)
    assert fresh["revision"] != loaded["revision"]
    with pytest.raises(CommandError, match="Schedule changed"):
        await client.set_schedule(
            DEVICE, {"Monday": []}, loaded["revision"], hot_water=water
        )
    assert all(call.args[0] == "GET" for call in client._request.call_args_list)


@pytest.mark.parametrize("operation", ["status", "geofence", "timed"])
async def test_old_unscoped_revision_never_authorizes_writes(client, raw, operation):
    legacy = hashlib.sha256(
        json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    client._request.return_value = raw
    with pytest.raises(CommandError, match="Schedule changed"):
        if operation == "status":
            await client.set_schedule_enabled(DEVICE, True, legacy)
        elif operation == "geofence":
            await client.set_schedule_mode(
                DEVICE, "Geofence", legacy, confirm_change=True
            )
        else:
            await client.set_schedule(DEVICE, {"Monday": []}, legacy)
    assert [call.args[0] for call in client._request.call_args_list] == ["GET"]


@pytest.mark.parametrize("water", [False, True])
async def test_cached_internal_identity_survives_partial_poll_and_reload(
    client, raw, water
):
    device = client.devices[DEVICE]
    device.raw["deviceInternalID"] = 42
    device.raw["dhwZone"]["deviceInternalId"] = 101
    client.capabilities.apply_modes(device)
    week = _water() if water else raw
    week["deviceInternalID"] = 101 if water else 42
    client._request.return_value = week
    loaded = await client.get_schedule(DEVICE, hot_water=water)
    cache = client.capabilities.snapshot()
    client.capabilities = DeviceCapabilities(cache)
    partial = replacement(client)
    partial.raw.pop("deviceInternalID")
    partial.raw["dhwZone"].pop("deviceInternalId")
    client.capabilities.apply_modes(partial)
    assert (await client.get_schedule(DEVICE, hot_water=water))["revision"] == loaded[
        "revision"
    ]
    client._request.return_value = {**week, "deviceInternalID": 99}
    with pytest.raises(InvalidResponse):
        await client.get_schedule(DEVICE, hot_water=water)
    with pytest.raises(InvalidResponse):
        await client.set_schedule(
            DEVICE, {"Monday": []}, loaded["revision"], hot_water=water
        )
    assert all(call.args[0] == "GET" for call in client._request.call_args_list)


async def test_zone_aliases_are_equivalent_and_conflict_is_rejected(client):
    device = client.devices[DEVICE]
    device.raw["deviceInternalID"] = 42
    zone = device.raw["dhwZone"]
    zone["deviceInternalId"] = 101
    week = {**_water(), "deviceInternalID": "101"}
    empty = {"scheduleType": "None", "timedSchedule": None, "deviceInternalID": 101}
    client._request.side_effect = [week, week, week, None, empty]
    loaded = await client.get_schedule(DEVICE, hot_water=True)
    zone["deviceInternalID"] = "101"
    assert await client.get_schedule(DEVICE, hot_water=True) == loaded
    result = await client.set_schedule(
        DEVICE, {"Monday": []}, loaded["revision"], hot_water=True
    )
    assert result["verification_status"] == "verified"
    zone["deviceInternalID"] = 102
    with pytest.raises(InvalidResponse):
        await client.get_schedule(DEVICE, hot_water=True)
    assert client._request.await_count == 5


async def test_new_identity_while_waiting_for_token_requires_new_review(client, raw):
    device = client.devices[DEVICE]
    device.raw.pop("deviceInternalID", None)
    client._request.return_value = raw
    loaded = await client.get_schedule(DEVICE)
    session = Mock()
    session.request.return_value = _response(200, raw)
    auth = Mock()
    api = NativeClient(session, auth)
    api.devices = client.devices

    async def access():
        if session.request.called:
            device.raw["deviceInternalId"] = 987
        return "token"

    auth.access_token = access
    with pytest.raises(CommandError, match="identity changed"):
        await api.set_schedule(DEVICE, {"Monday": []}, loaded["revision"])
    assert [call.args[0] for call in session.request.call_args_list] == ["GET"]


async def test_rejected_status_blocks_old_review_until_fresh_discovery(client, raw):
    device = client.devices[DEVICE]
    device.raw["deviceInternalID"] = 1234
    client.capabilities.apply_modes(device)
    client._request.return_value = raw
    review = await client.get_schedule(DEVICE)
    locations = test_schedules.dhw_locations()
    locations[0]["devices"][-1].update(scheduleStatus="Resume", deviceInternalID=7654)
    client._request.side_effect = [raw, None, *[locations] * 5]
    result = await client.set_schedule_enabled(DEVICE, True, review["revision"])
    assert result["verification_status"] == "unconfirmed"
    client._request.reset_mock()
    with pytest.raises(CommandError, match="Refresh"):
        await client.set_schedule(DEVICE, {"Monday": []}, review["revision"])
    client._request.assert_not_awaited()

    client._initialized = True
    client._request.side_effect = [locations, raw]
    await client.update()
    assert (await client.get_schedule(DEVICE))["revision"] != review["revision"]


async def test_rejected_fan_observation_blocks_until_newer_discovery():
    from test_fan_renewal import Account

    account = Account()
    account.device["deviceInternalID"] = 456
    with pytest.raises(CommandError, match="identity"):
        await account.select()
    with pytest.raises(CommandError, match="Refresh"):
        account.api.observed_device("T9-test")
    await account.api.update()
    await account.select()
    assert len(account.posts) == 1


@pytest.mark.parametrize("water", [False, True])
async def test_partial_published_identity_cannot_adopt_new_staged_cache(client, raw, water):
    original = client.devices[DEVICE]
    original.raw["deviceInternalID"] = 42
    original.raw["dhwZone"]["deviceInternalId"] = 101
    client.capabilities.apply_modes(original)
    partial = replacement(client)
    partial.raw.pop("deviceInternalID")
    partial.raw["dhwZone"].pop("deviceInternalId")
    client.capabilities.apply_modes(partial)
    latest = deepcopy(original)
    if water:
        latest.raw["dhwZone"]["deviceInternalId"] = 102
    else:
        latest.raw["deviceInternalID"] = 43
    client.capabilities.apply_modes(latest)
    client._staged_devices = {DEVICE: latest}
    client._request.return_value = _water() if water else raw
    with pytest.raises(InvalidResponse):
        await client.get_schedule(DEVICE, hot_water=water)
    client._request.assert_not_awaited()
