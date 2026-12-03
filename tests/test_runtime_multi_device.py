"""Exercise multi-location, room, mode and shared-account isolation in real HA."""

import asyncio
from unittest.mock import AsyncMock, Mock, patch

import test_runtime_homeassistant as runtime_fixtures
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_protocol import locations
from test_runtime_homeassistant import (
    advance,
    entity_id,
    page,
    reading,
    settle,
)

from custom_components.resideo_native.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.protocol.rooms import parse_room_response
from custom_components.resideo_native.protocol.runtime_api import RuntimeHTTPError

# Register the same HA and simulated report fixtures in this module.
client = runtime_fixtures.client
custom_integrations = runtime_fixtures.custom_integrations
entry = runtime_fixtures.entry
clock = runtime_fixtures.clock
fetch = runtime_fixtures.fetch


def location(
    device_id="T6-test", report_id=111, location_id=123, zone="Europe/Bucharest"
):
    data = locations()[0]
    data.update(locationID=location_id, ianaTimeZone=zone)
    data["devices"][1].update(
        deviceID=device_id,
        deviceInternalID=report_id,
        deviceType="FlyCatcher",
        deviceModel="FlyCatcher",
    )
    return data


def rooms(temperature):
    accessory = {
        "accessoryId": "wireless-a",
        "accessoryAttribute": {"type": "IndoorAirSensor"},
        "accessoryValue": {"indoorTemperature": temperature, "indoorHumidity": 45},
    }
    return parse_room_response(
        {"rooms": [{"id": 1, "accessories": [accessory]}]},
        group_id=0,
        convert_temperature=float,
    )


async def refresh(hass, entry):
    await entry.runtime_data.async_refresh()
    await settle(hass, entry)


async def test_same_names_and_room_ids_in_two_time_zones(
    hass, entry, client, fetch, clock
):
    a, b = "T6-test", "T6-other"
    client.devices = parse_locations(
        [location(), location(b, 222, 567, "Pacific/Kiritimati")]
    )
    for device, temp in zip(client.devices.values(), [18, 24], strict=True):
        device.room_accessories = rooms(temp)

    def response(account, report_id, interval):
        assert account is client
        if report_id == "111":
            return (
                page(reading("2026-03-29", 1.25))
                if interval == "month"
                else page(reading("2026-03-01", 23))
            )
        return page(reading("2026-03-29", 2.25), reading("2026-03-30", 3.75))

    fetch.side_effect = response
    await refresh(hass, entry)
    assert {call.args[1] for call in fetch.await_args_list} == {"111", "222"}
    assert len(fetch.await_args_list) == len(
        {call.args[1:] for call in fetch.await_args_list}
    )

    def state(device_id, key="heating_today"):
        return hass.states.get(entity_id(hass, key, device_id)).state

    assert float(state(a)) == 1.25 and float(state(b)) == 3.75
    assert state(a, "latest_report") == "2026-03-29"
    assert state(b, "latest_report") == "2026-03-30"
    assert float(state(b, "heating_yesterday")) == 2.25
    assert len(entry.runtime_data.runtime_reports) == 2
    registry = er.async_get(hass)
    for device_id, temp in zip((a, b), (18, 24), strict=True):
        room = registry.async_get_entity_id(
            "sensor",
            "resideo_native",
            f"{device_id}_room_sensor_0:wireless-a_temperature",
        )
        assert float(hass.states.get(room).state) == temp
        parent = registry.async_get(
            entity_id(hass, "heating_today", device_id)
        ).device_id
        assert (
            dr.async_get(hass)
            .async_get(registry.async_get(room).device_id)
            .via_device_id
            == parent
        )

    def fail_a(account, report_id, interval):
        if report_id == "111":
            raise RuntimeHTTPError(403)
        return page(reading("2026-03-30", 4.25))

    fetch.side_effect = fail_a
    await advance(hass, entry, clock, 60)
    assert state(a) == "unavailable" and float(state(b)) == 4.25
    assert len(clock.timers) == 2


async def test_partial_modes_keep_history_until_explicit_change(
    hass, entry, client, fetch, clock
):
    client.devices = parse_locations([location()])
    device = client.devices["T6-test"]
    thermostat = device.thermostat
    thermostat["allowedModes"] = ["Heat", "Cool", "Off"]
    fetch.return_value = page(reading("2026-03-29", 1, 2))
    await refresh(hass, entry)

    def state(mode):
        return hass.states.get(entity_id(hass, mode + "_today")).state

    for current in ("Cool", "Off", "Heat"):
        thermostat.pop("allowedModes", None)
        thermostat["changeableValues"]["mode"] = current
        await refresh(hass, entry)
        assert float(state("heating")) == 1 and float(state("cooling")) == 2

    thermostat["allowedModes"] = ["Cool", "Off"]
    await refresh(hass, entry)
    thermostat["allowedModes"] = []
    thermostat["changeableValues"]["mode"] = "Off"
    await refresh(hass, entry)
    assert state("heating") == "unavailable" and float(state("cooling")) == 2
    device.raw["deviceInternalID"] = 333
    await refresh(hass, entry)
    assert state("cooling") == "unavailable"


