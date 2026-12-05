"""Exercise account throttling with the real config entry setup and mock HTTP."""

import json
import time
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.resideo_native.account_limits import bind_limits, initial_limits
from custom_components.resideo_native.protocol import (
    NativeClient,
    RateLimited,
    ResideoAuth,
    Token,
)
from custom_components.resideo_native.protocol.cooldown import Cooldown


def _entry(hass, uid="one", **data):
    token = Token("access", "refresh", time.time() + 3600)
    entry = MockConfigEntry(
        domain="resideo_native", unique_id=uid, data={"token": token.as_dict(), **data}
    )
    entry.add_to_hass(hass)
    return entry


def _response(status, body=None, delay="120"):
    response = AsyncMock(status=status, headers={"Retry-After": delay})
    response.__aenter__.return_value = response
    response.text.return_value = json.dumps(body)
    return response


async def test_api_429_during_setup_survives_retry_then_expires(
    hass, enable_custom_integrations
):
    entry = _entry(hass)
    session = Mock()
    ok = _response(200, {"user": {"userID": "one"}})
    session.request.side_effect = [ok, _response(429), ok, _response(200, [])]
    with (
        patch(
            "custom_components.resideo_native.async_get_clientsession",
            return_value=session,
        ),
        patch("custom_components.resideo_native.protocol.cooldown.time") as clock,
    ):
        clock.time.return_value = 1000
        clock.monotonic.return_value = 900
        await hass.config_entries.async_setup(entry.entry_id)
        assert entry.state is ConfigEntryState.SETUP_RETRY
        assert session.request.call_count == 2
        assert entry.data["api_retry_until"] == 1120
        # A new process can start with a completely different monotonic origin.
        clock.monotonic.return_value = 2
        clock.time.return_value = 1119
        await hass.config_entries.async_reload(entry.entry_id)
        assert entry.state is ConfigEntryState.SETUP_RETRY
        assert session.request.call_count == 2
        clock.time.return_value = 1121
        await hass.config_entries.async_reload(entry.entry_id)
        assert entry.state is ConfigEntryState.LOADED
        assert session.request.call_count == 4
        await hass.async_block_till_done()


async def test_auth_429_is_independent_and_survives_reconstruction(hass):
    entry = _entry(hass)
    session = Mock()
    session.request.side_effect = [_response(429), _response(200, [])]
    auth = ResideoAuth(session, Token.from_storage(entry.data["token"]))
    bind_limits(hass, entry, auth)
    with pytest.raises(RateLimited):
        await auth.access_token(rejected_token="access")
    assert entry.data["auth_retry_until"] > time.time()
    assert "api_retry_until" not in entry.data

    restored = ResideoAuth(session, Token.from_storage(entry.data["token"]))
    bind_limits(hass, entry, restored)
    with pytest.raises(RateLimited):
        await restored.access_token(rejected_token="access")
    # The still-valid token can access the separate locations host.
    client = NativeClient(session, restored)
    assert await client._request("GET", "api/v4/locations") == []
    assert session.request.call_count == 2


async def test_shared_auth_and_late_responses_do_not_bypass_or_shorten_limit(hass):
    entry = _entry(hass)
    other = _entry(hass, "two")
    session = Mock()
    session.request.side_effect = [_response(429), _response(200, [])]
    auth, restored, independent = [
        ResideoAuth(session, Token.from_storage(item.data["token"]))
        for item in (entry, entry, other)
    ]
    bind_limits(hass, entry, auth)
    bind_limits(hass, entry, restored)
    bind_limits(hass, other, independent)
    rebuilt = NativeClient(session, restored)
    with pytest.raises(RateLimited):
        await NativeClient(session, auth)._request("GET", "api/v4/locations")
    until = entry.data["api_retry_until"]
    restored.api_limit.limited(5)
    assert entry.data["api_retry_until"] == until
    for client in (rebuilt, NativeClient(session, auth)):
        with pytest.raises(RateLimited):
            await client._request("GET", "api/v4/locations")
    assert (
        await NativeClient(session, independent)._request("GET", "api/v4/locations")
        == []
    )
    assert session.request.call_count == 2


def test_optional_discovery_limit_and_independent_clocks():
    auth = ResideoAuth(None)
    assert initial_limits(auth) == {}
    auth.api_limit.limited(120)
    assert initial_limits(auth) == {"api_retry_until": auth.api_limit.until}
    with pytest.raises(RateLimited):
        NativeClient(None, auth).api_limit.check()
    auth.auth_limit.check()


@pytest.mark.parametrize(
    "value", [None, True, {}, [], "invalid", -10, float("inf"), float("nan"), 10**400]
)
def test_invalid_or_expired_saved_deadline_is_ignored(value):
    limit = Cooldown()
    limit.read = lambda: value
    limit.check()


async def test_loaded_account_throttling_survives_manual_reload(
    hass, enable_custom_integrations
):
    entry = _entry(hass)
    session = Mock()
    session.request.side_effect = [
        _response(200, {"user": {"userID": "one"}}),
        _response(200, []),
        _response(429),
    ]
    with patch(
        "custom_components.resideo_native.async_get_clientsession", return_value=session
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        assert entry.state is ConfigEntryState.LOADED
        client = entry.runtime_data.client
        with pytest.raises(RateLimited):
            await client.update()
        await hass.async_block_till_done()
        assert entry.runtime_data.client is client
        await hass.config_entries.async_reload(entry.entry_id)
        assert entry.state is ConfigEntryState.SETUP_RETRY
        assert session.request.call_count == 3
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("header", ["NaN", "inf", "1e100", "invalid"])
async def test_unusable_retry_after_gets_finite_default(header):
    session = Mock()
    session.request.return_value = _response(429, delay=header)
    auth = ResideoAuth(session, Token("access", "refresh", time.time() + 3600))
    with pytest.raises(RateLimited) as error:
        await NativeClient(session, auth)._request("GET", "api/v4/locations")
    assert error.value.retry_after == pytest.approx(60)
