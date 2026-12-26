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
from custom_components.resideo_native.protocol.capabilities import DeviceCapabilities
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.protocol.schedules import revision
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

    async def respond(method, path, *, poll=None):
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

    async def respond(method, path, *, poll=None):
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


async def test_missing_family_preserves_wire_units_and_write_after_reload():
    api = NativeClient(None, None)
    api._initialized = True
    payload = locations()
    raw = payload[0]["devices"][1]
    raw.update(deviceInternalID=777)
    api._request = AsyncMock(return_value=deepcopy(payload))
    await api.update()

    # A beta 1 snapshot has hashed family fields, but no explicit wire flag.
    old_snapshot = api.capabilities.snapshot()
    next(iter(old_snapshot.values())).pop("fahrenheit_wire")
    api.capabilities = DeviceCapabilities(old_snapshot)
    del raw["deviceType"], raw["deviceModel"]
    api._request.return_value = deepcopy(payload)
    current = (await api.update())["T6-test"]
    assert current.current_temperature == 21
    assert current.setpoint("heat") == 22
    assert current.temperature_limits("heat") == (5, 35)
    await api.set_temperature("T6-test", heat=23)
    assert api._request.await_args.args[2]["thermostatSetpoint"] == 73.4
    assert "deviceType" not in current.raw
    assert not current.can_control_fan

    # A replacement may use another scale. Neither a missing family nor
    # generic placeholder labels justify publishing these Celsius values.
    raw.update(deviceInternalID=888, deviceType="Thermostat", deviceModel="Unknown")
    api._request.return_value = deepcopy(payload)
    replacement = (await api.update())["T6-test"]
    assert replacement.wire_unit is None
    assert replacement.current_temperature is None
    assert replacement.setpoint("heat") is None
    assert replacement.temperature_limits("heat") == (None, None)
    api._request.reset_mock()
    with pytest.raises(CommandError):
        await api.set_temperature("T6-test", heat=70)
    api._request.assert_not_awaited()

    raw.update(deviceType="HoneyBadger")
    raw["thermostat"]["indoorTemperature"] = 20
    api._request.return_value = deepcopy(payload)
    assert (await api.update())["T6-test"].current_temperature == 20


@pytest.mark.parametrize("placeholder", ["Thermostat", " UNKNOWN ", "LCC", None])
async def test_partial_family_never_assigns_unscoped_priority_to_another_group(
    placeholder,
):
    api = NativeClient(None, None)
    rooms = _rooms()
    known = _fly([0, 1])
    api._request = AsyncMock(side_effect=[[rooms[0]], [rooms[1]], _priority(rooms)])
    await api._update_flycatcher_rooms(known)
    assert known.room_accessories["0:12"].temperature == 20

    api.capabilities = DeviceCapabilities(api.capabilities.snapshot())
    partial = _fly()
    partial.raw["deviceType"] = placeholder

    async def respond(method, path):
        if path.endswith("group/1/rooms"):
            return [rooms[1]]
        if path.endswith("/priority"):
            return _priority([rooms[1]])
        raise CannotConnect("room group unavailable")

    api._request.side_effect = respond
    await api._update_flycatcher_rooms(partial)
    assert "0:12" not in partial.room_accessories
    assert partial.room_accessories["1:12"].room_id == "1"

    # Even a specific new display label cannot prove group identity.
    partial = _fly()
    partial.raw["deviceModel"] = "T10"
    await api._update_flycatcher_rooms(partial)
    assert "0:12" not in partial.room_accessories


@pytest.mark.parametrize("observed", ["Cool", "Auto", "AutoHeat", "AutoCool"])
async def test_cooling_without_initial_declaration_blocks_schedule_after_reload(
    observed,
):
    api = NativeClient(None, None)
    api._initialized = True
    payload = locations()
    raw = payload[0]["devices"][1]
    raw["thermostat"].pop("allowedModes")
    values = raw["thermostat"]["changeableValues"]
    values["mode"] = observed
    api._request = AsyncMock(return_value=deepcopy(payload))
    await api.update()
    api.capabilities = DeviceCapabilities(api.capabilities.snapshot())
    values["mode"] = "Heat"
    api._request.return_value = deepcopy(payload)
    device = (await api.update())["T6-test"]
    assert device.allowed_modes == ["Heat"]
    assert not supports_schedule(device)
    api._request.reset_mock()
    with pytest.raises(CommandError, match="heating-only"):
        await api.set_schedule("T6-test", {}, "irrelevant")
    api._request.assert_not_awaited()

    raw["thermostat"]["allowedModes"] = ["Heat", "Off"]
    api._request.return_value = deepcopy(payload)
    assert supports_schedule((await api.update())["T6-test"])


