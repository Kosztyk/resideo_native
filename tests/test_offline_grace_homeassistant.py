"""Issue #19 end-to-end entity and lifecycle regressions in the pinned HA harness."""

import asyncio
import time

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.resideo_native.protocol import AuthenticationError, CannotConnect, RateLimited, Token
from test_hot_water_homeassistant import client, custom_integrations  # noqa: F401


@pytest.fixture
async def load_grace(hass, client):
    async def load(seconds):
        entry = MockConfigEntry(
            domain="resideo_native", unique_id="456", title="Resideo Native",
            data={"country": "GB", "token": Token("access", "refresh", time.time() + 3600).as_dict()},
            options={"poll_interval": 30, "offline_grace_period": seconds},
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry
    return load


def entity_id(hass, domain, uid):
    result = er.async_get(hass).async_get_entity_id(domain, "resideo_native", uid)
    assert result
    return result


def heat(hass, uid="T6-test"):
    return hass.states.get(entity_id(hass, "climate", uid))


def water(hass):
    return hass.states.get(entity_id(hass, "water_heater", "T6R-parent_dhw"))


def dhw_sensor(hass):
    return hass.states.get(entity_id(hass, "sensor", "T6R-parent_dhw_state"))


async def poll(hass, entry):
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_default_disabled_keeps_existing_unavailability(hass, client, load_grace):
    entry = await load_grace(0)
    assert "data_stale" not in heat(hass).attributes
    client.devices["T6-test"].raw["isAlive"] = False
    await poll(hass, entry)
    assert heat(hass).state == "unavailable"
    assert heat(hass, "T6R-parent").state == "heat"
    client.update.side_effect = CannotConnect("offline")
    await poll(hass, entry)
    assert water(hass).state == "unavailable"


async def test_device_offline_preserves_display_not_live_data_or_commands(hass, client, load_grace):
    entry = await load_grace(90)
    coordinator = entry.runtime_data
    parent = client.devices["T6R-parent"]
    parent.raw["isAlive"] = False
    parent.values["heatSetpoint"] = 32
    parent.hot_water.values["dhwState"] = "On"
    client.devices["T6-test"].values["heatSetpoint"] = 77
    await poll(hass, entry)
    state = heat(hass, "T6R-parent")
    assert state.state == "heat"
    assert state.attributes["temperature"] == 22
    assert state.attributes["data_stale"] is True
    assert state.attributes["cloud_connected"] is False
    assert water(hass).state == "auto"
    assert dhw_sensor(hass).state == "off"
    assert dhw_sensor(hass).attributes["data_stale"] is True
    assert heat(hass).attributes["temperature"] == 25
    assert heat(hass).attributes["data_stale"] is False
    assert coordinator.last_update_success is True
    assert not coordinator.data["T6R-parent"].online
    assert coordinator.data["T6R-parent"].hot_water.state == "On"
    for domain, action, data in [
        ("climate", "set_temperature", {"entity_id": state.entity_id, "temperature": 23}),
        ("climate", "set_hvac_mode", {"entity_id": state.entity_id, "hvac_mode": "off"}),
        ("climate", "set_preset_mode", {"entity_id": state.entity_id, "preset_mode": "permanent_hold"}),
        ("water_heater", "set_operation_mode", {"entity_id": water(hass).entity_id, "operation_mode": "on"}),
        ("resideo_native", "apply_schedule_profile", {"entity_id": state.entity_id, "profile": "Normal"}),
    ]:
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(domain, action, data, blocking=True)
    client.set_temperature.assert_not_awaited()
    client.set_mode.assert_not_awaited()
    client.set_hold.assert_not_awaited()
    client.set_hot_water_mode.assert_not_awaited()
    parent.raw["isAlive"] = True
    parent.values["heatSetpoint"] = 75.2
    await poll(hass, entry)
    assert heat(hass, "T6R-parent").attributes["temperature"] == 24
    assert heat(hass, "T6R-parent").attributes["data_stale"] is False
    assert dhw_sensor(hass).state == "on"
    assert coordinator._grace_timer is None


async def test_account_failures_expire_without_extra_poll_or_false_confirmation(hass, client, load_grace):
    entry = await load_grace(1)
    c = entry.runtime_data
    client.update.side_effect = CannotConnect("timeout")
    await poll(hass, entry)
    assert heat(hass).state == "heat" and heat(hass).attributes["data_stale"]
    assert water(hass).state == "auto"
    assert not c.last_update_success
    assert not c._read_back_confirmed(lambda _: True, 0)
    deadline = c.offline_grace.next_deadline()
    client.update.side_effect = RateLimited(120)
    await poll(hass, entry)
    assert c.offline_grace.next_deadline() == deadline
    calls = client.update.await_count
    await asyncio.sleep(1.15)
    await hass.async_block_till_done()
    assert heat(hass).state == "unavailable"
    assert water(hass).state == "unavailable"
    assert client.update.await_count == calls
    assert c._grace_timer is None
    client.update.side_effect = lambda: client.devices
    await poll(hass, entry)
    assert heat(hass).state == "heat"
    assert heat(hass).attributes["cloud_connected"] is True


async def test_terminal_authentication_error_invalidates_existing_grace(hass, client, load_grace):
    entry = await load_grace(90)
    c = entry.runtime_data
    client.update.side_effect = CannotConnect("timeout")
    await poll(hass, entry)
    assert heat(hass).attributes["data_stale"]
    client.update.side_effect = AuthenticationError("auth expired")
    await poll(hass, entry)
    assert heat(hass).state == "unavailable"
    assert water(hass).state == "unavailable"
    assert c._grace_timer is None
    assert not c.grace_active("T6-test")
    assert hass.config_entries.flow.async_progress_by_handler("resideo_native")


async def test_reload_drops_cached_states_and_cancelled_timer(hass, client, load_grace):
    entry = await load_grace(90)
    c = entry.runtime_data
    client.devices["T6-test"].raw["isAlive"] = False
    await poll(hass, entry)
    assert heat(hass).attributes["data_stale"]
    timer = c._grace_timer
    assert timer is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert timer.cancelled()
    assert not c.offline_grace.cached("T6-test")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert heat(hass).state == "unavailable"
    assert entry.runtime_data is not c


async def test_complete_poll_removal_and_new_zone_are_not_masked(hass, client, load_grace):
    entry = await load_grace(90)
    client.devices.pop("T6-test")
    client.devices["T6R-parent"].raw.pop("dhwZone")
    await poll(hass, entry)
    assert heat(hass).state == "unavailable"
    assert heat(hass, "T6R-parent").state == "heat"
    assert water(hass).state == "unavailable"
    assert dhw_sensor(hass).state == "unavailable"
