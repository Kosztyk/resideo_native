"""Exercise real HTTP serialization and protocol behavior without an account."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import socket
import sys
import time
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components/resideo_native"))

from protocol import (
    AuthenticationError,
    CannotConnect,
    CommandError,
    InteractionRequired,
    InvalidResponse,
    NativeClient,
    RateLimited,
    ResideoAuth,
    Token,
)
from protocol import auth as auth_module
from protocol import client as client_module
from protocol.device import parse_locations


def locations():
    """Synthetic data following the APK's Location/StatDevice response models."""
    return [
        {
            "locationID": 123,
            "name": "Test home",
            "devices": [
                {"deviceClass": "LeakDetector", "deviceID": "ignored"},
                {
                    "deviceClass": "Thermostat",
                    "deviceID": "T6-test",
                    "name": "Test thermostat",
                    "deviceType": "Jasper",
                    "deviceModel": "Jasper",
                    "isAlive": True,
                    "displayIndoorHumidity": False,
                    "thermostat": {
                        "units": "Celsius",
                        "indoorTemperature": 69.8,
                        "indoorHumidity": 128,
                        "allowedModes": ["Off", "Heat"],
                        "minHeatSetpoint": 41,
                        "maxHeatSetpoint": 95,
                        "operationStatus": {"mode": "Heat"},
                        "changeableValues": {
                            "mode": "Heat",
                            "heatSetpoint": 71.6,
                            "thermostatSetpointStatus": "NoHold",
                        },
                    },
                },
            ],
        }
    ]


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.auth_codes = {}
        self.refresh_count = 0
        self.failures = {}
        self.cookie_verified = False
        self.opaque_b2c_cookies = False
        self.callback_path = ""
        self.login_redirects = 0
        self.login_redirect_status = 302
        self.login_redirect_target = None
        self.interactive_page = False
        self.credential_reply = None
        self.confirmation_reply = None
        self.payload = locations()
        self.app = web.Application()
        self.app.router.add_route("*", "/{tail:.*}", self.handle)
        self.server = TestServer(self.app, host="localhost")
        await self.server.start_server()
        self.root = str(self.server.make_url("/")).rstrip("/")
        self.authority = self.root + "/lyricprod.onmicrosoft.com"
        self.patches = [
            patch.object(auth_module, "AUTHORITY", self.authority),
            patch.object(client_module, "BASE_URL", self.root + "/"),
        ]
        for p in self.patches:
            p.start()
        self.session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(family=socket.AF_INET)
        )
        self.auth = ResideoAuth(self.session, Token("valid", "refresh-initial", time.time() + 3600))
        self.client = NativeClient(self.session, self.auth)

    async def asyncTearDown(self):
        await self.session.close()
        await self.server.close()
        for p in self.patches:
            p.stop()

    async def handle(self, request):
        body = await request.read()
        self.calls.append((request.method, request.path, dict(request.headers), body))
        status = self.failures.get(request.path)
        if status:
            return web.json_response(
                {"private": "must-not-appear-in-errors"},
                status=status,
                headers={"Retry-After": "120"} if status == 429 else {},
            )
        if request.path.endswith("/authorize"):
            self.auth_codes["state"] = request.query["state"]
            self.auth_codes["challenge"] = request.query["code_challenge"]
            if self.login_redirects or self.login_redirect_target:
                response = web.Response(
                    status=self.login_redirect_status,
                    headers={"Location": self.login_redirect_target or "/signin/1"},
                )
                response.set_cookie("pre-login", "redirect-cookie")
                return response
            return self.login_page()
        if request.path.startswith("/signin/"):
            if request.cookies.get("pre-login") != "redirect-cookie":
                return web.Response(status=403)
            index = int(request.path.rsplit("/", 1)[-1])
            if index < self.login_redirects:
                return web.Response(
                    status=self.login_redirect_status,
                    headers={"Location": f"/signin/{index + 1}"},
                )
            return self.login_page()
        if self.opaque_b2c_cookies and request.path.endswith(("/SelfAsserted", "/confirmed")):
            # B2C rejects quoting added to its unquoted, padded cookie values.
            raw_cookies = request.headers.get("Cookie", "").split("; ")
            if not all(
                pair in raw_cookies
                for pair in (
                    "x-ms-cpim-trans=eyJ0cmFucyI6InRlc3QifQ==",
                    "x-ms-cpim-cache|test_0=YWJjL2RlZis/==",
                )
            ):
                return web.Response(status=400, text="Bad Request", content_type="text/html")
        if request.path.endswith("/SelfAsserted"):
            self.cookie_verified = request.cookies.get("x-ms-cpim-csrf") == "cookie-test"
            if not self.cookie_verified or request.headers.get("X-CSRF-TOKEN") != "csrf-test":
                return web.json_response({"status": "400"})
            form = parse_qs(body.decode())
            if form.get("password") != ["correct-password"]:
                return web.json_response(
                    {"status": "400", "message": "Incorrect password for private@example.test"}
                )
            if self.credential_reply is not None:
                if isinstance(self.credential_reply, dict):
                    return web.json_response(self.credential_reply)
                return web.Response(text=self.credential_reply)
            return web.json_response({"status": "200"})
        if request.path.endswith("/confirmed"):
            if self.confirmation_reply is not None:
                return web.Response(text=self.confirmation_reply)
            location = (
                auth_module.REDIRECT_URI
                + self.callback_path
                + "?"
                + urlencode({"code": "one-time-code", "state": self.auth_codes["state"]})
            )
            return web.Response(status=302, headers={"Location": location})
        if request.path.endswith("/token"):
            form = parse_qs(body.decode())
            if form["grant_type"] == ["authorization_code"]:
                verifier = form["code_verifier"][0]
                challenge = (
                    base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                    .decode()
                    .rstrip("=")
                )
                if challenge != self.auth_codes["challenge"]:
                    return web.json_response({"error": "invalid_grant"}, status=400)
            else:
                self.refresh_count += 1
            return web.json_response(
                {
                    "access_token": "valid",
                    "refresh_token": f"rotated-{self.refresh_count}",
                    "expires_in": 3600,
                }
            )
        if request.headers.get("Authorization") != "Bearer valid":
            return web.json_response({"error": "expired"}, status=401)
        if request.path == "/api/v2/session":
            return web.json_response(
                {
                    "user": {"userID": 456, "username": "private@example.test"},
                    "bodytoken": "not-to-be-logged",
                }
            )
        if request.path == "/api/v4/locations":
            return web.json_response(self.payload)
        if request.method in ("PUT", "POST") and request.path.startswith("/api/"):
            return web.Response(status=204)
        return web.Response(status=404)

    def login_page(self):
        if self.interactive_page:
            return web.Response(text="<html>Complete account verification</html>")
        settings = {
            "hosts": {
                "tenant": "/lyricprod.onmicrosoft.com/B2C_1A_SignIn_Mob_HH",
                "policy": "B2C_1A_SignIn_Mob_HH",
            },
            "csrf": "csrf-test",
            "transId": "StateProperties=test",
            "api": "CombinedSigninAndSignup",
        }
        response = web.Response(
            text="<html><script>var SETTINGS = " + json.dumps(settings) + ";</script></html>"
        )
        response.set_cookie("x-ms-cpim-csrf", "cookie-test")
        if self.opaque_b2c_cookies:
            # Raw Set-Cookie headers model the production service. set_cookie()
            # would itself quote the value and hide the client-side regression.
            response.headers.add(
                "Set-Cookie", "x-ms-cpim-trans=eyJ0cmFucyI6InRlc3QifQ==; Path=/; HttpOnly"
            )
            response.headers.add(
                "Set-Cookie", "x-ms-cpim-cache|test_0=YWJjL2RlZis/==; Path=/; HttpOnly"
            )
        return response

    async def test_full_hosted_login_keeps_csrf_cookie_and_pkce(self):
        auth = ResideoAuth(self.session)
        token = await auth.login("private@example.test", "correct-password", "RO")
        self.assertTrue(self.cookie_verified)
        self.assertEqual(token.access_token, "valid")
        self.assertFalse(hasattr(auth, "password"))
        posts = [call for call in self.calls if call[0] == "POST"]
        self.assertEqual(len(posts), 2)
        self.assertNotIn("client_secret", posts[-1][3].decode())

    async def test_hosted_login_preserves_unquoted_b2c_cookie_values(self):
        self.opaque_b2c_cookies = True
        self.login_redirects = 1
        auth = ResideoAuth(self.session)
        token = await auth.login("private@example.test", "correct-password", "RO")
        self.assertEqual(token.access_token, "valid")
        self.assertIn("stage=complete, reason=none", auth.login_diagnostic())
        token_call = self.calls[-1]
        self.assertTrue(token_call[1].endswith("/token"))
        self.assertNotIn("Cookie", token_call[2])
        self.assertEqual(len([call for call in self.calls if call[0] == "POST"]), 2)

    async def test_bad_password_is_not_retried_or_exposed(self):
        auth = ResideoAuth(self.session)
        with self.assertRaises(AuthenticationError) as error:
            await auth.login("private@example.test", "bad-password")
        self.assertNotIn("private@example.test", str(error.exception))
        self.assertNotIn("bad-password", str(error.exception))
        self.assertEqual(len([x for x in self.calls if x[1].endswith("/SelfAsserted")]), 1)

    async def test_hosted_login_follows_initial_redirects_and_keeps_cookies(self):
        self.login_redirects = 2
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                self.calls.clear()
                self.login_redirect_status = status
                auth = ResideoAuth(self.session)
                token = await auth.login("private@example.test", "correct-password", "RO")
                self.assertEqual(token.access_token, "valid")
                self.assertTrue(self.cookie_verified)
                self.assertEqual(
                    [x[1] for x in self.calls[:3]],
                    ["/lyricprod.onmicrosoft.com/oauth2/v2.0/authorize", "/signin/1", "/signin/2"],
                )
                self.assertEqual(len([x for x in self.calls if x[0] == "POST"]), 2)
                self.assertNotIn("pre-login", self.calls[-1][2].get("Cookie", ""))

    async def test_hosted_login_rejects_initial_redirect_to_another_origin(self):
        for target in (
            "https://unexpected.example.test/signin",
            self.root.replace("localhost", "127.0.0.1") + "/signin/1",
            self.root.replace("http://", "http://user:secret@") + "/signin/1",
            auth_module.REDIRECT_URI + "?state=unexpected&code=unexpected",
        ):
            with self.subTest(target_shape=urlsplit(target).path):
                self.calls.clear()
                self.login_redirect_target = target
                with self.assertRaises(InvalidResponse):
                    await ResideoAuth(self.session).login(
                        "private@example.test", "correct-password"
                    )
                self.assertEqual(len(self.calls), 1)
                self.assertFalse(any(x[0] == "POST" for x in self.calls))

    async def test_hosted_login_bounds_initial_redirect_loops(self):
        self.login_redirects = 20
        with self.assertRaises(InteractionRequired):
            await ResideoAuth(self.session).login("private@example.test", "correct-password")
        self.assertEqual(len(self.calls), 8)
        self.assertFalse(any(x[0] == "POST" for x in self.calls))

    async def test_interactive_page_after_redirects_still_requires_browser(self):
        self.login_redirects = 2
        self.interactive_page = True
        with self.assertRaises(InteractionRequired):
            await ResideoAuth(self.session).login("private@example.test", "correct-password")
        self.assertEqual(len(self.calls), 3)
        self.assertFalse(any(x[0] == "POST" for x in self.calls))

    async def test_initial_redirect_service_errors_do_not_become_browser_prompts(self):
        self.login_redirects = 1
        for status, error in ((429, RateLimited), (503, CannotConnect)):
            with self.subTest(status=status):
                self.calls.clear()
                self.failures["/signin/1"] = status
                auth = ResideoAuth(self.session)
                with self.assertRaises(error):
                    await auth.login("private@example.test", "correct-password")
                self.assertEqual(len(self.calls), 2)
                self.assertFalse(any(x[0] == "POST" for x in self.calls))

    async def test_login_diagnostic_identifies_each_fallback_without_response_data(self):
        private = "private@example.test private-password private-response-token"
        cases = [
            ({"interactive_page": True}, "authorization_page", "unsupported_login_page"),
            (
                {"credential_reply": "<html>" + private + "</html>"},
                "submit_credentials",
                "credential_response_not_json",
            ),
            (
                {"credential_reply": {"status": "400", "message": "Verify " + private}},
                "submit_credentials",
                "server_requested_interaction",
            ),
            (
                {"confirmation_reply": "<html>" + private + "</html>"},
                "confirm_sign_in",
                "confirmation_not_redirect",
            ),
        ]
        for overrides, stage, reason in cases:
            with self.subTest(stage=stage, reason=reason):
                self.interactive_page = False
                self.credential_reply = self.confirmation_reply = None
                for key, value in overrides.items():
                    setattr(self, key, value)
                auth = ResideoAuth(self.session)
                with self.assertRaises(InteractionRequired):
                    await auth.login("private@example.test", "correct-password")
                diagnostic = auth.login_diagnostic()
                self.assertIn("stage=" + stage, diagnostic)
                self.assertIn("reason=" + reason, diagnostic)
                self.assertIn("http=200", diagnostic)
                for secret in private.split() + ["correct-password", "csrf-test", "one-time-code"]:
                    self.assertNotIn(secret, diagnostic)

    async def test_login_diagnostic_resets_after_a_successful_retry(self):
        auth = ResideoAuth(self.session)
        self.credential_reply = "<html>Unsupported sign-in response</html>"
        with self.assertRaises(InteractionRequired):
            await auth.login("private@example.test", "correct-password")
        self.credential_reply = None
        token = await auth.login("private@example.test", "correct-password")
        self.assertIn("stage=complete, reason=none", auth.login_diagnostic())
        self.assertNotIn(token.refresh_token, auth.login_diagnostic())

    async def test_hosted_login_accepts_browser_normalized_callback_slash(self):
        self.callback_path = "/"
        token = await ResideoAuth(self.session).login("private@example.test", "correct-password")
        self.assertEqual(token.access_token, "valid")
        grant = parse_qs(self.calls[-1][3].decode())
        self.assertEqual(grant["redirect_uri"], [auth_module.REDIRECT_URI])

    async def test_browser_callback_accepts_both_paths_and_preserves_pkce(self):
        for path in ("", "/"):
            with self.subTest(path=path):
                authorization = ResideoAuth.new_authorization()
                query = parse_qs(urlsplit(authorization["url"]).query)
                self.auth_codes["challenge"] = query["code_challenge"][0]
                callback = (
                    auth_module.REDIRECT_URI
                    + path
                    + "?"
                    + urlencode(
                        {"state": authorization["state"], "code": "opaque-code+with/symbols_-."}
                    )
                )
                token = await self.auth.exchange_callback(callback, authorization)
                self.assertEqual(token.access_token, "valid")
                grant = parse_qs(self.calls[-1][3].decode())
                self.assertEqual(grant["code"], ["opaque-code+with/symbols_-."])
                self.assertEqual(grant["code_verifier"], [authorization["verifier"]])
                self.assertEqual(grant["redirect_uri"], [auth_module.REDIRECT_URI])

    async def test_browser_callback_requires_matching_state_and_redirect(self):
        authorization = ResideoAuth.new_authorization()
        query = "?" + urlencode({"code": "synthetic-code", "state": authorization["state"]})
        for callback in [
            auth_module.REDIRECT_URI + "?code=stolen&state=wrong",
            "https://evil.test?code=x&state=x",
            auth_module.REDIRECT_URI + "/unexpected" + query,
            auth_module.REDIRECT_URI + "//" + query,
            auth_module.REDIRECT_URI + query + "#unexpected",
            auth_module.REDIRECT_URI + query + "&state=",
            auth_module.REDIRECT_URI + query + "&code=",
            auth_module.REDIRECT_URI + "?code=x&state=\u021b",
            "https://[",
        ]:
            with (
                self.subTest(callback_shape=callback.split("?")[0]),
                self.assertRaises(AuthenticationError),
            ):
                await self.auth.exchange_callback(callback, authorization)
        self.assertFalse(self.calls)

    async def test_browser_callback_with_wrong_verifier_is_rejected(self):
        authorization = ResideoAuth.new_authorization()
        self.auth_codes["challenge"] = "different-challenge"
        callback = (
            auth_module.REDIRECT_URI
            + "/?"
            + urlencode({"state": authorization["state"], "code": "synthetic-code"})
        )
        with self.assertRaises(AuthenticationError):
            await self.auth.exchange_callback(callback, authorization)
        self.assertEqual(len(self.calls), 1)

    async def test_current_b2c_settings_and_malicious_settings(self):
        good = {
            "hosts": {
                "tenant": "/lyricprod.onmicrosoft.com/B2C_1A_SignIn_Mob_HH",
                "policy": "B2C_1A_SignIn_Mob_HH",
            },
            "csrf": "x",
            "transId": "x",
            "api": "CombinedSigninAndSignup",
        }
        self.assertEqual(ResideoAuth.read_settings("var SETTINGS = " + json.dumps(good)), good)
        good["hosts"]["tenant"] = "//evil.test"
        with self.assertRaises(InteractionRequired):
            ResideoAuth.read_settings("var SETTINGS = " + json.dumps(good))

    async def test_session_then_discovery_and_units(self):
        devices = await self.client.update()
        self.assertEqual(list(devices), ["T6-test"])
        self.assertEqual(devices["T6-test"].unit, "Celsius")
        self.assertEqual(devices["T6-test"].current_temperature, 21)
        self.assertEqual(devices["T6-test"].temperature_limits("heat"), (5, 35))
        self.assertIsNone(devices["T6-test"].humidity)
        self.assertEqual(self.client.account_id, "456")
        self.assertEqual([x[1] for x in self.calls], ["/api/v2/session", "/api/v4/locations"])
        self.assertEqual(self.calls[-1][2]["AppVer"], "6.21.1")
        self.assertEqual(
            self.calls[-1][2]["Ocp-Apim-Subscription-Key"], "8c9485374bab4b1aa4b3555ac2f032c4"
        )

    async def test_concurrent_expired_tokens_refresh_only_once(self):
        changes = []
        self.auth.on_token = changes.append
        self.auth.token.expires_at = 0
        tokens = await asyncio.gather(*(self.auth.access_token() for _ in range(8)))
        self.assertEqual(tokens, ["valid"] * 8)
        self.assertEqual(self.refresh_count, 1)
        self.assertEqual(changes[0].refresh_token, "rotated-1")

    async def test_http_401_refreshes_once_then_retries(self):
        self.auth.token.access_token = "expired"
        await self.client.update()
        self.assertEqual(self.refresh_count, 1)
        self.assertEqual(len([x for x in self.calls if x[1] == "/api/v2/session"]), 2)

    async def test_permanent_401_does_not_loop(self):
        self.failures["/api/v2/session"] = 401
        with self.assertRaises(AuthenticationError):
            await self.client.update()
        self.assertEqual(self.refresh_count, 1)
        self.assertEqual(len([x for x in self.calls if x[1] == "/api/v2/session"]), 2)

    async def test_429_prevents_repeated_requests(self):
        self.failures["/api/v2/session"] = 429
        for _ in range(3):
            with self.assertRaises(RateLimited):
                await self.client.update()
        self.assertEqual(len(self.calls), 1)

    async def test_invalid_locations_does_not_become_successful_empty_account(self):
        self.payload = {"unexpected": "shape"}
        with self.assertRaises(InvalidResponse):
            await self.client.update()

    async def test_setpoint_mode_and_schedule_match_apk_routes(self):
        await self.client.update()
        await self.client.set_temperature("T6-test", heat=22.5)
        method, path, _, data = self.calls[-1]
        self.assertEqual(
            (method, path), ("PUT", "/api/v2/locations/123/devices/T6-test/thermostat/HeatSetpoint")
        )
        self.assertEqual(
            json.loads(data),
            {
                "thermostatSetpoint": 72.5,
                "thermostatSetpointStatus": "TemporaryHold",
                "unit": "Celsius",
            },
        )
        await self.client.set_mode("T6-test", "Off")
        self.assertEqual(json.loads(self.calls[-1][3]), {"thermostatMode": "Off"})
        self.assertEqual(self.calls[-1][1], "/api/locations/123/devices/T6-test/thermostat/Mode")
        await self.client.set_hold("T6-test", "NoHold")
        self.assertEqual(json.loads(self.calls[-1][3]), {"Status": "NoHold"})

    async def test_jasper_fan_write_is_isolated_from_hvac_and_holds(self):
        raw = self.payload[0]["devices"][1]
        raw["settings"] = {"fan": {"allowedModes": ["Auto", "On", "Circulate"],
                                      "changeableValues": {"mode": "Auto"}}}
        raw["scheduleStatus"] = "Resume"
        values = raw["thermostat"]["changeableValues"]
        values.update(heatSetpoint=71, coolSetpoint=77, autoChangeoverActive=True,
                      holdUntil="22:00:00", nextPeriodTime="23:00:00")
        for hold in ("PermanentHold", "TemporaryHold", "HoldUntil", "NoHold"):
            values["thermostatSetpointStatus"] = hold
            await self.client.update()
            before = deepcopy(self.client.devices["T6-test"].raw)
            for mode in ("On", "Circulate", "Auto"):
                baseline = len(self.calls)
                await self.client.set_fan_mode("T6-test", mode)
                self.assertEqual(len(self.calls), baseline + 1)
                method, path, _, body = self.calls[-1]
                self.assertEqual((method, path), ("POST", "/api/v2/locations/123/devices/T6-test/fan/changeableValues"))
                self.assertEqual(json.loads(body), {"mode": mode})
                self.assertEqual(self.client.devices["T6-test"].raw, before)

    def _flycatcher_fan(self):
        """Cache a T9 alongside Jasper. Subsequent changes simulate fresh cloud state."""
        raw = deepcopy(self.payload[0]["devices"][1])
        raw.update(
            deviceID="T9-test", deviceType="FlyCatcher", deviceModel="FlyCatcher",
            scheduleStatus="Resume", scheduleType={"scheduleType": "Timed"},
            settings={"fan": {
                "allowedModes": ["On", "Auto", "Circulate"],
                "changeableValues": {"mode": "Auto"},
            }},
        )
        raw["thermostat"]["changeableValues"].update(
            thermostatSetpointStatus="NoHold", nextPeriodTime="06:05:00",
        )
        self.payload[0]["devices"].append(raw)
        self.client.devices = parse_locations(deepcopy(self.payload))
        return raw

    async def test_flycatcher_fan_posts_only_app_hold_fields_from_fresh_state(self):
        from protocol.rooms import parse_room_priority

        raw = self._flycatcher_fan()
        device = self.client.devices["T9-test"]
        device.room_priority = parse_room_priority({
            "status": "NoHold",
            "currentPriority": {"priorityType": "PickARoom", "selectedRooms": [1],
                                "rooms": [{"id": 1, "roomName": "Office"}]},
        })
        self.assertEqual(device.room_priority.selected_rooms, (1,))
        before = deepcopy(self.client.devices)
        values = raw["thermostat"]["changeableValues"]
        raw["vacationHold"] = {"enabled": False}
        permanent = {"HoldStatus": "PermanentHold"}
        temporary = {"HoldStatus": "TemporaryHold"}
        next_period = {"HoldStatus": "HoldUntil", "HoldUntil": "06:05"}
        for schedule, status, hold, expiry, mode, expected in (
            ("Timed", "Resume", "NoHold", None, "On", next_period),
            ("Timed", "Resume", "TemporaryHold", "12:30:00", "Auto", next_period),
            ("Timed", "Resume", "HoldUntil", "00:00:00", "Circulate",
             {"HoldStatus": "HoldUntil", "HoldUntil": "00:00"}),
            ("Timed", "Resume", "HoldUntil", "22:45", "On",
             {"HoldStatus": "HoldUntil", "HoldUntil": "22:45"}),
            ("Timed", "Resume", "PermanentHold", None, "Auto", permanent),
            ("Timed", "Pause", "NoHold", None, "Circulate", permanent),
            ("None", "Resume", "NoHold", None, "Auto", permanent),
            ("Geofence", "Resume", "NoHold", None, "Circulate", temporary),
            ("Geofence", "Resume", "PermanentHold", None, "On", temporary),
        ):
            with self.subTest(schedule=schedule, status=status, hold=hold, expiry=expiry):
                raw["scheduleStatus"] = status
                raw["scheduleType"]["scheduleType"] = schedule
                values.update(thermostatSetpointStatus=hold, holdUntil=expiry)
                self.calls.clear()
                await self.client.set_fan_mode("T9-test", mode)
                self.assertEqual([(m, p) for m, p, _, _ in self.calls], [
                    ("GET", "/api/v4/locations"),
                    ("POST", "/api/v2/locations/123/devices/T9-test/fan/changeableValues"),
                ])
                self.assertEqual(json.loads(self.calls[-1][3]), {"mode": mode, **expected})
                self.assertEqual(self.client.devices, before)
                # The next case exercises a genuine change from this selection.
                raw["settings"]["fan"]["changeableValues"]["mode"] = mode

    async def test_flycatcher_fan_same_selection_never_changes_hold(self):
        raw = self._flycatcher_fan()
        # The cached value can lag a wall or app change. Only the fresh GET counts.
        self.client.devices["T9-test"].fan_settings["changeableValues"]["mode"] = "On"
        for schedule, hold in (
            ("Timed", "NoHold"), ("Geofence", "PermanentHold"), ("Timed", "HoldUntil")
        ):
            with self.subTest(schedule=schedule, hold=hold):
                raw["scheduleType"]["scheduleType"] = schedule
                raw["thermostat"]["changeableValues"]["thermostatSetpointStatus"] = hold
                self.calls.clear()
                await self.client.set_fan_mode("T9-test", "Auto")
                self.assertEqual([(m, p) for m, p, _, _ in self.calls],
                                 [("GET", "/api/v4/locations")])

    async def test_flycatcher_fan_fresh_difference_wins_over_matching_cache(self):
        raw = self._flycatcher_fan()
        raw["settings"]["fan"]["changeableValues"]["mode"] = "On"
        await self.client.set_fan_mode("T9-test", "Auto")
        self.assertEqual([m for m, *_ in self.calls], ["GET", "POST"])

    async def test_flycatcher_fan_unknown_current_mode_cannot_safely_change_hold(self):
        raw = self._flycatcher_fan()
        raw["settings"]["fan"].pop("changeableValues")
        with self.assertRaises(CommandError):
            await self.client.set_fan_mode("T9-test", "Auto")
        self.assertEqual([m for m, *_ in self.calls], ["GET"])

    async def test_flycatcher_fan_duplicate_pending_and_rapid_reversal(self):
        raw = self._flycatcher_fan()
        await self.client.set_fan_mode("T9-test", "On")
        await self.client.set_fan_mode("T9-test", "On")
        self.assertEqual([m for m, *_ in self.calls], ["GET", "POST", "GET"])
        self.calls.clear()

        async def expose_prior_change(delay):
            self.assertFalse(self.client._command_lock.locked())
            raw["settings"]["fan"]["changeableValues"]["mode"] = "On"
            raw["thermostat"]["changeableValues"]["thermostatSetpointStatus"] = "PermanentHold"

        with patch.object(client_module, "asyncio", wraps=asyncio) as local_asyncio:
            local_asyncio.sleep.side_effect = expose_prior_change
            await self.client.set_fan_mode("T9-test", "Auto")
        self.assertEqual([m for m, *_ in self.calls], ["GET", "GET", "POST"])
        self.assertEqual(json.loads(self.calls[-1][3]), {
            "mode": "Auto", "HoldStatus": "PermanentHold",
        })

    async def test_flycatcher_fan_stale_reversal_fails_without_hold_write(self):
        self._flycatcher_fan()
        await self.client.set_fan_mode("T9-test", "On")
        self.calls.clear()
        with (
            patch.object(client_module, "_FAN_RECHECK_DELAYS", (0, 0)),
            self.assertRaisesRegex(CommandError, "unconfirmed"),
        ):
            await self.client.set_fan_mode("T9-test", "Auto")
        self.assertEqual([m for m, *_ in self.calls], ["GET"] * 3)

    async def test_flycatcher_fan_can_retry_after_expired_or_failed_request(self):
        self._flycatcher_fan()
        path = "/api/v2/locations/123/devices/T9-test/fan/changeableValues"
        self.failures[path] = 400
        with self.assertRaises(CommandError):
            await self.client.set_fan_mode("T9-test", "On")
        self.failures.clear()
        with patch.object(client_module, "_FAN_PENDING_SECONDS", 0):
            await self.client.set_fan_mode("T9-test", "On")
        await self.client.set_fan_mode("T9-test", "On")
        self.assertEqual([m for m, *_ in self.calls], ["GET", "POST"] * 3)

    async def test_flycatcher_fan_expiry_during_reversal_cannot_confirm_stale_auto(self):
        self._flycatcher_fan()
        with (
            patch.object(client_module, "time", wraps=time) as clock,
            patch.object(client_module, "asyncio", wraps=asyncio) as local_asyncio,
            patch.object(self.client, "_update_flycatcher_rooms"),
        ):
            for poll in (False, True):
                with self.subTest(poll_clears_expired_request=poll):
                    clock.monotonic.return_value = 0
                    await self.client.set_fan_mode("T9-test", "On")
                    self.calls.clear()
                    clock.monotonic.return_value = 12

                    async def advance(delay, *, run_poll=poll):
                        clock.monotonic.return_value += delay
                        if run_poll and clock.monotonic.return_value >= 30:
                            await self.client.update()

                    local_asyncio.sleep.side_effect = advance
                    with self.assertRaisesRegex(CommandError, "unconfirmed"):
                        await self.client.set_fan_mode("T9-test", "Auto")
                    self.assertEqual(clock.monotonic.return_value, 34)
                    self.assertTrue(all(m == "GET" for m, *_ in self.calls))
                    # A separate command starts after expiry and can safely
                    # accept the freshly reported Auto without another write.
                    self.calls.clear()
                    await self.client.set_fan_mode("T9-test", "Auto")
                    self.assertEqual([m for m, *_ in self.calls], ["GET"])

    async def test_flycatcher_fan_poll_ack_allows_subsequent_external_changes(self):
        raw = self._flycatcher_fan()
        await self.client.set_fan_mode("T9-test", "On")
        raw["settings"]["fan"]["changeableValues"]["mode"] = "On"
        with patch.object(self.client, "_update_flycatcher_rooms"):
            await self.client.update()
        raw["settings"]["fan"]["changeableValues"]["mode"] = "Auto"
        self.calls.clear()
        await self.client.set_fan_mode("T9-test", "On")
        self.assertEqual([m for m, *_ in self.calls], ["GET", "POST"])

    async def test_flycatcher_fan_overlapping_poll_does_not_hide_reversal(self):
        raw = self._flycatcher_fan()
        await self.client.set_fan_mode("T9-test", "On")
        original = self.client._request
        first = True

        async def delayed_get(method, path, *args, **kwargs):
            nonlocal first
            response = await original(method, path, *args, **kwargs)
            if first:
                first = False
                # A separate poll confirms On while the reversal's old Auto
                # response is in flight. The reversal still needs a fresh read.
                raw["settings"]["fan"]["changeableValues"]["mode"] = "On"
                await self.client.update()
            return response

        with (
            patch.object(client_module, "_FAN_RECHECK_DELAYS", (0,)),
            patch.object(self.client, "_update_flycatcher_rooms"),
            patch.object(self.client, "_request", delayed_get),
        ):
            await self.client.set_fan_mode("T9-test", "Auto")
        self.assertEqual(
            [json.loads(body)["mode"] for m, _, _, body in self.calls if m == "POST"],
            ["On", "Auto"],
        )

    async def test_flycatcher_fan_uses_schedule_alias_and_latest_state_inside_lock(self):
        raw = self._flycatcher_fan()
        raw["schedule"] = raw.pop("scheduleType")
        async with self.client._command_lock:
            pending = asyncio.create_task(self.client.set_fan_mode("T9-test", "On"))
            await asyncio.sleep(0)
            self.assertFalse(self.calls)
            raw["thermostat"]["changeableValues"].update(
                thermostatSetpointStatus="HoldUntil", holdUntil="7:02",
            )
        await pending
        self.assertEqual(json.loads(self.calls[-1][3]), {
            "mode": "On", "HoldStatus": "HoldUntil", "HoldUntil": "07:02",
        })

    async def test_flycatcher_fan_rejects_unsafe_fresh_state_without_post(self):
        raw = self._flycatcher_fan()
        baseline = deepcopy(raw)
        for overrides, changes in (
            ({"deviceType": "Jasper", "deviceModel": "Jasper"}, {}),
            ({"deviceType": "Storm"}, {}),
            ({"deviceID": "other"}, {}),
            ({"isAlive": False}, {}),
            ({"isAlive": "false"}, {}),
            ({"isAlive": 0}, {}),
            ({"isAlive": None}, {}),
            ({"settings": {"fan": {"allowedModes": ["Auto"]}}}, {}),
            ({"vacationHold": {"enabled": True}}, {}),
            ({"vacationHold": {"enabled": "false"}}, {}),
            ({}, {"thermostatSetpointStatus": "VacationHold"}),
            ({"scheduleStatus": "Pause"}, {"thermostatSetpointStatus": "VacationHold"}),
            ({}, {"thermostatSetpointStatus": "Unknown"}),
            ({"scheduleStatus": None}, {}),
            ({"schedule": {"scheduleType": "Geofence"}}, {}),
            ({"scheduleType": {"scheduleType": "FutureRoutine"}}, {}),
            ({"scheduleType": None}, {}),
            ({}, {"nextPeriodTime": None}),
            ({}, {"nextPeriodTime": "24:00:00"}),
            ({}, {"nextPeriodTime": ["10:00"]}),
            ({}, {"thermostatSetpointStatus": "HoldUntil", "holdUntil": None}),
            ({}, {"thermostatSetpointStatus": "HoldUntil", "holdUntil": "01:60"}),
        ):
            with self.subTest(overrides=overrides, changes=changes):
                raw.clear()
                raw.update(deepcopy(baseline))
                # Each case starts with a confirmed original device. A rejected
                # target now blocks further commands until fresh discovery.
                await self.client.update()
                raw.update(overrides)
                raw["thermostat"]["changeableValues"].update(changes)
                self.calls.clear()
                with self.assertRaises(CommandError):
                    await self.client.set_fan_mode("T9-test", "On")
                self.assertEqual([(m, p) for m, p, _, _ in self.calls],
                                 [("GET", "/api/v4/locations")])

    async def test_flycatcher_fan_rejects_changed_location_without_rerouting(self):
        self._flycatcher_fan()
        self.payload[0]["locationID"] = 999
        with self.assertRaises(CommandError):
            await self.client.set_fan_mode("T9-test", "On")
        self.assertEqual([(m, p) for m, p, _, _ in self.calls],
                         [("GET", "/api/v4/locations")])

    async def test_flycatcher_fan_rejects_off_and_never_falls_back_after_http_errors(self):
        self._flycatcher_fan()
        for unsupported in ("Off", "FollowSchedule"):
            with self.assertRaises(CommandError):
                await self.client.set_fan_mode("T9-test", unsupported)
        self.assertFalse(self.calls)
        locations_path = "/api/v4/locations"
        fan_path = "/api/v2/locations/123/devices/T9-test/fan/changeableValues"
        self.failures[fan_path] = 400
        with self.assertRaises(CommandError):
            await self.client.set_fan_mode("T9-test", "On")
        self.assertEqual([(m, p) for m, p, _, _ in self.calls],
                         [("GET", locations_path), ("POST", fan_path)])
        self.calls.clear()
        self.failures.clear()
        self.failures[locations_path] = 429
        for _ in range(2):
            with self.assertRaises(RateLimited):
                await self.client.set_fan_mode("T9-test", "On")
        self.assertEqual([(m, p) for m, p, _, _ in self.calls], [("GET", locations_path)])

    async def test_fan_rejects_unsupported_modes_models_offline_and_removed_device(self):
        raw = self.payload[0]["devices"][1]
        raw["settings"] = {"fan": {"allowedModes": ["Auto", "On", "FollowSchedule"]}}
        await self.client.update()
        device = self.client.devices["T6-test"]
        baseline = len(self.calls)
        for mode in ("Circulate", "FollowSchedule", "on", "Unknown", None):
            with self.assertRaises(CommandError):
                await self.client.set_fan_mode("T6-test", mode)
        for model in ("FlyCatcher", "Storm", "Houdini", "Blackbeard", "UnverifiedFamily"):
            device.raw["deviceType"] = model
            with self.assertRaises(CommandError):
                await self.client.set_fan_mode("T6-test", "On")
        device.raw["deviceType"] = "Jasper"
        device.raw["isAlive"] = False
        with self.assertRaises(CommandError):
            await self.client.set_fan_mode("T6-test", "On")
        device.raw["isAlive"] = True
        device.raw.pop("settings")
        with self.assertRaises(CommandError):
            await self.client.set_fan_mode("T6-test", "On")
        with self.assertRaises(CommandError):
            await self.client.set_fan_mode("missing", "On")
        self.assertEqual(len(self.calls), baseline)

    async def test_fan_model_fallback_and_conflicting_families(self):
        raw = self.payload[0]["devices"][1]
        raw["settings"] = {"fan": {"allowedModes": ["Auto", "On"]}}
        for device_type, model, supported in (
            ("Thermostat", "Jasper", True), ("unknown", " jasper ", True),
            (None, "Jasper", True), ("LCC", "Jasper", True),
            ("Jasper", "T6 Pro", True), ("Jasper", "FlyCatcher", False),
            ("Jasper", "T9", False), ("Jasper", "T10 Pro", False),
            ("FlyCatcher", "FlyCatcher", True), ("Thermostat", " flycatcher ", True),
            ("FlyCatcher", "T9", True), ("FlyCatcher", "T10", True),
            ("Thermostat", "T9", False), ("FlyCatcherFuture", "T10", False),
            ("FlyCatcher", "Jasper", False), ("Storm", "FlyCatcher", False),
            ("FlyCatcher", "Storm", False), ("FutureFamily", "FlyCatcher", False),
            ("FlyCatcher T10", "Jasper", False), ("Storm", "Jasper", False),
            ("Jasper", "Houdini", False), ("Blackbeard", "Jasper", False),
            ("Focus Pro", "Jasper", False), ("FutureFamily", "Jasper", False),
            ("Thermostat", "T6", False), (None, None, False),
            ([], "Jasper", False), ("Jasper", {}, False),
        ):
            with self.subTest(device_type=device_type, model=model):
                raw.update(deviceType=device_type, deviceModel=model)
                device = parse_locations(self.payload)["T6-test"]
                self.assertIs(device.can_control_fan, supported)

    async def test_fan_http_400_is_sanitized_without_fallback(self):
        self.payload[0]["devices"][1]["settings"] = {"fan": {"allowedModes": ["On"]}}
        await self.client.update()
        path = "/api/v2/locations/123/devices/T6-test/fan/changeableValues"
        self.failures[path] = 400
        baseline = len(self.calls)
        with self.assertRaisesRegex(CommandError, r"^Resideo rejected the command \(HTTP 400\)$"):
            await self.client.set_fan_mode("T6-test", "On")
        self.assertEqual([(c[0], c[1]) for c in self.calls[baseline:]], [("POST", path)])

    async def test_fan_http_500_does_not_repeat_write(self):
        self.payload[0]["devices"][1]["settings"] = {"fan": {"allowedModes": ["On"]}}
        await self.client.update()
        path = "/api/v2/locations/123/devices/T6-test/fan/changeableValues"
        self.failures[path] = 500
        baseline = len(self.calls)
        with self.assertRaises(CannotConnect):
            await self.client.set_fan_mode("T6-test", "On")
        self.assertEqual([(c[0], c[1]) for c in self.calls[baseline:]], [("POST", path)])

    async def test_fan_http_429_enforces_backoff(self):
        self.payload[0]["devices"][1]["settings"] = {"fan": {"allowedModes": ["On"]}}
        await self.client.update()
        path = "/api/v2/locations/123/devices/T6-test/fan/changeableValues"
        self.failures[path] = 429
        baseline = len(self.calls)
        for _ in range(2):
            with self.assertRaises(RateLimited):
                await self.client.set_fan_mode("T6-test", "On")
        self.assertEqual([(c[0], c[1]) for c in self.calls[baseline:]], [("POST", path)])

    async def test_concurrent_fan_writes_are_isolated_by_device(self):
        raw = self.payload[0]["devices"][1]
        raw["settings"] = {"fan": {"allowedModes": ["On", "Circulate"]}}
        other = deepcopy(raw)
        other["deviceID"] = "T6-other"
        self.payload[0]["devices"].append(other)
        await self.client.update()
        baseline = len(self.calls)
        await asyncio.gather(
            self.client.set_fan_mode("T6-test", "On"),
            self.client.set_fan_mode("T6-other", "Circulate"),
        )
        self.assertCountEqual(
            [(c[0], c[1], json.loads(c[3])["mode"]) for c in self.calls[baseline:]],
            [("POST", "/api/v2/locations/123/devices/T6-test/fan/changeableValues", "On"),
             ("POST", "/api/v2/locations/123/devices/T6-other/fan/changeableValues", "Circulate")],
        )

    async def test_fan_capabilities_revalidated_after_lock(self):
        self.payload[0]["devices"][1]["settings"] = {"fan": {"allowedModes": ["On"]}}
        await self.client.update()
        baseline = len(self.calls)
        async with self.client._command_lock:
            pending = asyncio.create_task(self.client.set_fan_mode("T6-test", "On"))
            await asyncio.sleep(0)
            self.assertFalse(pending.done())
            self.client.devices["T6-test"].fan_settings["allowedModes"] = ["Auto"]
        with self.assertRaises(CommandError):
            await pending
        self.assertEqual(len(self.calls), baseline)

    async def test_fan_data_are_strict_and_never_inferred(self):
        raw = self.payload[0]["devices"][1]
        for settings in (None, [], "bad", {"fan": []}, {"fan": {"allowedModes": "Auto", "changeableValues": [], "fanRunning": 1}}):
            raw["settings"] = settings
            device = parse_locations(self.payload)["T6-test"]
            self.assertFalse(device.can_control_fan)
            self.assertIsNone(device.fan_mode)
            self.assertIsNone(device.fan_running)
        raw["settings"] = {"fan": {"allowedModes": ["Auto", "On", "Auto", None, {}, "Circulate", "FollowSchedule", "Future"],
                                    "changeableValues": {"mode": "Circulate"}, "fanRunning": False}}
        raw["thermostat"]["operationStatus"] = {"mode": "EquipmentOff", "fanRequest": True, "circulationFanRequest": True}
        device = parse_locations(self.payload)["T6-test"]
        self.assertEqual(device.allowed_fan_modes, ["Auto", "On", "Circulate"])
        self.assertTrue(device.can_control_fan)
        self.assertEqual(device.fan_mode, "Circulate")
        self.assertIs(device.fan_running, False)
        self.assertIs(device.fan_request, True)
        self.assertIs(device.circulation_fan_request, True)
        del raw["settings"]["fan"]["fanRunning"]
        self.assertIsNone(device.fan_running)

    async def test_invalid_and_unsupported_commands_never_reach_network(self):
        await self.client.update()
        baseline = len(self.calls)
        for value in [float("nan"), float("inf"), -100, 100, True, "bad"]:
            with self.assertRaises(CommandError):
                await self.client.set_temperature("T6-test", heat=value)
        with self.assertRaises(CommandError):
            await self.client.set_temperature("T6-test", cool=20)
        with self.assertRaises(CommandError):
            await self.client.set_mode("T6-test", "Cool")
        self.client.devices["T6-test"].raw["thermostat"]["units"] = "Unknown"
        with self.assertRaises(CommandError):
            await self.client.set_temperature("T6-test", heat=22)
        self.assertEqual(len(self.calls), baseline)

    async def test_auto_mode_sends_both_values_atomically(self):
        raw = self.payload[0]["devices"][1]["thermostat"]
        raw.update(
            {
                "allowedModes": ["Heat", "Cool", "Auto", "Off"],
                "minCoolSetpoint": 60.8,
                "maxCoolSetpoint": 95,
                "deadband": 2,
            }
        )
        raw["changeableValues"].update(autoChangeoverActive=True, coolSetpoint=77)
        await self.client.update()
        with self.assertRaises(CommandError):
            await self.client.set_temperature("T6-test", heat=22, cool=23)
        await self.client.set_temperature("T6-test", heat=20, cool=24)
        method, path, _, body = self.calls[-1]
        self.assertEqual(
            (method, path),
            ("POST", "/api/locations/123/devices/T6-test/thermostat/changeableValues"),
        )
        data = json.loads(body)
        self.assertEqual(
            (data["heatSetPoint"], data["coolSetPoint"], data["unit"]), (68, 75.2, "Celsius")
        )

    async def test_reported_jasper_values_and_celsius_command_round_trip(self):
        raw = self.payload[0]["devices"][1]["thermostat"]
        raw["indoorTemperature"] = 78.8
        raw["changeableValues"]["heatSetpoint"] = 73.4
        await self.client.update()
        device = self.client.devices["T6-test"]
        self.assertEqual(device.current_temperature, 26)
        self.assertEqual(device.setpoint("heat"), 23)
        self.assertEqual(device.temperature_limits("heat"), (5, 35))
        await self.client.set_temperature("T6-test", heat=23)
        self.assertEqual(
            json.loads(self.calls[-1][3]),
            {
                "thermostatSetpoint": 73.4,
                "thermostatSetpointStatus": "TemporaryHold",
                "unit": "Celsius",
            },
        )
        # Read conversion must not mutate or progressively reconvert API data.
        self.assertEqual(device.thermostat["indoorTemperature"], 78.8)
        self.assertEqual(device.current_temperature, 26)

    async def test_fahrenheit_preference_is_not_converted_twice(self):
        raw = self.payload[0]["devices"][1]["thermostat"]
        raw["units"] = "Fahrenheit"
        raw["indoorTemperature"] = 78.8
        raw["changeableValues"]["heatSetpoint"] = 73.4
        await self.client.update()
        device = self.client.devices["T6-test"]
        self.assertEqual(device.current_temperature, 78.8)
        self.assertEqual(device.setpoint("heat"), 73.4)
        self.assertEqual(device.temperature_limits("heat"), (41, 95))
        await self.client.set_temperature("T6-test", heat=74)
        data = json.loads(self.calls[-1][3])
        self.assertEqual((data["thermostatSetpoint"], data["unit"]), (74, "Fahrenheit"))

    async def test_native_celsius_model_is_not_converted(self):
        raw = self.payload[0]["devices"][1]
        raw["deviceType"] = raw["deviceModel"] = "HoneyBadger"
        raw["thermostat"].update(
            {"indoorTemperature": 26, "minHeatSetpoint": 5, "maxHeatSetpoint": 35}
        )
        raw["thermostat"]["changeableValues"]["heatSetpoint"] = 23
        await self.client.update()
        device = self.client.devices["T6-test"]
        self.assertEqual(device.current_temperature, 26)
        self.assertEqual(device.setpoint("heat"), 23)
        self.assertEqual(device.temperature_limits("heat"), (5, 35))
        await self.client.set_temperature("T6-test", heat=23)
        self.assertEqual(json.loads(self.calls[-1][3])["thermostatSetpoint"], 23)

    async def test_jasper_model_fallback_and_temperature_boundaries(self):
        raw = self.payload[0]["devices"][1]
        del raw["deviceType"]
        raw["deviceModel"] = "Jasper"
        await self.client.update()
        self.assertEqual(self.client.devices["T6-test"].temperature_limits("heat"), (5, 35))
        for value, wire in ((5, 41), (35, 95), (22.5, 72.5)):
            await self.client.set_temperature("T6-test", heat=value)
            self.assertEqual(json.loads(self.calls[-1][3])["thermostatSetpoint"], wire)
        baseline = len(self.calls)
        for value in (4.5, 35.5, 73.4):
            with self.assertRaises(CommandError):
                await self.client.set_temperature("T6-test", heat=value)
        self.assertEqual(len(self.calls), baseline)

    async def test_auto_deadband_is_checked_in_preferred_units(self):
        raw = self.payload[0]["devices"][1]["thermostat"]
        raw.update(
            {
                "allowedModes": ["Heat", "Cool", "Auto", "Off"],
                "minCoolSetpoint": 60.8,
                "maxCoolSetpoint": 95,
                "deadband": 2,
            }
        )
        raw["changeableValues"].update(autoChangeoverActive=True, coolSetpoint=77)
        await self.client.update()
        baseline = len(self.calls)
        with self.assertRaises(CommandError):
            await self.client.set_temperature("T6-test", heat=22, cool=23.5)
        self.assertEqual(len(self.calls), baseline)
        await self.client.set_temperature("T6-test", heat=22, cool=24)
        data = json.loads(self.calls[-1][3])
        self.assertEqual((data["heatSetPoint"], data["coolSetPoint"]), (71.6, 75.2))

    async def test_offline_and_missing_limits_prevent_writes(self):
        await self.client.update()
        baseline = len(self.calls)
        self.client.devices["T6-test"].raw["isAlive"] = False
        with self.assertRaises(CommandError):
            await self.client.set_mode("T6-test", "Heat")
        self.client.devices["T6-test"].raw["isAlive"] = True
        del self.client.devices["T6-test"].raw["thermostat"]["maxHeatSetpoint"]
        with self.assertRaises(CommandError):
            await self.client.set_temperature("T6-test", heat=22)
        self.assertEqual(len(self.calls), baseline)

    async def test_parser_ignores_titan_and_other_products(self):
        payload = deepcopy(locations())
        payload[0]["devices"].append(
            {"deviceClass": "Thermostat", "deviceID": "Titan", "status": {}}
        )
        self.assertEqual(list(parse_locations(payload)), ["T6-test"])


