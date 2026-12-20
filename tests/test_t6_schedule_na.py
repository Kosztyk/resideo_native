"""North American Jasper v4 reads, location templates and v3 timed writes."""

from copy import deepcopy
from unittest.mock import call

import pytest
import t6_fixtures
from t6_fixtures import _monday, _week

from custom_components.resideo_native.protocol import (
    CannotConnect,
    CommandError,
)
from custom_components.resideo_native.protocol.schedule_na import location_template
from custom_components.resideo_native.protocol.schedule_rules import DAYS
from custom_components.resideo_native.protocol.schedule_target import (
    ScheduleTargetChanged,
)
from custom_components.resideo_native.protocol.schedules import (
    present,
    revision,
    timed_body,
)

api = t6_fixtures.api
DEVICE = "thermostat-3"
GET = "api/v4/locations/3/devices/thermostat-3/Schedule"
PUT = "api/v3/locations/3/ThermostatSchedule"
TEMPLATES = "api/v2/locations/3/DefaultScheduleTemplates"
EMPTY = {"scheduleType": "None", "scheduleSubType": "None", "timedSchedule": None}
WAKE = {
    "time": "07:00",
    "temperature": 68,
    "cool_temperature": 76,
    "period_type": "Wake",
}


async def test_named_slots_drive_edits_not_clocks_or_property_names(api):
    raw = api._request.return_value
    rows = _monday(raw)
    rows[0]["fanSwitch"] = "On"
    rows[1]["startTime"] = rows[0]["startTime"]
    rows[1]["fanSwitch"] = "Circulate"
    rows[2]["priority"] = {"selectedRooms": ["private-room"]}
    before = deepcopy(raw)
    current = await api.get_schedule(DEVICE)
    assert current["dual_setpoints"] and current["write_supported"]
    assert current["period_types"] == ["Wake", "Away", "Home", "Sleep"]
    assert current["max_periods_per_day"] == 4 and current["time_step_minutes"] == 15
    assert current["minimum_setpoint_gap"] == 3
    assert current["cool_temperature_limits"] == [50, 99]
    assert not current["schedule_controls_supported"]
    assert "private-room" not in str(current)
    monday = current["days"]["Monday"]
    assert [p["period_type"] for p in monday] == ["Wake", "Home", "Sleep"]
    assert monday[0]["temperature"] == 68 and monday[0]["cool_temperature"] == 75
    # Reactivate Away at Wake's old time, move Wake and cancel Home.
    changes = {
        "Monday": [
            {
                **monday[0],
                "period_type": "Away",
                "temperature": 63,
                "cool_temperature": 80,
            },
            WAKE,
            monday[-1],
        ]
    }
    expected = deepcopy(raw)
    wake, away, home, _ = _monday(expected)
    wake.update(startTime="07:00:00", coolSetPoint=76)
    away.update(heatSetPoint=63, coolSetPoint=80, isCancelled=False)
    home.update(isCancelled=True)
    expected["deviceIDs"] = [DEVICE]
    # Cloud can reorder days and slots, or omit explicit false.
    reply = deepcopy(expected)
    del _monday(reply)[0]["isCancelled"]
    _monday(reply).reverse()
    reply["timedSchedule"]["days"].reverse()
    api._request.side_effect = [raw, None, reply]
    actual = await api.set_schedule(DEVICE, changes, current["revision"])
    assert actual["verification_status"] == "verified"
    assert actual["days"]["Monday"][0]["period_type"] == "Away"
    assert actual["days"]["Monday"][1]["period_type"] == "Wake"
    assert raw == before
    assert api._request.call_args_list == [
        call("GET", GET),
        call("GET", GET),
        call("PUT", PUT, expected),
        call("GET", GET),
    ]


