"""Issue #22. An omitted heating/DHW parent should not interrupt its sibling."""

import asyncio
from unittest.mock import patch

import aiohttp
import pytest
import test_offline_grace_homeassistant as grace
from dhw_fixtures import dhw_locations
from homeassistant.exceptions import HomeAssistantError
from test_request_telemetry import client as make_client
from test_request_telemetry import response

from custom_components.resideo_native.diagnostics import (
    async_get_config_entry_diagnostics,
)

client = grace.client
custom_integrations = grace.custom_integrations
load_grace = grace.load_grace


async def _check_pending(hass, coordinator, client):
    """Refresh listeners and exercise HA services while the extra GET is in flight."""
    assert coordinator.offline_grace.next_deadline() is None
    assert "grace_started" not in coordinator.offline_grace.diagnostics()["counts"]
    coordinator.async_update_listeners()
    heat = grace.heat(hass, "T6R-parent")
    water = grace.water(hass)
    assert (heat.state, water.state) == ("heat", "auto")
    for domain, action, entity, fields in (
        ("resideo_native", "get_heating_schedule", heat, {}),
        ("resideo_native", "get_hot_water_schedule", water, {}),
        ("climate", "set_temperature", heat, {"temperature": 23}),
        ("water_heater", "set_operation_mode", water, {"operation_mode": "on"}),
    ):
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                domain,
                action,
                {"entity_id": entity.entity_id, **fields},
                blocking=True,
                return_response=domain == "resideo_native",
            )
    client.set_temperature.assert_not_awaited()
    client.set_hot_water_mode.assert_not_awaited()
    client.get_schedule.assert_not_awaited()

    coordinator.ensure_command_ready("T6-test")
    await hass.services.async_call(
        "resideo_native",
        "get_heating_schedule",
        {"entity_id": grace.heat(hass).entity_id},
        blocking=True,
        return_response=True,
    )
    client.get_schedule.assert_awaited_once_with("T6-test", hot_water=False)


async def _load_account(hass, client, load_grace, seconds):
    native = make_client()
    native._initialized = True
    native.get_schedule = client.get_schedule
    native.set_temperature = client.set_temperature
    native.set_hot_water_mode = client.set_hot_water_mode
    native.session.request.return_value = response(200, dhw_locations())
    with patch("custom_components.resideo_native.NativeClient", return_value=native):
        entry = await load_grace(seconds)
    coordinator = entry.runtime_data
    await asyncio.gather(*tuple(coordinator.initial_mode_reads.values()))
    await hass.async_block_till_done()
    client.get_schedule.reset_mock()
    native.session.request.reset_mock()
    return entry, native


