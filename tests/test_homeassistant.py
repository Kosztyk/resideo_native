"""Load the integration into real Home Assistant 2026.10.2 test instances."""

from __future__ import annotations

import asyncio
import time
from copy import deepcopy
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_protocol import locations

from custom_components.resideo_native.const import VERSION
from custom_components.resideo_native.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.resideo_native.protocol import (
    AuthenticationError,
    InteractionRequired,
    Token,
)
from custom_components.resideo_native.protocol.device import parse_locations


@pytest.fixture(autouse=True)
def custom_integrations(enable_custom_integrations):
    """Allow the integration under test."""


@pytest.fixture
def client():
    client = Mock()
    client.account_id = "456"
    client.devices = parse_locations(locations())
    client.update = AsyncMock(side_effect=lambda: client.devices)
    client.get_schedule = AsyncMock(return_value={"schedule_type": "Timed", "revision": "startup", "schedule_controls_supported": True})
    client.set_temperature = AsyncMock()
    client.set_mode = AsyncMock()
    client.set_hold = AsyncMock()
    client.set_fan_mode = AsyncMock()
    with (
        patch("custom_components.resideo_native.NativeClient", return_value=client),
        patch("custom_components.resideo_native.config_flow.NativeClient", return_value=client),
    ):
        yield client


@pytest.fixture
async def entry(hass, client):
    entry = MockConfigEntry(
        domain="resideo_native",
        unique_id="456",
        title="Resideo Native",
        data={
            "country": "RO",
            "token": Token("private-access", "private-refresh", time.time() + 3600).as_dict(),
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    if entry.runtime_data.initial_mode_reads:
        await asyncio.gather(*tuple(entry.runtime_data.initial_mode_reads.values()))
    await hass.async_block_till_done()
    return entry


def thermostat_state(hass):
    states = hass.states.async_all("climate")
    assert len(states) == 1
    return states[0]


async def test_setup_creates_real_climate_entity(hass, entry):
    state = thermostat_state(hass)
    assert state.state == "heat"
    assert state.attributes["current_temperature"] == 21
    assert state.attributes["temperature"] == 22
    assert state.attributes["min_temp"] == 5
    assert state.attributes["max_temp"] == 35
    assert state.attributes["hvac_action"] == "heating"
    assert state.attributes["hvac_modes"] == ["off", "heat"]
    assert state.attributes.get("current_humidity") is None


async def test_reported_fahrenheit_values_display_as_celsius(hass, entry, client):
    raw = client.devices["T6-test"].thermostat
    raw["indoorTemperature"] = 78.8
    raw["changeableValues"]["heatSetpoint"] = 73.4
    entry.runtime_data.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    state = thermostat_state(hass)
    assert state.attributes["current_temperature"] == 26
    assert state.attributes["temperature"] == 23
    assert state.attributes["target_temp_step"] == 0.5
    assert (state.attributes["min_temp"], state.attributes["max_temp"]) == (5, 35)
    assert raw["indoorTemperature"] == 78.8


@pytest.mark.parametrize(
    ("system_units", "requested", "expected_wire"),
    [("metric", 23, 73.4), ("us", 74, 74)],
)
async def test_temperature_service_reaches_correct_native_command(
    hass, entry, client, system_units, requested, expected_wire
):
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

    from custom_components.resideo_native.protocol import NativeClient, ResideoAuth

    if system_units == "us":
        hass.config.units = US_CUSTOMARY_SYSTEM
    session = async_get_clientsession(hass)
    native = NativeClient(session, ResideoAuth(session))
    native.devices = client.devices
    entry.runtime_data.client = native
    with (
        patch.object(native, "_request", new_callable=AsyncMock) as request,
        patch.object(entry.runtime_data, "async_request_refresh", new_callable=AsyncMock),
    ):
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": thermostat_state(hass).entity_id, "temperature": requested},
            blocking=True,
        )
    request.assert_awaited_once_with(
        "PUT",
        "api/v2/locations/123/devices/T6-test/thermostat/HeatSetpoint",
        {
            "thermostatSetpoint": expected_wire,
            "thermostatSetpointStatus": "TemporaryHold",
            "unit": "Celsius",
        },
    )


async def test_auto_temperature_range_is_normalized_before_display(hass, entry, client):
    raw = client.devices["T6-test"].thermostat
    raw.update(
        {
            "allowedModes": ["Heat", "Cool", "Auto", "Off"],
            "minCoolSetpoint": 60.8,
            "maxCoolSetpoint": 95,
        }
    )
    raw["changeableValues"].update(
        {"autoChangeoverActive": True, "heatSetpoint": 68, "coolSetpoint": 75.2}
    )
    entry.runtime_data.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    state = thermostat_state(hass)
    assert state.state == "heat_cool"
    assert state.attributes["target_temp_low"] == 20
    assert state.attributes["target_temp_high"] == 24
    assert (state.attributes["min_temp"], state.attributes["max_temp"]) == (5, 35)


async def test_climate_services_call_the_shared_client(hass, entry, client):
    entity_id = thermostat_state(hass).entity_id
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": entity_id, "temperature": 22.5}, blocking=True
    )
    client.set_temperature.assert_awaited_once_with("T6-test", heat=22.5, hold="TemporaryHold")
    await hass.services.async_call(
        "climate", "set_hvac_mode", {"entity_id": entity_id, "hvac_mode": "off"}, blocking=True
    )
    client.set_mode.assert_awaited_once_with("T6-test", "Off")
    await hass.services.async_call(
        "climate", "set_preset_mode", {"entity_id": entity_id, "preset_mode": "none"}, blocking=True
    )
    client.set_hold.assert_awaited_once_with("T6-test", "NoHold")


