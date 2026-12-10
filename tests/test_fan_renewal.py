"""Fan transport tests with real request handling and a simulated account."""

from copy import deepcopy
from unittest.mock import AsyncMock, Mock

import pytest
from test_account_limits import _response
from test_protocol import locations

from custom_components.resideo_native.protocol import (
    AuthenticationError,
    CannotConnect,
    CommandError,
    NativeClient,
)
from custom_components.resideo_native.protocol.device import parse_locations


class Account:
    """Capture only transmitted bodies. Make refresh and discovery interleavings explicit."""

    def __init__(self):
        self.data = locations()
        self.device = self.data[0]["devices"][1]
        self.device.update(
            deviceID="T9-test",
            deviceType="FlyCatcher",
            deviceModel="FlyCatcher",
            deviceInternalID=123,
            scheduleStatus="Resume",
            scheduleType={"scheduleType": "Timed"},
            settings={
                "fan": {
                    "allowedModes": ["On", "Auto", "Circulate"],
                    "changeableValues": {"mode": "Auto"},
                }
            },
        )
        self.values = self.device["thermostat"]["changeableValues"]
        self.values.update(thermostatSetpointStatus="NoHold", nextPeriodTime="06:05:00")
        self.selection = self.device["settings"]["fan"]["changeableValues"]
        self.posts = []
        self.responses = [200]
        self.reads = 0
        self.renewals = 0
        self.on_renewal = AsyncMock()
        self.on_first_post_token = AsyncMock()
        self.api = NativeClient(Mock(), Mock())
        self.api._initialized = True
        self.api.devices = parse_locations(deepcopy(self.data))
        self.api._update_flycatcher_rooms = AsyncMock()
        self.api.session.request.side_effect = self.request
        self.api.auth.access_token = self.access_token

    async def access_token(self, rejected_token=None):
        if rejected_token:
            self.renewals += 1
            await self.on_renewal()
        elif self.reads == 1 and not self.posts:
            hook = self.on_first_post_token
            self.on_first_post_token = AsyncMock()
            await hook()
        return "token"

    def request(self, method, url, **kwargs):
        if method == "GET":
            assert url.endswith("/locations")
            self.reads += 1
            return _response(200, self.data)
        assert method == "POST" and url.endswith("/fan/changeableValues")
        assert type(kwargs["json"]) is dict
        self.posts.append(kwargs["json"])
        return _response(self.responses.pop(0), {})

    async def select(self):
        await self.api.set_fan_mode("T9-test", "On")


ORIGINAL = {"mode": "On", "HoldStatus": "HoldUntil", "HoldUntil": "06:05"}


@pytest.mark.parametrize("poll", [False, True])
async def test_rejected_request_skips_newly_active_selection(poll):
    account = Account()
    account.responses = [401]

    async def on_renewal():
        account.selection["mode"] = "On"
        account.values["thermostatSetpointStatus"] = "PermanentHold"
        if poll:
            await account.api.update()

    account.on_renewal = on_renewal
    await account.select()
    assert account.posts == [ORIGINAL]
    assert not account.api._pending_fan
    assert account.reads == 2 + int(poll)


async def test_rejected_request_rebuilds_changed_hold_once():
    account = Account()
    account.responses = [401, 200]

    async def on_renewal():
        account.values["thermostatSetpointStatus"] = "PermanentHold"

    account.on_renewal = on_renewal
    await account.select()
    assert account.posts == [ORIGINAL, {"mode": "On", "HoldStatus": "PermanentHold"}]
    assert account.reads == 2
    assert account.api._pending_fan[("123", "T9-test")].mode == "On"


@pytest.mark.parametrize("change", ["identity", "vacation", "unsupported"])
async def test_renewal_rejects_changed_device_or_hold(change):
    account = Account()
    account.responses = [401]

    async def on_renewal():
        if change == "identity":
            account.device["deviceInternalID"] = 456
        elif change == "vacation":
            account.values["thermostatSetpointStatus"] = "VacationHold"
        else:
            account.device["settings"]["fan"]["allowedModes"] = ["Auto"]

    account.on_renewal = on_renewal
    with pytest.raises(CommandError):
        await account.select()
    assert account.posts == [ORIGINAL]
    assert not account.api._pending_fan


@pytest.mark.parametrize("cached_only", [False, True])
async def test_conflicting_preflight_internal_id_blocks_dispatch(cached_only):
    account = Account()
    device = account.api.devices["T9-test"]
    if cached_only:
        account.api.capabilities.apply_modes(device)
        device.raw.pop("deviceInternalID")
    account.device.pop("deviceInternalID")
    account.device["deviceInternalId"] = "456"
    with pytest.raises(CommandError, match="identity"):
        await account.select()
    assert not account.posts


@pytest.mark.parametrize("change", ["poll", "silent_renewal"])
async def test_state_changes_during_initial_token_wait(change):
    account = Account()

    async def change_state():
        account.selection["mode"] = "On"
        if change == "poll":
            await account.api.update()
        else:
            account.api.auth.token = object()

    account.on_first_post_token = change_state
    await account.select()
    assert not account.posts
    assert not account.api._pending_fan


async def test_repeated_rejection_stops_after_one_renewal():
    account = Account()
    account.responses = [401, 401]
    with pytest.raises(AuthenticationError):
        await account.select()
    assert account.renewals == 1
    assert account.posts == [ORIGINAL, ORIGINAL]


async def test_uncertain_delivery_never_retries():
    account = Account()
    account.responses = [503]
    with pytest.raises(CannotConnect):
        await account.select()
    assert account.posts == [ORIGINAL]
    assert account.renewals == 0
    assert account.reads == 1


async def test_replacement_during_success_cannot_inherit_pending_selection():
    account = Account()
    send = account.request

    async def replace():
        account.device["deviceInternalID"] = 456
        await account.api.update()
        return "{}"

    def delayed_response(method, url, **kwargs):
        response = send(method, url, **kwargs)
        if method == "POST":
            response.text.side_effect = replace
        return response

    account.api.session.request.side_effect = delayed_response
    with pytest.raises(CommandError, match="identity"):
        await account.select()
    assert account.posts == [ORIGINAL]
    assert not account.api._pending_fan


async def test_renewal_skips_active_geofence_mode_without_changing_permanent_hold():
    account = Account()
    account.responses = [401]
    account.device["scheduleType"] = {"scheduleType": "Geofence"}
    account.values["thermostatSetpointStatus"] = "PermanentHold"

    async def on_renewal():
        account.selection["mode"] = "On"

    account.on_renewal = on_renewal
    await account.select()
    assert account.posts == [{"mode": "On", "HoldStatus": "TemporaryHold"}]
    assert not account.api._pending_fan


@pytest.mark.parametrize("conflict_first", [False, True])
async def test_conflicting_fan_preflight_never_writes(conflict_first):
    account = Account()
    conflict = {**account.device, "deviceInternalID": 999}
    rows = account.data[0]["devices"]
    rows.insert(0 if conflict_first else len(rows), conflict)

    with pytest.raises(CommandError):
        await account.select()

    assert account.posts == []
    with pytest.raises(CommandError):
        account.api.observed_device("T9-test")


async def test_fan_preflight_requires_explicit_connectivity():
    account = Account()
    account.device.pop("isAlive")
    with pytest.raises(CommandError):
        await account.select()
    assert account.posts == []