async def test_initial_template_is_suggested_not_live_or_auto_applied(api):
    raw = _week()
    rows = raw["timedSchedule"]["days"]
    rows[1]["periods"][0]["startTime"] = "08:00:00"
    template = {"scheduleType": "Timed", "timedSchedule": {"days": rows[:2]}}
    api._request.side_effect = [EMPTY, [{"scheduleType": "Geofence"}, template]]
    result = await api.get_schedule(DEVICE)
    assert result["days"] == {} and result["requires_full_week"]
    proposed = result["template_days"]
    assert list(proposed) == list(DAYS)
    assert proposed["Friday"][0]["time"] == "06:30:00"
    assert proposed["Saturday"][0]["time"] == "08:00:00"
    assert api._request.call_args_list == [call("GET", GET), call("GET", TEMPLATES)]
    proposed["Monday"][0]["cool_temperature"] = 77
    assert proposed["Tuesday"][0]["cool_temperature"] == 75
    native = location_template([template], api.devices[DEVICE])
    written = timed_body(EMPTY, proposed, api.devices[DEVICE], template=native)
    assert len(_monday(written)) == 4
    assert _monday(written)[1] == {
        "periodType": "Away",
        "startTime": "08:15:00",
        "heatSetPoint": 60,
        "coolSetPoint": 82,
        "isCancelled": True,
    }
    api._request.side_effect = [EMPTY, [template], None, written]
    response = await api.set_schedule(DEVICE, proposed, result["revision"])
    assert response["verification_status"] == "verified"
    assert written["scheduleSubType"] == "NA" and written["deviceIDs"] == [DEVICE]
    assert _monday(written)[0] == {
        "startTime": "06:30:00",
        "periodType": "Wake",
        "isCancelled": False,
        "heatSetPoint": 68,
        "coolSetPoint": 77,
    }


@pytest.mark.parametrize(
    "response", [None, [], CannotConnect(), [_week() | {"scheduleSubType": "EMEA"}]]
)
async def test_unavailable_template_never_blocks_manual_creation(api, response):
    api._request.side_effect = [EMPTY, response, EMPTY, response]
    result = await api.get_schedule(DEVICE)
    assert result["write_supported"] and "template_days" not in result
    with pytest.raises(CommandError, match="all seven days"):
        await api.set_schedule(DEVICE, {"Monday": [WAKE]}, result["revision"])
    assert all(c.args[0] == "GET" for c in api._request.call_args_list)


@pytest.mark.parametrize(
    "patch",
    [
        {"period_type": "Custom1"},
        {"period_type": "P1"},
        {"period_type": None},
        {"time": "07:01"},
        {"time": "25:00"},
        {"temperature": 34},
        {"temperature": False},
        {"cool_temperature": True},
        {"cool_temperature": "75"},
        {"cool_temperature": 72.0, "temperature": 70},
        {"cool_temperature": float("nan")},
        {"cool_temperature": 100},
        {"cool_temperature": 67},
        {"deviceIDs": ["other"]},
        {"isCancelled": True},
        {"source_time": "06:30"},
    ],
)
async def test_invalid_period_never_writes(api, patch):
    raw = api._request.return_value
    with pytest.raises(CommandError, match="no write was sent"):
        await api.set_schedule(
            DEVICE, {"Monday": [{**WAKE, **patch}]}, revision(raw, api.devices[DEVICE])
        )
    assert api._request.call_args_list == [call("GET", GET)]


@pytest.mark.parametrize("auto", ["Auto", "AutoHeat", "AutoCool", "active"])
async def test_auto_without_deadband_can_read_but_not_write(api, auto):
    thermostat = api.devices[DEVICE].thermostat
    thermostat.pop("deadband")
    thermostat["allowedModes"] = ["Off", "Heat", "Cool"]
    if auto == "active":
        thermostat["changeableValues"]["autoChangeoverActive"] = True
    else:
        thermostat["allowedModes"].append(auto)
    current = await api.get_schedule(DEVICE)
    assert current["days"]["Monday"][0]["cool_temperature"] == 75
    assert current["minimum_setpoint_gap"] is None
    assert not current["write_supported"] and "deadband" in current["read_only_reason"]
    with pytest.raises(CommandError, match="deadband"):
        await api.set_schedule(DEVICE, {"Monday": [WAKE]}, current["revision"])
    assert all(c.args[0] == "GET" for c in api._request.call_args_list)


@pytest.mark.parametrize("auto", [False, True])
def test_missing_gap_without_auto_or_explicit_zero_gap(api, auto):
    device = api.devices[DEVICE]
    if auto:
        device.thermostat["deadband"] = 0
    else:
        device.thermostat["allowedModes"] = ["Heat", "Cool"]
        device.thermostat.pop("deadband")
    raw = api._request.return_value
    current = present(raw, device, False)
    assert current["minimum_setpoint_gap"] == 0 and current["write_supported"]
    timed_body(raw, {"Monday": [WAKE]}, device)
    with pytest.raises(CommandError, match="exceed"):
        timed_body(raw, {"Monday": [{**WAKE, "cool_temperature": 68}]}, device)


