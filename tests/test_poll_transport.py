"""Issue #22. Keep transport recovery bounded, private and separate from writes."""

import asyncio
import json
import logging
import time
from unittest.mock import Mock, patch

import aiohttp
import pytest
from dhw_fixtures import dhw_locations
from test_request_telemetry import client, response

from custom_components.resideo_native.protocol import (
    CannotConnect,
    InvalidResponse,
    NativeClient,
    RateLimited,
    ResideoAuth,
    ResideoError,
    Token,
    telemetry,
)
from custom_components.resideo_native.protocol import client as client_module


def poll_client(*steps):
    c = client()
    c._initialized = True
    c.session.request.side_effect = steps
    return c


def retries(c):
    return c.telemetry.transport_snapshot()["poll_retries"]


def interrupted_body(status=200):
    result = response(status)
    result.text.side_effect = aiohttp.ClientPayloadError("private-body")
    return result


@pytest.mark.parametrize("error", [
    aiohttp.ClientConnectorDNSError(None, OSError(1, "private-host")),
    aiohttp.ClientConnectorError(None, OSError(1, "private-host")),
    aiohttp.ServerDisconnectedError("private-message"),
    aiohttp.ClientConnectionResetError(),
    aiohttp.ClientOSError(),
])
async def test_single_delayed_poll_recovery(error, caplog):
    c = poll_client(error, response(200, dhw_locations()))
    with caplog.at_level(logging.WARNING), patch.object(asyncio, "sleep") as pause:
        assert len(await c.update()) == 2
        pause.assert_awaited_once_with(2.0)
    assert f"locations GET exception={type(error).__name__} phase=before_headers" in caplog.text
    assert "private" not in caplog.text
    assert c.location_generation == 1
    assert not c.awaiting_poll_recovery
    assert [call.args[0] for call in c.session.request.call_args_list] == ["GET", "GET"]
    assert c.telemetry.snapshot()["events"] == {"transport_error": 1}
    assert retries(c) == {"attempted": 1, "succeeded": 1, "failed": 0, "cancelled": 0}
    row, = c.telemetry.transport_snapshot()["recent_failures"]
    assert row["exception"] == type(error).__name__
    assert row["status"] is None and row["phase"] == "before_headers"
    assert row["elapsed_ms"] >= 0 and row["at"].endswith("+00:00")


async def test_incomplete_200_is_not_a_complete_poll(monkeypatch):
    monkeypatch.setattr(client_module, "POLL_RETRY_DELAY", 0)
    c = poll_client(interrupted_body(), response(200, {"unexpected": True}))
    with pytest.raises(InvalidResponse):
        await c.update()
    assert c.telemetry.snapshot()["http"]["locations:GET"]["status_counts"] == {"200": 2}
    row, = c.telemetry.transport_snapshot()["recent_failures"]
    assert row["phase"] == "response_body" and row["status"] == 200
    assert row["exception"] == "ClientPayloadError"
    assert retries(c)["failed"] == 1 and not retries(c)["succeeded"]
    assert c.awaiting_poll_recovery and c.location_generation == 0


@pytest.mark.parametrize("step", [
    response(403), response(408), response(429), response(503), response(200, {}),
    interrupted_body(400), TimeoutError(), aiohttp.SocketTimeoutError(),
    aiohttp.ClientConnectorCertificateError(None, ValueError("private-cert")),
    aiohttp.ClientConnectorSSLError(None, OSError(1, "private-cert")),
    aiohttp.ClientProxyConnectionError(None, OSError(1, "private-proxy")),
    aiohttp.ServerFingerprintMismatch(b"secret", b"secret", "private-host", 443),
    aiohttp.InvalidURL("private-url"), aiohttp.ClientError(),
])
async def test_non_retryable_poll_errors(step):
    c = poll_client(step)
    with pytest.raises(ResideoError):
        await c.update()
    assert c.session.request.call_count == 1
    assert not any(retries(c).values())


