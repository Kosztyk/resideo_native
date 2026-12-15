"""HA discovery of dual Jasper thermostats and per-property schedule routing."""

from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest
import test_homeassistant as fixtures
from homeassistant.helpers import entity_registry as er
from t6_fixtures import _property

from custom_components.resideo_native.const import DOMAIN
from custom_components.resideo_native.protocol.capabilities import DeviceCapabilities
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.switch import supports_schedule

client = fixtures.client
entry = fixtures.entry
custom_integrations = fixtures.custom_integrations


def _dual():
    return parse_locations([_property()])["thermostat-1"]


@pytest.mark.parametrize(
    ("family", "model", "supported"),
    [
        ("Jasper", "T6 Pro", True),
        ("Jasper", "Jasper", True),
        ("Thermostat", "Jasper", True),
        ("Thermostat", "T6 Pro", False),
        ("FlyCatcher", "Jasper", False),
        ("Jasper", "FlyCatcher", False),
        ("Jasper", "T10 Pro", False),
        ("Jasper", "T10+ Pro", False),
        ("Jasper", "D6 Pro", False),
        ("Jasper", "M5", False),
        ("Storm", "Jasper", False),
        ("Jasper", "Houdini", False),
        ("Jasper", {}, False),
    ],
)
def test_jasper_family_and_verified_permissions_required(family, model, supported):
    cache = DeviceCapabilities()
    device = _dual()
    device.raw.update(deviceType=family, deviceModel=model)
    cache.apply_modes(device)
    assert device.dual_schedule is supported
    assert device.schedule_supported is supported
    assert cache.permits_dual_schedule(device) is supported
    assert not supports_schedule(device)
    assert not cache.permits_heating_schedule(device)


@pytest.mark.parametrize(
    ("modes", "supported"),
    [
        (["Heat", "Cool"], True),
        (["Heat", "Cool", "EmergencyHeat", "Auto", "SouthernAway"], True),
        (["Heat", "Cool", "other"], False),
        (["Heat", "Auto"], False),
        (["Off", "Cool"], False),
    ],
)
def test_dual_mode_declarations(modes, supported):
    device = _dual()
    device.thermostat["allowedModes"] = modes
    assert device.dual_schedule is supported


def test_dual_schedule_evidence_across_polls_and_reload():
    cache = DeviceCapabilities()
    first = _dual()
    cache.apply_modes(first)
    partial = _dual()
    partial.thermostat.pop("allowedModes")
    assert not partial.dual_schedule
    cache = DeviceCapabilities(cache.snapshot())
    cache.apply_modes(partial)
    assert cache.permits_dual_schedule(partial)

    malformed = _dual()
    malformed.thermostat["allowedModes"].append(None)
    cache.apply_modes(malformed)
    assert not cache.permits_dual_schedule(first)
    assert not cache.permits_dual_schedule(malformed)
    cache = DeviceCapabilities(cache.snapshot())
    cache.apply_modes(partial)
    assert not partial.schedule_supported

    cache.apply_modes(first)
    assert cache.permits_dual_schedule(first)
    heating = _dual()
    heating.thermostat["allowedModes"] = ["Heat", "Off"]
    cache.apply_modes(heating)
    assert not cache.permits_dual_schedule(first)
    assert cache.permits_heating_schedule(heating)


def test_prior_flycatcher_evidence_vetoes_jasper_schedule():
    cache = DeviceCapabilities()
    other = _dual()
    other.raw.update(deviceType="FlyCatcher", deviceModel="T10")
    cache.apply_modes(other)
    cache = DeviceCapabilities(cache.snapshot())
    ambiguous = _dual()
    cache.apply_modes(ambiguous)
    assert not ambiguous.dual_schedule
    assert not cache.permits_dual_schedule(ambiguous)


async def test_four_properties_have_separate_editors_and_route_actions(
    hass, entry, client
):
    client.devices = parse_locations(
        [
            _property(index, mode)
            for index, mode in enumerate(("Off", "Heat", "Cool", "Auto"), 1)
        ]
    )
    client.get_schedule.reset_mock()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    client.get_schedule.assert_not_awaited()

    registry = er.async_get(hass)
    climates = {}
    for key in client.devices:
        climate = registry.async_get_entity_id("climate", DOMAIN, key)
        climates[key] = climate
        assert hass.states.get(climate).attributes["schedule_supported"] is True
        editor = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{key}_schedule_editor"
        )
        state = hass.states.get(editor)
        assert state.state == "Open"
        assert parse_qs(urlsplit(state.attributes["editor_url"]).query) == {
            "config_entry": [entry.entry_id],
            "entity": [climate],
        }
        assert registry.async_get_entity_id("switch", DOMAIN, f"{key}_schedule_sidebar")
        for suffix in ("geofencing", "heating_schedule"):
            assert not registry.async_get_entity_id("switch", DOMAIN, f"{key}_{suffix}")
    assert len(set(climates.values())) == 4

    selected = "thermostat-3"
    entity = climates[selected]
    days = {
        "Monday": [
            {
                "time": "07:00",
                "temperature": 68,
                "cool_temperature": 76,
                "period_type": "Wake",
            }
        ]
    }
    client.get_schedule.return_value = {"days": days, "revision": "target-revision"}
    client.set_schedule = AsyncMock(return_value={"days": days, "revision": "updated"})
    current = await hass.services.async_call(
        DOMAIN,
        "get_heating_schedule",
        {"entity_id": entity},
        blocking=True,
        return_response=True,
    )
    client.get_schedule.assert_awaited_once_with(selected, hot_water=False)
    assert current[entity]["days"] == days
    result = await hass.services.async_call(
        DOMAIN,
        "set_heating_schedule",
        {
            "entity_id": entity,
            "days": days,
            "expected_revision": current[entity]["revision"],
        },
        blocking=True,
        return_response=True,
    )
    client.set_schedule.assert_awaited_once_with(
        selected, days, "target-revision", hot_water=False
    )
    assert result[entity]["revision"] == "updated"
    client.set_hold.assert_not_awaited()
    client.set_temperature.assert_not_awaited()