async def test_unsupported_cooling_is_not_sent(hass, entry, client):
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "climate",
            "set_hvac_mode",
            {"entity_id": thermostat_state(hass).entity_id, "hvac_mode": "cool"},
            blocking=True,
        )
    client.set_mode.assert_not_called()


async def test_offline_device_becomes_unavailable(hass, entry, client):
    client.devices["T6-test"].raw["isAlive"] = False
    entry.runtime_data.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    assert thermostat_state(hass).state == "unavailable"


async def test_token_persistence_does_not_reload_the_integration(hass, entry):
    with patch.object(hass.config_entries, "async_reload", new_callable=AsyncMock) as reload:
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, "token": Token("new", "rotated", time.time() + 3600).as_dict()},
        )
        await hass.async_block_till_done()
        reload.assert_not_awaited()
        hass.config_entries.async_update_entry(entry, options={"poll_interval": 120})
        await hass.async_block_till_done()
        reload.assert_awaited_once_with(entry.entry_id)


async def test_expired_authorization_starts_reauth(hass, entry, client):
    client.update.side_effect = AuthenticationError("Sign in again")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler("resideo_native")
    assert len(flows) == 1
    assert flows[0]["context"]["source"] == SOURCE_REAUTH


async def test_diagnostics_omit_all_account_material(hass, entry):
    import json

    text = json.dumps(await async_get_config_entry_diagnostics(hass, entry))
    data = json.loads(text)
    assert data["integration_version"] == VERSION
    assert data["thermostats"][0]["units"] == "Celsius"
    assert data["thermostats"][0]["api_temperature_units"] == "Fahrenheit"
    for secret in (
        "private-access",
        "private-refresh",
        "private@example.test",
        "T6-test",
        "Test home",
        "Test thermostat",
    ):
        assert secret not in text


async def test_account_flow_stores_tokens_and_no_password(hass, client):
    async def login(auth, *args):
        auth.token = Token("test-access", "test-refresh", time.time() + 3600)
        return auth.token

    with patch("custom_components.resideo_native.config_flow.ResideoAuth.login", new=login):
        menu = await hass.config_entries.flow.async_init(
            "resideo_native", context={"source": SOURCE_USER}
        )
        assert menu["type"] == "menu"
        form = await hass.config_entries.flow.async_configure(
            menu["flow_id"], {"next_step_id": "account"}
        )
        assert form["step_id"] == "account"
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"],
            {"username": "private@example.test", "password": "do-not-save", "country": "RO"},
        )
        assert result["type"] == "create_entry"
        assert result["data"]["token"]["refresh_token"] == "test-refresh"
        assert "password" not in result["data"]
        assert "username" not in result["data"]
        await hass.async_block_till_done()


