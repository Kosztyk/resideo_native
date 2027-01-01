"""A successful but partial account response has one recovery opportunity."""

import asyncio
from copy import deepcopy
from unittest.mock import patch

import aiohttp
import pytest
from dhw_fixtures import dhw_locations
from test_request_telemetry import client, response

from custom_components.resideo_native.protocol import (
    AuthenticationError,
    CannotConnect,
    CommandError,
    RateLimited,
)
from custom_components.resideo_native.protocol import client as client_module
from custom_components.resideo_native.protocol.offline_grace import OfflineGrace

RETRY_DELAY = client_module.POLL_RETRY_DELAY
UP, DOWN = "T6-test", "T6R-parent"


def account(*parents):
    payload = dhw_locations()
    _, up, down = payload[0]["devices"]
    up["deviceInternalID"] = 111
    down["deviceInternalID"] = 222
    payload[0]["devices"] = [row for row in (up, down) if row["deviceID"] in parents]
    return payload


@pytest.fixture
async def api():
    native = client()
    native._initialized = True
    native.session.request.return_value = response(200, account(UP, DOWN))
    await native.update()
    native.session.request.reset_mock()
    with patch.object(client_module, "POLL_RETRY_DELAY", 0):
        yield native


def counters(api):
    return api.telemetry.transport_snapshot()["missing_device_retries"]


@pytest.mark.parametrize("both", [True, False])
async def test_one_get_for_multiple_missing_parents(api, both):
    expected = {UP, DOWN} if both else {UP}
    retry = account(*expected)
    api.session.request.side_effect = [response(200, []), response(200, retry)]
    with patch.object(client_module, "POLL_RETRY_DELAY", RETRY_DELAY), patch.object(asyncio, "sleep") as pause:
        result = await api.update()
        pause.assert_awaited_once_with(2.0)
    assert set(result) == expected
    assert [c.args[0] for c in api.session.request.call_args_list] == ["GET", "GET"]
    assert counters(api) == {"attempted": 1, "succeeded": int(both), "failed": int(not both), "cancelled": 0}
    assert api.location_generation == 2


@pytest.mark.parametrize("status", ["absent", "offline", "rejected", "conflict", "moved"])
async def test_second_response_cannot_erase_or_resurrect_a_sibling(api, status):
    initial = account(DOWN)
    initial[0]["devices"][0]["thermostat"]["indoorTemperature"] = 77
    extra = account(UP, DOWN)
    rows = extra[0]["devices"]
    if status == "absent":
        rows.pop()
    elif status == "offline":
        rows[-1]["isAlive"] = False
    elif status == "rejected":
        rows[-1].pop("thermostat")
    elif status == "conflict":
        rows.append(deepcopy(rows[-1]))
    else:
        rows[-1]["deviceID"] = "new-address"
    api.session.request.side_effect = [response(200, initial), response(200, extra)]
    result = await api.update()
    assert result[UP].online
    if status == "absent":
        assert result[DOWN].thermostat["indoorTemperature"] == 77
    elif status == "offline":
        assert not result[DOWN].online
    else:
        assert DOWN not in result and DOWN in api.discovery_evidence.conflicts


@pytest.mark.parametrize("case", ["offline", "filtered", "conflict", "readdressed",
                                  "no-zone", "unowned", "unhealthy", "incomplete"])
async def test_only_a_wholly_omitted_healthy_owned_parent_triggers_recovery(api, case):
    full = account(UP, DOWN)
    rows = full[0]["devices"]
    if case == "offline":
        rows[-1]["isAlive"] = False
    elif case == "filtered":
        rows[-1].pop("deviceClass")
    elif case == "conflict":
        rows.append(deepcopy(rows[-1]))
    elif case == "readdressed":
        rows[-1]["deviceID"] = "replacement"
    elif case == "no-zone":
        rows[-1].pop("dhwZone")
    elif case == "incomplete":
        rows[-1]["thermostat"].pop("changeableValues")
    else:
        rows.pop()
        if case == "unowned":
            api.can_retry_missing = lambda key: key != DOWN
        else:
            api.devices[DOWN].raw["isAlive"] = False
    api.session.request.side_effect = [response(200, full)]
    await api.update()
    assert not any(counters(api).values())
    assert api.session.request.call_count == 1