async def test_grandfathered_clock_must_belong_to_an_active_slot(api):
    raw = api._request.return_value
    wake, away, *_ = _monday(raw)
    wake["startTime"] = away["startTime"] = "06:32:00"
    device = api.devices[DEVICE]
    current = await api.get_schedule(DEVICE)
    rows = current["days"]["Monday"]
    rows[0]["cool_temperature"] = 77
    written = timed_body(raw, {"Monday": rows}, device)
    assert _monday(written)[0]["startTime"] == "06:32:00"
    assert _monday(written)[1] == away
    rows[0]["period_type"] = "Away"
    with pytest.raises(CommandError, match="time increment"):
        await api.set_schedule(DEVICE, {"Monday": rows}, current["revision"])
    assert all(c.args[0] == "GET" for c in api._request.call_args_list)


@pytest.mark.parametrize(
    "case",
    [
        "duplicate",
        "bad_flag",
        "bad_slot",
        "partial",
        "alias",
        "missing_cool",
        "invalid_step",
        "emea",
        "wrong_type",
        "empty_with_periods",
        "step10",
        "bad_limits",
        "unknown",
        "partner",
        "geofence",
    ],
)
async def test_ambiguous_live_schedule_is_read_only(api, case):
    raw = api._request.return_value
    rows = _monday(raw)
    device = api.devices[DEVICE]
    if case == "duplicate":
        rows[0]["periodType"] = "Away"
    elif case == "bad_flag":
        rows[1]["isCancelled"] = 1
    elif case == "bad_slot":
        rows[0]["periodType"] = "Unknown"
    elif case == "partial":
        raw["timedSchedule"]["days"].pop()
    elif case == "alias":
        rows[0]["coolSetpoint"] = 88
    elif case == "missing_cool":
        rows[0].pop("coolSetPoint")
    elif case == "invalid_step":
        device.raw["allowedTimeIncrements"] = "15"
    elif case == "step10":
        device.raw["allowedTimeIncrements"] = 10
    elif case == "bad_limits":
        device.thermostat.pop("minCoolSetpoint")
    elif case == "unknown":
        raw.pop("scheduleSubType")
    elif case == "emea":
        raw["scheduleSubType"] = "EMEA"
    else:
        raw["scheduleType"] = {
            "wrong_type": "Other",
            "partner": "Partner",
            "empty_with_periods": "None",
            "geofence": "Geofence",
        }[case]
    result = await api.get_schedule(DEVICE)
    assert not result["write_supported"] and result["read_only_reason"]
    with pytest.raises(CommandError):
        await api.set_schedule(
            DEVICE, {"Monday": [WAKE]}, result["revision"], confirm_conversion=True
        )
    assert all(c.args[0] == "GET" for c in api._request.call_args_list)


@pytest.mark.parametrize("change", ["cool", "flag", "slot", "schema", "day"])
async def test_readback_requires_exact_dual_payload_without_replaying(api, change):
    raw = api._request.return_value
    device = api.devices[DEVICE]
    draft = {"Monday": [WAKE]}
    returned = timed_body(raw, draft, device)
    if change == "schema":
        returned["scheduleSubType"] = "EMEA"
    elif change == "day":
        returned["timedSchedule"]["days"].pop()
    else:
        _monday(returned)[0].update(
            {
                "cool": {"coolSetPoint": 77},
                "flag": {"isCancelled": True},
                "slot": {"periodType": "Home"},
            }[change]
        )
    api._request.side_effect = [raw, None, *([returned] * 5)]
    result = await api.set_schedule(DEVICE, draft, revision(raw, device))
    assert result["verification_status"] == "unconfirmed"
    assert sum(c.args[0] == "PUT" for c in api._request.call_args_list) == 1


async def test_thermostat_changes_during_read_aborts_write(api):
    raw = api._request.return_value
    device = api.devices[DEVICE]

    async def read(method, path):
        assert method == "GET"
        device.thermostat["maxCoolSetpoint"] = 94
        return raw

    api._request.side_effect = read
    with pytest.raises(CommandError, match="limits"):
        await api.set_schedule(DEVICE, {"Monday": [WAKE]}, revision(raw, device))


async def test_location_revision_and_mode_controls_remain_isolated(api):
    raw = api._request.return_value
    rev = revision(raw, api.devices[DEVICE])
    with pytest.raises(CommandError, match="changed"):
        await api.set_schedule("thermostat-1", {"Monday": [WAKE]}, rev)
    with pytest.raises(CommandError):
        await api.set_schedule_enabled(DEVICE, True, rev)
    with pytest.raises(CommandError):
        await api.set_schedule_mode(DEVICE, "Timed", rev, confirm_change=True)
    raw["locationID"] = 2
    with pytest.raises(ScheduleTargetChanged):
        await api.get_schedule(DEVICE)
    assert all(c.args[0] == "GET" for c in api._request.call_args_list)