@pytest.mark.usefixtures("local_http_server")
async def test_account_flow_completes_redirected_login_without_pasting_a_url(hass, client):
    import base64
    import hashlib
    import json
    import socket
    from urllib.parse import urlencode

    import aiohttp
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    from custom_components.resideo_native.protocol import auth as auth_module

    authorization = {}
    paths = []
    expected_cookies = {
        "x-ms-cpim-trans=eyJ0cmFucyI6InRlc3QifQ==",
        "x-ms-cpim-cache|test_0=YWJjL2RlZis/==",
    }

    async def request(request):
        paths.append(request.path)
        if request.path.endswith("/authorize"):
            authorization.update(request.query)
            response = web.Response(status=302, headers={"Location": "/signin"})
            response.set_cookie("pre-login", "redirect-cookie")
            return response
        if request.path.endswith("/signin"):
            assert request.cookies.get("pre-login") == "redirect-cookie"
            settings = {
                "hosts": {
                    "tenant": "/lyricprod.onmicrosoft.com/B2C_1A_SignIn_Mob_HH",
                    "policy": "B2C_1A_SignIn_Mob_HH",
                },
                "csrf": "csrf-test",
                "transId": "StateProperties=test",
                "api": "CombinedSigninAndSignup",
            }
            response = web.Response(text="var SETTINGS = " + json.dumps(settings))
            for cookie in expected_cookies:
                response.headers.add("Set-Cookie", cookie + "; Path=/; HttpOnly")
            response.set_cookie("x-ms-cpim-csrf", "cookie-test")
            return response
        if request.path.endswith(("/SelfAsserted", "/confirmed")) and not expected_cookies.issubset(
            request.headers.get("Cookie", "").split("; ")
        ):
            return web.Response(status=400, text="Bad Request", content_type="text/html")
        if request.path.endswith("/SelfAsserted"):
            assert request.method == "POST"
            assert request.headers["X-CSRF-TOKEN"] == "csrf-test"
            assert request.cookies["x-ms-cpim-csrf"] == "cookie-test"
            form = await request.post()
            assert form["password"] == "do-not-save"
            return web.json_response({"status": "200"})
        if request.path.endswith("/confirmed"):
            callback = (
                auth_module.REDIRECT_URI
                + "?"
                + urlencode({"state": authorization["state"], "code": "one-time-code"})
            )
            return web.Response(status=302, headers={"Location": callback})
        assert request.path.endswith("/token")
        assert "Cookie" not in request.headers
        grant = await request.post()
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(grant["code_verifier"].encode()).digest())
            .decode()
            .rstrip("=")
        )
        assert challenge == authorization["code_challenge"]
        assert grant["code"] == "one-time-code"
        return web.json_response(
            {"access_token": "test-access", "refresh_token": "test-refresh", "expires_in": 3600}
        )

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", request)
    async with (
        TestServer(app, host="localhost") as server,
        aiohttp.ClientSession(
            cookie_jar=aiohttp.DummyCookieJar(),
            connector=aiohttp.TCPConnector(
                resolver=aiohttp.ThreadedResolver(), family=socket.AF_INET
            ),
        ) as http,
    ):
        with (
            patch.object(
                auth_module, "AUTHORITY", str(server.make_url("/lyricprod.onmicrosoft.com"))
            ),
            patch(
                "custom_components.resideo_native.config_flow.async_get_clientsession",
                return_value=http,
            ),
        ):
            menu = await hass.config_entries.flow.async_init(
                "resideo_native", context={"source": SOURCE_USER}
            )
            form = await hass.config_entries.flow.async_configure(
                menu["flow_id"], {"next_step_id": "account"}
            )
            result = await hass.config_entries.flow.async_configure(
                form["flow_id"],
                {"username": "private@example.test", "password": "do-not-save", "country": "RO"},
            )
    assert result["type"] == "create_entry"
    assert result["data"]["token"]["refresh_token"] == "test-refresh"
    assert result["data"]["country"] == "RO"
    assert not any(key in result["data"] for key in ("username", "password", "redirect_url"))
    assert len(paths) == 5
    await hass.async_block_till_done()


