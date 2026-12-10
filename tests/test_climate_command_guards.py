"""Climate writes must use confirmed family evidence and current Auto limits."""

import pytest
from homeassistant.exceptions import HomeAssistantError
from test_flycatcher_hold import DEVICE, DelayedCloud
from test_flycatcher_homeassistant import call
from test_flycatcher_homeassistant import flycatcher as flycatcher_fixture

from custom_components.resideo_native.climate import ResideoThermostat
from custom_components.resideo_native.protocol import CommandError
from custom_components.resideo_native.protocol.capabilities import DeviceCapabilities

flycatcher = flycatcher_fixture


@pytest.mark.parametrize(
    "labels",
    [
        {},
        {"deviceType": "Jasper", "deviceModel": "T10"},
        {"deviceType": "Jasper", "deviceModel": "Jasper"},
    ],
)
async def test_partial_family_cannot_bypass_hold_or_vacation_checks(
    hass, flycatcher, labels
):
    cloud, entry, entity_id = flycatcher
    cloud.raw.pop("deviceType")
    cloud.raw.pop("deviceModel")
    cloud.raw.update(labels, vacationHold={"enabled": True})
    cloud.values["thermostatSetpointStatus"] = "VacationHold"
    await entry.runtime_data.async_refresh()
    assert hass.states.get(entity_id).state == "cool"
    with pytest.raises(HomeAssistantError, match="family"):
        await call(hass, entity_id, "set_preset_mode", preset_mode="permanent_hold")

    cloud.raw["vacationHold"]["enabled"] = False
    cloud.values["thermostatSetpointStatus"] = "TemporaryHold"
    await entry.runtime_data.async_refresh()
    with pytest.raises(HomeAssistantError, match="family"):
        await call(hass, entity_id, "set_temperature", temperature=82)
    with pytest.raises(HomeAssistantError, match="family"):
        await call(hass, entity_id, "set_hvac_mode", hvac_mode="heat_cool")
    assert not cloud.writes

    cloud.raw.update(deviceType="FlyCatcher", deviceModel="FlyCatcher")
    await entry.runtime_data.async_refresh()
    await call(hass, entity_id, "set_preset_mode", preset_mode="permanent_hold")
    assert hass.states.get(entity_id).attributes["preset_mode"] == "permanent_hold"
    assert len(cloud.writes) == 1


async def test_upgrade_veto_follows_hardware_and_survives_reload():
    cloud = DelayedCloud()
    client = cloud.client
    await client.update()
    saved = client.capabilities.snapshot()
    for record in saved.values():
        record.pop("requires_flycatcher_controls", None)
    client.capabilities = DeviceCapabilities(saved)
    cloud.raw.pop("deviceType")
    cloud.raw.pop("deviceModel")
    await client.update()
    with pytest.raises(CommandError):
        await client.set_hold(DEVICE, "PermanentHold")
    client.capabilities = DeviceCapabilities(client.capabilities.snapshot())
    cloud.raw.update(deviceType="Jasper", deviceModel="Jasper")
    await client.update()
    with pytest.raises(CommandError):
        await client.set_mode(DEVICE, "Heat")
    assert not cloud.writes

    cloud.raw["deviceInternalID"] = 2002
    await client.update()
    await client.set_hold(DEVICE, "PermanentHold")
    assert len(cloud.writes) == 1
    assert cloud.writes[0][2] == {"Status": "PermanentHold"}


@pytest.mark.parametrize(
    "field,new_limit,request_data",
    [
        ("coolSetpoint", 89, {"target_temp_low": 64}),
        ("heatSetpoint", 65, {"target_temp_high": 85}),
    ],
)
async def test_direct_auto_call_rechecks_other_limit_at_dispatch(
    hass, flycatcher, monkeypatch, field, new_limit, request_data
):
    cloud, entry, entity_id = flycatcher
    await call(hass, entity_id, "set_hvac_mode", hvac_mode="heat_cool")
    coordinator = entry.runtime_data
    entity = ResideoThermostat(coordinator, DEVICE)
    auth = coordinator.client.auth
    original = auth.access_token

    async def concurrent_update(*args, **kwargs):
        monkeypatch.setattr(auth, "access_token", original)
        cloud.values[field] = new_limit
        await coordinator.async_refresh()
        return await original(*args, **kwargs)

    monkeypatch.setattr(auth, "access_token", concurrent_update)
    # HA's service schema requires both limits. Direct callers may supply one.
    with pytest.raises(HomeAssistantError, match="changed"):
        await entity.async_set_temperature(**request_data)
    assert len(cloud.writes) == 1
    await entity.async_set_temperature(**request_data)
    assert len(cloud.writes) == 2
    assert cloud.writes[-1][2][field.replace("point", "Point")] == new_limit


@pytest.mark.parametrize("model", [None, "T10 Pro", 123])
async def test_unidentified_first_poll_does_not_authorize_legacy_hold(model):
    cloud = DelayedCloud()
    cloud.raw.update(deviceType="Thermostat", deviceModel=model)
    await cloud.client.update()
    with pytest.raises(CommandError):
        await cloud.client.set_hold(DEVICE, "PermanentHold")
    cloud.raw.pop("deviceModel")
    await cloud.client.update()
    with pytest.raises(CommandError):
        await cloud.client.set_hold(DEVICE, "PermanentHold")
    assert not cloud.writes


async def test_family_rechecked_after_authorization():
    cloud = DelayedCloud()
    cloud.raw.update(deviceType="Jasper", deviceModel="Jasper")
    client = cloud.client
    client.capabilities = DeviceCapabilities()
    await client.update()

    async def concurrent_update(**kwargs):
        cloud.auth.access_token.side_effect = None
        cloud.raw.update(deviceType="FlyCatcher", deviceModel="FlyCatcher")
        await client.update()
        return "token"

    cloud.auth.access_token.side_effect = concurrent_update
    with pytest.raises(CommandError):
        await client.set_hold(DEVICE, "PermanentHold")
    assert not cloud.writes
