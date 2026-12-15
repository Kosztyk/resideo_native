"""A retired account cannot dispatch commands, publish snapshots or start reauth."""

import asyncio
from unittest.mock import Mock, patch

import pytest
import test_schedules
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from test_account_limits import _entry, _response
from test_capability_recovery import _device

from custom_components.resideo_native.protocol import AuthenticationError, CommandError

schedule = test_schedules.raw
DOMAIN = "resideo_native"
DEVICE = "T6-test"


class Account:
    def __init__(self, schedule):
        self.schedule = schedule
        self.modes = ["Heat", "Off"]
        self.session = Mock()
        self.session.request.side_effect = self.request
        self.writes = []
        self.refreshes = 0
        self.delay = None
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    def request(self, method, url, **kwargs):
        if url.endswith("/session"):
            response = _response(200, {"user": {"userID": "one"}})
        elif url.endswith("/locations"):
            device = _device()
            if self.modes is None:
                device["thermostat"].pop("allowedModes")
            else:
                device["thermostat"]["allowedModes"] = self.modes.copy()
            response = _response(200, [{"locationID": 123, "devices": [device]}])
        elif url.endswith("/token"):
            self.refreshes += 1
            response = _response(400, {"error": "invalid_grant"})
        elif method == "PUT":
            self.writes.append(kwargs["json"])
            response = _response(200, {})
        else:
            response = _response(200, self.writes[-1] if self.writes else self.schedule)
        if self.delay and url.endswith(self.delay[0]):
            status = self.delay[1]
            self.delay = None

            async def delayed():
                self.started.set()
                await self.release.wait()
                return response if status == 200 else _response(status)

            response.__aenter__.side_effect = delayed
        return response


