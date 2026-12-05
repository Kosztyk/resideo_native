"""Schedule action schemas, entity addressing and HA response handling."""

from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError

from test_hot_water_homeassistant import custom_integrations, client, entry, water_state
from custom_components.resideo_native.protocol.errors import CommandError


@pytest.mark.parametrize("hot", [False, True])
async def test_schedule_actions_return_responses(hass, entry, client, hot):
    entity = (
        water_state(hass).entity_id
        if hot
        else hass.states.async_all("climate")[0].entity_id
    )
    kind = "hot_water" if hot else "heating"
    payload = {"revision": "test-revision", "days": {"Monday": []}}
    client.get_schedule = AsyncMock(return_value=payload)
    client.set_schedule = AsyncMock(return_value=payload)
    response = await hass.services.async_call(
        "resideo_native",
        f"get_{kind}_schedule",
        {"entity_id": entity},
        blocking=True,
        return_response=True,
    )
    assert response[entity] == payload
    assert client.get_schedule.call_args.kwargs == {"hot_water": hot}
    await hass.services.async_call(
        "resideo_native",
        f"set_{kind}_schedule",
        {
            "entity_id": entity,
            "days": {"Monday": []},
            "expected_revision": "test-revision",
        },
        blocking=True,
        return_response=True,
    )
    assert client.set_schedule.call_args.args[1:] == ({"Monday": []}, "test-revision")
    assert client.set_schedule.call_args.kwargs == {"hot_water": hot}


async def test_schedule_errors_surface_in_ha(hass, entry, client):
    client.get_schedule = AsyncMock(
        side_effect=CommandError("Unexpected schedule shape")
    )
    with pytest.raises(HomeAssistantError, match="Unexpected schedule shape"):
        await hass.services.async_call(
            "resideo_native",
            "get_hot_water_schedule",
            {"entity_id": water_state(hass).entity_id},
            blocking=True,
            return_response=True,
        )


async def test_conversion_confirmation_reaches_client(hass, entry, client):
    client.set_schedule = AsyncMock(return_value={"revision": "new", "days": {}})
    entity = hass.states.async_all("climate")[0].entity_id
    await hass.services.async_call(
        "resideo_native",
        "set_heating_schedule",
        {
            "entity_id": entity,
            "days": {},
            "expected_revision": "old",
            "confirm_conversion": True,
        },
        blocking=True,
        return_response=True,
    )
    assert client.set_schedule.call_args.kwargs["confirm_conversion"] is True


async def test_schedule_control_actions_pass_parameters_and_responses(hass, entry, client):
    entity = hass.states.async_all("climate")[0].entity_id
    result = {"revision": "new", "days": {}, "schedule_following": False}
    client.set_schedule_enabled = AsyncMock(return_value=result)
    client.set_schedule_mode = AsyncMock(return_value=result)
    response = await hass.services.async_call("resideo_native", "set_heating_schedule_enabled",
        {"entity_id": entity, "enabled": False, "expected_revision": "old"}, blocking=True, return_response=True)
    assert response[entity] == result
    assert client.set_schedule_enabled.call_args.args[1:] == (False, "old")
    await hass.services.async_call("resideo_native", "set_heating_schedule_mode",
        {"entity_id": entity, "mode": "Geofence", "expected_revision": "old", "confirm_change": True,
         "geofence": {"home_temperature": 20, "away_temperature": 16}}, blocking=True, return_response=True)
    assert client.set_schedule_mode.call_args.kwargs == {"confirm_change": True, "days": None, "geofence": {"home_temperature": 20, "away_temperature": 16}}


async def test_device_configuration_links_scope_to_the_account(hass, entry, client):
    from homeassistant.helpers import device_registry as dr
    registry = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(registry, entry.entry_id)
    assert devices
    assert all(d.configuration_url == f"homeassistant://resideo-schedules?config_entry={entry.entry_id}" for d in devices)


async def test_unconfirmed_schedule_is_response_data_instead_of_http_error(hass, entry, client):
    result = {"status": "readback_unconfirmed", "write_accepted": True, "days": {"Sunday": []}, "verification_status": "unconfirmed"}
    client.set_schedule = AsyncMock(return_value=result)
    entity = water_state(hass).entity_id
    response = await hass.services.async_call("resideo_native", "set_hot_water_schedule", {"entity_id": entity, "days": {"Sunday": []}, "expected_revision": "fresh"}, blocking=True, return_response=True)
    assert response[entity] == result


async def test_resume_without_a_routine_never_reports_following(hass, entry, client):
    for device in client.devices.values():
        device.raw["scheduleStatus"] = "Resume"
        device.values["thermostatSetpointStatus"] = "NoHold"
    result = {
        "revision": "current", "schedule_type": "None", "schedule_enabled": True,
        "schedule_controls_supported": True, "schedule_following": False,
        "verification_scope": "native_schedule_status",
    }
    client.set_schedule_enabled = AsyncMock(return_value=result)
    entity = hass.states.async_all("climate")[0].entity_id
    response = await hass.services.async_call(
        "resideo_native", "set_heating_schedule_enabled",
        {"entity_id": entity, "enabled": True, "expected_revision": "previous"},
        blocking=True, return_response=True,
    )
    assert response[entity]["schedule_enabled"] is True
    assert response[entity]["schedule_following"] is False


