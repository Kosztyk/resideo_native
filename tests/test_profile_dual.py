"""T6 Pro profile persistence, device isolation and two-setpoint verification."""

from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
import t6_fixtures
import test_hot_water_homeassistant as fixtures
from t6_fixtures import _monday, _week
from test_profile_roundtrip import caller

from custom_components.resideo_native.protocol import CommandError
from custom_components.resideo_native.protocol.profiles import profile_fingerprint

client = fixtures.client
custom_integrations = fixtures.custom_integrations
api = t6_fixtures.api
DEVICE = "thermostat-1"


async def test_profile_lifecycle_for_four_properties(hass, client, api):
    client.devices = api.devices
    live = {key: _week() for key in client.devices}
    writes = []

    async def request(method, path, body=None):
        location = path.split("/")[3]
        key = f"thermostat-{location}"
        if method == "GET":
            assert path == f"api/v4/locations/{location}/devices/{key}/Schedule"
            return deepcopy(live[key])
        assert (
            method == "PUT"
            and path == f"api/v3/locations/{location}/ThermostatSchedule"
        )
        assert body["deviceIDs"] == [key] and body["scheduleSubType"] == "NA"
        writes.append(key)
        live[key] = deepcopy(dict(body))

    api._request = request
    for method in (
        "get_schedule",
        "present_schedule_profile",
        "save_schedule_profile",
        "apply_schedule_profile",
    ):
        setattr(client, method, getattr(api, method))
    entry = await fixtures.load_entry(hass)
    for key in client.devices:
        call = caller(hass, device=key)
        current = await call("read")
        assert current["dual_setpoints"] and current["write_supported"]
        assert not current["profiles"]["items"]
        saved = await call(
            "create", new_name="Work", expected_revision=current["revision"]
        )
        assert saved["profiles"]["active"] == "Work"

    call = caller(hass, device="thermostat-4")
    current = await call("read")
    fields = {"profile": "Work", "version": current["profiles"]["items"][0]["revision"]}
    draft = (await call("get", **fields))["schedule"]
    monday = draft["days"]["Monday"]
    assert [row["period_type"] for row in monday] == ["Wake", "Home", "Sleep"]
    assert monday[0]["cool_temperature"] == 75
    monday[0]["cool_temperature"] = 78
    edited = await call(
        "update", **fields, expected_revision=draft["revision"], days={"Monday": monday}
    )
    assert edited["profiles"]["active"] == "Custom"
    assert not writes
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    fields["version"] = edited["profiles"]["items"][0]["revision"]
    result = await call("apply", **fields, expected_revision=current["revision"])
    assert result["verification_status"] == "verified"
    assert result["profiles"]["active"] == "Work"
    assert (await call("auto", profile="Work"))["write_skipped"]
    assert writes == ["thermostat-4"]
    rows = {p["periodType"]: p for p in _monday(live["thermostat-4"])}
    assert rows["Wake"] == {**_monday(_week())[0], "coolSetPoint": 78}
    assert rows["Away"] == _monday(_week())[1]
    assert all(live[key] == _week() for key in client.devices if key != "thermostat-4")


@pytest.mark.parametrize(
    "field,value",
    [
        ("heatSetPoint", 67),
        ("coolSetPoint", 78),
        ("coolSetPoint", "75"),
        ("periodType", "Home"),
        ("isCancelled", True),
    ],
)
async def test_profile_verifies_both_temperatures_and_native_flags(api, field, value):
    live, profile = await api.read_schedule_profile(DEVICE)
    assert live["profile_fingerprint"] == profile_fingerprint(profile)
    current = _week()
    _monday(current)[0]["coolSetPoint"] = 78
    wrong = _week()
    _monday(wrong)[0][field] = value
    api._request = AsyncMock(side_effect=[current, None, *([wrong] * 5)])
    result = await api.apply_schedule_profile(DEVICE, profile)
    assert result["verification_status"] == "unconfirmed"
    assert result["profile_fingerprint"] != profile_fingerprint(profile)


async def test_profile_matches_native_defaults_but_retains_disabled_slots(api):
    row = _monday(api._request.return_value)[0]
    del row["isCancelled"]
    row["coolSetpoint"] = row.pop("coolSetPoint")
    live, saved = await api.read_schedule_profile(DEVICE)
    assert live["profile_fingerprint"] == profile_fingerprint(saved)
    row["isCancelled"] = None
    assert (await api.apply_schedule_profile(DEVICE, saved))["write_skipped"]
    assert all(call.args[0] == "GET" for call in api._request.call_args_list)
    _monday(api._request.return_value)[1]["coolSetPoint"] = 80
    assert (await api.get_schedule(DEVICE))[
        "profile_fingerprint"
    ] != profile_fingerprint(saved)


