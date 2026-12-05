"""Exercise bounded observability without changing the native request policy."""

import json
import logging
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.resideo_native.protocol import (
    AuthenticationError, CannotConnect, NativeClient, RateLimited,
)


def response(status, payload=None):
    value = AsyncMock(status=status, headers={"Retry-After": "120"})
    value.__aenter__.return_value = value
    value.text.return_value = json.dumps(payload)
    return value


def client():
    auth = Mock(access_token=AsyncMock(return_value="secret-bearer"))
    return NativeClient(Mock(), auth)


async def test_success_and_renewal_are_body_free(caplog):
    c = client()
    c.session.request.side_effect = [response(401), response(200, {"private": "body-secret"})]
    path = "api/v4/locations/private-location/devices/private-device/Schedule"
    with caplog.at_level(logging.DEBUG):
        assert await c._request("GET", path) == {"private": "body-secret"}
    snapshot = c.telemetry.snapshot()
    row = snapshot["http"]["heating_schedule:GET"]
    assert row["responses"] == 2
    assert row["status_counts"] == {"401": 1, "200": 1}
    assert row["last_response_ms"] >= 0
    assert snapshot["events"] == {"authorization_renewal": 1}
    assert c.auth.access_token.await_count == 3
    for secret in ("private-location", "private-device", "secret-bearer", "body-secret"):
        assert secret not in caplog.text
        assert secret not in json.dumps(snapshot)
    # Consumers cannot mutate the live counters.
    snapshot["http"].clear()
    assert c.telemetry.snapshot()["http"]


async def test_429_cooldown_does_not_dispatch_again():
    c = client()
    c.session.request.return_value = response(429)
    for _ in range(2):
        with pytest.raises(RateLimited):
            await c._request("GET", "api/v4/locations")
    assert c.session.request.call_count == 1
    assert c.telemetry.snapshot()["events"] == {"rate_limited": 1, "api_cooldown": 1}


async def test_write_timeout_never_replayed():
    c = client()
    c.session.request.side_effect = TimeoutError("private timeout")
    with pytest.raises(CannotConnect, match="delivery may be unknown"):
        await c._request("PUT", "api/v3/locations/private/ThermostatSchedule", {"private": 1})
    assert c.session.request.call_count == 1
    assert c.telemetry.snapshot()["events"] == {"timeout": 1}


async def test_failed_authorization_is_counted_without_http():
    c = client()
    c.auth.access_token.side_effect = AuthenticationError("private")
    with pytest.raises(AuthenticationError):
        await c._request("GET", "api/v4/locations")
    c.session.request.assert_not_called()
    assert c.telemetry.snapshot() == {"http": {}, "events": {"authorization_unavailable": 1}}
