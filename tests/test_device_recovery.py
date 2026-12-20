"""Regressions for temporary schedule and wireless group outages."""

import asyncio
from copy import deepcopy
from datetime import timedelta
from unittest.mock import AsyncMock

import test_homeassistant as fixtures
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.resideo_native.protocol import CannotConnect, NativeClient
from custom_components.resideo_native.protocol.device import Thermostat

client = fixtures.client
entry = fixtures.entry
custom_integrations = fixtures.custom_integrations


async def test_geofencing_recovers_after_first_schedule_read_fails(hass, entry, client):
    """An initial outage must leave a polling switch, even for a new device."""
    device = deepcopy(client.devices["T6-test"])
    device.device_id = device.raw["deviceID"] = "second"
    client.devices[device.device_id] = device
    client.get_schedule.side_effect = CannotConnect("Temporary outage")
    entry.runtime_data.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    if entry.runtime_data.initial_mode_reads:
        await asyncio.gather(*tuple(entry.runtime_data.initial_mode_reads.values()))
    await hass.async_block_till_done()

    entity = er.async_get(hass).async_get_entity_id(
        "switch", "resideo_native", "second_geofencing"
    )
    assert entity
    assert hass.states.get(entity).state == "unavailable"

    client.get_schedule.side_effect = None
    client.get_schedule.return_value = {"schedule_type": "Geofence"}
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=75))
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == "on"


async def test_editor_tracks_parent_availability_and_capability(hass, entry, client):
    entity = er.async_get(hass).async_get_entity_id(
        "sensor", "resideo_native", "T6-test_schedule_editor"
    )
    assert hass.states.get(entity).state == "Open"
    device = client.devices["T6-test"]
    update = entry.runtime_data.async_set_updated_data
    device.raw["isAlive"] = False
    update(client.devices)
    assert hass.states.get(entity).state == "unavailable"
    device.raw["isAlive"] = True
    device.thermostat["allowedModes"].append("Cool")
    update(client.devices)
    assert hass.states.get(entity).state == "Open"
    device.thermostat["allowedModes"].remove("Heat")
    update(client.devices)
    assert hass.states.get(entity).state == "unavailable"
    device.thermostat["allowedModes"].remove("Cool")
    device.thermostat["allowedModes"].append("Heat")
    update({})
    assert hass.states.get(entity).state == "unavailable"
    update(client.devices)
    assert hass.states.get(entity).state == "Open"


def _room(room_id, temperature):
    return {
        "id": room_id,
        "accessories": [
            {
                "accessoryId": 12,
                "type": "IndoorAirSensor",
                "accessoryValue": {"indoorTemperature": temperature},
            }
        ],
    }


def _thermostat(*groups):
    raw = {
        "deviceType": "FlyCatcher",
        "groups": [{"id": group} for group in groups],
        "thermostat": {"units": "Fahrenheit"},
    }
    return Thermostat("loc", "Home", "thermostat", raw)


async def test_unscoped_priority_never_moves_readings_between_groups():
    api = NativeClient(None, None)
    rooms = [_room(1, 68), _room(2, 78)]
    priority = {"currentPriority": {"priorityType": "FollowMe", "rooms": rooms}}
    reads = [[rooms[0]], [rooms[1]], priority]
    api._request = AsyncMock(
        side_effect=[*reads, CannotConnect(), CannotConnect(), priority]
    )
    healthy = _thermostat(0, 1)
    await api._update_flycatcher_rooms(healthy)
    assert healthy.room_accessories["0:12"].temperature == 68
    assert healthy.room_accessories["1:12"].temperature == 78

    outage = _thermostat(0, 1)
    await api._update_flycatcher_rooms(outage)
    assert outage.room_priority.priority_type == "FollowMe"
    assert not outage.room_accessories


async def test_single_group_still_uses_priority_fallback():
    api = NativeClient(None, None)
    priority = {"currentPriority": {"priorityType": "FollowMe", "rooms": [_room(1, 68)]}}
    api._request = AsyncMock(side_effect=[CannotConnect(), priority])
    device = _thermostat(7)
    await api._update_flycatcher_rooms(device)
    assert device.room_accessories["7:12"].temperature == 68
