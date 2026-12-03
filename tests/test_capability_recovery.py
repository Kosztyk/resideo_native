"""Partial location payloads must retain only this thermostat's proven capabilities."""

from copy import deepcopy
from unittest.mock import AsyncMock, patch

import pytest
import test_homeassistant as fixtures
from homeassistant.helpers import entity_registry as er
from test_protocol import locations

from custom_components.resideo_native.protocol import (
    CannotConnect,
    CommandError,
    NativeClient,
)
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.switch import supports_schedule

client = fixtures.client
entry = fixtures.entry
custom_integrations = fixtures.custom_integrations


def _device():
    return deepcopy(locations()[0]["devices"][1])


def _rooms():
    return [
        {
            "id": i,
            "accessories": [
                {
                    "accessoryId": 12,
                    "type": "IndoorAirSensor",
                    "accessoryValue": {"indoorTemperature": value},
                }
            ],
        }
        for i, value in enumerate((68, 78))
    ]


def _priority(rooms):
    return {"currentPriority": {"priorityType": "FollowMe", "rooms": rooms}}


def _fly(groups=None):
    raw = _device()
    raw.update(deviceType="FlyCatcher", deviceModel="FlyCatcher")
    if groups is not None:
        raw["groups"] = [{"id": i} for i in groups]
    return parse_locations([{"locationID": 123, "devices": [raw]}])["T6-test"]


async def test_omitted_groups_do_not_reassign_another_rooms_reading():
    api = NativeClient(None, None)
    rooms = _rooms()
    known = _fly([0, 1])
    api._request = AsyncMock(side_effect=[[rooms[0]], [rooms[1]], _priority(rooms)])
    await api._update_flycatcher_rooms(known)
    assert known.room_accessories["0:12"].temperature == 20
    missing = _fly()

    async def outage(method, path):
        if path.endswith("group/0/rooms"):
            raise CannotConnect("group offline")
        if path.endswith("group/1/rooms"):
            return [rooms[1]]
        return _priority(rooms)

    api._request.side_effect = outage
    await api._update_flycatcher_rooms(missing)
    assert "0:12" not in missing.room_accessories
    assert missing.room_accessories["1:12"].room_id == "1"
    assert missing.room_priority.priority_type == "FollowMe"


async def test_first_poll_ambiguous_priority_ids_do_not_overwrite_or_hide_unique_sensor():
    api = NativeClient(None, None)
    rooms = _rooms()
    rooms[0]["accessories"].append(
        {
            "accessoryId": 99,
            "type": "IndoorAirSensor",
            "accessoryValue": {"indoorTemperature": 68},
        }
    )
    device = _fly()
    api._request = AsyncMock(side_effect=[CannotConnect(), _priority(rooms)])
    await api._update_flycatcher_rooms(device)
    assert set(device.room_accessories) == {"0:99"}
    assert device.room_priority.priority_type == "FollowMe"


async def test_off_partial_modes_survive_reload_without_fabricating_a_command(
    hass, entry, client
):
    registry = er.async_get(hass)
    schedule = registry.async_get_entity_id(
        "sensor", "resideo_native", "T6-test_schedule_editor"
    )
    climate = registry.async_get_entity_id("climate", "resideo_native", "T6-test")
    raw = _device()
    raw["thermostat"].pop("allowedModes")
    raw["thermostat"]["changeableValues"]["mode"] = "Off"
    for reload in (False, True):
        client.devices = parse_locations(
            [{"locationID": 123, "devices": [deepcopy(raw)]}]
        )
        if reload:
            assert await hass.config_entries.async_reload(entry.entry_id)
        else:
            await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get(schedule).state == "Open"
        assert hass.states.get(climate).attributes["hvac_modes"] == ["off", "heat"]
        assert "allowedModes" not in client.devices["T6-test"].thermostat
    client.set_mode.assert_not_awaited()
    await hass.services.async_call(
        "climate", "turn_on", {"entity_id": climate}, blocking=True
    )
    client.set_mode.assert_awaited_once_with("T6-test", "Heat")
    api = NativeClient(None, None)
    api.devices = client.devices
    api._request = AsyncMock()
    assert api._schedule_device("T6-test", False) is client.devices["T6-test"]
    with pytest.raises(CommandError):
        await api.set_mode("T6-test", "Cool")
    api._request.assert_not_awaited()


async def test_explicit_change_and_replacement_discard_old_modes(hass, entry, client):
    raw = _device()
    raw["thermostat"]["changeableValues"]["mode"] = "Off"

    async def poll(location=123):
        client.devices = parse_locations(
            [{"locationID": location, "devices": [deepcopy(raw)]}]
        )
        await entry.runtime_data.async_refresh()
        return client.devices["T6-test"]

    raw["thermostat"]["allowedModes"] = ["Off", "Cool"]
    assert (await poll()).allowed_modes == ["Off", "Cool"]
    raw["thermostat"].pop("allowedModes")
    assert (await poll()).allowed_modes == ["Off", "Cool"]
    assert (await poll(456)).allowed_modes == ["Off"]
    raw["deviceInternalID"] = 777
    raw["thermostat"]["allowedModes"] = ["Off", "Heat"]
    assert supports_schedule(await poll(456))
    raw["thermostat"].pop("allowedModes")
    raw["deviceInternalID"] = 888
    assert not supports_schedule(await poll(456))