async def test_login_failure_can_retry_without_saving_password(hass, client):
    with patch(
        "custom_components.resideo_native.config_flow.ResideoAuth.login",
        new_callable=AsyncMock,
        side_effect=AuthenticationError("rejected"),
    ):
        form = await hass.config_entries.flow.async_init(
            "resideo_native", context={"source": SOURCE_USER}, data=None
        )
        form = await hass.config_entries.flow.async_configure(
            form["flow_id"], {"next_step_id": "account"}
        )
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"],
            {"username": "private@example.test", "password": "wrong", "country": "RO"},
        )
        assert result["type"] == "form"
        assert result["errors"] == {"base": "invalid_auth"}
        assert not hass.config_entries.async_entries("resideo_native")


async def test_browser_required_login_continues_with_selected_country(hass, client, caplog):
    from urllib.parse import parse_qs, urlsplit

    with patch(
        "custom_components.resideo_native.config_flow.ResideoAuth.login",
        new_callable=AsyncMock,
        side_effect=InteractionRequired("private@example.test do-not-save private-response-token"),
    ):
        menu = await hass.config_entries.flow.async_init(
            "resideo_native", context={"source": SOURCE_USER}
        )
        form = await hass.config_entries.flow.async_configure(
            menu["flow_id"], {"next_step_id": "account"}
        )
        browser = await hass.config_entries.flow.async_configure(
            form["flow_id"],
            {"username": "private@example.test", "password": "do-not-save", "country": "GB"},
        )
    assert browser["step_id"] == "browser"
    assert browser["errors"] == {"base": "interaction_required"}
    assert "Resideo automatic sign-in fell back to browser (stage=" in caplog.text
    for secret in ("private@example.test", "do-not-save", "private-response-token"):
        assert secret not in caplog.text
    query = parse_qs(urlsplit(browser["description_placeholders"]["login_url"]).query)
    assert query["country"] == ["GB"]

    async def exchange(auth, *args):
        auth.token = Token("browser-access", "browser-refresh", time.time() + 3600)
        return auth.token

    with patch(
        "custom_components.resideo_native.config_flow.ResideoAuth.exchange_callback", new=exchange
    ):
        result = await hass.config_entries.flow.async_configure(
            browser["flow_id"], {"redirect_url": "synthetic-callback"}
        )
    assert result["type"] == "create_entry"
    assert result["data"]["country"] == "GB"
    assert "password" not in result["data"]
    assert "username" not in result["data"]
    await hass.async_block_till_done()


async def test_invalid_browser_callback_keeps_the_current_authorization(hass, client):
    menu = await hass.config_entries.flow.async_init(
        "resideo_native", context={"source": SOURCE_USER}
    )
    browser = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "browser"}
    )
    original_url = browser["description_placeholders"]["login_url"]
    with patch(
        "custom_components.resideo_native.config_flow.ResideoAuth._token_request",
        new_callable=AsyncMock,
    ) as token_request:
        result = await hass.config_entries.flow.async_configure(
            browser["flow_id"],
            {
                "redirect_url": "com.honeywell.acs.lyric.enterprise://oauth2redirect/?code=x&state=wrong"
            },
        )
        token_request.assert_not_awaited()
    assert result["step_id"] == "browser"
    assert result["errors"] == {"base": "invalid_callback"}
    assert result["description_placeholders"]["login_url"] == original_url


async def test_rejected_browser_code_generates_a_fresh_link(hass, client):
    menu = await hass.config_entries.flow.async_init(
        "resideo_native", context={"source": SOURCE_USER}
    )
    browser = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "browser"}
    )
    original_url = browser["description_placeholders"]["login_url"]
    with patch(
        "custom_components.resideo_native.config_flow.ResideoAuth.exchange_callback",
        new_callable=AsyncMock,
        side_effect=AuthenticationError("Expired code"),
    ):
        result = await hass.config_entries.flow.async_configure(
            browser["flow_id"], {"redirect_url": "synthetic-callback"}
        )
    assert result["errors"] == {"base": "invalid_auth"}
    assert result["description_placeholders"]["login_url"] != original_url


