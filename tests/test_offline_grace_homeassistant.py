"""Issue #19 end-to-end entity and lifecycle regressions in the pinned HA harness."""

import asyncio
import time
from contextlib import nullcontext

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


async def test_missing_parent_enters_grace_but_missing_zone_is_not_masked(hass, client, load_grace):
    entry = await load_grace(90)
    client.devices.pop("T6-test")
    client.devices["T6R-parent"].raw.pop("dhwZone")
    await poll(hass, entry)
    assert heat(hass).state == "heat"
    assert heat(hass).attributes["offline_reason"] == "device_missing_from_poll"
    assert not entry.runtime_data.target_connected("T6-test")
    assert heat(hass, "T6R-parent").state == "heat"
    assert water(hass).state == "unavailable"
    assert dhw_sensor(hass).state == "unavailable"


async def test_omitted_thermostat_expiry_recovery_and_diagnostic_slot(hass, client, load_grace):
    """Use the HA entity lifecycle, not only the pure snapshot implementation."""
    from custom_components.resideo_native.diagnostics import async_get_config_entry_diagnostics

    entry = await load_grace(1)
    coordinator = entry.runtime_data
    old = client.devices.pop("T6-test")
    slot = heat(hass).attributes["availability_target_slot"]
    await poll(hass, entry)
    state = heat(hass)
    assert state.state == "heat"
    assert state.attributes["data_stale"] is True
    assert state.attributes["offline_reason"] == "device_missing_from_poll"
    assert state.attributes["availability_target_slot"] == slot
    assert "T6-test" not in coordinator.data
    assert not coordinator.target_connected("T6-test")
    assert heat(hass, "T6R-parent").attributes["cloud_connected"] is True
    assert water(hass).attributes["cloud_connected"] is True
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert any(row["availability_target_slot"] == slot and row["data_stale"]
               for row in diag["availability_observations"]["targets"])
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("climate", "set_temperature", {
            "entity_id": state.entity_id, "temperature": 23,
        }, blocking=True)
    client.set_temperature.assert_not_awaited()
    deadline = coordinator.offline_grace.next_deadline()
    await poll(hass, entry)
    assert coordinator.offline_grace.next_deadline() == deadline
    calls = client.update.await_count
    await asyncio.sleep(1.15)
    await hass.async_block_till_done()
    assert heat(hass).state == "unavailable"
    assert client.update.await_count == calls
    client.devices["T6-test"] = old
    await poll(hass, entry)
    assert heat(hass).state == "heat"
    assert heat(hass).attributes["cloud_connected"] is True


async def test_missing_temperature_units_use_previous_display_only(hass, client, load_grace):
    entry = await load_grace(90)
    c = entry.runtime_data
    original = heat(hass).attributes["temperature"]
    device = client.devices["T6-test"]
    units = device.thermostat.pop("units")
    await poll(hass, entry)
    assert heat(hass).attributes["temperature"] == original
    assert heat(hass).attributes["offline_reason"] == "temperature_units_missing"
    assert not c.target_connected("T6-test")
    assert c.data["T6-test"].unit is None
    device.thermostat["units"] = units
    await poll(hass, entry)
    assert heat(hass).attributes["data_stale"] is False


@pytest.mark.parametrize("seconds", [0, 90])
async def test_incomplete_heating_observation_does_not_invalidate_dhw(hass, client, load_grace, seconds):
    entry = await load_grace(seconds)
    parent = client.devices["T6R-parent"]
    original = parent.thermostat.pop("changeableValues")
    await poll(hass, entry)
    state = heat(hass, "T6R-parent")
    assert state.state == ("heat" if seconds else "unavailable")
    if seconds:
        assert state.attributes["data_stale"] is True
        assert state.attributes["offline_reason"] == "incomplete_device_data"
        assert state.attributes["temperature"] == 22
        assert water(hass).attributes["data_stale"] is False
    assert water(hass).state == "auto"
    with pytest.raises(HomeAssistantError, match="connectivity is not confirmed"):
        entry.runtime_data.ensure_command_ready("T6R-parent")
    # HA skips unavailable entities. With a retained display the action
    # reaches the integration, which must explicitly reject the stale target.
    with pytest.raises(HomeAssistantError) if seconds else nullcontext():
        await hass.services.async_call("climate", "set_hvac_mode", {
            "entity_id": state.entity_id, "hvac_mode": "off",
        }, blocking=True)
    client.set_mode.assert_not_awaited()
    parent.thermostat["changeableValues"] = original
    await poll(hass, entry)
    assert heat(hass, "T6R-parent").state == "heat"