@pytest.fixture
async def account(hass, enable_custom_integrations, schedule):
    server = Account(schedule)
    entry = _entry(hass)
    with patch(
        "custom_components.resideo_native.async_get_clientsession",
        return_value=server.session,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        yield entry, server


async def test_retired_poll_cannot_erase_new_cooling_evidence(hass, account):
    entry, server = account
    old = entry.runtime_data
    server.delay = ("/locations", 200)
    pending = asyncio.create_task(old.async_refresh())
    await asyncio.wait_for(server.started.wait(), 3)
    try:
        server.modes = ["Heat", "Cool", "Off"]
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert not entry.runtime_data.data[DEVICE].heating_only
        saved = entry.data["device_capabilities"]
        assert next(iter(saved.values()))["modes"] == server.modes
    finally:
        server.release.set()
        await pending

    old.async_set_updated_data(old.data)
    assert entry.data["device_capabilities"] == saved
    assert old.active is False
    server.modes = None
    assert await hass.config_entries.async_reload(entry.entry_id)
    current = entry.runtime_data
    assert not current.data[DEVICE].heating_only
    assert current.data[DEVICE].dual_schedule
    # A dual-capable thermostat may read the returned EMEA routine, but the
    # retired heat-only observation must never authorize edits or controls.
    result = await current.client.get_schedule(DEVICE)
    assert result["native_schema"]["schedule_subtype"] == "EMEA"
    assert result["write_supported"] is False
    assert result["schedule_controls_supported"] is False
    revision = result["revision"]
    with pytest.raises(CommandError, match="North American"):
        await current.client.set_schedule(
            DEVICE, {"Monday": [{"time": "07:00", "temperature": 19}]}, revision
        )
    with pytest.raises(CommandError, match="heating-only"):
        await current.client.set_schedule_mode(
            DEVICE, "Geofence", revision, confirm_change=True,
            geofence={"home_temperature": 20, "away_temperature": 16},
        )
    with pytest.raises(CommandError, match="heating-only"):
        await current.client.set_schedule_enabled(DEVICE, False, revision)
    assert not server.writes


@pytest.mark.parametrize(
    "case", ["reload", "reauth", "credentials", "unload", "in_flight_put"]
)
async def test_obsolete_service_cannot_write_or_confirm(hass, account, case):
    entry, server = account
    old = entry.runtime_data
    baseline = await old.client.get_schedule(DEVICE)
    server.delay = (
        "/ThermostatSchedule" if case == "in_flight_put" else "/Schedule",
        401 if case in ("reauth", "credentials") else 200,
    )
    pending = asyncio.create_task(
        hass.services.async_call(
            DOMAIN,
            "set_heating_schedule",
            {
                "entity_id": "climate.test_thermostat",
                "days": {
                    "Monday": [
                        {"time": "08:00", "temperature": 20},
                        {"time": "22:00", "temperature": 16},
                    ]
                },
                "expected_revision": baseline["revision"],
            },
            blocking=True,
            return_response=True,
        )
    )
    await asyncio.wait_for(server.started.wait(), 3)
    try:
        server.modes = ["Heat", "Cool", "Off"]
        if case in ("reauth", "credentials"):
            new = dict(
                entry.data["token"], access_token="new", refresh_token="newrefresh"
            )
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, "token": new}
            )
        if case == "unload":
            assert await hass.config_entries.async_unload(entry.entry_id)
        elif case != "credentials":
            assert await hass.config_entries.async_reload(entry.entry_id)
            assert not entry.runtime_data.data[DEVICE].heating_only
    finally:
        server.release.set()
    with pytest.raises(HomeAssistantError, match="connection changed"):
        await pending
    await hass.async_block_till_done()
    assert len(server.writes) == int(case == "in_flight_put")
    assert server.refreshes == 0
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_unload_in_progress_blocks_dispatch_and_failed_unload_recovers(
    hass, account
):
    entry, server = account
    coordinator = entry.runtime_data

    async def fail(*args, **kwargs):
        assert entry.state is ConfigEntryState.UNLOAD_IN_PROGRESS
        with pytest.raises(CommandError, match="connection changed"):
            await coordinator.client._request("PUT", "test", {})
        return False

    with patch.object(hass.config_entries, "async_unload_platforms", side_effect=fail):
        assert not await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.FAILED_UNLOAD
    assert coordinator.active
    assert not server.writes
    assert (await coordinator.client.get_schedule(DEVICE))["revision"]
    # HA marks failed unloads non-recoverable. Restore the original state for
    # normal test cleanup after this simulated platform refusal.
    entry._async_set_state(hass, ConfigEntryState.LOADED, None)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_retired_auth_failure_cannot_prompt_for_new_session(hass, account):
    entry, _ = account
    old = entry.runtime_data
    started, release = asyncio.Event(), asyncio.Event()

    async def rejected():
        started.set()
        await release.wait()
        raise AuthenticationError("expired")

    pending = asyncio.create_task(old.async_command(rejected()))
    await asyncio.wait_for(started.wait(), 3)
    try:
        assert await hass.config_entries.async_reload(entry.entry_id)
    finally:
        release.set()
    with pytest.raises(HomeAssistantError, match="connection changed"):
        await pending
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    # The current owner must still be able to request reauthentication.
    with pytest.raises(HomeAssistantError, match="Sign in"):
        await entry.runtime_data.async_command(rejected())
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert len(flows) == 1
    hass.config_entries.flow.async_abort(flows[0]["flow_id"])


async def test_replaced_while_waiting_for_access_token(hass, account):
    entry, server = account
    client = entry.runtime_data.client
    started, release = asyncio.Event(), asyncio.Event()

    async def wait_for_token():
        started.set()
        await release.wait()
        return "access"

    with patch.object(client.auth, "access_token", side_effect=wait_for_token):
        pending = asyncio.create_task(client._request("PUT", "test", {}))
        await asyncio.wait_for(started.wait(), 3)
        try:
            new = dict(
                entry.data["token"], access_token="new", refresh_token="newrefresh"
            )
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, "token": new}
            )
            assert await hass.config_entries.async_reload(entry.entry_id)
        finally:
            release.set()
        with pytest.raises(CommandError, match="connection changed"):
            await pending
    assert not server.writes


async def test_late_limit_still_protects_reloaded_account(hass, account):
    from custom_components.resideo_native.protocol import RateLimited

    entry, server = account
    server.delay = ("/locations", 429)
    pending = asyncio.create_task(
        entry.runtime_data.client._request("GET", "api/v4/locations")
    )
    await asyncio.wait_for(server.started.wait(), 3)
    try:
        assert await hass.config_entries.async_reload(entry.entry_id)
    finally:
        server.release.set()
    with pytest.raises(RateLimited):
        await pending
    requests = server.session.request.call_count
    with pytest.raises(RateLimited):
        await entry.runtime_data.client.update()
    assert server.session.request.call_count == requests
