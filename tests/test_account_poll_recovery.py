"""Issue #22 account polling through the native client and HA coordinator."""

import asyncio
import json
from contextlib import suppress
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


def _states(hass):
    return grace.heat(hass), grace.heat(hass, "T6R-parent"), grace.water(hass)


async def _read_schedule(hass):
    return await hass.services.async_call(
        "resideo_native",
        "get_heating_schedule",
        {"entity_id": grace.heat(hass).entity_id},
        blocking=True,
        return_response=True,
    )


async def _set_temperature(hass):
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": grace.heat(hass).entity_id, "temperature": 21},
        blocking=True,
    )


async def _assert_blocked(hass, client, *, unavailable=False):
    for action in (_read_schedule, _set_temperature):
        # HA can skip an unavailable entity without invoking its service.
        with (
            suppress(HomeAssistantError)
            if unavailable else pytest.raises(HomeAssistantError, match="fresh online update")
        ):
            await action(hass)
    client.set_temperature.assert_not_awaited()
    client.get_schedule.assert_not_awaited()


async def _assert_transport_diagnostics(hass, entry, exhausted):
    data = await async_get_config_entry_diagnostics(hass, entry)
    failures = 2 if exhausted else 1
    assert data["cloud_api_observations"]["events"] == {"transport_error": failures}
    transport = data["transport_diagnostics"]
    assert transport["counts"] == {"locations:GET:ServerDisconnectedError": failures}
    assert transport["poll_retries"] == {
        "attempted": 1,
        "succeeded": int(not exhausted),
        "failed": int(exhausted),
        "cancelled": 0,
    }
    assert len(transport["recent_failures"]) == failures
    for failure in transport["recent_failures"]:
        assert failure["exception"] == "ServerDisconnectedError"
        assert failure["phase"] == "before_headers"
        assert failure["status"] is None
    assert "private-detail" not in json.dumps(transport)


@pytest.mark.parametrize("seconds", [120, 0], ids=["grace", "no-grace"])
@pytest.mark.parametrize("exhausted", [False, True], ids=["retry-ok", "retry-failed"])
async def test_account_poll_recovery(hass, client, load_grace, monkeypatch, seconds, exhausted):
    monkeypatch.setattr("custom_components.resideo_native.protocol.client.POLL_RETRY_DELAY", 0)
    native = make_client()
    native._initialized = True
    native.get_schedule = client.get_schedule
    native.set_temperature = client.set_temperature
    native.session.request.return_value = response(200, dhw_locations())
    with patch("custom_components.resideo_native.NativeClient", return_value=native):
        entry = await load_grace(seconds)
    coordinator = entry.runtime_data
    await asyncio.gather(*tuple(coordinator.initial_mode_reads.values()))
    await hass.async_block_till_done()
    client.get_schedule.reset_mock()
    native.session.request.reset_mock()
    assert coordinator.target_connected("T6-test")

    payload = dhw_locations()
    _, first, second = payload[0]["devices"]
    first["thermostat"]["indoorTemperature"] = 77
    second["thermostat"]["indoorTemperature"] = 68
    second["dhwZone"]["dhw"]["dhwState"] = "On"
    retry = response(200, payload)
    started, resume = asyncio.Event(), asyncio.Event()

    async def wait_for_retry():
        started.set()
        await resume.wait()
        if exhausted:
            raise aiohttp.ServerDisconnectedError("private-detail")
        return retry

    retry.__aenter__.side_effect = wait_for_retry
    native.session.request.side_effect = [
        aiohttp.ServerDisconnectedError("private-detail"),
        retry,
        response(200, payload),  # Next poll after an exhausted retry, or command refresh.
        response(200, payload),
    ]
    poll = hass.async_create_task(coordinator.async_refresh())
    try:
        async with asyncio.timeout(5):
            await started.wait()
            assert coordinator.last_update_success
            assert coordinator.offline_grace.next_deadline() is None
            coordinator.async_update_listeners()
            assert [state.state for state in _states(hass)] == ["heat", "heat", "auto"]
            await _assert_blocked(hass, client)
    finally:
        resume.set()
        await poll
    await hass.async_block_till_done()
    assert native.session.request.call_count == 2
    await _assert_transport_diagnostics(hass, entry, exhausted)
    if exhausted:
        assert not coordinator.last_update_success
        for state in _states(hass):
            if seconds:
                assert state.state != "unavailable"
                assert state.attributes["data_stale"] is True
                assert state.attributes["offline_reason"] == "account_poll_failed"
            else:
                assert state.state == "unavailable"
        await _assert_blocked(hass, client, unavailable=not seconds)
        await grace.poll(hass, entry)
        assert native.session.request.call_count == 3
    else:
        assert "grace_started" not in coordinator.offline_grace.diagnostics()["counts"]

    assert coordinator.last_update_success
    assert coordinator.offline_grace.next_deadline() is None
    assert [state.state for state in _states(hass)] == ["heat", "heat", "auto"]
    assert grace.heat(hass).attributes["current_temperature"] == 25
    assert grace.heat(hass, "T6R-parent").attributes["current_temperature"] == 20
    assert grace.dhw_sensor(hass).state == "on"
    for state in _states(hass):
        if seconds:
            assert state.attributes["data_stale"] is False
            assert state.attributes["cloud_connected"] is True
        else:
            assert "data_stale" not in state.attributes

    await _read_schedule(hass)
    client.get_schedule.assert_awaited_once_with("T6-test", hot_water=False)
    await _set_temperature(hass)
    client.set_temperature.assert_awaited_once()