async def test_browser_callback_with_root_slash_completes_setup(hass, client):
    import base64
    import hashlib
    from urllib.parse import parse_qs, urlencode, urlsplit

    from custom_components.resideo_native.protocol.auth import REDIRECT_URI, ResideoAuth

    menu = await hass.config_entries.flow.async_init(
        "resideo_native", context={"source": SOURCE_USER}
    )
    browser = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "browser"}
    )
    query = parse_qs(urlsplit(browser["description_placeholders"]["login_url"]).query)
    callback = (
        REDIRECT_URI + "/?" + urlencode({"state": query["state"][0], "code": "synthetic-code"})
    )

    async def token_request(auth, grant):
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(grant["code_verifier"].encode()).digest())
            .decode()
            .rstrip("=")
        )
        assert challenge == query["code_challenge"][0]
        assert grant["code"] == "synthetic-code"
        auth.token = Token("browser-access", "browser-refresh", time.time() + 3600)
        return auth.token

    with patch.object(ResideoAuth, "_token_request", new=token_request):
        result = await hass.config_entries.flow.async_configure(
            browser["flow_id"], {"redirect_url": callback}
        )
    assert result["type"] == "create_entry"
    assert result["data"]["token"]["refresh_token"] == "browser-refresh"
    assert not any(key in result["data"] for key in ("password", "username", "redirect_url"))
    await hass.async_block_till_done()


async def test_options_flow_works_on_current_homeassistant(hass, entry):
    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert form["type"] == "form"
    with patch.object(hass.config_entries, "async_reload", new_callable=AsyncMock):
        result = await hass.config_entries.options.async_configure(
            form["flow_id"], {"poll_interval": 120, "default_hold": "PermanentHold"}
        )
        assert result["type"] == "create_entry"
        assert entry.options["poll_interval"] == 120
        await hass.async_block_till_done()


async def test_browser_and_refresh_token_forms_are_available(hass, client):
    for method in ("browser", "refresh_token"):
        menu = await hass.config_entries.flow.async_init(
            "resideo_native", context={"source": SOURCE_USER}
        )
        form = await hass.config_entries.flow.async_configure(
            menu["flow_id"], {"next_step_id": method}
        )
        assert form["type"] == "form"
        assert form["step_id"] == method
        if method == "browser":
            assert form["description_placeholders"]["login_url"].startswith(
                "https://lyricprod.b2clogin.com/"
            )
        hass.config_entries.flow.async_abort(form["flow_id"])


async def test_reauth_success_updates_the_existing_entry(hass, entry, client):
    async def login(auth, *args):
        auth.token = Token("reauth-access", "reauth-refresh", time.time() + 3600)
        return auth.token

    entry.async_start_reauth(hass)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler("resideo_native")
    with (
        patch("custom_components.resideo_native.config_flow.ResideoAuth.login", new=login),
        patch.object(hass.config_entries, "async_reload", new_callable=AsyncMock),
    ):
        form = await hass.config_entries.flow.async_configure(
            flows[0]["flow_id"], {"next_step_id": "account"}
        )
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"],
            {"username": "private@example.test", "password": "not-persisted", "country": "RO"},
        )
        assert result["type"] == "abort"
        assert result["reason"] == "reauth_successful"
        assert entry.data["token"]["refresh_token"] == "reauth-refresh"
        assert "password" not in entry.data
        assert len(hass.config_entries.async_entries("resideo_native")) == 1
        await hass.async_block_till_done()


async def test_reauth_rejects_a_different_resideo_account(hass, entry, client):
    async def login(auth, *args):
        auth.token = Token("wrong-access", "wrong-refresh", time.time() + 3600)
        return auth.token

    client.account_id = "other-account"
    entry.async_start_reauth(hass)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler("resideo_native")
    with patch("custom_components.resideo_native.config_flow.ResideoAuth.login", new=login):
        form = await hass.config_entries.flow.async_configure(
            flows[0]["flow_id"], {"next_step_id": "account"}
        )
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"],
            {"username": "other@example.test", "password": "not-persisted", "country": "RO"},
        )
        assert result["type"] == "abort"
        assert result["reason"] == "wrong_account"
        assert entry.data["token"]["refresh_token"] == "private-refresh"