@pytest.mark.parametrize("online", [True, False])
async def test_room_identity_across_reload_with_missing_fields(hass, entry, online):
    raw = _fly([0, 1]).raw
    raw.update(deviceID="shared-t10", deviceInternalID=777, isAlive=online)
    rooms = _rooms()
    token = entry.data["token"]

    async def respond(method, path):
        if path.endswith("/locations"):
            return [{"locationID": 123, "devices": [deepcopy(raw)]}]
        if path.endswith("/priority"):
            return _priority([rooms[1]])
        if path.endswith("/rooms"):
            raise CannotConnect("group outage")
        raise AssertionError(path)

    async def reload():
        api = NativeClient(None, None)
        api._initialized = True
        api._request = AsyncMock(side_effect=respond)
        with patch("custom_components.resideo_native.NativeClient", return_value=api):
            assert await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
        assert entry.data["token"] == token
        device = entry.runtime_data.data["shared-t10"]
        if device.online:
            assert device.room_priority.priority_type == "FollowMe"
        return device

    assert not (await reload()).room_accessories
    raw["isAlive"] = True
    for field in ("groups", "deviceModel", "deviceInternalID"):
        raw.pop(field)
    raw["thermostat"].pop("allowedModes")
    partial = await reload()
    assert not partial.room_accessories
    assert partial.allowed_modes == ["Off", "Heat"]
    raw["groups"] = [{"id": 0}]
    assert not (await reload()).room_accessories
    raw["deviceInternalID"] = 888
    replacement = await reload()
    assert replacement.room_accessories["0:12"].room_id == "1"
    assert not replacement.effective_modes


async def test_upgrade_uses_registry_to_block_ambiguous_fallback_without_new_requests(
    hass, entry
):
    registry = er.async_get(hass)
    for group in (0, 7):
        registry.async_get_or_create(
            "sensor",
            "resideo_native",
            f"old-t10_room_sensor_{group}:12_temperature",
            config_entry=entry,
            disabled_by=er.RegistryEntryDisabler.USER,
        )
    raw = _fly().raw
    raw["deviceID"] = "old-t10"
    api = NativeClient(None, None)
    api._initialized = True

    async def respond(method, path):
        if path.endswith("/locations"):
            return [{"locationID": 123, "devices": [deepcopy(raw)]}]
        if path.endswith("/priority"):
            return _priority([_rooms()[1]])
        if path.endswith("/group/0/rooms"):
            raise CannotConnect("group outage")
        raise AssertionError(path)

    api._request = AsyncMock(side_effect=respond)
    with patch("custom_components.resideo_native.NativeClient", return_value=api):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    result = entry.runtime_data.data["old-t10"]
    assert result.room_priority.priority_type == "FollowMe"
    assert not result.room_accessories


@pytest.mark.parametrize("mode", ["Cool", "AutoHeat", "AutoCool", "Auto", "changeover"])
async def test_contrary_active_mode_blocks_heat_only_until_new_declaration(
    hass, entry, client, mode
):
    raw = _device()
    thermostat = raw["thermostat"]
    thermostat.pop("allowedModes")
    thermostat.update(minCoolSetpoint=60.8, maxCoolSetpoint=95, deadband=2)
    values = thermostat["changeableValues"]
    values.update(mode=mode, coolSetpoint=75.2)
    if mode == "changeover":
        values.update(mode="Heat", autoChangeoverActive=True)
    api = NativeClient(None, None)
    api._request = AsyncMock()

    async def poll(reload=False):
        client.devices = parse_locations(
            [{"locationID": 123, "devices": [deepcopy(raw)]}]
        )
        if reload:
            assert await hass.config_entries.async_reload(entry.entry_id)
        else:
            await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        api.devices = client.devices
        return api.devices["T6-test"]

    current = await poll()
    assert not supports_schedule(current)
    with pytest.raises(CommandError):
        api._schedule_device("T6-test", False)
    assert not current.supports_temperature_range
    assert "Auto" not in current.allowed_modes
    if mode == "Cool":
        await api.set_temperature("T6-test", cool=24)
        assert api._request.await_args.args[1].endswith("/Coolsetpoint")
    else:
        with pytest.raises(CommandError):
            await api.set_temperature("T6-test", heat=20, cool=24)
        api._request.assert_not_awaited()
    values.update(mode="Off", autoChangeoverActive=False)
    off = await poll(reload=True)
    assert not supports_schedule(off)
    assert "Cool" not in off.allowed_modes
    assert "Auto" not in off.allowed_modes
    with pytest.raises(CommandError):
        api._schedule_device("T6-test", False)
    thermostat["allowedModes"] = ["Off", "Heat"]
    assert supports_schedule(await poll())


async def test_missing_modes_keep_dual_restriction_and_current_heat(
    hass, entry, client
):
    raw = _device()
    thermostat = raw["thermostat"]
    thermostat["allowedModes"] = ["Off", "Cool"]
    thermostat["changeableValues"]["mode"] = "Cool"

    async def poll():
        client.devices = parse_locations(
            [{"locationID": 123, "devices": [deepcopy(raw)]}]
        )
        await entry.runtime_data.async_refresh()
        return client.devices["T6-test"]

    await poll()
    thermostat.pop("allowedModes")
    thermostat["changeableValues"]["mode"] = "Heat"
    current = await poll()
    assert "Heat" in current.allowed_modes
    assert not supports_schedule(current)
    thermostat["allowedModes"] = ["Off", "Heat", "Cool", "Auto"]
    await poll()
    thermostat.pop("allowedModes")
    thermostat["changeableValues"]["mode"] = "AutoCool"
    current = await poll()
    assert current.supports_temperature_range
    assert not supports_schedule(current)


def test_first_poll_without_cached_permissions_keeps_legacy_fallback():
    raw = _device()
    raw["thermostat"].pop("allowedModes")
    raw["thermostat"]["changeableValues"]["mode"] = "Auto"
    device = parse_locations([{"locationID": 123, "devices": [raw]}])["T6-test"]
    assert device.allowed_modes == ["Auto"]
    raw["thermostat"]["allowedModes"] = []
    assert device.allowed_modes == []
