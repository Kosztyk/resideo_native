"""Offline checks of the Android runtime report request and failure isolation."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock
from uuid import UUID

import aiohttp
import pytest

from custom_components.resideo_native.protocol.client import NativeClient
from custom_components.resideo_native.protocol.errors import (
    AuthenticationError,
    CannotConnect,
    CommandError,
    InvalidResponse,
    RateLimited,
)
from custom_components.resideo_native.protocol.runtime_api import (
    RuntimeHTTPError,
    fetch_runtime,
    valid_runtime_id,
)


@pytest.fixture
def transport():
    auth = Mock(access_token=AsyncMock(return_value="sample-authorization"))
    response = AsyncMock()
    response.status = 200
    response.headers = {}
    response.__aenter__.return_value = response
    session = Mock()
    session.request.return_value = response
    return NativeClient(session, auth), response


@pytest.mark.parametrize(("interval", "count"), [("month", "2"), ("year", "1")])
async def test_native_report_request_and_payload(transport, interval, count):
    client, response = transport
    payload = {
        "data": {"deviceReports": [{"coordinates": [{
            "reportDate": "2026-11-01T00:00:00",
            "timeHeatingInHours": 1.5, "timeHeatingInMinutes": 90,
            "timeCoolingInHours": 0, "timeCoolingInMinutes": 0,
        }]}]},
        "pageInfo": {"hasNextPage": True, "endCursor": "sample-page"},
    }
    response.read.return_value = json.dumps(payload).encode()
    assert await fetch_runtime(client, "sample:internal", interval) == payload
    client.auth.access_token.assert_awaited_once_with()
    client.session.request.assert_called_once()
    args, kwargs = client.session.request.call_args
    assert args == ("GET", "https://api.resideo.com/consumerapi/data/sample%3Ainternal")
    assert kwargs["params"] == {"interval": interval, "first": count, "version": "v2"}
    assert kwargs["headers"]["Authorization"] == "Bearer sample-authorization"
    assert kwargs["headers"]["Ocp-Apim-Subscription-Key"]
    assert UUID(kwargs["headers"]["ActivityId"])
    assert kwargs["allow_redirects"] is False and kwargs["timeout"].total > 0


@pytest.mark.parametrize("value", ["", None, 0, -3, True, " ", "..", "/path", "id?x=1", "a#b", "a%2Fb", "a\nb"])
async def test_invalid_target_never_requests_authorization(transport, value):
    client, _ = transport
    assert not valid_runtime_id(value)
    with pytest.raises(CommandError):
        await fetch_runtime(client, value, "month")
    client.session.request.assert_not_called()
    client.auth.access_token.assert_not_awaited()


async def test_valid_numeric_internal_id_and_empty_report(transport):
    client, response = transport
    assert valid_runtime_id(45) and valid_runtime_id("abc-123_45")
    response.read.return_value = b'{"data":{"deviceReports":[]}}'
    assert await fetch_runtime(client, "45", "month") == {"data": {"deviceReports": []}}
    with pytest.raises(CommandError):
        await fetch_runtime(client, "45", "week")
    client.session.request.assert_called_once()


@pytest.mark.parametrize("status", [301, 307, 401, 403, 404, 500])
async def test_report_denial_does_not_retry_or_invalidate_climate(transport, status):
    client, response = transport
    response.status = status
    response.headers = {"Location": "https://example.invalid/"}
    with pytest.raises(RuntimeHTTPError, match=f"HTTP {status}$") as exc:
        await fetch_runtime(client, "sample", "year")
    assert exc.value.status == status
    response.read.assert_not_awaited()
    client.auth.access_token.assert_awaited_once_with()
    client.session.request.assert_called_once()
    assert client._retry_at == 0


@pytest.mark.parametrize(("header", "expected"), [("360", 360), ("bad", 60), ("inf", 60)])
async def test_report_rate_limit_is_local(transport, header, expected):
    client, response = transport
    response.status = 429
    response.headers = {"Retry-After": header}
    with pytest.raises(RateLimited) as exc:
        await fetch_runtime(client, "sample", "month")
    assert exc.value.retry_after == expected and client._retry_at == 0


@pytest.mark.parametrize("body", [
    b"", b"private-body", b"[]", b'{"data":null}', b'{"data":{"deviceReports":{}}}',
    b'{"data":{"deviceReports":[]},"errors":[{"message":"private-body"}]}',
])
async def test_invalid_response_omits_private_detail(transport, body):
    client, response = transport
    response.read.return_value = body
    with pytest.raises(InvalidResponse) as exc:
        await fetch_runtime(client, "sample", "month")
    assert "private-body" not in str(exc.value)


async def test_transport_and_account_errors_do_not_expose_request_details(transport, caplog):
    client, response = transport
    response.read.side_effect = aiohttp.ClientError("private-url")
    with pytest.raises(CannotConnect) as exc:
        await fetch_runtime(client, "sample", "month")
    assert "private-url" not in str(exc.value)
    assert "runtime_report GET exception=ClientError phase=response_body status=200" in caplog.text
    assert "private" not in caplog.text and "sample" not in caplog.text
    assert client.telemetry.transport_snapshot()["counts"] == {}
    assert client.telemetry.transport_snapshot()["recent_failures"] == []
    client.auth.access_token.side_effect = AuthenticationError("private-auth")
    with pytest.raises(CannotConnect) as exc:
        await fetch_runtime(client, "sample", "month")
    assert "private-auth" not in str(exc.value)
    client.session.request.assert_called_once()


async def test_cancellation_propagates(transport):
    client, response = transport
    response.read.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await fetch_runtime(client, "sample", "month")