@pytest.mark.parametrize("case", ["family", "moved", "internal", "missing-labels"])
async def test_hardware_identity_checked_before_counting_recovery(api, case):
    retry = account(UP, DOWN)
    row = retry[0]["devices"][1]
    if case == "family":
        api.devices[DOWN].raw.pop("deviceModel")
        row.pop("deviceType")
        row["deviceModel"] = "FlyCatcher"
    elif case == "internal":
        row["deviceInternalID"] += 1
    elif case == "moved":
        retry = account(DOWN)
        retry[0]["locationID"] = 99999
    else:
        row.pop("deviceType")
        row.pop("deviceModel")
    api.session.request.side_effect = [response(200, account(UP)), response(200, retry)]
    result = await api.update()
    assert result[UP].online
    if case == "missing-labels":
        assert result[DOWN].heating_observation_reason is None
        assert counters(api)["succeeded"] == 1
    else:
        assert DOWN not in result and DOWN in api.discovery_evidence.conflicts
        assert counters(api)["failed"] == 1


@pytest.mark.parametrize("cause", ["transport", "401-first", "401-last", "transport-401"])
async def test_two_get_limit_across_recovery_and_renewal(api, cause):
    omitted = response(200, account(UP))
    disconnect = aiohttp.ServerDisconnectedError()
    steps = {
        "transport": [disconnect, omitted],
        "401-first": [response(401), omitted],
        "401-last": [omitted, response(401)],
        "transport-401": [disconnect, response(401)],
    }
    api.session.request.side_effect = steps[cause]
    if cause == "transport-401":
        with pytest.raises(CannotConnect, match="renewed"):
            await api.update()
    else:
        assert set(await api.update()) == {UP}
    assert api.session.request.call_count == 2
    assert counters(api)["attempted"] == int(cause == "401-last")
    assert api.telemetry.transport_snapshot()["poll_retries"]["attempted"] == int(cause.startswith("transport"))
    assert api.telemetry.snapshot()["events"].get("authorization_renewal", 0) == int("401" in cause)


@pytest.mark.parametrize("status", [403, 408, 429, 503, 200])
async def test_optional_failure_preserves_cooldown_and_terminal_auth(api, status):
    api.session.request.side_effect = [response(200, account(UP)), response(status, {"malformed": True})]
    if status == 403:
        with pytest.raises(AuthenticationError):
            await api.update()
    else:
        assert set(await api.update()) == {UP}
    if status == 429:
        with pytest.raises(RateLimited):
            await api.update()
    assert api.session.request.call_count == 2 and counters(api)["failed"] == 1


@pytest.mark.parametrize("outcome", ["absent", "offline", "incomplete", "expired"])
async def test_first_omission_anchors_grace_even_for_slow_retry(api, outcome):
    clock = [136.0]
    api.poll_clock = lambda: clock[0]
    grace = OfflineGrace(30, clock=api.poll_clock)
    grace.observe(api.devices)
    second = account(UP)
    if outcome in ("offline", "incomplete"):
        second = account(UP, DOWN)
        row = second[0]["devices"][-1]
        if outcome == "offline":
            row["isAlive"] = False
        else:
            row["thermostat"]["changeableValues"] = None
    api.session.request.side_effect = [response(200, account(UP)), response(200, second)]
    devices = await api.update()
    first_seen = api.discovery_evidence.missing_since[DOWN]
    assert first_seen == 136.0
    clock[0] = first_seen + (32 if outcome == "expired" else 6)
    grace.observe(devices, evidence=api.discovery_evidence)
    assert counters(api)["failed"] == 1
    if outcome == "expired":
        assert grace.cached(DOWN) is None and grace.next_deadline() is None
    else:
        assert grace.next_deadline() == first_seen + 30


async def test_cancellation_does_not_authorize_an_omitted_device(api):
    api.session.request.side_effect = [response(200, account(UP)), asyncio.CancelledError()]
    with pytest.raises(asyncio.CancelledError):
        await api.update()
    assert counters(api)["cancelled"] == 1
    assert api.observed_device(UP).online
    with pytest.raises(CommandError):
        api.observed_device(DOWN)
    assert api.session.request.call_count == 2


