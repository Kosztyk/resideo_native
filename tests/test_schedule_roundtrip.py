"""Model-specific scheduler display and lossless partial-week changes."""

from copy import deepcopy

import pytest

from custom_components.resideo_native.protocol.errors import CommandError
from custom_components.resideo_native.protocol.schedules import DAYS, merge_days, present, revision
from custom_components.resideo_native.protocol.schedule_rules import geofence_profile, geofence_settings
from test_schedules import client, raw


def test_temperature_and_time_edits_preserve_native_identity_and_precision(client, raw):
    device = client.devices["T6R-parent"]
    morning, evening = raw["timedSchedule"]["days"][0]["periods"]
    morning["fanSwitch"] = {"position": "Auto"}
    evening.update(heatSetPoint=70, fanSwitch={"position": "On"}, priority={"selectedRooms": [4]})
    exact = present(raw, device, False)["days"]["Monday"][1]["temperature"]
    assert exact == 21.111111
    for new_time in ("22:30", "22:15"):
        changes = [{"time": new_time, "temperature": exact, "source_time": "22:30"}]
        merged = merge_days(raw, {"Monday": changes}, device, False)
        assert merged[0]["periods"] == [{**evening, "startTime": new_time + ":00"}]
    plain = merge_days(raw, {"Monday": [{"time": "22:30", "temperature": exact}]}, device, False)
    assert plain[0]["periods"][0]["fanSwitch"] == {"position": "On"}
    with pytest.raises(CommandError, match="source_time"):
        merge_days(raw, {"Monday": [{"time": "08:00", "temperature": 19}]}, device, False)
    with pytest.raises(CommandError, match="missing or referenced twice"):
        merge_days(raw, {"Monday": [{"time": "08:00", "temperature": 19, "source_time": "01:00"}]}, device, False)


def test_missing_step_defaults_and_untouched_off_grid_time_survives(client, raw):
    device = client.devices["T6R-parent"]
    device.raw.pop("allowedTimeIncrements", None)
    raw["timedSchedule"]["days"][0]["periods"][0]["startTime"] = "06:07:00"
    displayed = present(raw, device, False)
    assert displayed["time_step_minutes"] == 15
    monday = displayed["days"]["Monday"]
    monday[1]["temperature"] = 20
    merged = merge_days(raw, {"Monday": monday}, device, False)
    assert merged[0]["periods"][0]["startTime"] == "06:07:00"
    monday[0]["time"] = "06:08"
    with pytest.raises(CommandError, match="15-minute"):
        merge_days(raw, {"Monday": monday}, device, False)
    device.raw["allowedTimeIncrements"] = 5
    assert device.schedule_time_step == 5


def test_geofence_alias_and_subset_sleep_keep_unedited_wire_fields(client):
    device = client.devices["T6R-parent"]
    sleep = {"heatSetpoint": 70, "coolSetpoint": 0, "fanSwitch": {"position": "Auto"},
             "triggers": [{"days": ["Monday", "Tuesday"], "startTime": "22:00", "endTime": "06:00", "extra": 7}]}
    raw = {"geoFenceSchedule": {"homePeriod": {"heatSetpoint": 68}, "awayPeriod": {"heatSetpoint": 70, "coolSetpoint": 0}, "sleepMode": sleep}}
    profile = geofence_profile(raw, device)
    assert profile["away_temperature"] == 21 and profile["sleep_days"] == ["Monday", "Tuesday"]
    changes = {"home_temperature": 21, "away_temperature": 21}
    native = geofence_settings(raw, device, changes)
    assert native["awayPeriod"] == {"heatSetPoint": 70, "coolSetPoint": 0}
    assert native["sleepMode"] == sleep
    changes["sleep"] = {**profile["sleep"], "end_time": "07:00"}
    edited = geofence_settings(raw, device, changes)["sleepMode"]
    assert edited["heatSetPoint"] == 70 and edited["fanSwitch"] == sleep["fanSwitch"]
    assert edited["triggers"] == [{"days": ["Monday", "Tuesday"], "startTime": "22:00:00", "endTime": "07:00:00", "extra": 7}]
    assert sleep["triggers"][0]["endTime"] == "06:00"
    raw["geoFenceSchedule"]["sleepMode"]["triggers"].append(dict(sleep["triggers"][0], days=["Friday"]))
    with pytest.raises(CommandError, match="safely edit"):
        geofence_settings(raw, device, changes)
    del changes["sleep"]
    assert geofence_settings(raw, device, changes)["sleepMode"] == sleep


async def test_rounding_does_not_hide_unapplied_wire_value(client, raw):
    raw["timedSchedule"]["days"][0]["periods"][0]["heatSetPoint"] = 68
    response = deepcopy(raw)
    response["timedSchedule"]["days"][0]["periods"][0]["heatSetPoint"] = 70
    client._request.side_effect = [raw, None, *[response] * 5]
    monday = present(raw, client.devices["T6R-parent"], False)["days"]["Monday"]
    monday[0]["temperature"] = 21  # request sends 69.8 F, returned 70 F displays equally
    result = await client.set_schedule("T6R-parent", {"Monday": monday}, revision(raw, client.devices["T6R-parent"]))
    assert result["verification_status"] == "unconfirmed"
    assert result["mismatched_days"] == ["Monday"]