@pytest.mark.parametrize("seconds", [120, 0], ids=["grace", "no-grace"])
@pytest.mark.parametrize("outcome", ["restored", "still-missing", "disconnected"])
async def test_missing_dhw_parent(hass, client, load_grace, monkeypatch, seconds, outcome):
    monkeypatch.setattr("custom_components.resideo_native.protocol.client.POLL_RETRY_DELAY", 0)
    entry, native = await _load_account(hass, client, load_grace, seconds)
    coordinator = entry.runtime_data
    # A previous command read must not authorize the newly missing target.
    native.note_location_read(native.begin_location_read(), native.devices)

    full = dhw_locations()
    _, healthy, parent = full[0]["devices"]
    healthy["thermostat"]["indoorTemperature"] = 77
    parent["thermostat"]["indoorTemperature"] = 68
    parent["dhwZone"]["dhw"]["dhwState"] = "On"
    partial = dhw_locations()
    partial[0]["devices"] = [healthy]
    recovered = outcome == "restored"
    retry = response(200, full if recovered else partial)
    started, resume = asyncio.Event(), asyncio.Event()

    async def pause_retry():
        started.set()
        await resume.wait()
        if outcome == "disconnected":
            raise aiohttp.ServerDisconnectedError()
        return retry

    retry.__aenter__.side_effect = pause_retry
    native.session.request.side_effect = [
        response(200, partial), retry, response(200, partial), response(200, full),
    ]
    poll = hass.async_create_task(coordinator.async_refresh())
    try:
        async with asyncio.timeout(5):
            await started.wait()
            retry_in_flight = hass.loop.time()
            await _check_pending(hass, coordinator, client)
    finally:
        resume.set()
        await poll
    await hass.async_block_till_done()

    # Even a disconnect on the optional GET must preserve the healthy reading.
    assert native.session.request.call_count == 2
    assert coordinator.last_update_success
    assert grace.heat(hass).attributes["current_temperature"] == 25
    coordinator.ensure_command_ready("T6-test")
    data = await async_get_config_entry_diagnostics(hass, entry)
    transport = data["transport_diagnostics"]
    assert transport["missing_device_retries"] == {
        "attempted": 1, "succeeded": int(recovered), "failed": int(not recovered), "cancelled": 0,
    }
    assert not any(transport["poll_retries"].values())
    if recovered:
        assert "grace_started" not in data["availability_observations"]["counts"]
    else:
        deadline = coordinator.offline_grace.next_deadline()
        assert (deadline is not None) == bool(seconds)
        if seconds:
            # Time spent waiting for the optional GET counts toward grace.
            assert deadline <= retry_in_flight + seconds
        for state in (grace.heat(hass, "T6R-parent"), grace.water(hass)):
            if seconds:
                assert state.attributes["data_stale"] is True
                assert state.attributes["offline_reason"] == "device_missing_from_poll"
            else:
                assert state.state == "unavailable"
        for hot_water in (False, True):
            with pytest.raises(HomeAssistantError):
                coordinator.ensure_command_ready("T6R-parent", hot_water)

        # A persistent omission neither spends another retry nor moves the deadline.
        await grace.poll(hass, entry)
        assert native.session.request.call_count == 3
        assert coordinator.offline_grace.next_deadline() == deadline
        await grace.poll(hass, entry)
        assert native.session.request.call_count == 4

    assert coordinator.offline_grace.next_deadline() is None
    assert grace.heat(hass, "T6R-parent").attributes["current_temperature"] == 20
    assert grace.dhw_sensor(hass).state == "on"
    coordinator.ensure_command_ready("T6R-parent")
    coordinator.ensure_command_ready("T6R-parent", True)


@pytest.mark.parametrize("seconds", [0, 120], ids=["no-grace", "grace"])
async def test_command_read_cannot_mask_an_offline_retry(hass, client, load_grace, seconds):
    entry, native = await _load_account(hass, client, load_grace, seconds)
    coordinator = entry.runtime_data
    first = dhw_locations()
    first[0]["devices"].pop()
    retry = dhw_locations()
    retry[0]["devices"][1]["isAlive"] = False
    native.session.request.side_effect = [
        response(200, first), response(200, dhw_locations()), response(200, retry),
        response(200, dhw_locations()),
    ]
    sleep = asyncio.sleep

    async def during_pause(delay, *args, **kwargs):
        if delay != 2.0:
            return await sleep(delay, *args, **kwargs)
        sequence = native.begin_location_read()
        seen = await native._read_command_locations(sequence)
        native.note_location_read(sequence, {"T6-test": seen["T6-test"]})

    with patch.object(asyncio, "sleep", during_pause):
        await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert native.session.request.call_count == 3
    coordinator.ensure_command_ready("T6R-parent")
    with pytest.raises(HomeAssistantError):
        coordinator.ensure_command_ready("T6-test")
    if not seconds:
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                "climate", "set_temperature",
                {"entity_id": grace.heat(hass).entity_id, "temperature": 23},
                blocking=True,
            )
    client.set_temperature.assert_not_awaited()

    def sees_thermostat(devices):
        return "T6-test" in devices

    assert not coordinator._read_back_confirmed(sees_thermostat, 0)
    assert coordinator._read_back_confirmed(lambda devices: "T6R-parent" in devices, 0)
    await coordinator.async_refresh()
    coordinator.ensure_command_ready("T6-test")
    assert coordinator._read_back_confirmed(sees_thermostat, 0)