def test_native_precision_and_celsius_conversion(api):
    raw = api._request.return_value
    device = api.devices[DEVICE]
    device.thermostat.update(units="Celsius", deadband=1.5)
    _monday(raw)[0]["coolSetPoint"] = 75.1234567
    rows = present(raw, device, False)["days"]["Monday"]
    rows[0]["temperature"] = 20.5
    sent = timed_body(raw, {"Monday": rows}, device)
    assert _monday(sent)[0]["heatSetPoint"] == 68.9
    assert _monday(sent)[0]["coolSetPoint"] == 75.1234567
    rows[0]["cool_temperature"] = 24
    sent = timed_body(raw, {"Monday": rows}, device)
    assert _monday(sent)[0]["coolSetPoint"] == 75.2


async def test_celsius_targets_must_stay_distinct_after_encoding(api):
    device = api.devices[DEVICE]
    device.thermostat.update(units="Celsius", deadband=0)
    # Service calls can supply more precision than the wire format supports.
    wake = {**WAKE, "temperature": 20.9999999, "cool_temperature": 21.0000001}
    with pytest.raises(CommandError, match="exceed"):
        await api.set_schedule(
            DEVICE, {"Monday": [wake]}, revision(api._request.return_value, device)
        )
    assert api._request.call_args_list == [call("GET", GET)]


def test_duplicate_time_or_slot_and_empty_week_rejected(api):
    device = api.devices[DEVICE]
    raw = api._request.return_value
    for changes in (
        {"Monday": [WAKE, {**WAKE, "time": "08:00"}]},
        {"Sunday": [WAKE, {**WAKE, "period_type": "Home"}]},
        {"Monday": [{"time": "07:30", "temperature": 68}]},
        {day: [] for day in DAYS},
    ):
        with pytest.raises(CommandError):
            timed_body(raw, changes, device)


async def test_changed_location_template_invalidates_initial_review(api):
    first = _week()
    second = deepcopy(first)
    _monday(second)[1]["coolSetPoint"] = 81
    api._request.side_effect = [EMPTY, [first], EMPTY, [second]]
    initial = await api.get_schedule(DEVICE)
    with pytest.raises(CommandError, match="changed"):
        await api.set_schedule(DEVICE, initial["template_days"], initial["revision"])
    assert all(c.args[0] == "GET" for c in api._request.call_args_list)


@pytest.mark.parametrize("retained", [True, False])
async def test_readback_protects_inactive_geofence(api, retained):
    raw = _week()
    raw["geoFenceSchedule"] = {
        "homePeriod": {"heatSetPoint": 68, "coolSetPoint": 77},
        "awayPeriod": {"heatSetPoint": 62, "coolSetPoint": 82},
    }
    changes = {"Monday": [WAKE]}
    result = timed_body(raw, changes, api.devices[DEVICE])
    if retained:
        result["geoFenceSchedule"] = deepcopy(raw["geoFenceSchedule"])
    api._request.side_effect = [raw, None] + [result] * 5
    response = await api.set_schedule(
        DEVICE, changes, revision(raw, api.devices[DEVICE])
    )
    assert response["verification_status"] == (
        "verified" if retained else "unconfirmed"
    )


async def test_template_cancel_all_except_one_weekday(api):
    defaults = _week()
    api._request.side_effect = [EMPTY, [defaults], EMPTY, [defaults]]
    current = await api.get_schedule(DEVICE)
    changes = {day: [] for day in DAYS}
    changes["Tuesday"] = [WAKE]
    device = api.devices[DEVICE]
    written = timed_body(
        EMPTY, changes, device, template=location_template([defaults], device)
    )
    assert all(row["isCancelled"] for row in _monday(written))
    assert all(len(day["periods"]) == 4 for day in written["timedSchedule"]["days"])
    with pytest.raises(CommandError, match="four named"):
        timed_body(EMPTY, changes, device)
    api._request.side_effect = [EMPTY, [defaults], None, written]
    response = await api.set_schedule(DEVICE, changes, current["revision"])
    assert response["verification_status"] == "verified"


async def test_set_schedule_rejects_missing_days(api):
    raw = api._request.return_value
    with pytest.raises(CommandError, match="Provide the days"):
        await api.set_schedule(DEVICE, None, revision(raw, api.devices[DEVICE]))
    assert api._request.call_args_list == [call("GET", GET)]
