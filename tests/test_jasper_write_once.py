"""Use real aiohttp connections to count timed heating writes on the wire."""

import logging

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from test_jasper_hold import CLOCK, DEVICE, NOW, boost, jasper

from custom_components.resideo_native.protocol import (
    CannotConnect,
    CommandError,
)


@pytest.mark.usefixtures("local_http_server")
@pytest.mark.parametrize(
    ("action", "outcome"),
    [
        ("boost", "disconnect"),
        ("boost", "unauthorized"),
        ("boost", "malformed"),
        ("preset", "disconnect"),
        ("mode", "disconnect"),
        ("target", "disconnect"),
        ("resume", "disconnect"),
        ("permanent", "disconnect"),
        ("mode", "unauthorized"),
        ("target", "unauthorized"),
        ("resume", "unauthorized"),
    ],
)
async def test_heating_put_is_sent_once(monkeypatch, caplog, action, outcome):
    """Even a disconnect after consuming the body must not replay a PUT."""
    monkeypatch.setattr(CLOCK, lambda: NOW)
    cloud = jasper()
    writes = []
    probes = []
    middleware_methods = []
    token = "private-test-token"
    secret = "private-response-value"
    caplog.set_level(logging.DEBUG, logger="custom_components.resideo_native")

    async def session_middleware(request, handler):
        # HA adds middleware to its shared session. A per-request override can
        # inadvertently drop it, even when redirects have been disabled.
        middleware_methods.append(request.method)
        return await handler(request)

    async def access_token(rejected_token=None):
        if rejected_token is not None:
            cloud.auth.token = object()
        return token

    async def handle(request):
        if request.method == "GET" and request.path == "/api/v4/locations":
            return web.json_response(cloud.payload)
        if request.method == "GET" and request.path == "/probe":
            probes.append(request.method)
            if len(probes) == 1:
                request.transport.close()
            return web.Response()
        writes.append((request.method, request.path, await request.json()))
        if outcome == "disconnect":
            request.transport.close()
            return web.Response()
        if outcome == "unauthorized":
            return web.json_response({"error": secret}, status=401)
        return web.Response(status=200, text="{" + secret)

    cloud.auth.access_token.side_effect = access_token
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", handle)
    async with (
        TestServer(app, host="127.0.0.1") as server,
        aiohttp.ClientSession(middlewares=(session_middleware,)) as session,
    ):
        monkeypatch.setattr(
            "custom_components.resideo_native.protocol.client.BASE_URL",
            str(server.make_url("/")),
        )
        cloud.client.session = session
        target = boost(cloud)
        command = {
            "boost": lambda: cloud.client.set_heating_hold(target),
            "preset": lambda: cloud.client.set_hold(DEVICE, "TemporaryHold"),
            "mode": lambda: cloud.client.set_mode(DEVICE, "Off"),
            "target": lambda: cloud.client.set_temperature(DEVICE, heat=22),
            "resume": lambda: cloud.client.set_hold(DEVICE, "NoHold"),
            "permanent": lambda: cloud.client.set_hold(DEVICE, "PermanentHold"),
        }[action]()
        message = ""
        if outcome == "malformed":
            # A 2xx may still be verified independently via a fresh account GET.
            await command
            assert target.delivery == "accepted"
        else:
            expected = CannotConnect if outcome == "disconnect" else CommandError
            with pytest.raises(expected) as caught:
                await command
            message = str(caught.value)
        if outcome == "disconnect":
            # A different caller using this session must retain aiohttp's GET
            # retry policy and the original session middleware.
            async with session.get(server.make_url("/probe")) as response:
                assert response.status == 200
            assert probes == ["GET", "GET"]
            assert middleware_methods[-2:] == ["GET", "GET"]

    assert len(writes) == 1
    method, path, body = writes[0]
    assert method == "PUT" and f"/devices/{DEVICE}/" in path
    if action in ("boost", "preset"):
        assert path.endswith("/thermostat/HeatSetpoint")
        assert body["thermostatSetpointStatus"] == "HoldUntil"
        assert body["holdUntil"] == ("20:15" if action == "boost" else "08:00")
    assert "PUT" in middleware_methods
    if outcome == "unauthorized":
        cloud.auth.access_token.assert_any_await(rejected_token=token)
    telemetry = cloud.client.telemetry
    transport = telemetry.transport_snapshot()
    if outcome == "disconnect":
        (failure,) = transport["recent_failures"]
        assert failure["method"] == "PUT" and failure["phase"] == "before_headers"
        assert failure["exception"] in {
            "ServerDisconnectedError",
            "ClientOSError",
            "ClientConnectionResetError",
        }
    logs = [
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("custom_components.resideo_native")
    ]
    visible = str((message, logs, telemetry.snapshot(), transport))
    for private in (DEVICE, token, secret, "thermostatSetpoint", path):
        assert private not in visible
