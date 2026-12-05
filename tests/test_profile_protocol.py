"""Native profile capture, matching, conditional writes and confirmation."""

import asyncio
import json
from copy import deepcopy
from unittest.mock import AsyncMock, Mock

import pytest
import test_schedules as fixtures
from test_account_limits import _response

from custom_components.resideo_native.protocol import (
    AuthenticationError,
    CannotConnect,
    CommandError,
    NativeClient,
)
from custom_components.resideo_native.protocol.errors import InvalidResponse
from custom_components.resideo_native.protocol.profiles import (
    profile_fingerprint,
    profiles_match,
)
from custom_components.resideo_native.protocol.schedules import revision

D = "T6R-parent"
client = fixtures.client
raw = fixtures.raw


@pytest.fixture(autouse=True)
def fast_verification(monkeypatch):
    monkeypatch.setattr(
        "custom_components.resideo_native.protocol.schedule_readback.READBACK_DELAYS",
        (0, 0, 0),
    )


def first(raw):
    return raw["timedSchedule"]["days"][0]["periods"][0]


def geo():
    return {
        "scheduleType": "Geofence",
        "geoFenceSchedule": {
            "homePeriod": {"heatSetPoint": 68, "fanSwitch": "Auto"},
            "awayPeriod": {"heatSetpoint": 61},
            "sleepMode": {
                "heatSetPoint": 60.8,
                "triggers": [
                    {
                        "startTime": "22:00",
                        "endTime": "07:00",
                        "days": ["Sunday", "Monday"],
                    }
                ],
            },
        },
    }


def water():
    return {
        "timedSchedule": {
            "days": [
                {
                    "day": "Sunday",
                    "periods": [{"startTime": "23:00", "dhwState": "On"}],
                },
                {
                    "day": "Monday",
                    "periods": [{"startTime": "05:00", "dhwState": "Off"}],
                },
            ]
        }
    }


async def capture(client, raw, hot_water=False):
    client._request.return_value = raw
    live, snapshot = await client.read_schedule_profile(D, hot_water=hot_water)
    snapshot = json.loads(json.dumps(snapshot))
    assert live["profile_fingerprint"] == profile_fingerprint(snapshot)
    assert live["profile_fingerprint"]
    client._request.reset_mock()
    return live, snapshot


async def test_save_edit_local_and_reapply_exact_options(client, raw):
    first(raw).update(
        heatSetPoint=69, fanSwitch="On", priority={"selectedRooms": [45, 98]}
    )
    unedited = deepcopy(raw)
    live, saved = await capture(client, raw)
    assert "selectedRooms" not in json.dumps(live)
    preview = client.present_schedule_profile(D, saved)
    assert preview["revision"] != live["revision"]
    assert preview["profile_fingerprint"] == live["profile_fingerprint"]
    edits = {
        "Monday": [
            {
                "time": "07:00",
                "temperature": preview["days"]["Monday"][0]["temperature"],
                "source_time": "06:30",
            }
        ]
    }
    winter, view = await client.save_schedule_profile(
        D, preview["revision"], days=edits, base=saved
    )
    assert view is None and not profiles_match(winter, saved)
    client._request.assert_not_awaited()
    with pytest.raises(CommandError, match="changed"):
        await client.save_schedule_profile(D, live["revision"], base=saved)
    same, view = await client.save_schedule_profile(D, live["revision"], days=edits)
    assert view == live and profiles_match(winter, same)
    client._request.assert_awaited_once()
    assert raw == unedited
    assert first(saved["routine"])["startTime"] == "06:30:00"
    client._request.reset_mock()
    current = deepcopy(raw)
    first(current).update(priority={"selectedRooms": [789]}, fanSwitch="Auto")
    client._request.side_effect = [
        current,
        None,
        {**winter["routine"], "scheduleSubType": "EMEA"},
    ]
    result = await client.apply_schedule_profile(D, winter)
    assert result["verification_status"] == "verified" and not result["write_skipped"]
    assert result["profile_fingerprint"] == profile_fingerprint(winter)
    method, path, body = client._request.call_args_list[1].args
    assert method == "PUT" and path.endswith("/ThermostatSchedule")
    assert body["deviceIDs"] == [D]
    assert first(body) == {
        "startTime": "07:00:00",
        "heatSetPoint": 69,
        "coolSetPoint": 0,
        "priority": {"selectedRooms": [45, 98]},
        "fanSwitch": "On",
    }