async def test_conflicting_first_identity_cannot_be_erased_by_filtered_retry(api):
    first = account(DOWN)
    first[0]["devices"][0]["deviceInternalID"] = 999
    retry = account(UP, DOWN)
    retry[0]["devices"][1].pop("thermostat")
    api.session.request.side_effect = [response(200, first), response(200, retry)]
    grace = OfflineGrace(120)
    grace.observe(api.devices)
    result = await api.update()
    grace.observe(result, evidence=api.discovery_evidence)
    assert DOWN not in result and grace.cached(DOWN) is None


async def test_superseding_poll_while_waiting_does_not_spend_another_get(api):
    api.session.request.side_effect = [response(200, account(UP)), response(200, account(UP, DOWN))]

    async def during_pause(_delay):
        await api.update()

    with patch.object(asyncio, "sleep", during_pause):
        assert await api.update() is api.devices
    assert api.location_generation == 3 and set(api.devices) == {UP, DOWN}
    assert not any(counters(api).values()) and api.session.request.call_count == 2


@pytest.mark.parametrize("reason", ["rate_limit", "ownership", "unload", "cancel"])
async def test_backoff_rechecks_before_sending_optional_get(api, reason):
    api.session.request.side_effect = [response(200, account(UP))]

    async def race(_delay):
        if reason == "rate_limit":
            api.api_limit.limited(60)
        elif reason == "ownership":
            api.can_retry_missing = lambda _key: False
        elif reason == "unload":
            def inactive():
                raise CommandError("unloaded")
            api.check_active = inactive
        else:
            raise asyncio.CancelledError

    with patch.object(asyncio, "sleep", race):
        if reason in ("cancel", "unload"):
            with pytest.raises(asyncio.CancelledError if reason == "cancel" else CommandError):
                await api.update()
        else:
            assert set(await api.update()) == {UP}
    assert api.session.request.call_count == 1
    assert not any(counters(api).values())


@pytest.mark.parametrize("status", ["offline", "missing", "conflict", "incomplete"])
async def test_recovery_cannot_authorize_from_an_overlapping_command_read(api, status):
    """Online evidence during the delay cannot overrule a contradictory retry."""
    key = DOWN if status == "missing" else UP
    sibling = UP if key == DOWN else DOWN
    retry = account(UP) if status == "missing" else account(UP, DOWN)
    row = retry[0]["devices"][0]
    if status == "offline":
        row["isAlive"] = False
    elif status == "conflict":
        row["deviceInternalID"] = 999
    elif status == "incomplete":
        row["thermostat"]["changeableValues"] = None

    async def command_read(_delay):
        api.note_location_read(api.begin_location_read(), {key: api.devices[key]})

    api.session.request.side_effect = [
        response(200, account(UP)), response(200, retry),
        response(200), response(200, account(UP, DOWN)), response(200),
    ]
    with patch.object(asyncio, "sleep", command_read):
        await api.update()
    with pytest.raises(CommandError):
        await api.set_hold(key, "NoHold")
    with pytest.raises(CommandError):
        await api.get_schedule(key)
    assert api.session.request.call_count == 2

    # A different thermostat stays usable. A fresh poll restores the affected one.
    await api.set_hold(sibling, "NoHold")
    await api.update()
    await api.set_hold(key, "NoHold")
    assert [c.args[0] for c in api.session.request.call_args_list] == [
        "GET", "GET", "PUT", "GET", "PUT",
    ]


async def test_conflicting_retry_blocks_writes_while_room_data_is_pending(api):
    retry = account(UP, DOWN)
    retry[0]["devices"][0]["isAlive"] = False
    rooms = deepcopy(retry[0]["devices"][0])
    rooms.update(deviceID="T9-rooms", deviceInternalID=333,
                 isAlive=True, deviceType="FlyCatcher", deviceModel="FlyCatcher")
    retry[0]["devices"].append(rooms)
    api.session.request.side_effect = [
        response(200, account(UP)), response(200, retry), response(200),
    ]

    async def command_read(_delay):
        api.note_location_read(api.begin_location_read(), {UP: api.devices[UP]})

    async def check_staged(_device):
        with pytest.raises(CommandError):
            await api.set_hold(UP, "NoHold")
        assert api.observed_device(DOWN).online

    with (
        patch.object(asyncio, "sleep", command_read),
        patch.object(api, "_update_flycatcher_rooms", side_effect=check_staged) as reads,
    ):
        await api.update()
        reads.assert_awaited_once()
    assert api.session.request.call_count == 2
