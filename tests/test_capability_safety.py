"""Avoid unsafe heating writes and ambiguous wireless readings across polls."""

from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
import test_homeassistant as fixtures
from homeassistant.helpers import entity_registry as er
from test_capability_recovery import _fly, _priority, _rooms
from test_protocol import locations

from custom_components.resideo_native.protocol import (
    CannotConnect,
    CommandError,
    NativeClient,
)
from custom_components.resideo_native.protocol.capabilities import DeviceCapabilities
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.protocol.schedules import revision
from custom_components.resideo_native.switch import supports_schedule

client = fixtures.client
entry = fixtures.entry
custom_integrations = fixtures.custom_integrations


def _jasper(modes=None):
    device = parse_locations(locations())["T6-test"]
    if modes is None:
        device.thermostat.pop("allowedModes")
    else:
        device.thermostat["allowedModes"] = modes
    return device


async def _assert_blocked(cache, device):
    api = NativeClient(None, None)
    api.capabilities = cache
    api.devices = {device.device_id: device}
    api._request = AsyncMock()
    with pytest.raises(CommandError, match="heating-only"):
        await api.set_schedule(device.device_id, {}, "revision")
    with pytest.raises(CommandError, match="heating-only"):
        await api.set_schedule_mode(device.device_id, "Geofence", "revision")
    with pytest.raises(CommandError, match="heating-only"):
        await api.set_schedule_enabled(device.device_id, False, "revision")
    api._request.assert_not_awaited()


@pytest.mark.parametrize("bad", [None, {}, False, 2, "", " Cool "])
async def test_truncated_heat_list_cannot_replace_cooling_across_reload(bad):
    cache = DeviceCapabilities()
    cache.apply_modes(_jasper(["Heat", "Cool"]))
    for modes in (["Heat", bad], None, []):
        device = _jasper(modes)
        cache.apply_modes(device)
        assert "Cool" in device.allowed_modes
        assert not supports_schedule(device)
        await _assert_blocked(cache, device)
        cache = DeviceCapabilities(cache.snapshot())
    device = _jasper(["Heat", "Off"])
    cache.apply_modes(device)
    assert supports_schedule(device)
    assert cache.permits_heating_schedule(device)


@pytest.mark.parametrize("evidence", ["previous", "operation", "limits", "malformed"])
async def test_partial_poll_cooling_veto_survives_return_to_heat(evidence):
    cache = DeviceCapabilities()
    cache.apply_modes(_jasper(["Off", "Heat"]))
    device = _jasper()
    device.values["mode"] = "Off"
    if evidence == "previous":
        device.values["heatCoolMode"] = "Cool"
    elif evidence == "operation":
        device.thermostat["operationStatus"] = {"mode": "Cooling"}
    elif evidence == "limits":
        device.thermostat.update(minCoolSetpoint=55, maxCoolSetpoint=95)
        device.values["coolSetpoint"] = 77
    else:
        device.thermostat["allowedModes"] = ["Heat", "Cool", None]
    cache.apply_modes(device)
    cache = DeviceCapabilities(cache.snapshot())
    device = _jasper()
    cache.apply_modes(device)
    assert "Heat" in device.allowed_modes
    assert not supports_schedule(device)
    await _assert_blocked(cache, device)


async def test_current_heat_and_old_unvalidated_cache_require_fresh_declaration():
    cache = DeviceCapabilities()
    device = _jasper()
    cache.apply_modes(device)
    assert device.allowed_modes == ["Heat"]
    await _assert_blocked(cache, device)

    cache.apply_modes(_jasper(["Off", "Heat"]))
    legacy = cache.snapshot()
    next(iter(legacy.values())).pop("complete_modes")
    cache = DeviceCapabilities(legacy)
    cache.apply_modes(device)
    assert device.allowed_modes == ["Off", "Heat"]
    await _assert_blocked(cache, device)

    cache.apply_modes(_jasper(["Off", "Heat"]))
    cache = DeviceCapabilities(cache.snapshot())
    device.thermostat.update(minCoolSetpoint=0, maxCoolSetpoint=0)
    device.values["coolSetpoint"] = 0
    cache.apply_modes(device)
    assert supports_schedule(device)
    assert cache.permits_heating_schedule(device)


async def test_newer_read_observing_cooling_vetoes_inflight_schedule_edit():
    api = NativeClient(None, None)
    device = _jasper(["Off", "Heat"])
    api.capabilities.apply_modes(device)
    api.devices = {device.device_id: device}
    schedule = {"scheduleType": "Timed", "timedSchedule": {"days": []}}

    async def read(method, path):
        assert method == "GET"
        # A newer location read may still be polling other thermostats.
        api.capabilities.apply_modes(_jasper(["Off", "Heat", "Cool"]))
        return schedule

    api._request = AsyncMock(side_effect=read)
    with pytest.raises(CommandError, match="heating-only"):
        await api.set_schedule_enabled(device.device_id, False, revision(schedule, device))
    assert api._request.await_count == 1