async def test_noop_normalizes_wire_aliases_order_and_ignores_inactive_settings(
    client, raw
):
    first(raw).update(priority={"selectedRooms": [1, 2]}, fanSwitch="On")
    _, saved = await capture(client, raw)
    row = first(raw)
    row.update(startTime="06:30", heatSetpoint=row.pop("heatSetPoint"))
    row.pop("coolSetPoint")
    row["priority"]["selectedRooms"] = ["2", "1"]
    row["periodType"] = "P7"
    raw["geoFenceSchedule"] = geo()["geoFenceSchedule"]
    raw["timedSchedule"]["days"][0]["periods"].reverse()
    raw["timedSchedule"]["days"].reverse()
    result = await client.apply_schedule_profile(D, saved)
    assert result["write_skipped"] and result["verification_status"] == "verified"
    assert client._request.call_args.args[0] == "GET"
    client._request.assert_awaited_once()
    row["fanSwitch"] = "Auto"
    assert (await client.get_schedule(D))["profile_fingerprint"] != profile_fingerprint(
        saved
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("fanSwitch", "Auto"),
        ("priority", {"selectedRooms": [2]}),
        ("heatSetPoint", 69.000001),
    ],
)
async def test_readback_requires_exact_active_options_and_wire_temperature(
    client, raw, field, value
):
    first(raw)["heatSetPoint"] = 69
    _, saved = await capture(client, raw)
    first(raw)[field] = value
    client._request.side_effect = [raw, None, raw, raw, raw]
    result = await client.apply_schedule_profile(D, saved)
    assert result["verification_status"] == "unconfirmed"
    assert result["profile_fingerprint"] != profile_fingerprint(saved)
    assert [c.args[0] for c in client._request.call_args_list] == [
        "GET",
        "PUT",
        "GET",
        "GET",
        "GET",
    ]


@pytest.mark.parametrize("hot", [False, True])
async def test_review_and_device_identity_veto_even_identical_contents(
    client, raw, hot
):
    source = water() if hot else raw
    live, saved = await capture(client, source, hot)
    source["someNewField"] = True
    with pytest.raises(CommandError, match="changed"):
        await client.apply_schedule_profile(
            D, saved, hot_water=hot, expected_revision=live["revision"]
        )
    device = client.devices[D]
    (device.hot_water if hot else device).raw["deviceInternalId"] = 999991
    with pytest.raises(CommandError):
        await client.apply_schedule_profile(D, saved, hot_water=hot)
    assert all(c.args[0] == "GET" for c in client._request.call_args_list)


async def test_damaged_snapshot_and_wrong_target_refused(client, raw):
    _, saved = await capture(client, raw)
    client._request.return_value = water()
    with pytest.raises(CommandError):
        await client.apply_schedule_profile(D, saved, hot_water=True)
    client._request.return_value = raw
    first(saved["routine"])["heatSetPoint"] = 300
    assert profile_fingerprint(saved) is None
    with pytest.raises(CommandError):
        await client.apply_schedule_profile(D, saved)
    assert all(c.args[0] == "GET" for c in client._request.call_args_list)


@pytest.mark.parametrize("source", ["none", "geo", "na", "partner"])
async def test_heating_profiles_never_convert_or_activate(client, raw, source):
    _, saved = await capture(client, raw)
    client._request.return_value = {
        "none": {"scheduleType": "None"},
        "geo": geo(),
        "na": {**raw, "scheduleSubType": "NA"},
        "partner": {**raw, "scheduleType": "Partner"},
    }[source]
    with pytest.raises(CommandError):
        await client.apply_schedule_profile(D, saved)
    client._request.assert_awaited_once()


async def test_geo_edits_stay_in_mode_keep_sleep_and_require_verified_days(client, raw):
    current = {**raw, **geo()}
    live, _ = await capture(client, current)
    profile, _ = await client.save_schedule_profile(
        D, live["revision"], geofence={"home_temperature": 21, "away_temperature": 16}
    )
    expected = profile["routine"]
    wrong = {**deepcopy(expected), "timedSchedule": current["timedSchedule"]}
    wrong["geoFenceSchedule"]["sleepMode"]["triggers"][0]["days"] = ["Tuesday"]
    normalized = {**deepcopy(expected), "timedSchedule": current["timedSchedule"]}
    normalized["geoFenceSchedule"]["sleepMode"]["triggers"][0]["days"].reverse()
    client._request.reset_mock()
    client._request.side_effect = [current, None, wrong, normalized]
    result = await client.apply_schedule_profile(D, profile)
    assert (
        result["verification_status"] == "verified"
        and result["verification_attempts"] == 2
    )
    body = client._request.call_args_list[1].args[2]
    assert set(body) == {"scheduleType", "geoFenceSchedule", "deviceIDs"}
    assert body["scheduleType"] == "Geofence"
    assert body["geoFenceSchedule"]["homePeriod"]["fanSwitch"] == "Auto"
    assert (
        body["geoFenceSchedule"]["sleepMode"]
        == current["geoFenceSchedule"]["sleepMode"]
    )


