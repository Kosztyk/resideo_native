"""Exercise credential replacement, reload and initial setup cooldown races."""

import asyncio
import time
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from test_account_limits import _entry, _response

from custom_components.resideo_native.const import DOMAIN
from custom_components.resideo_native.protocol import ResideoAuth, Token
from custom_components.resideo_native.protocol.auth import REDIRECT_URI


def _discovery():
    return [_response(200, {"user": {"userID": "one"}}), _response(200, [])]


def _rotated(name):
    return _response(
        200,
        {"access_token": name, "refresh_token": name + "-refresh", "expires_in": 3600},
    )


def _delayed(response):
    started, release = asyncio.Event(), asyncio.Event()

    async def wait():
        started.set()
        await release.wait()
        return response

    response.__aenter__.side_effect = wait
    return started, release


@pytest.mark.parametrize("reload_first", [False, True])
async def test_late_rotation_cannot_overwrite_reauth(
    hass, enable_custom_integrations, reload_first
):
    entry = _entry(hass)
    session = Mock()
    late = _rotated("stale")
    started, release = _delayed(late)
    session.request.side_effect = [
        *_discovery(),
        late,
        *_discovery(),
        _rotated("fresh"),
        _rotated("fresh2"),
        *_discovery(),
    ]
    with patch(
        f"custom_components.{DOMAIN}.async_get_clientsession", return_value=session
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        old = entry.runtime_data.client.auth
        task = asyncio.create_task(old.access_token(rejected_token="access"))
        await asyncio.wait_for(started.wait(), 3)
        replacement = Token("new", "new-refresh", time.time() + 3600).as_dict()
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "token": replacement}
        )
        try:
            if reload_first:
                await asyncio.wait_for(
                    hass.config_entries.async_reload(entry.entry_id), 3
                )
        finally:
            release.set()
            await task
        assert entry.data["token"] == replacement
        if not reload_first:
            await hass.config_entries.async_reload(entry.entry_id)
        current = entry.runtime_data.client.auth
        assert current is not old
        for before, after in [("new", "fresh"), ("fresh", "fresh2")]:
            assert await current.access_token(rejected_token=before) == after
            assert entry.data["token"]["refresh_token"] == after + "-refresh"
        await hass.config_entries.async_reload(entry.entry_id)
        assert entry.state is ConfigEntryState.LOADED
        assert entry.runtime_data.client.auth.token.access_token == "fresh2"
        await hass.async_block_till_done()


async def test_same_credentials_reload_keeps_inflight_rotation(
    hass, enable_custom_integrations
):
    entry = _entry(hass)
    session = Mock()
    pending = _rotated("rotated")
    started, release = _delayed(pending)
    session.request.side_effect = [*_discovery(), pending, *_discovery()]
    with patch(
        f"custom_components.{DOMAIN}.async_get_clientsession", return_value=session
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        auth = entry.runtime_data.client.auth
        task = asyncio.create_task(auth.access_token(rejected_token="access"))
        await asyncio.wait_for(started.wait(), 3)
        reload_task = asyncio.create_task(
            hass.config_entries.async_reload(entry.entry_id)
        )
        try:
            # Wait for the replacement coordinator to enter its first refresh.
            async with asyncio.timeout(3):
                while entry.state is not ConfigEntryState.SETUP_IN_PROGRESS:
                    await asyncio.sleep(0)
        finally:
            release.set()
            await task
            await reload_task
        assert entry.state is ConfigEntryState.LOADED
        assert entry.data["token"]["refresh_token"] == "rotated-refresh"
        assert entry.runtime_data.client.auth.token.access_token == "rotated"
        assert session.request.call_count == 5
        await hass.async_block_till_done()


async def _form(hass, method):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"next_step_id": method}
    )