async def test_profile_rejects_mixed_targets_modes_and_invalid_limits(api):
    _, saved = await api.read_schedule_profile(DEVICE)
    with pytest.raises(CommandError):
        await api.apply_schedule_profile("thermostat-2", saved)
    for schema in (
        {"scheduleSubType": "EMEA"},
        {"scheduleSubType": "None"},
        {"scheduleType": "None"},
        {"scheduleType": "Geofence", "geoFenceSchedule": {}},
        {"scheduleType": "Partner"},
    ):
        api._request.return_value = {**_week(), **schema}
        with pytest.raises(CommandError):
            await api.apply_schedule_profile(DEVICE, saved)
    api._request.return_value = _week()
    api.devices[DEVICE].thermostat["maxCoolSetpoint"] = 74
    with pytest.raises(CommandError):
        await api.apply_schedule_profile(DEVICE, saved)
    assert all(call.args[0] == "GET" for call in api._request.call_args_list)


async def test_profile_cannot_move_a_legacy_clock_to_another_named_slot(api):
    rows = _monday(api._request.return_value)
    rows[0]["startTime"] = "06:32:00"
    _, saved = await api.read_schedule_profile(DEVICE)
    rows[0]["startTime"] = "06:30:00"
    rows[2]["startTime"] = "06:32:00"
    with pytest.raises(CommandError, match="15-minute"):
        await api.apply_schedule_profile(DEVICE, saved)
    assert all(call.args[0] == "GET" for call in api._request.call_args_list)


async def test_initial_profile_needs_an_explicit_complete_week_and_application(api):
    empty = {"scheduleType": "None", "timedSchedule": None}
    api._request.side_effect = [empty, [_week()]]
    live = await api.get_schedule(DEVICE)
    api._request.side_effect = [empty, [_week()]] * 3
    week = live["template_days"]
    for days in (None, {"Monday": week["Monday"]}):
        with pytest.raises(CommandError):
            await api.save_schedule_profile(DEVICE, live["revision"], days=days)
    saved, _ = await api.save_schedule_profile(DEVICE, live["revision"], days=week)
    assert all(call.args[0] == "GET" for call in api._request.call_args_list)
    assert _monday(saved["routine"])[1]["isCancelled"] is True
    assert _monday(saved["routine"])[1]["coolSetPoint"] == 82
    api._request.side_effect = [empty, [_week()], None, saved["routine"]]
    result = await api.apply_schedule_profile(
        DEVICE, saved, expected_revision=live["revision"]
    )
    assert result["verification_status"] == "verified"
    assert api._request.call_args_list[-2].args[2] == {
        **saved["routine"],
        "deviceIDs": [DEVICE],
    }


@pytest.mark.parametrize("with_template", [False, True])
async def test_partial_profile_cannot_seed_a_first_week(api, with_template):
    """Existing weeks may omit a slot, but creating a week needs all four."""
    _monday(api._request.return_value).pop(1)
    _, profile = await api.read_schedule_profile(DEVICE)
    empty = {"scheduleType": "None", "timedSchedule": None}
    api._request.side_effect = [
        empty,
        [_week()] if with_template else [],
        None,
        profile["routine"],
    ]
    with pytest.raises(CommandError, match="all four"):
        await api.apply_schedule_profile(DEVICE, profile)
    assert all(call.args[0] == "GET" for call in api._request.call_args_list)


async def test_first_week_checks_cancelled_slot_clock_too(api):
    """First creation cannot inherit an old time outside the current increment."""
    _monday(api._request.return_value)[1]["startTime"] = "08:17:00"
    _, profile = await api.read_schedule_profile(DEVICE)
    assert (await api.apply_schedule_profile(DEVICE, profile))["write_skipped"]
    empty = {"scheduleType": "None", "timedSchedule": None}
    api._request.side_effect = [empty, [], None, profile["routine"]]
    with pytest.raises(CommandError, match="15-minute"):
        await api.apply_schedule_profile(DEVICE, profile)
    assert all(call.args[0] == "GET" for call in api._request.call_args_list)


async def test_profile_cannot_reactivate_an_off_grid_slot(api):
    row = _monday(api._request.return_value)[1]
    row.update(startTime="08:17:00", isCancelled=False)
    _, profile = await api.read_schedule_profile(DEVICE)
    row["isCancelled"] = True
    api._request.side_effect = [api._request.return_value, None, profile["routine"]]
    with pytest.raises(CommandError, match="15-minute"):
        await api.apply_schedule_profile(DEVICE, profile)
    assert all(call.args[0] == "GET" for call in api._request.call_args_list)


async def test_profile_keeps_existing_sparse_slots_and_unchanged_legacy_times(api):
    rows = _monday(api._request.return_value)
    rows.pop(2)
    rows[0]["startTime"] = "06:32:00"
    rows[1]["startTime"] = "08:17:00"
    _, profile = await api.read_schedule_profile(DEVICE)
    rows[0]["coolSetPoint"] = 78
    api._request.side_effect = [api._request.return_value, None, profile["routine"]]
    result = await api.apply_schedule_profile(DEVICE, profile)
    assert result["verification_status"] == "verified"
    written = api._request.call_args_list[-2].args[2]
    assert _monday(written) == _monday(profile["routine"])