async def test_geo_refuses_unrecognized_sleep_replacement_and_mode_change(client, raw):
    _, saved = await capture(client, geo())
    changed = geo()
    changed["geoFenceSchedule"]["sleepMode"]["triggers"] = []
    for current in (raw, changed):
        client._request.return_value = current
        with pytest.raises(CommandError):
            await client.apply_schedule_profile(D, saved)
    assert all(c.args[0] == "GET" for c in client._request.call_args_list)


async def test_dhw_overnight_clear_restore_and_null_noop(client):
    current = water()
    live, saved = await capture(client, current, True)
    with pytest.raises(CommandError, match="alternate"):
        await client.save_schedule_profile(
            D, live["revision"], hot_water=True, days={"Monday": []}
        )
    empty, _ = await client.save_schedule_profile(
        D, live["revision"], hot_water=True, days={"Sunday": [], "Monday": []}
    )
    cleared = {"scheduleType": "None", "timedSchedule": None}
    client._request.reset_mock()
    client._request.side_effect = [
        current,
        None,
        cleared,
        cleared,
        cleared,
        None,
        current,
    ]
    result = await client.apply_schedule_profile(D, empty, hot_water=True)
    assert result["verification_status"] == "verified"
    result = await client.apply_schedule_profile(D, empty, hot_water=True)
    assert result["write_skipped"]
    result = await client.apply_schedule_profile(D, saved, hot_water=True)
    assert result["verification_status"] == "verified"
    writes = [c.args for c in client._request.call_args_list if c.args[0] == "PUT"]
    assert len(writes) == 2
    for _, path, body in writes:
        assert path.endswith(f"/devices/{D}/dhw/schedule")
        assert set(body) == {"timedSchedule"}
        assert len(body["timedSchedule"]["days"]) == 7


async def test_parallel_automations_serialize_and_skip_second_write(client, raw):
    _, saved = await capture(client, raw)
    changed = deepcopy(raw)
    first(changed)["heatSetPoint"] = 68
    client._request.side_effect = [changed, None, raw, raw]
    results = await asyncio.gather(
        *(client.apply_schedule_profile(D, saved) for _ in range(2))
    )
    assert [r["write_skipped"] for r in results] == [False, True]


async def test_stale_live_draft_and_invalid_temperature_never_saved(client, raw):
    client._request.return_value = raw
    with pytest.raises(CommandError, match="changed"):
        await client.save_schedule_profile(D, "old")
    with pytest.raises(CommandError):
        await client.save_schedule_profile(
            D,
            revision(raw, client.devices[D]),
            days={"Monday": [{"time": "06:30", "temperature": -100}]},
        )
    assert all(c.args[0] == "GET" for c in client._request.call_args_list)


@pytest.mark.parametrize("after", ["already", "mode", "rejected", "success", "lost"])
async def test_transport_rechecks_after_401_and_never_replays_uncertain_writes(
    client, raw, after
):
    _, saved = await capture(client, raw)
    changed = deepcopy(raw)
    first(changed)["heatSetPoint"] = 68
    api = NativeClient(Mock(), Mock(access_token=AsyncMock(return_value="token")))
    api.devices = client.devices
    api.session.request.side_effect = [
        _response(200, changed),
        _response(503 if after == "lost" else 401),
        _response(200, {"already": raw, "mode": geo()}.get(after, changed)),
        _response(401 if after == "rejected" else 200),
        _response(200, raw),
    ]
    error = {
        "mode": CommandError,
        "rejected": AuthenticationError,
        "lost": CannotConnect,
    }.get(after)
    if error:
        with pytest.raises(error):
            await api.apply_schedule_profile(D, saved)
    else:
        result = await api.apply_schedule_profile(D, saved)
        assert result["verification_status"] == "verified"
        assert result["write_skipped"] == (after == "already")
    methods = [c.args[0] for c in api.session.request.call_args_list]
    assert (
        methods
        == {
            "already": ["GET", "PUT", "GET"],
            "mode": ["GET", "PUT", "GET"],
            "rejected": ["GET", "PUT", "GET", "PUT"],
            "success": ["GET", "PUT", "GET", "PUT", "GET"],
            "lost": ["GET", "PUT"],
        }[after]
    )