async def test_schedule_status_readback_uses_known_wire_units_on_partial_response():
    api = NativeClient(None, None)
    api._initialized = True
    payload = locations()
    api._request = AsyncMock(return_value=payload)
    await api.update()
    partial = deepcopy(payload)
    raw = partial[0]["devices"][1]
    del raw["deviceType"], raw["deviceModel"]
    raw["scheduleStatus"] = "Resume"
    schedule = {
        "scheduleType": "Timed",
        "scheduleSubType": "EMEA",
        "timedSchedule": {
            "days": [
                {
                    "day": "Monday",
                    "periods": [{"startTime": "07:00:00", "heatSetPoint": 68}],
                }
            ]
        },
    }
    api._request.side_effect = [schedule, None, partial, schedule]
    result = await api.set_schedule_enabled("T6-test", True, revision(schedule, api.devices["T6-test"]))
    assert result["verification_status"] == "verified"
    assert result["schedule_content_refreshed"]
    assert result["days"]["Monday"][0]["temperature"] == 20
    assert result["temperature_limits"] == [5, 35]


def test_upgrade_restores_registry_veto_after_generic_family_erased_groups():
    partial = _fly()
    partial.raw["deviceType"] = "Thermostat"
    old = DeviceCapabilities()
    old.apply_modes(partial)
    restored = DeviceCapabilities(old.snapshot())
    restored.note_registered_groups(partial.device_id, {0, 1})
    assert restored.room_groups(partial) == ((0,), False)


def test_marketing_name_without_family_does_not_prove_native_celsius():
    cache = DeviceCapabilities()
    device = parse_locations(locations())["T6-test"]
    cache.apply_modes(device)
    device.raw.update(deviceType="Thermostat", deviceModel="T6 Pro")
    cache.apply_modes(device)
    assert device.current_temperature is None
    with pytest.raises(CommandError):
        device.temperature_to_wire(70)
    device.raw["deviceType"] = "Jasper"
    cache.apply_modes(device)
    assert device.current_temperature == 21
    assert device.temperature_to_wire(20) == 68


@pytest.mark.parametrize("internal", [777, None])
def test_legacy_snapshot_model_change_needs_matching_physical_id(internal):
    cache = DeviceCapabilities()
    device = parse_locations(locations())["T6-test"]
    device.raw["deviceInternalID"] = 777
    cache.apply_modes(device)
    legacy = cache.snapshot()
    next(iter(legacy.values())).pop("fahrenheit_wire")
    cache = DeviceCapabilities(legacy)
    device.raw.update(
        deviceType="Thermostat", deviceModel="T6H700RW4011", deviceInternalID=internal
    )
    for _ in range(2):
        cache.apply_modes(device)
        if internal is None:
            assert device.current_temperature is None
            with pytest.raises(CommandError):
                device.temperature_to_wire(70)
        else:
            assert device.current_temperature == 21
            assert device.temperature_to_wire(20) == 68
        cache = DeviceCapabilities(cache.snapshot())

    # The original ID returning after an omission resolves the ambiguity.
    device.raw["deviceInternalID"] = 777
    cache.apply_modes(device)
    assert device.current_temperature == 21
    assert device.temperature_to_wire(20) == 68

    # A replacement with the same labels must not inherit the prior scale.
    device.raw["deviceInternalID"] = 888
    cache.apply_modes(device)
    assert device.current_temperature is None
    device.raw.update(deviceType="HoneyBadger", deviceModel="HoneyBadger")
    device.thermostat["indoorTemperature"] = 19
    cache.apply_modes(device)
    assert device.current_temperature == 19


def test_new_internal_id_cannot_prove_old_encoding_after_label_change():
    cache = DeviceCapabilities()
    device = parse_locations(locations())["T6-test"]
    cache.apply_modes(device)
    device.raw.update(
        deviceType="Thermostat",
        deviceModel="Unrecognized product code",
        deviceInternalID=777,
    )
    for _ in range(2):
        cache.apply_modes(device)
        assert device.wire_unit is None
        with pytest.raises(CommandError):
            device.temperature_to_wire(70)
        cache = DeviceCapabilities(cache.snapshot())
    device.raw["deviceType"] = "Jasper"
    cache.apply_modes(device)
    assert device.current_temperature == 21


def test_registered_multiple_groups_veto_even_when_snapshot_kept_one_group():
    partial = _fly([1])
    old = DeviceCapabilities()
    old.apply_modes(partial)
    restored = DeviceCapabilities(old.snapshot())
    restored.note_registered_groups(partial.device_id, {0, 1})
    assert restored.room_groups(partial) == ((1,), False)
