"""Issue #20 service-level regressions on the pinned HA harness (mock cloud)."""

import asyncio
import time
from unittest.mock import Mock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.resideo_native.protocol import Token
from test_flycatcher_hold import DelayedCloud, DEVICE


@pytest.fixture
async def flycatcher(hass, enable_custom_integrations):
    hass.config.units = US_CUSTOMARY_SYSTEM
    cloud = DelayedCloud(mode="Cool")
    entry = MockConfigEntry(
        domain="resideo_native", unique_id="test-account",
        data={"country": "US", "token": Token("access", "refresh", time.time() + 3600).as_dict()},
        options={"offline_grace_period": 120},
    )
    entry.add_to_hass(hass)
    with (
        patch("custom_components.resideo_native.async_get_clientsession", return_value=cloud.session),
        patch("custom_components.resideo_native.coordinator.READ_BACK_DELAYS", (0, 0, 0)),
        patch("custom_components.resideo_native.coordinator.PERMANENT_HOLD_CHECK_DELAY", 0),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        entity_id = er.async_get(hass).async_get_entity_id("climate", "resideo_native", DEVICE)
        assert entity_id is not None
        yield cloud, entry, entity_id
        await hass.config_entries.async_unload(entry.entry_id)


async def call(hass, entity_id, service, **data):
    await hass.services.async_call("climate", service, {"entity_id": entity_id, **data}, blocking=True)


async def test_delayed_mode_temperature_and_permanent_hold_services(hass, flycatcher):
    cloud, _, entity_id = flycatcher
    await call(hass, entity_id, "set_hvac_mode", hvac_mode="heat_cool")
    assert hass.states.get(entity_id).state == "heat_cool"
    await call(hass, entity_id, "set_temperature", target_temp_low=63, target_temp_high=85)
    state = hass.states.get(entity_id)
    assert state.attributes["target_temp_low"] == 63
    assert state.attributes["target_temp_high"] == 85
    await call(hass, entity_id, "set_preset_mode", preset_mode="permanent_hold")
    assert hass.states.get(entity_id).attributes["preset_mode"] == "permanent_hold"
    assert len(cloud.writes) == 3
    assert cloud.writes[-1][1].endswith("/hold")
    assert cloud.writes[-1][2] == {"Status": "PermanentHold"}
    await call(hass, entity_id, "set_temperature", target_temp_low=64, target_temp_high=86)
    assert hass.states.get(entity_id).attributes["preset_mode"] == "permanent_hold"
    assert len(cloud.writes) == 4


async def test_ignored_mode_reports_service_error(hass, flycatcher):
    cloud, _, entity_id = flycatcher
    cloud.ignored.add("mode")
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await call(hass, entity_id, "set_hvac_mode", hvac_mode="heat_cool")
    assert hass.states.get(entity_id).state == "cool"
    assert len(cloud.writes) == 1


async def test_ignored_permanent_hold_reports_error_not_optimistic_state(hass, flycatcher):
    cloud, _, entity_id = flycatcher
    await call(hass, entity_id, "set_hvac_mode", hvac_mode="heat_cool")
    cloud.ignored.add("permanent")
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await call(hass, entity_id, "set_preset_mode", preset_mode="permanent_hold")
    assert hass.states.get(entity_id).attributes["preset_mode"] == "temporary_hold"
    assert len(cloud.writes) == 2


async def test_grace_cannot_confirm_or_authorize_permanent_hold(hass, flycatcher):
    cloud, entry, entity_id = flycatcher
    cloud.after_write = lambda kind, raw: raw.update(isAlive=False)
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await call(hass, entity_id, "set_preset_mode", preset_mode="permanent_hold")
    assert entry.runtime_data.grace_active(DEVICE)
    state = hass.states.get(entity_id)
    assert state.attributes["offline_grace_active"] is True
    assert state.attributes["preset_mode"] == "temporary_hold"
    with pytest.raises(HomeAssistantError, match="connectivity"):
        await call(hass, entity_id, "set_preset_mode", preset_mode="permanent_hold")
    assert len(cloud.writes) == 1


def queue_reversal(cloud):
    def revert(kind, raw):
        cloud.pending.append((
            len(cloud.reads) + cloud.delay + 1, raw,
            {"thermostatSetpointStatus": "TemporaryHold"},
        ))

    cloud.after_write = revert


@pytest.mark.parametrize("delay", [1, 4])
async def test_transient_permanent_hold_never_confirms(hass, flycatcher, delay):
    """Cover both an immediate match and the final scheduled first match."""
    cloud, _, entity_id = flycatcher
    await call(hass, entity_id, "set_hvac_mode", hvac_mode="heat_cool")
    await call(hass, entity_id, "set_temperature", target_temp_low=63, target_temp_high=85)
    cloud.delay = delay

    queue_reversal(cloud)
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await call(hass, entity_id, "set_preset_mode", preset_mode="permanent_hold")
    assert hass.states.get(entity_id).attributes["preset_mode"] == "temporary_hold"
    assert len(cloud.writes) == 3


async def test_temperature_preserving_permanent_requires_stable_result(hass, flycatcher):
    cloud, _, entity_id = flycatcher
    cloud.delay = 4
    await call(hass, entity_id, "set_preset_mode", preset_mode="permanent_hold")

    queue_reversal(cloud)
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await call(hass, entity_id, "set_temperature", temperature=82)
    assert hass.states.get(entity_id).attributes["preset_mode"] == "temporary_hold"
    assert len(cloud.writes) == 2


async def test_intervening_downgrade_invalidates_later_match(hass, flycatcher):
    cloud, entry, entity_id = flycatcher
    cloud.delay = 1

    async def intervening_polls(delay):
        for status in ("TemporaryHold", "PermanentHold"):
            cloud.values["thermostatSetpointStatus"] = status
            await entry.runtime_data.async_refresh()

    wrapped = Mock(wraps=asyncio, sleep=intervening_polls)
    with (
        patch("custom_components.resideo_native.coordinator.asyncio", wrapped),
        pytest.raises(HomeAssistantError, match="not confirmed"),
    ):
        await call(hass, entity_id, "set_preset_mode", preset_mode="permanent_hold")
    assert hass.states.get(entity_id).attributes["preset_mode"] == "permanent_hold"
    assert len(cloud.writes) == 1


async def test_second_read_is_spaced_and_independent(hass, flycatcher):
    cloud, _, entity_id = flycatcher
    cloud.delay = 1
    reads = []

    def record(method, url, **kwargs):
        if method == "GET" and url.endswith("/locations"):
            reads.append(hass.loop.time())
        return cloud.request(method, url, **kwargs)

    cloud.session.request.side_effect = record
    with patch("custom_components.resideo_native.coordinator.PERMANENT_HOLD_CHECK_DELAY", 0.02):
        await call(hass, entity_id, "set_preset_mode", preset_mode="permanent_hold")
    assert len(reads) == 3  # preflight and two independent reads
    assert reads[-1] - reads[-2] >= 0.02
    assert len(cloud.writes) == 1