async def test_wireless_room_entities_share_sensor_device_linked_to_thermostat(
    hass, entry, client, caplog,
):
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    from custom_components.resideo_native.protocol.rooms import parse_room_response

    device = client.devices["T6-test"]
    device.raw["deviceType"] = "FlyCatcher"
    device.room_accessories = parse_room_response(
        {
            "rooms": [
                {
                    "id": 1,
                    "name": "Office",
                    "accessories": [
                        {
                            "id": 1,
                            "type": "IndoorAirSensor",
                            "temperature": 68,
                            "motionDet": True,
                        },
                    ],
                },
            ],
        },
        group_id=0,
        convert_temperature=device._temperature_from_wire,
    )
    entry.runtime_data.async_set_updated_data(client.devices)
    await hass.async_block_till_done()

    entities = er.async_get(hass)
    thermostat = entities.async_get(thermostat_state(hass).entity_id)
    room_device_ids = set()
    for platform, suffix in (("sensor", "temperature"), ("binary_sensor", "motion")):
        entity_id = entities.async_get_entity_id(
            platform, "resideo_native", f"T6-test_room_sensor_0:1_{suffix}",
        )
        assert entity_id is not None
        room_device_ids.add(entities.async_get(entity_id).device_id)
    assert len(room_device_ids) == 1
    room = dr.async_get(hass).async_get(room_device_ids.pop())
    assert room.id != thermostat.device_id
    assert room.via_device_id == thermostat.device_id
    assert "deprecated `via_device` parameter" not in caplog.text


async def test_jasper_fan_service_and_external_updates(hass, entry, client):
    from homeassistant.components.climate import ClimateEntityFeature
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    from custom_components.resideo_native.protocol import NativeClient, ResideoAuth

    coordinator = entry.runtime_data
    device = client.devices["T6-test"]
    assert not thermostat_state(hass).attributes["supported_features"] & ClimateEntityFeature.FAN_MODE
    device.raw["settings"] = {"fan": {"allowedModes": ["Auto", "On", "Circulate", "FollowSchedule"],
                                       "changeableValues": {"mode": "Auto"}, "fanRunning": False}}
    device.values["thermostatSetpointStatus"] = "PermanentHold"
    coordinator.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    state = thermostat_state(hass)
    assert state.attributes["supported_features"] & ClimateEntityFeature.FAN_MODE
    assert state.attributes["fan_modes"] == ["auto", "on", "diffuse"]
    assert state.attributes["fan_mode"] == "auto"
    before = dict(device.values)
    session = async_get_clientsession(hass)
    native = NativeClient(session, ResideoAuth(session))
    native.devices = client.devices
    coordinator.client = native
    async def refresh():
        device.fan_settings["changeableValues"]["mode"] = "Circulate"
        coordinator._refresh_generation += 1
        coordinator._successful_refresh_generation = coordinator._refresh_generation
        coordinator.async_set_updated_data(client.devices)
    with patch.object(native, "_request", new_callable=AsyncMock) as request, patch.object(coordinator, "async_request_refresh", side_effect=refresh):
        await hass.services.async_call("climate", "set_fan_mode", {"entity_id": state.entity_id, "fan_mode": "diffuse"}, blocking=True)
        request.assert_awaited_once_with("POST", "api/v2/locations/123/devices/T6-test/fan/changeableValues", {"mode": "Circulate"})
    assert device.values == before
    assert thermostat_state(hass).attributes["preset_mode"] == "permanent_hold"
    assert thermostat_state(hass).attributes["fan_mode"] == "diffuse"
    device.fan_settings["changeableValues"]["mode"] = "On"
    device.fan_settings["fanRunning"] = True
    device.thermostat["operationStatus"]["mode"] = "EquipmentOff"
    coordinator.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    assert thermostat_state(hass).attributes["fan_mode"] == "on"
    assert thermostat_state(hass).attributes["hvac_action"] == "fan"
    sensors = hass.states.async_all("binary_sensor")
    assert len(sensors) == 1 and sensors[0].state == "on"
    del device.fan_settings["fanRunning"]
    coordinator.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    assert hass.states.get(sensors[0].entity_id).state == "unknown"
    assert thermostat_state(hass).attributes["hvac_action"] == "idle"
    device.raw["settings"] = None
    coordinator.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    assert not thermostat_state(hass).attributes["supported_features"] & ClimateEntityFeature.FAN_MODE


async def _enable_fan(hass, entry, client, *, second=False):
    """Advertise Jasper capabilities on one or two actual HA climate entities."""
    device = client.devices["T6-test"]
    device.raw["settings"] = {"fan": {
        "allowedModes": ["Auto", "On", "Circulate"],
        "changeableValues": {"mode": "Auto"},
    }}
    device.values["thermostatSetpointStatus"] = "PermanentHold"
    if second:
        raw = deepcopy(device.raw)
        raw.update(deviceID="T6-other", name="Other thermostat")
        payload = [{"locationID": 123, "name": "Test home", "devices": [raw]}]
        client.devices.update(parse_locations(payload))
    entry.runtime_data.async_set_updated_data(client.devices)
    await hass.async_block_till_done()