@pytest.mark.parametrize("mode", ["Timed", "Geofence"])
async def test_never_confirm_if_cloud_loses_inactive_routine(client, raw, mode):
    current = {**raw, **geo(), "scheduleType": mode}
    _, saved = await capture(client, current)
    changed = deepcopy(current)
    if mode == "Timed":
        first(changed)["heatSetPoint"] = 69
        missing = "geoFenceSchedule"
    else:
        changed["geoFenceSchedule"]["homePeriod"]["heatSetPoint"] = 69
        missing = "timedSchedule"
    current.pop(missing)
    client._request.side_effect = [changed, None, current, current, current]
    result = await client.apply_schedule_profile(D, saved)
    assert result["verification_status"] == "unconfirmed"
    assert "inactive routine" in result["message"]
    assert missing not in client._request.call_args_list[1].args[2]


async def test_ambiguous_null_timed_water_cannot_authorize_or_confirm_a_clear(client):
    ambiguous = {"scheduleType": "Timed", "timedSchedule": None}
    empty = {"scheduleType": "None", "timedSchedule": None}
    _, snapshot = await capture(client, empty, True)
    client._request.return_value = ambiguous
    with pytest.raises(CommandError):
        await client.read_schedule_profile(D, hot_water=True)
    with pytest.raises(CommandError):
        await client.apply_schedule_profile(D, snapshot, hot_water=True)
    assert all(c.args[0] == "GET" for c in client._request.call_args_list)
    client._request.side_effect = [water(), None, ambiguous, ambiguous, ambiguous]
    result = await client.apply_schedule_profile(D, snapshot, hot_water=True)
    assert result["verification_status"] == "unconfirmed"


async def test_conflicting_temperature_alias_cannot_be_saved_or_replaced(client, raw):
    _, saved = await capture(client, raw)
    first(raw)["heatSetpoint"] = 70
    with pytest.raises(CommandError):
        await client.read_schedule_profile(D)
    with pytest.raises(CommandError):
        await client.apply_schedule_profile(D, saved)
    assert all(c.args[0] == "GET" for c in client._request.call_args_list)


async def test_missing_water_data_allows_explicit_creation_but_never_infers_clear(
    client,
):
    missing = {"timedSchedule": None}
    _, empty = await capture(client, {"scheduleType": "None", **missing}, True)
    _, full = await capture(client, water(), True)
    client._request.return_value = missing
    with pytest.raises(CommandError):
        await client.read_schedule_profile(D, hot_water=True)
    with pytest.raises(CommandError):
        await client.apply_schedule_profile(D, empty, hot_water=True)
    assert all(c.args[0] == "GET" for c in client._request.call_args_list)
    client._request.side_effect = [missing, None, water()]
    result = await client.apply_schedule_profile(D, full, hot_water=True)
    assert result["verification_status"] == "verified"


async def test_removing_supported_sleep_requires_readback_without_old_rule(client):
    current = geo()
    live, _ = await capture(client, current)
    profile, _ = await client.save_schedule_profile(
        D,
        live["revision"],
        geofence={
            "home_temperature": 20,
            "away_temperature": 16,
            "sleep": None,
        },
    )
    assert "sleepMode" not in profile["routine"]["geoFenceSchedule"]
    client._request.side_effect = [current, None, current, current, current]
    result = await client.apply_schedule_profile(D, profile)
    assert result["verification_status"] == "unconfirmed"


async def test_live_limits_and_new_identity_after_token_wait_block_writes(client, raw):
    _, saved = await capture(client, raw)
    first(raw)["heatSetPoint"] = 70
    thermostat = client.devices[D].thermostat
    old = thermostat["maxHeatSetpoint"]
    thermostat["maxHeatSetpoint"] = 65
    with pytest.raises(CommandError):
        await client.apply_schedule_profile(D, saved)
    assert all(c.args[0] == "GET" for c in client._request.call_args_list)
    thermostat["maxHeatSetpoint"] = old
    api = NativeClient(Mock(), Mock())
    api.devices = client.devices

    async def token():
        if api.session.request.called:
            api.devices[D].raw["deviceInternalID"] = 90887
        return "token"

    api.auth.access_token = token
    api.session.request.return_value = _response(200, raw)

    with pytest.raises((CommandError, InvalidResponse)):
        await api.apply_schedule_profile(D, saved)
    assert [c.args[0] for c in api.session.request.call_args_list] == ["GET"]


async def test_room_descriptions_can_change_but_group_identity_must_match(client, raw):
    first(raw)["priority"] = {"selectedRooms": [{"id": 5, "groupId": 1}, 6]}
    original, _ = await capture(client, raw)
    rooms = first(raw)["priority"]["selectedRooms"]
    rooms[:] = [{"roomId": "6", "name": "Upstairs"}, {"id": "5", "groupId": 1}]
    assert (await client.get_schedule(D))["profile_fingerprint"] == original[
        "profile_fingerprint"
    ]
    rooms[1]["groupId"] = 2
    assert (await client.get_schedule(D))["profile_fingerprint"] != original[
        "profile_fingerprint"
    ]