def test_sparse_dhw_creation_with_week_wrap_and_invalid_repeats(client):
    device = client.devices["T6R-parent"]
    days = {day: [] for day in DAYS}
    days["Sunday"] = [{"time": "23:00", "state": "On"}]
    days["Monday"] = [{"time": "01:00", "state": "Off"}]
    merged = merge_days({"timedSchedule": None}, days, device, True)
    assert merged[0]["periods"] == [{"startTime": "01:00:00", "dhwState": "Off"}]
    assert merged[3]["periods"] == []
    days["Thursday"] = [{"time": "08:00", "state": "On"}]
    with pytest.raises(CommandError, match="alternate"):
        merge_days({"timedSchedule": None}, days, device, True)
    days["Thursday"] = [{"time": f"0{hour}:00", "state": "On"} for hour in range(1, 5)]
    with pytest.raises(CommandError, match="three On windows"):
        merge_days({"timedSchedule": None}, days, device, True)


def test_hot_water_validates_native_events_in_local_week_order(client):
    device = client.devices["T6R-parent"]
    # The native response starts on Sunday and lists its two events out of order.
    sunday = {"day": "Sunday", "periods": [
        {"startTime": "23:00", "dhwState": "On"}, {"startTime": "01:00", "dhwState": "Off"}]}
    raw = {"timedSchedule": {"days": [
        sunday, {"day": "Tuesday", "periods": [{"startTime": "00:30", "dhwState": "Off"}]},
        {"day": "Saturday", "periods": [{"startTime": "22:00", "dhwState": "On"}]},
    ]}}
    before = deepcopy(raw)
    monday = [{"time": "00:40", "state": "Off"}, {"time": "06:00", "state": "On"}, {"time": "08:00", "state": "Off"}]
    changed = merge_days(raw, {"Monday": monday, "Tuesday": []}, device, True)
    assert [day["day"] for day in changed] == ["Monday", "Tuesday", "Saturday", "Sunday"]
    assert changed[-1] == sunday and before == raw
    with pytest.raises(CommandError, match="alternate"):
        merge_days(raw, {"Monday": monday + [{"time": "09:00", "state": "Off"}], "Tuesday": []}, device, True)


async def test_copy_and_json_restore_exact_temperature_across_days(client, raw):
    import json
    raw["timedSchedule"]["days"][0]["periods"][0]["heatSetPoint"] = 70
    # Tuesday already displays 21°C, but holds a different precise setting.
    raw["timedSchedule"]["days"][1]["periods"][0]["heatSetPoint"] = 69.8
    raw["timedSchedule"]["days"][2]["periods"] = []
    sent = []
    wire = raw

    async def transport(method, path, body=None):
        nonlocal wire
        if method == "PUT":
            sent.append(body)
            wire = body
        return wire

    client._request.side_effect = transport
    current = await client.get_schedule("T6R-parent")
    monday = current["days"]["Monday"]
    assert monday[0]["temperature"] == 21.111111
    assert current["days"]["Tuesday"][0]["temperature"] == 21
    backup = json.loads(json.dumps(current["days"]))
    result = await client.set_schedule("T6R-parent", {"Tuesday": monday, "Wednesday": backup["Monday"]}, current["revision"])
    assert result["verification_status"] == "verified"
    written = {day["day"]: day["periods"] for day in sent[0]["timedSchedule"]["days"]}
    assert written["Tuesday"][0]["heatSetPoint"] == written["Wednesday"][0]["heatSetPoint"] == 70
    # A caller explicitly supplying the rounded display value is a real edit.
    replacement = deepcopy(result["days"]["Wednesday"])
    replacement[0]["temperature"] = 21
    result = await client.set_schedule("T6R-parent", {"Wednesday": replacement}, result["revision"])
    assert result["verification_status"] == "verified"
    assert sent[-1]["timedSchedule"]["days"][2]["periods"][0]["heatSetPoint"] == 69.8


def test_geofence_rounded_boundary_keeps_original_only_for_the_same_field(client):
    device = client.devices["T6R-parent"]
    device.thermostat["minHeatSetpoint"] = 45
    raw = {"geoFenceSchedule": {
        "homePeriod": {"heatSetPoint": 68},
        "awayPeriod": {"heatSetPoint": 45},
        "sleepMode": {"heatSetPoint": 45, "triggers": [
            {"days": ["Monday"], "startTime": "22:00", "endTime": "06:00"}
        ]},
    }}
    shown = geofence_profile(raw, device)
    assert shown["away_temperature"] == shown["sleep"]["temperature"] == 7
    assert device.temperature_limits("heat")[0] > 7
    changes = {"home_temperature": 21, "away_temperature": 7,
               "sleep": {**shown["sleep"], "end_time": "07:00"}}
    payload = geofence_settings(raw, device, changes)
    assert payload["awayPeriod"]["heatSetPoint"] == payload["sleepMode"]["heatSetPoint"] == 45
    with pytest.raises(CommandError, match="outside"):
        geofence_settings(raw, device, {**changes, "home_temperature": 7})
