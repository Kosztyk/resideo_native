"""Adversarial cloud responses must preserve HTTP handling without leaking data."""

import json
import time
from unittest.mock import AsyncMock, Mock, patch

import pytest

from custom_components.resideo_native.protocol import NativeClient, ResideoAuth, Token
from custom_components.resideo_native.protocol.errors import (
    CannotConnect,
    CommandError,
    InteractionRequired,
    InvalidResponse,
    RateLimited,
)
from custom_components.resideo_native.protocol.validation_error import (
    schedule_validation_detail,
)


def _client(status, text=""):
    response = AsyncMock(status=status, headers={"Retry-After": "123"})
    response.__aenter__.return_value = response
    response.text.return_value = text
    session = Mock()
    session.request.return_value = response
    auth = ResideoAuth(session, Token("access", "refresh", time.time() + 3600))
    return NativeClient(session, auth), response


async def test_nested_identifiers_and_message_text_never_escape():
    private = "Example bedroom AA:BB:CC:DD:EE:FF 123456 token@home.invalid"
    client, _ = _client(
        400,
        json.dumps(
            {
                "errors": {
                    "priority": {
                        "roomName": "Example bedroom",
                        "mac": "AA:BB:CC:DD:EE:FF",
                    },
                    private: [{"Message": f"Invalid selectedRooms for {private}"}],
                    "request.days[0].periods[1].startTime": [f"required for {private}"],
                },
                "error_description": f"Unsupported fanSwitch {private}",
                "code": 123456,
                "stackTrace": private,
            }
        ),
    )
    with pytest.raises(CommandError) as exc:
        await client._request("PUT", "api/ThermostatSchedule", {})
    assert str(exc.value) == (
        "Resideo rejected the command (HTTP 400): Invalid selectedRooms; "
        "startTime is required; fanSwitch is unsupported"
    )
    client.session.request.assert_called_once()


def test_unrecognized_detail_never_echoes_server_values():
    detail = schedule_validation_detail(
        json.dumps(
            {
                "errors": {
                    "priority": {
                        "roomName": "Example bedroom",
                        "mac": "AA:BB:CC:DD:EE:FF",
                    }
                },
                "message": "Device Jasper-123 at my home",
                "code": 123456,
            }
        )
    )
    assert detail == "No recognized validation message returned"


@pytest.mark.parametrize(
    ("status", "method", "error", "pattern"),
    [
        (503, "GET", CannotConnect, "temporarily unavailable"),
        (503, "PUT", CannotConnect, "temporarily unavailable"),
        (403, "PUT", InteractionRequired, "denied access"),
        (429, "PUT", RateLimited, "limited requests"),
        (400, "PUT", CommandError, "HTTP 400"),
        (404, "GET", InvalidResponse, "HTTP 404"),
        (200, "GET", InvalidResponse, "unreadable"),
        (200, "PUT", InvalidResponse, "delivery may be unknown"),
    ],
)
async def test_invalid_encoding_preserves_http_status_and_never_replays(
    status, method, error, pattern
):
    client, response = _client(status)
    response.text.side_effect = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "private")
    with pytest.raises(error, match=pattern) as exc:
        await client._request(method, "api/ThermostatSchedule")
    assert "private" not in str(exc.value)
    if status in (403, 429, 503):
        response.text.assert_not_awaited()
    if status == 429:
        assert exc.value.retry_after == pytest.approx(123, abs=1)
        with pytest.raises(RateLimited):
            await client._request(method, "api/ThermostatSchedule")
    client.session.request.assert_called_once()


async def test_unreadable_sign_in_response_does_not_replace_credentials():
    client, response = _client(200)
    original = client.auth.token
    response.text.side_effect = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "private")
    with pytest.raises(CannotConnect, match="unreadable sign-in response"):
        await client.auth.access_token(rejected_token="access")
    assert client.auth.token is original
    client.session.request.assert_called_once()


@pytest.mark.parametrize(
    ("status", "path", "error"),
    [
        (400, "api/ThermostatSchedule", CommandError),
        (400, "api/priority", CommandError),
        (200, "api/ThermostatSchedule", InvalidResponse),
    ],
)
async def test_excessive_nesting_does_not_escape_protocol(status, path, error):
    # JSON nesting limits differ between Python builds. Simulate a decoder
    # reaching its limit without requiring a potentially unsafe nesting depth.
    client, _ = _client(status, "[[]]")
    with patch("json.loads", side_effect=RecursionError), pytest.raises(error):
        await client._request("PUT", path, {})
    client.session.request.assert_called_once()