async def test_real_heating_service_moves_native_metadata_and_inserts_new_period(hass, entry, client):
    """Cover HA action validation, registered entity method, wire body and readback."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.resideo_native.protocol.client import NativeClient

    native = NativeClient(None, None)
    native.devices = client.devices
    client.get_schedule = native.get_schedule
    client.set_schedule = native.set_schedule
    thermostat_id = "T6R-parent"
    entity = er.async_get(hass).async_get_entity_id("climate", "resideo_native", thermostat_id)
    assert entity is not None
    wire = {"scheduleType": "Timed", "scheduleSubType": "EMEA", "timedSchedule": {"days": [
        {"day": "Monday", "periods": [
            {"startTime": "06:30:00", "heatSetPoint": 70, "fanSwitch": {"position": "On"}},
            {"startTime": "22:00:00", "heatSetPoint": 60.8, "priority": {"selectedRooms": [3]}},
        ]},
        {"day": "Saturday", "periods": [{"startTime": "08:00:00", "heatSetPoint": 68}]},
    ]}}
    puts = []

    async def transport(method, path, body=None):
        nonlocal wire
        if method == "PUT":
            puts.append(body)
            wire = body
        return wire

    native._request = AsyncMock(side_effect=transport)
    current = await hass.services.async_call(
        "resideo_native", "get_heating_schedule", {"entity_id": entity}, blocking=True, return_response=True
    )
    result = await hass.services.async_call(
        "resideo_native", "set_heating_schedule",
        {"entity_id": entity, "expected_revision": current[entity]["revision"], "days": {"Monday": [
            {"time": "06:30", "temperature": 18, "source_time": None},
            {"time": "07:45", "temperature": current[entity]["days"]["Monday"][0]["temperature"], "source_time": "06:30"},
            {"time": "22:00", "temperature": 16},
        ]}}, blocking=True, return_response=True,
    )
    assert result[entity]["verification_status"] == "verified"
    assert len(puts) == 1 and puts[0]["deviceIDs"] == [thermostat_id]
    morning, moved, evening = puts[0]["timedSchedule"]["days"][0]["periods"]
    assert "fanSwitch" not in morning
    assert moved["fanSwitch"] == {"position": "On"}
    assert moved["startTime"] == "07:45:00" and moved["heatSetPoint"] == 70
    assert evening["priority"] == {"selectedRooms": [3]}
    assert all("source_time" not in period for period in (morning, moved, evening))
    assert "source_time" not in result[entity]["days"]["Monday"][1]


@pytest.mark.usefixtures("entry", "client")
async def test_copy_temperature_hint_through_real_service(hass, request):
    """Keep the source temperature and destination fan through the HA action."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.resideo_native.protocol.client import NativeClient

    account = request.getfixturevalue("client")
    native = NativeClient(None, None)
    native.devices = account.devices
    account.get_schedule = native.get_schedule
    account.set_schedule = native.set_schedule
    entity = er.async_get(hass).async_get_entity_id("climate", "resideo_native", "T6R-parent")
    wire = {
        "scheduleType": "Timed",
        "scheduleSubType": "EMEA",
        "timedSchedule": {"days": [
            {"day": "Monday", "periods": [
                {"startTime": "07:00:00", "heatSetPoint": 69, "priority": {"selectedRooms": [7]}}
            ]},
            {"day": "Saturday", "periods": [
                {"startTime": "07:00:00", "heatSetPoint": 69.000001, "fanSwitch": "Auto"}
            ]},
        ]},
    }
    puts = []

    async def transport(method, path, body=None):
        if method == "PUT":
            puts.append(body)
        return puts[-1] if puts else wire

    native._request = AsyncMock(side_effect=transport)
    current = await hass.services.async_call(
        "resideo_native", "get_heating_schedule", {"entity_id": entity}, blocking=True, return_response=True
    )
    base = current[entity]
    assert base["days"]["Monday"] == base["days"]["Saturday"]
    assert base["precision_keys"]["Monday"] != base["precision_keys"]["Saturday"]
    result = await hass.services.async_call(
        "resideo_native", "set_heating_schedule",
        {"entity_id": entity, "expected_revision": base["revision"], "days": {"Saturday": [
            {**base["days"]["Monday"][0], "temperature_source": {"day": "Monday", "index": 0}}
        ]}}, blocking=True, return_response=True,
    )
    assert result[entity]["verification_status"] == "verified"
    assert len(puts) == 1
    target = puts[0]["timedSchedule"]["days"][1]["periods"][0]
    assert target["heatSetPoint"] == 69
    assert target["fanSwitch"] == "Auto"
    assert "priority" not in target
    assert "temperature_source" not in target
    assert "temperature_source" not in result[entity]["days"]["Saturday"][0]