@pytest.mark.parametrize("discovery_limit", [False, True])
async def test_setup_429_shared_across_flows_and_expires(
    hass, enable_custom_integrations, discovery_limit
):
    session = Mock()
    first = [_rotated("grant"), _response(429)] if discovery_limit else [_response(429)]
    session.request.side_effect = [*first, _response(401, {}), _response(401, {})]
    flows = hass.config_entries.flow
    with (
        patch(
            f"custom_components.{DOMAIN}.config_flow.async_get_clientsession",
            return_value=session,
        ),
        patch(f"custom_components.{DOMAIN}.protocol.cooldown.time") as clock,
        patch(f"custom_components.{DOMAIN}.account_limits.time") as setup_clock,
    ):
        setup_clock.monotonic.side_effect = lambda: clock.monotonic()
        clock.time.return_value = time.time()
        clock.monotonic.return_value = time.monotonic()
        form = await _form(hass, "refresh_token")
        for attempt in range(3):
            if attempt == 2:
                flows.async_abort(form["flow_id"])
                form = await _form(hass, "refresh_token")
            form = await flows.async_configure(
                form["flow_id"], {"refresh_token": " private-input "}
            )
            assert form["errors"]["base"] == "rate_limited"
        assert session.request.call_count == len(first)
        assert "private-input" not in repr(hass.data[DOMAIN]["setup_attempts"])
        other = await flows.async_configure(
            form["flow_id"], {"refresh_token": "unrelated"}
        )
        assert other["errors"]["base"] == "invalid_auth"
        clock.monotonic.return_value += 121
        retry = await flows.async_configure(
            form["flow_id"], {"refresh_token": "private-input"}
        )
        assert retry["errors"]["base"] == "invalid_auth"
        assert session.request.call_count == len(first) + 2
        assert not hass.data[DOMAIN]["setup_attempts"]
        flows.async_abort(form["flow_id"])


async def test_parallel_email_attempts_share_wait_but_other_accounts_can_sign_in(
    hass, enable_custom_integrations
):
    calls = []
    started, release = asyncio.Event(), asyncio.Event()

    async def login(auth, username, password, country):
        calls.append(username)
        if len(calls) == 1:
            started.set()
            await release.wait()
        raise auth.auth_limit.limited(120)

    forms = [await _form(hass, "account") for _ in range(3)]

    async def submit(index, username):
        return await hass.config_entries.flow.async_configure(
            forms[index]["flow_id"],
            {"username": username, "password": "test", "country": "RO"},
        )

    with patch.object(ResideoAuth, "login", new=login):
        first = asyncio.create_task(submit(0, "User@example.test"))
        await asyncio.wait_for(started.wait(), 3)
        second = asyncio.create_task(submit(1, "user@example.test"))
        try:
            other = await asyncio.wait_for(submit(2, "other@example.test"), 3)
        finally:
            release.set()
            results = await asyncio.gather(first, second)
        for result in [*results, other]:
            assert result["errors"]["base"] == "rate_limited"
        assert calls == ["User@example.test", "other@example.test"]
        for form in forms:
            hass.config_entries.flow.async_abort(form["flow_id"])


async def test_browser_setup_wait_survives_new_authorization(
    hass, enable_custom_integrations
):
    session = Mock()
    session.request.return_value = _response(429)
    flows = hass.config_entries.flow
    with patch(
        f"custom_components.{DOMAIN}.config_flow.async_get_clientsession",
        return_value=session,
    ):
        form = await _form(hass, "browser")
        for _ in range(2):
            url = form["description_placeholders"]["login_url"]
            state = parse_qs(urlsplit(url).query)["state"][0]
            callback = (
                REDIRECT_URI + "?" + urlencode({"code": "example", "state": state})
            )
            form = await flows.async_configure(
                form["flow_id"], {"redirect_url": callback}
            )
            assert form["errors"]["base"] == "rate_limited"
        assert session.request.call_count == 1
        assert form["description_placeholders"]["login_url"] == url
        flows.async_abort(form["flow_id"])


async def test_reauth_respects_existing_discovery_wait_before_sending_token(
    hass, enable_custom_integrations
):
    entry = _entry(hass, api_retry_until=time.time() + 120)
    entry.async_start_reauth(hass)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow
    flow_id = flows.async_progress_by_handler(DOMAIN)[0]["flow_id"]
    await flows.async_configure(flow_id, {"next_step_id": "refresh_token"})
    session = Mock()
    with patch(
        f"custom_components.{DOMAIN}.config_flow.async_get_clientsession",
        return_value=session,
    ):
        result = await flows.async_configure(flow_id, {"refresh_token": "separate"})
    assert result["errors"]["base"] == "rate_limited"
    session.request.assert_not_called()
    assert entry.data["token"]["refresh_token"] == "refresh"
    flows.async_abort(flow_id)