class RoomPriorityTests(unittest.IsolatedAsyncioTestCase):
    async def test_follow_me_uses_scheduled_override_and_preserves_existing_hold(self):
        from unittest.mock import AsyncMock

        from protocol.rooms import RoomPriority

        devices = parse_locations(locations())
        device = devices["T6-test"]
        device.raw["deviceType"] = "FlyCatcher"
        device.raw["scheduleStatus"] = "Resume"
        client = NativeClient(None, None)
        client.devices = devices
        client._request = AsyncMock()

        for current, expected in (
            ("NoHold", "TemporaryHold"),
            ("PermanentHold", "PermanentHold"),
        ):
            with self.subTest(current=current):
                device.room_priority = RoomPriority(
                    "PickARoom", (1,), ((1, "Office"),), current
                )
                client._request.reset_mock()
                await client.set_room_priority(device.device_id, "FollowMe", [])
                client._request.assert_awaited_once_with(
                    "PUT", "api/v1/locations/123/devices/T6-test/priority",
                    {"currentPriority": {"priorityType": "FollowMe"}, "status": expected},
                )

    def test_ignore_flycatcher_wire_zero_before_temperature_conversion(self):
        device = parse_locations(locations())["T6-test"]
        device.raw["deviceType"] = "FlyCatcher"
        assert device.setpoint("heat") == 22
        device.values["heatSetpoint"] = 0
        assert device.setpoint("heat") is None


if __name__ == "__main__":
    unittest.main()