async def _call_fan(hass, entity_id, mode):
    await hass.services.async_call(
        "climate", "set_fan_mode", {"entity_id": entity_id, "fan_mode": mode},
        blocking=True,
    )


async def test_flycatcher_fan_controls_follow_cloud_capabilities_per_thermostat(
    hass, entry, client,
):
    from homeassistant.components.climate import ClimateEntityFeature
    from homeassistant.helpers import entity_registry as er

    coordinator = entry.runtime_data
    jasper = thermostat_state(hass)
    payload = locations()
    raw = payload[0]["devices"][1]
    raw.update(
        deviceID="T9-test", name="T9", deviceType="FlyCatcher", deviceModel="FlyCatcher",
        scheduleStatus="Resume", scheduleType={"scheduleType": "Timed"},
        settings={"fan": {
            "allowedModes": ["On", "Auto", "Circulate"],
            "changeableValues": {"mode": "Auto"},
        }},
    )
    raw["thermostat"]["changeableValues"]["thermostatSetpointStatus"] = "PermanentHold"
    client.devices.update(parse_locations(payload))
    coordinator.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id("climate", "resideo_native", "T9-test")
    state = hass.states.get(entity_id)
    assert state.attributes["supported_features"] & ClimateEntityFeature.FAN_MODE
    assert state.attributes["fan_modes"] == ["on", "auto", "diffuse"]
    assert state.attributes["fan_mode"] == "auto"
    assert not hass.states.get(jasper.entity_id).attributes["supported_features"] & ClimateEntityFeature.FAN_MODE
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    t9 = next(t for t in diagnostics["thermostats"] if t["model"] == "FlyCatcher")
    assert t9["fan"]["control_supported"] is True

    fan = client.devices["T9-test"].fan_settings

    def refresh():
        fan["changeableValues"]["mode"] = "Circulate"
        return client.devices

    client.update.side_effect = refresh
    await _call_fan(hass, entity_id, "diffuse")
    await hass.async_block_till_done()
    client.set_fan_mode.assert_awaited_once_with("T9-test", "Circulate")
    assert hass.states.get(entity_id).attributes["fan_mode"] == "diffuse"
    assert hass.states.get(entity_id).attributes["preset_mode"] == "permanent_hold"

    # An unknown Off token must never become On or switch off HVAC.
    fan["allowedModes"] = ["Auto", "Off", "FollowSchedule"]
    fan["changeableValues"]["mode"] = "Off"
    coordinator.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).attributes["fan_modes"] == ["auto"]
    assert hass.states.get(entity_id).attributes.get("fan_mode") is None
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    t9 = next(t for t in diagnostics["thermostats"] if t["model"] == "FlyCatcher")
    assert t9["fan"]["mode"] == "Off"
    assert t9["fan"]["allowed_modes"] == ["Auto"]
    for mode in ("off", "on"):
        with pytest.raises(HomeAssistantError):
            await _call_fan(hass, entity_id, mode)
    client.set_fan_mode.assert_awaited_once()
    client.set_mode.assert_not_awaited()

    fan.pop("allowedModes")
    coordinator.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    assert not hass.states.get(entity_id).attributes["supported_features"] & ClimateEntityFeature.FAN_MODE


async def test_fan_delayed_readback_confirms_without_repeating_write(hass, entry, client):
    await _enable_fan(hass, entry, client)
    device = client.devices["T6-test"]
    before = deepcopy(device.values)
    client.update.reset_mock()

    def update():
        if client.update.await_count >= 3:
            device.fan_settings["changeableValues"]["mode"] = "Circulate"
        return client.devices

    client.update.side_effect = update
    with patch("custom_components.resideo_native.coordinator.READ_BACK_DELAYS", (0, 0, 0)):
        await _call_fan(hass, thermostat_state(hass).entity_id, "diffuse")
        await hass.async_block_till_done(wait_background_tasks=True)
    assert thermostat_state(hass).attributes["fan_mode"] == "diffuse"
    assert client.update.await_count == 3
    client.set_fan_mode.assert_awaited_once_with("T6-test", "Circulate")
    assert device.values == before
    assert not entry.runtime_data._read_back_tasks