async def test_authorization_renewal_does_not_stack_with_recovery():
    c = poll_client(response(401), aiohttp.ServerDisconnectedError())
    with pytest.raises(CannotConnect):
        await c.update()
    assert c.session.request.call_count == 2
    assert c.telemetry.snapshot()["events"] == {"authorization_renewal": 1, "transport_error": 1}
    assert not any(retries(c).values())


@pytest.mark.parametrize("method,path", [
    ("PUT", "private/ThermostatSchedule"), ("POST", "private"),
    ("GET", "private/dhw/schedule"), ("GET", "private/ThermostatSchedule"),
    ("GET", "api/v2/session"), ("GET", "api/v4/locations"),
])
async def test_other_reads_and_mutations_never_retry(method, path):
    c = poll_client(aiohttp.ServerDisconnectedError())
    with pytest.raises(CannotConnect) as error:
        if path == "api/v4/locations":
            await c._read_command_locations(c.begin_location_read())
        else:
            await c._request(method, path, None if method == "GET" else {"private": True})
    assert ("delivery may be unknown" in str(error.value)) == (method != "GET")
    assert c.session.request.call_count == 1
    assert not any(retries(c).values()) and not c.awaiting_poll_recovery


@pytest.mark.parametrize("renewal", [False, True])
async def test_refresh_failure_is_separate_and_never_replayed(renewal, caplog):
    session = Mock()
    token = Token("private-access", "private-refresh", time.time() + (3600 if renewal else 0))
    c = NativeClient(session, ResideoAuth(session, token))
    c._initialized = True
    session.request.side_effect = ([response(401)] if renewal else []) + [interrupted_body()]
    with caplog.at_level(logging.DEBUG), pytest.raises(CannotConnect, match="sign-in"):
        await c.update()
    assert [call.args[0] for call in session.request.call_args_list] == (
        ["GET", "POST"] if renewal else ["POST"]
    )
    assert c.telemetry.snapshot()["events"]["authorization_unavailable"] == 1
    snapshot = c.telemetry.transport_snapshot()
    assert snapshot["counts"] == {"token_refresh:POST:ClientPayloadError": 1}
    assert "token_refresh POST exception=ClientPayloadError phase=response_body status=200" in caplog.text
    assert "private" not in json.dumps(snapshot) + caplog.text
    assert not any(retries(c).values())


async def test_sign_in_and_reload_are_isolated(caplog):
    session = Mock()
    auth = ResideoAuth(session)
    first = NativeClient(session, auth)
    session.request.side_effect = aiohttp.ServerDisconnectedError()
    with pytest.raises(CannotConnect):
        await auth._request(session, "GET", "private-url")
    assert "sign_in GET exception=ServerDisconnectedError" in caplog.text
    assert "private" not in caplog.text
    first.telemetry.set_dhw_identity_enabled(True)
    first.telemetry.dhw_identity({"reason": "unknown"})
    first.telemetry.event("timeout")
    second = NativeClient(session, auth)
    assert first.telemetry.transport_snapshot()["counts"] == {"sign_in:GET:ServerDisconnectedError": 1}
    assert second.telemetry.transport_snapshot()["recent_failures"] == []
    assert second.telemetry.snapshot()["events"] == {}
    assert second.telemetry.dhw_identity_snapshot()["counts"] == {}