@pytest.mark.parametrize("first", [0, None])
@pytest.mark.parametrize("rename", [False, True])
async def test_alternating_single_groups_never_lend_priority_readings(first, rename):
    api = NativeClient(None, None)
    rooms = _rooms()
    initial = _fly(None if first is None else [first])
    api._request = AsyncMock(side_effect=[[rooms[0]], _priority([rooms[0]])])
    await api._update_flycatcher_rooms(initial)
    assert initial.room_accessories["0:12"].temperature == 20
    api.capabilities = DeviceCapabilities(api.capabilities.snapshot())

    other = _fly(["1"])
    if rename:
        other.raw["deviceModel"] = "T10"
    api._request.side_effect = [[rooms[1]], _priority([rooms[1]])]
    await api._update_flycatcher_rooms(other)
    assert other.room_accessories["1:12"].temperature == pytest.approx(25.555556)
    api.capabilities = DeviceCapabilities(api.capabilities.snapshot())

    partial = deepcopy(other)
    partial.room_accessories.clear()
    partial.raw.pop("groups")
    api._request.side_effect = [CannotConnect(), _priority([rooms[0]])]
    await api._update_flycatcher_rooms(partial)
    assert not partial.room_accessories
    assert partial.room_priority.priority_type == "FollowMe"

    # Reload clears the endpoint backoff but must retain group ambiguity.
    restored = NativeClient(None, None)
    restored.capabilities = DeviceCapabilities(api.capabilities.snapshot())
    restored._request = AsyncMock(side_effect=[[rooms[1]], _priority([rooms[0]])])
    await restored._update_flycatcher_rooms(partial)
    assert partial.room_accessories["1:12"].room_id == "1"
    assert len(restored._request.await_args_list) == 2


def test_old_single_route_and_registry_are_evidence_but_never_new_routes():
    cache = DeviceCapabilities()
    device = _fly([1])
    cache.apply_modes(device)
    legacy = cache.snapshot()
    next(iter(legacy.values())).pop("first_group")
    restored = DeviceCapabilities(legacy)
    restored.note_registered_groups(device.device_id, {0})
    assert restored.room_groups(device) == ((1,), False)
    # A different thermostat with the same accessory IDs remains independent.
    second = _fly([1])
    second.device_id = "second"
    assert restored.room_groups(second) == ((1,), True)


@pytest.mark.parametrize("level", ["root", "priority", "room", "accessory"])
async def test_explicit_conflicting_scope_vetoes_unscoped_fallback(level):
    api = NativeClient(None, None)
    device = _fly([1])
    payload = _priority([_rooms()[0]])
    current = payload["currentPriority"]
    room = current["rooms"][0]
    {
        "root": payload,
        "priority": current,
        "room": room,
        "accessory": room["accessories"][0],
    }[level]["groupId"] = "0"
    api._request = AsyncMock(side_effect=[CannotConnect(), payload])
    await api._update_flycatcher_rooms(device)
    assert not device.room_accessories
    assert device.room_priority.priority_type == "FollowMe"
    # If the next priority response omits its scope, the previous conflict
    # still matters. Never use the hint to start polling unrelated routes.
    restored = DeviceCapabilities(api.capabilities.snapshot())
    assert restored.room_groups(_fly()) == ((1,), False)


async def test_new_group_discovered_while_priority_request_is_pending():
    api = NativeClient(None, None)
    device = _fly([0])

    async def read(method, path):
        if path.endswith("/rooms"):
            raise CannotConnect()
        api.capabilities.apply_modes(_fly([1]))
        return _priority([_rooms()[1]])

    api._request = AsyncMock(side_effect=read)
    await api._update_flycatcher_rooms(device)
    assert not device.room_accessories


async def test_editor_and_climate_follow_recovered_capabilities_after_ha_reload(
    hass, entry, client
):
    registry = er.async_get(hass)
    editor = registry.async_get_entity_id(
        "sensor", "resideo_native", "T6-test_schedule_editor"
    )
    climate = registry.async_get_entity_id("climate", "resideo_native", "T6-test")
    assert hass.states.get(editor).state == "Open"
    # A complete Heat/Cool declaration now permits reading the schedule.
    # Truncated declarations must still disable editing, including on reload.
    for modes, state in ((["Off", "Heat", "Cool"], "Open"), (["Heat", None], "unavailable")):
        client.devices = {"T6-test": _jasper(modes)}
        await entry.runtime_data.async_refresh()
        assert hass.states.get(editor).state == state
        assert hass.states.get(climate).attributes["schedule_supported"] == (state == "Open")
    client.devices = {"T6-test": _jasper()}
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(editor).state == "unavailable"
    assert "cool" in hass.states.get(climate).attributes["hvac_modes"]
    client.devices = {"T6-test": _jasper(["Off", "Heat"])}
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(editor).state == "Open"
    assert "cool" not in hass.states.get(climate).attributes["hvac_modes"]