async def test_fan_unconfirmed_readback_is_bounded(hass, entry, client, caplog):
    await _enable_fan(hass, entry, client)
    client.update.reset_mock()
    with patch("custom_components.resideo_native.coordinator.READ_BACK_DELAYS", (0, 0, 0)):
        await _call_fan(hass, thermostat_state(hass).entity_id, "on")
        await hass.async_block_till_done(wait_background_tasks=True)
    assert thermostat_state(hass).attributes["fan_mode"] == "auto"
    assert client.update.await_count == 4
    client.set_fan_mode.assert_awaited_once_with("T6-test", "On")
    assert "requested mode was not confirmed" in caplog.text
    assert not entry.runtime_data._read_back_tasks


async def test_rapid_fan_commands_replace_only_same_device_readback(hass, entry, client):
    await _enable_fan(hass, entry, client)
    coordinator = entry.runtime_data
    key = "T6-test:fan_mode"
    entity_id = thermostat_state(hass).entity_id
    with patch("custom_components.resideo_native.coordinator.READ_BACK_DELAYS", (3600,)):
        await _call_fan(hass, entity_id, "on")
        old = coordinator._read_back_tasks[key]
        await _call_fan(hass, entity_id, "diffuse")
        await hass.async_block_till_done()
        assert old.cancelled()
        assert coordinator._read_back_tasks[key] is not old
        assert not coordinator._read_back_tasks[key].done()
        assert [call.args for call in client.set_fan_mode.await_args_list] == [
            ("T6-test", "On"), ("T6-test", "Circulate"),
        ]


async def test_simultaneous_fan_commands_keep_independent_readbacks(hass, entry, client):
    from homeassistant.helpers import entity_registry as er

    await _enable_fan(hass, entry, client, second=True)
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    first = registry.async_get_entity_id("climate", "resideo_native", "T6-test")
    second = registry.async_get_entity_id("climate", "resideo_native", "T6-other")
    assert first and second and first != second
    with patch("custom_components.resideo_native.coordinator.READ_BACK_DELAYS", (3600,)):
        await asyncio.gather(_call_fan(hass, first, "on"), _call_fan(hass, second, "diffuse"))
        assert set(coordinator._read_back_tasks) == {"T6-test:fan_mode", "T6-other:fan_mode"}
        other = coordinator._read_back_tasks["T6-other:fan_mode"]
        await _call_fan(hass, first, "diffuse")
        assert coordinator._read_back_tasks["T6-other:fan_mode"] is other
        assert not other.done()
        assert {call.args for call in client.set_fan_mode.await_args_list} == {
            ("T6-test", "On"), ("T6-other", "Circulate"), ("T6-test", "Circulate"),
        }


async def test_hvac_off_reports_only_explicit_fan_activity(hass, entry, client):
    await _enable_fan(hass, entry, client)
    device = client.devices["T6-test"]
    device.values["mode"] = "Off"
    device.thermostat["operationStatus"]["mode"] = "Heat"  # stale demand
    device.fan_settings["fanRunning"] = True
    entry.runtime_data.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    assert thermostat_state(hass).state == "off"
    assert thermostat_state(hass).attributes["hvac_action"] == "fan"
    device.fan_settings.pop("fanRunning")
    entry.runtime_data.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    assert thermostat_state(hass).attributes["hvac_action"] == "off"


@pytest.mark.parametrize("mode", ["AutoHeat", "AutoCool"])
async def test_directional_auto_range_only_advertised_with_writable_auto(hass, entry, client, mode):
    from homeassistant.components.climate import ClimateEntityFeature

    device = client.devices["T6-test"]
    device.thermostat.update(minCoolSetpoint=60.8, maxCoolSetpoint=95, deadband=2)
    device.values.update(mode=mode, heatSetpoint=68, coolSetpoint=75.2)
    for allowed, writable in ((["Heat", "Cool", "Off", "Auto"], True), (["Heat", "Cool", "Off"], False)):
        device.thermostat["allowedModes"] = allowed
        entry.runtime_data.async_set_updated_data(client.devices)
        state = thermostat_state(hass)
        assert state.state == "heat_cool"
        assert bool(state.attributes["supported_features"] & ClimateEntityFeature.TARGET_TEMPERATURE_RANGE) is writable