async def test_shared_account_preserves_owner_and_discovers_other_thermostats(
    hass, entry, client, fetch, clock, caplog
):
    client.devices = parse_locations([location()])
    await refresh(hass, entry)
    registry = er.async_get(hass)
    first = entity_id(hass, "heating_today")
    assert float(hass.states.get(first).state) == 2.5
    second = MockConfigEntry(
        domain="resideo_native", unique_id="789", title="Second", data=entry.data
    )
    other = Mock(account_id="789")
    other.devices = parse_locations([location()])
    other.update = AsyncMock(side_effect=lambda: other.devices)
    other.get_schedule = AsyncMock(return_value={"schedule_type": "Timed"})
    second.add_to_hass(hass)
    with patch("custom_components.resideo_native.NativeClient", return_value=other):
        assert await hass.config_entries.async_setup(second.entry_id)
        await settle(hass, second)
        assert second.runtime_data.data == {}
        assert second.runtime_data.runtime_reports == {}
        assert registry.async_get(first).config_entry_id == entry.entry_id
        diagnostics = await async_get_config_entry_diagnostics(hass, second)
        assert diagnostics["shared_thermostats_skipped"] == 1
        assert diagnostics["thermostats"] == []
        other.devices.update(parse_locations([location("T6-other", 222)]))
        fetch.return_value = page(reading("2026-03-29", 3.25))
        await refresh(hass, second)
        second_sensor = entity_id(hass, "heating_today", "T6-other")
        assert float(hass.states.get(first).state) == 2.5
        assert float(hass.states.get(second_sensor).state) == 3.25
        assert registry.async_get(second_sensor).config_entry_id == second.entry_id
        assert caplog.text.count("shared thermostat(s)") == 1
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.config_entries.async_reload(second.entry_id)
        await settle(hass, second)
        assert set(second.runtime_data.data) == {"T6-other"}
        assert registry.async_get(first).config_entry_id == entry.entry_id
        assert hass.states.get(first).state == "unavailable"
    fetch.return_value = page(reading("2026-03-29", 4.25))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass, entry)
    assert entity_id(hass, "heating_today") == first
    assert float(hass.states.get(first).state) == 4.25
    assert float(hass.states.get(second_sensor).state) == 3.25
    assert not any(
        call.args[0] is other and call.args[1] == "111"
        for call in fetch.await_args_list
    )

    # Explicit removal releases registry ownership. A later poll can discover
    # this thermostat for the remaining account and reports the change.
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    await refresh(hass, second)
    reassigned = entity_id(hass, "heating_today")
    assert registry.async_get(reassigned).config_entry_id == second.entry_id
    assert float(hass.states.get(reassigned).state) == 4.25
    assert "previously shared thermostat(s)" in caplog.text


async def test_concurrent_first_discovery_claims_once(
    hass, entry, client, fetch, clock
):
    """Race both polls before HA can register either new climate entity."""
    second = MockConfigEntry(
        domain="resideo_native", unique_id="789", title="Second", data=entry.data
    )
    other = Mock(account_id="789")
    other.devices = parse_locations([location("initial-other", 222)])
    other.update = AsyncMock(side_effect=lambda: other.devices)
    other.get_schedule = AsyncMock(return_value={"schedule_type": "Timed"})
    second.add_to_hass(hass)
    with patch("custom_components.resideo_native.NativeClient", return_value=other):
        assert await hass.config_entries.async_setup(second.entry_id)
        await settle(hass, second)
    for account in (client, other):
        account.devices.update(parse_locations([location("new-shared", 444)]))
    await asyncio.gather(refresh(hass, entry), refresh(hass, second))
    owners = [e for e in (entry, second) if "new-shared" in e.runtime_data.data]
    assert len(owners) == 1
    registry = er.async_get(hass)
    climate = registry.async_get_entity_id("climate", "resideo_native", "new-shared")
    runtime = entity_id(hass, "heating_today", "new-shared")
    assert registry.async_get(climate).config_entry_id == owners[0].entry_id
    assert registry.async_get(runtime).config_entry_id == owners[0].entry_id
    report_clients = {
        call.args[0] for call in fetch.await_args_list if call.args[1] == "444"
    }
    assert report_clients == {owners[0].runtime_data.client}