def test_transport_warning_throttle_is_per_account_and_failure(monkeypatch, caplog):
    now = 100.0
    monkeypatch.setattr(telemetry, "monotonic", lambda: now)
    caplog.set_level(logging.WARNING)
    first, second = telemetry.RequestTelemetry(), telemetry.RequestTelemetry()
    error = aiohttp.ServerDisconnectedError("private-url")
    first.transport_failure("locations", "GET", error, None, 1)
    now += 899
    first.transport_failure("locations", "GET", error, None, 1)
    assert len(caplog.records) == 1
    first.transport_failure("locations", "GET", error, 200, 1)
    first.transport_failure("locations", "GET", TimeoutError("private"), None, 1)
    first.transport_failure("device_api", "PUT", error, None, 1)
    second.transport_failure("locations", "GET", error, None, 1)
    assert len(caplog.records) == 5
    now += 1
    first.transport_failure("locations", "GET", error, None, 1)
    assert len(caplog.records) == 6
    assert "device_api PUT exception=ServerDisconnectedError" in caplog.text
    assert "exception=TimeoutError" in caplog.text
    assert "private" not in caplog.text
    assert all(record.levelno == logging.WARNING and not record.exc_info for record in caplog.records)
    assert first.transport_snapshot()["counts"]["locations:GET:ServerDisconnectedError"] == 4
    assert len(first.transport_snapshot()["recent_failures"]) == 6


def test_transport_warning_never_logs_unknown_labels_or_exception_details(caplog):
    private = type("private_error", (aiohttp.ClientError,), {})
    observer = telemetry.RequestTelemetry()
    with caplog.at_level(logging.DEBUG):
        observer.transport_failure("private-path", "private-method", private("private-body"), None, 1)
    assert "other other exception=ClientError" in caplog.text
    assert "private" not in caplog.text + json.dumps(observer.transport_snapshot())


async def test_bounded_sanitized_history_and_independent_snapshots(caplog):
    private_class = type("private_exception", (aiohttp.ClientError,), {})
    c = poll_client(aiohttp.ClientOSError(), *[private_class("private-body") for _ in range(50)])
    with caplog.at_level(logging.DEBUG):
        for _ in range(51):
            with pytest.raises(CannotConnect):
                await c._request("GET", "private-location/private-device/dhw/schedule")
    summary = c.telemetry.transport_snapshot()
    assert len(summary["recent_failures"]) == 50
    assert summary["counts"] == {"hot_water_schedule:GET:ClientError": 50,
                                 "hot_water_schedule:GET:ClientOSError": 1}
    assert "private" not in json.dumps(summary) + caplog.text
    summary["recent_failures"][0]["exception"] = "changed"
    summary["poll_retries"]["attempted"] = 99
    assert c.telemetry.transport_snapshot()["recent_failures"][0]["exception"] == "ClientError"
    assert not any(retries(c).values())


@pytest.mark.parametrize("outcome", ["rate_limit", "cancel", "inactive", "superseded"])
async def test_recheck_before_dispatch(outcome):
    c = poll_client(aiohttp.ServerDisconnectedError(), response(200, dhw_locations()))

    async def during_pause(_delay):
        assert c.awaiting_poll_recovery
        if outcome == "cancel":
            raise asyncio.CancelledError
        if outcome == "rate_limit":
            c.api_limit.limited(120)
        if outcome == "inactive":
            c.check_active = Mock(side_effect=CannotConnect("unloaded"))
        if outcome == "superseded":
            await c.update()

    with patch.object(asyncio, "sleep", during_pause):
        if outcome == "superseded":
            assert await c.update() is c.devices
            assert len(c.devices) == 2 and c.location_generation == 2
        else:
            failure = {"rate_limit": RateLimited, "cancel": asyncio.CancelledError,
                       "inactive": CannotConnect}[outcome]
            with pytest.raises(failure):
                await c.update()
    assert c.session.request.call_count == (2 if outcome == "superseded" else 1)
    assert not any(retries(c).values())


async def test_retry_cancellation_propagates(monkeypatch):
    monkeypatch.setattr(client_module, "POLL_RETRY_DELAY", 0)
    c = poll_client(aiohttp.ServerDisconnectedError(), asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await c.update()
    assert retries(c) == {"attempted": 1, "succeeded": 0, "failed": 0, "cancelled": 1}
    assert c.awaiting_poll_recovery
