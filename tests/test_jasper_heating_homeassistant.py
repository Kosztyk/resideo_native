"""Issue #24. Exercise HA services against a delayed, synthetic T6R cloud."""

import asyncio
import time
from datetime import UTC, datetime
from unittest.mock import patch

import probatio
import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_flycatcher_hold import DelayedCloud, response
from test_protocol import locations

from custom_components.resideo_native.const import DOMAIN
from custom_components.resideo_native.protocol import Token

DEVICE = "T6-test"
BOOST = {"temperature": 22, "duration": 120}


@pytest.fixture
async def jasper(hass, enable_custom_integrations):
    """Use a real config entry, the native client, and a mocked HTTP session."""
    cloud = DelayedCloud(delay=2)
    cloud.payload = locations()
    cloud.payload[0]["ianaTimeZone"] = "Asia/Kolkata"
    cloud.raw.update(
        deviceInternalID=1001,
        scheduleStatus="Resume",
        scheduleType={"scheduleType": "Timed"},
        vacationHold={"enabled": False},
    )
    cloud.values.update(heatSetpoint=68, nextPeriodTime="00:30:00")
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="test-account",
        data={
            "country": "GB",
            "token": Token("access", "refresh", time.time() + 3600).as_dict(),
        },
        options={"offline_grace_period": 120},
    )
    entry.add_to_hass(hass)
    with (
        patch(
            "custom_components.resideo_native.async_get_clientsession",
            return_value=cloud.session,
        ),
        patch(
            "custom_components.resideo_native.coordinator.JASPER_READ_BACK_DELAYS",
            (0,) * 5,
        ),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await asyncio.gather(*tuple(entry.runtime_data.initial_mode_reads.values()))
        entity_id = er.async_get(hass).async_get_entity_id("climate", DOMAIN, DEVICE)
        assert entity_id is not None
        yield cloud, entry, entity_id
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.fixture
def boost_clock(monkeypatch):
    # 23:15 in the thermostat's location. The boost crosses local midnight.
    monkeypatch.setattr(
        "custom_components.resideo_native.protocol.jasper_hold.utc_now",
        lambda: datetime(2027, 1, 15, 17, 45, tzinfo=UTC),
    )


async def boost(hass, entity_id, data):
    await hass.services.async_call(
        DOMAIN,
        "boost_heating",
        dict(data),
        target={"entity_id": entity_id},
        blocking=True,
    )


def assert_single_heat_write(cloud, wire_temp, expiry):
    assert len(cloud.writes) == 1
    method, url, body = cloud.writes[0]
    assert method == "PUT"
    assert url.endswith(
        f"/api/v2/locations/123/devices/{DEVICE}/thermostat/HeatSetpoint"
    )
    assert body == {
        "thermostatSetpoint": wire_temp,
        "thermostatSetpointStatus": "HoldUntil",
        "holdUntil": expiry,
        "unit": "Celsius",
    }


async def set_preset(hass, entity_id, preset="temporary_hold"):
    await hass.services.async_call(
        "climate",
        "set_preset_mode",
        {"entity_id": entity_id, "preset_mode": preset},
        blocking=True,
    )


@pytest.mark.parametrize(
    ("preset", "status"), [("none", "NoHold"), ("permanent_hold", "PermanentHold")]
)
async def test_other_presets_keep_hold_endpoint(hass, jasper, preset, status):
    cloud, _, entity_id = jasper
    await set_preset(hass, entity_id, preset)
    assert len(cloud.writes) == 1
    method, url, body = cloud.writes[0]
    assert method == "PUT" and url.endswith(f"/devices/{DEVICE}/hold")
    assert body == {"Status": status}


@pytest.mark.parametrize("has_zone", [True, False])
async def test_temporary_preset_preserves_target_until_next_period(
    hass, jasper, boost_clock, has_zone
):
    cloud, entry, entity_id = jasper
    if not has_zone:
        cloud.payload[0].pop("ianaTimeZone")
        await entry.runtime_data.async_refresh()
    await set_preset(hass, entity_id)
    assert_single_heat_write(cloud, 68, "00:30")
    attrs = hass.states.get(entity_id).attributes
    assert attrs["temperature"] == 20
    assert attrs["preset_mode"] == "temporary_hold"
    assert attrs["hold_until"] == "00:30"


@pytest.mark.parametrize("next_period", [None, "23:15:00"])
async def test_temporary_preset_rejects_missing_or_current_period(
    hass, jasper, boost_clock, next_period
):
    cloud, entry, entity_id = jasper
    cloud.values["nextPeriodTime"] = next_period
    await entry.runtime_data.async_refresh()
    with pytest.raises(HomeAssistantError):
        await set_preset(hass, entity_id)
    assert not cloud.writes


async def test_rejected_preset_surfaces_http_error_without_fallback(
    hass, jasper, boost_clock
):
    cloud, _, entity_id = jasper

    def reject_write(method, url, **kwargs):
        if method == "GET":
            return cloud.request(method, url, **kwargs)
        cloud.writes.append((method, url, kwargs["json"]))
        return response(400)

    cloud.session.request.side_effect = reject_write
    with pytest.raises(HomeAssistantError, match="HTTP 400"):
        await set_preset(hass, entity_id)
    assert_single_heat_write(cloud, 68, "00:30")
    assert hass.states.get(entity_id).attributes["hold_status"] == "NoHold"


@pytest.mark.parametrize(
    "data",
    [BOOST, {"temperature": "22", "duration": "120"}, {**BOOST, "duration": 120.0}],
)
async def test_native_boost_crosses_midnight_and_next_period(
    hass, jasper, boost_clock, data
):
    cloud, _, entity_id = jasper
    await boost(hass, entity_id, data)
    assert_single_heat_write(cloud, 71.6, "01:15")
    attrs = hass.states.get(entity_id).attributes
    assert attrs["temperature"] == 22
    assert attrs["hold_status"] == "HoldUntil"
    assert attrs["hold_until"] == "01:15"


@pytest.mark.parametrize(
    "data",
    [
        {"temperature": 22},
        {"duration": 120},
        {**BOOST, "temperature": True},
        {**BOOST, "duration": False},
        {**BOOST, "duration": 0},
        {**BOOST, "duration": 1.5},
        {**BOOST, "duration": 1440},
        {**BOOST, "rounding": "previous"},
        {**BOOST, "rounding": True},
        {**BOOST, "rounding": ["next"]},
        {**BOOST, "rounding": None},
    ],
)
async def test_incomplete_or_invalid_boost_never_writes(hass, jasper, data):
    cloud, _, entity_id = jasper
    with pytest.raises(probatio.Invalid):
        await boost(hass, entity_id, data)
    assert not cloud.writes


async def test_boost_preflight_protects_new_permanent_hold(hass, jasper, boost_clock):
    cloud, _, entity_id = jasper
    # A user switched to a permanent hold in the app since the last HA poll.
    cloud.values["thermostatSetpointStatus"] = "PermanentHold"
    reads = len(cloud.reads)
    with pytest.raises(HomeAssistantError):
        await boost(hass, entity_id, BOOST)
    assert len(cloud.reads) > reads
    assert not cloud.writes


@pytest.mark.parametrize(
    "reason", ["paused", "vacation", "no_zone", "dual", "permanent", "off"]
)
async def test_boost_refuses_unsafe_state(hass, jasper, boost_clock, reason):
    cloud, entry, entity_id = jasper
    if reason == "paused":
        cloud.raw["scheduleStatus"] = "Pause"
    elif reason == "vacation":
        cloud.raw["vacationHold"]["enabled"] = True
    elif reason == "no_zone":
        cloud.payload[0].pop("ianaTimeZone")
    elif reason == "dual":
        cloud.raw["thermostat"]["allowedModes"].append("Cool")
    elif reason == "permanent":
        cloud.values["thermostatSetpointStatus"] = "PermanentHold"
    else:
        cloud.values["mode"] = "Off"
    await entry.runtime_data.async_refresh()
    if reason == "dual":
        assert "boost_time_step_minutes" not in hass.states.get(entity_id).attributes
    with pytest.raises(HomeAssistantError):
        await boost(hass, entity_id, BOOST)
    assert not cloud.writes


@pytest.mark.parametrize(
    "mismatch",
    [
        {"thermostatSetpointStatus": "TemporaryHold"},
        {"heatSetpoint": 68},
        {"holdUntil": "00:30:00"},
    ],
)
async def test_wrong_readback_never_confirms_or_replays(
    hass, jasper, boost_clock, mismatch
):
    cloud, _, entity_id = jasper

    def change_response(kind, raw):
        cloud.pending[-1][2].update(mismatch)

    cloud.after_write = change_response
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await boost(hass, entity_id, BOOST)
    assert_single_heat_write(cloud, 71.6, "01:15")


async def test_grace_cannot_confirm_boost_or_authorize_another(
    hass, jasper, boost_clock
):
    cloud, entry, entity_id = jasper
    cloud.after_write = lambda kind, raw: raw.update(isAlive=False)
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await boost(hass, entity_id, BOOST)
    assert entry.runtime_data.grace_active(DEVICE)
    with pytest.raises(HomeAssistantError, match="connectivity"):
        await boost(hass, entity_id, BOOST)
    assert len(cloud.writes) == 1


async def test_queued_cancel_cannot_target_replacement_when_lock_released(hass, jasper):
    cloud, entry, entity_id = jasper
    coordinator = entry.runtime_data
    lock = coordinator.climate_command_locks[DEVICE]
    acquire = lock.acquire
    waiting = asyncio.Event()

    async def queued():
        waiting.set()
        return await acquire()

    async with lock:
        with patch.object(lock, "acquire", queued):
            task = asyncio.create_task(set_preset(hass, entity_id, "none"))
            await asyncio.wait_for(waiting.wait(), timeout=5)
            coordinator.data[DEVICE].raw["deviceInternalID"] = 2002
    with pytest.raises(HomeAssistantError, match="Thermostat information changed"):
        await task
    assert not cloud.writes
