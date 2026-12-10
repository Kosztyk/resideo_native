"""Cross-day precision, device scope and clearing a complete DHW week."""

from copy import deepcopy

import pytest
import test_schedules
from test_schedule_wire_verification import DEVICE, _heat, _serve, _unconfirmed

from custom_components.resideo_native.protocol.errors import InvalidResponse
from custom_components.resideo_native.protocol.schedules import (
    present,
    revision,
    timed_body,
)

client = test_schedules.client
raw = test_schedules.raw
ZONE = "DHW-zone-not-the-command-address"


@pytest.mark.parametrize("native", [69, "69", 70, 70.12345])
@pytest.mark.parametrize("echo", [True, False])
async def test_copy_reuses_native_value_and_rejoins_before_and_after_save(
    client, raw, native, echo
):
    device = client.devices[DEVICE]
    source = raw["timedSchedule"]["days"][0]["periods"][0]
    source["heatSetPoint"] = native
    week = present(raw, device, False)
    # With identical settings the draft can group immediately on copy.
    assert week["grouping_keys"]["Monday"] == week["grouping_keys"]["Tuesday"]

    def normalize(observed):
        if not echo:
            observed["timedSchedule"]["days"][1]["periods"][0]["heatSetPoint"] = float(
                native
            )

    writes = _serve(client, raw, normalize)
    result = await client.set_schedule(
        DEVICE, {"Tuesday": week["days"]["Monday"]}, revision(raw, client.devices[DEVICE])
    )
    assert len(writes) == 1
    assert writes[0]["timedSchedule"]["days"][1]["periods"][0]["heatSetPoint"] == float(
        native
    )
    assert result["verification_status"] == "verified"
    assert result["grouping_keys"]["Monday"] == result["grouping_keys"]["Tuesday"]
    assert result["days"]["Monday"] == result["days"]["Tuesday"]


async def test_copy_still_rejects_real_wire_difference_and_keeps_destination_settings(
    client, raw
):
    device = client.devices[DEVICE]
    first, second = raw["timedSchedule"]["days"][:2]
    first["periods"][0].update(heatSetPoint=69, fanSwitch="On")
    second["periods"][0].update(fanSwitch="Auto", priority={"selectedRooms": [3]})
    week = present(raw, device, False)
    assert week["grouping_keys"]["Monday"] != week["grouping_keys"]["Tuesday"]

    def alter(observed):
        observed["timedSchedule"]["days"][1]["periods"][0]["heatSetPoint"] = 69.000001

    writes = _serve(client, raw, alter)
    result = await client.set_schedule(
        DEVICE, {"Tuesday": week["days"]["Monday"]}, revision(raw, client.devices[DEVICE])
    )
    _unconfirmed(result, writes)
    assert result["mismatched_days"] == ["Tuesday"]
    saved = writes[0]["timedSchedule"]["days"][1]["periods"][0]
    assert saved["heatSetPoint"] == 69
    assert saved["fanSwitch"] == "Auto" and saved["priority"] == {"selectedRooms": [3]}


def test_ambiguous_wire_values_are_preserved_independently(client, raw):
    device = client.devices[DEVICE]
    first, second = raw["timedSchedule"]["days"][:2]
    first["periods"][0]["heatSetPoint"] = 69
    second["periods"][0]["heatSetPoint"] = 69.000001
    week = present(raw, device, False)
    assert week["days"]["Monday"] == week["days"]["Tuesday"]
    assert week["grouping_keys"]["Monday"] != week["grouping_keys"]["Tuesday"]
    saved = timed_body(raw, week["days"], device)["timedSchedule"]["days"]
    assert [day["periods"][0]["heatSetPoint"] for day in saved[:2]] == [69, 69.000001]


@pytest.mark.parametrize(
    "scope",
    [
        {"deviceIDs": ["other"]},
        {"DeviceIds": ["other"]},
        {"deviceId": "other"},
        {"deviceID": ZONE},
        {"deviceID": DEVICE, "deviceIds": ["other"]},
        {"deviceInternalID": 77},
        {"locationId": "other"},
        {"deviceIDs": [DEVICE, {}]},
    ],
)
async def test_conflicting_identity_cannot_be_displayed_or_written_or_verified(
    client, raw, scope
):
    client.devices[DEVICE].raw["deviceInternalID"] = 42
    conflict = {**raw, **scope}
    client._request.return_value = conflict
    with pytest.raises(InvalidResponse, match="requested device"):
        await client.get_schedule(DEVICE)
    with pytest.raises(InvalidResponse, match="requested device"):
        await _heat(client, conflict)
    assert [call.args[0] for call in client._request.call_args_list] == ["GET", "GET"]
    writes = _serve(client, raw, lambda observed: observed.update(scope))
    response = await _heat(client, raw)
    _unconfirmed(response, writes)
    assert "days" not in response
    assert "other" not in response["readback_error"]


async def test_temporary_scope_conflict_retries_only_reads(client, raw):
    device = client.devices[DEVICE]
    device.raw["deviceInternalID"] = 42
    saved = timed_body(raw, {"Monday": [{"time": "06:30", "temperature": 20}]}, device)
    saved.update(
        deviceInternalID="42",
        locationID=int(device.location_id),
        DeviceIds=[DEVICE, "other"],
    )
    wrong = deepcopy(saved)
    wrong["timedSchedule"]["deviceId"] = "other"
    client._request.side_effect = [raw, None, wrong, saved]
    result = await _heat(client, raw)
    assert result["verification_status"] == "verified"
    assert result["verification_attempts"] == 2
    assert [c.args[0] for c in client._request.call_args_list] == [
        "GET",
        "PUT",
        "GET",
        "GET",
    ]


def _water():
    periods = [
        {"startTime": "07:00", "dhwState": "On"},
        {"startTime": "08:00", "dhwState": "Off"},
    ]
    return {
        "scheduleType": "Timed",
        "scheduleSubType": "EMEA",
        "timedSchedule": {"days": [{"day": "Monday", "periods": periods}]},
    }


@pytest.mark.parametrize("target", [DEVICE, ZONE])
async def test_clearing_last_window_can_remove_timed_schema(client, target):
    raw = _water()
    empty = {"scheduleType": "None", "timedSchedule": None, "deviceId": target}
    client._request.side_effect = [raw, None, raw, empty]
    result = await client.set_schedule(
        DEVICE, {"Monday": []}, revision(raw, client.devices[DEVICE], hot_water=True), hot_water=True
    )
    assert result["verification_status"] == "verified"
    assert result["days"] == {} and result["requires_full_week"]
    assert result["verification_attempts"] == 2
    assert [c.args[0] for c in client._request.call_args_list] == [
        "GET",
        "PUT",
        "GET",
        "GET",
    ]


@pytest.mark.parametrize(
    "change",
    [
        "remaining",
        "missing",
        "other",
        "schema",
        "geofence",
        "mode",
        "metadata",
        "not_null",
    ],
)
async def test_empty_dhw_exception_is_narrow(client, change):
    raw = _water()
    empty = {"scheduleType": "None", "timedSchedule": None}
    if change == "remaining":
        monday = raw["timedSchedule"]["days"][0]
        raw["timedSchedule"]["days"].append({**deepcopy(monday), "day": "Tuesday"})
    elif change == "missing":
        del empty["timedSchedule"]
    elif change == "other":
        empty["deviceIDs"] = ["other"]
    elif change == "schema":
        empty["scheduleSubType"] = "NA"
    elif change == "geofence":
        empty["geoFenceSchedule"] = {"homePeriod": {}}
    elif change == "mode":
        empty["scheduleType"] = "Geofence"
    elif change == "metadata":
        raw["timedSchedule"]["days"][0]["vendor"] = "required"
    elif change == "not_null":
        empty["timedSchedule"] = {"days": []}
    client._request.side_effect = [raw, None, *[empty] * 5]
    result = await client.set_schedule(
        DEVICE, {"Monday": []}, revision(raw, client.devices[DEVICE], hot_water=True), hot_water=True
    )
    _unconfirmed(
        result, [c for c in client._request.call_args_list if c.args[0] == "PUT"]
    )


async def test_empty_assignment_list_is_optional_for_device_scoped_dhw(client, raw):
    heating = raw
    raw = _water()
    empty = {
        "scheduleType": "None",
        "deviceIDs": [],
        "deviceID": None,
        "timedSchedule": None,
    }
    client._request.side_effect = [raw, None, empty]
    result = await client.set_schedule(
        DEVICE, {"Monday": []}, revision(raw, client.devices[DEVICE], hot_water=True), hot_water=True
    )
    assert result["verification_status"] == "verified"
    client._request.side_effect = [{**raw, "DeviceIDs": []}, {**heating, "DeviceIDs": []}]
    assert (await client.get_schedule(DEVICE, hot_water=True))["write_supported"]
    with pytest.raises(InvalidResponse, match="requested device"):
        await client.get_schedule(DEVICE)


@pytest.mark.parametrize("zone_id", [[], {}, ["other"], {"id": "other"}, 123])
async def test_unsupported_hot_water_zone_shape_cannot_address_parent_schedule(
    client, raw, zone_id
):
    from custom_components.resideo_native.protocol.errors import CommandError

    client.devices[DEVICE].raw["dhwZone"]["deviceId"] = zone_id
    with pytest.raises(CommandError, match="no hot-water zone"):
        await client.get_schedule(DEVICE, hot_water=True)
    assert not client._request.called
    # An invalid zone must not affect the ordinary heating schedule.
    client._request.return_value = {**raw, "DeviceID": DEVICE}
    assert (await client.get_schedule(DEVICE))["write_supported"]


async def test_numeric_zone_response_matches_known_text_id_only_for_dhw(client, raw):
    zone = client.devices[DEVICE].raw["dhwZone"]
    zone["deviceID"] = "123"
    zone.pop("deviceId")
    client._request.return_value = {**_water(), "DeviceIds": [123]}
    assert (await client.get_schedule(DEVICE, hot_water=True))["write_supported"]
    client._request.return_value = {**raw, "DeviceIds": [123]}
    with pytest.raises(InvalidResponse, match="requested device"):
        await client.get_schedule(DEVICE)


async def test_geofence_verification_also_checks_nested_identity(client, raw):
    raw["geoFenceSchedule"] = {
        "homePeriod": {"heatSetPoint": 68},
        "awayPeriod": {"heatSetPoint": 59},
    }

    def alter(observed):
        observed["geoFenceSchedule"]["DeviceID"] = "foreign"

    writes = _serve(client, raw, alter)
    result = await client.set_schedule_mode(
        DEVICE, "Geofence", revision(raw, client.devices[DEVICE]), confirm_change=True
    )
    _unconfirmed(result, writes)
    assert "foreign" not in str(result)


@pytest.mark.parametrize("operation", ["heat", "water", "geofence", "status"])
@pytest.mark.parametrize("stage", ["before_write", "readback"])
async def test_identity_change_during_get_cannot_authorize_or_verify(
    client, raw, operation, stage
):
    from dhw_fixtures import dhw_locations

    water = operation == "water"
    device = client.devices[DEVICE]
    source = _water() if water else raw
    if water:
        source["deviceID"] = ZONE
    else:
        device.raw.pop("deviceInternalID", None)
        source["deviceInternalID"] = 132
    writes = []

    async def request(method, path, body=None):
        if method == "PUT":
            writes.append(body)
            return None
        if bool(writes) == (stage == "readback"):
            # Also exercise in-place mutation and conflict learned only from GET.
            if water:
                device.raw["dhwZone"]["deviceId"] = "replacement"
            else:
                device.raw["deviceInternalID"] = 765
        if not writes:
            return source
        if operation == "status":
            locations = dhw_locations()
            locations[0]["devices"][-1]["scheduleStatus"] = "Resume"
            return locations
        return writes[0]  # Omitted internal identity cannot hide a replacement.

    client._request.side_effect = request
    if operation == "status":
        call = client.set_schedule_enabled(DEVICE, True, revision(source, client.devices[DEVICE]))
    elif operation == "geofence":
        call = client.set_schedule_mode(
            DEVICE,
            "Geofence",
            revision(source, client.devices[DEVICE]),
            confirm_change=True,
            geofence={"home_temperature": 20, "away_temperature": 16},
        )
    else:
        call = client.set_schedule(
            DEVICE, {"Monday": []}, revision(source, client.devices[DEVICE], hot_water=water), hot_water=water
        )
    if stage == "before_write":
        with pytest.raises(InvalidResponse):
            await call
        assert not writes
    else:
        _unconfirmed(await call, writes)


async def test_status_from_replacement_never_confirms_or_changes_cached_capabilities(
    client, raw, monkeypatch
):
    from unittest.mock import Mock

    from dhw_fixtures import dhw_locations

    client.devices[DEVICE].raw["deviceInternalID"] = 1234
    locations = dhw_locations()
    locations[0]["devices"][-1].update(scheduleStatus="Resume", deviceInternalID=7654)
    apply = Mock()
    monkeypatch.setattr(client.capabilities, "apply_modes", apply)
    client._request.side_effect = [raw, None, *[locations] * 5]
    result = await client.set_schedule_enabled(DEVICE, True, revision(raw, client.devices[DEVICE]))
    assert result["verification_status"] == "unconfirmed"
    assert result["schedule_enabled"] is None
    # Other devices in the account still contribute safety observations.
    assert {call.args[0].device_id for call in apply.call_args_list} == {"T6-test"}


async def test_status_accepts_omitted_id_but_checks_final_schedule_identity(
    client, raw
):
    from dhw_fixtures import dhw_locations

    client.devices[DEVICE].raw["deviceInternalID"] = 1234
    locations = dhw_locations()
    locations[0]["devices"][-1].update(scheduleStatus="Resume")
    client._request.side_effect = [
        raw,
        None,
        locations,
        {**raw, "deviceInternalID": 7654},
    ]
    result = await client.set_schedule_enabled(DEVICE, True, revision(raw, client.devices[DEVICE]))
    assert result["verification_status"] == "unconfirmed"
    assert result["schedule_content_refreshed"] is False


@pytest.mark.parametrize("same_clock", [False, True])
async def test_explicit_copy_preserves_exact_source_temperature_only(
    client, raw, same_clock
):
    device = client.devices[DEVICE]
    mon, tue, wed = raw["timedSchedule"]["days"][:3]
    mon["periods"][0].update(
        heatSetPoint=69, fanSwitch="On", priority={"selectedRooms": [1]}
    )
    tue["periods"][0].update(
        heatSetPoint=69.000001, fanSwitch="Auto", priority={"selectedRooms": [2]}
    )
    wed["periods"][0].update(heatSetPoint=69.000001)
    week = present(raw, device, False)
    assert week["precision_keys"]["Monday"][0]
    assert week["precision_keys"]["Tuesday"][0] == ""
    copied = {
        **week["days"]["Monday"][0],
        "temperature_source": {"day": "Monday", "index": 0},
    }
    if not same_clock:
        copied.update(time="07:00", source_time="06:30")
    # Changing Monday in the same request cannot change Tuesday's source.
    changes = {
        "Monday": [{**week["days"]["Monday"][0], "temperature_source": None}],
        "Tuesday": [copied],
        "Wednesday": [{**copied, "temperature_source": {"day": "Tuesday", "index": 0}}],
    }
    writes = _serve(client, raw, lambda _: None)
    result = await client.set_schedule(DEVICE, changes, revision(raw, client.devices[DEVICE]))
    assert result["verification_status"] == "verified"
    assert len(writes) == 1
    first = [d["periods"][0] for d in writes[0]["timedSchedule"]["days"][:3]]
    assert [row["heatSetPoint"] for row in first] == [69.000001, 69, 69.000001]
    assert first[1]["fanSwitch"] == "Auto"
    assert first[1]["priority"] == {"selectedRooms": [2]}
    assert "temperature_source" not in str(writes)


@pytest.mark.parametrize(
    "hint",
    [
        {"day": "Monday", "index": True},
        {"day": "Monday", "index": -1},
        {"day": "Monday", "index": 90},
        {"day": "Monday", "index": 0, "priority": {}},
        {"day": "Monday", "index": 1},  # actual temperature differs
        {"day": [], "index": 0},
        {"day": "Funday", "index": 0},
        "Monday",
        [],
    ],
)
async def test_invalid_copy_reference_never_writes(client, raw, hint):
    from custom_components.resideo_native.protocol.errors import CommandError

    client._request.return_value = raw
    changes = {
        "Tuesday": [{"time": "06:30", "temperature": 19, "temperature_source": hint}]
    }
    with pytest.raises(CommandError, match="no write was sent"):
        await client.set_schedule(DEVICE, changes, revision(raw, client.devices[DEVICE]))
    assert client._request.await_count == 1


@pytest.mark.parametrize("operation", ["heat", "water", "geofence", "status"])
@pytest.mark.parametrize("retry", [False, True])
async def test_schedule_http_send_rechecks_identity_after_token_acquisition(
    client, raw, operation, retry
):
    from unittest.mock import Mock

    from test_account_limits import _response

    from custom_components.resideo_native.protocol.client import NativeClient

    source = _water() if operation == "water" else raw
    session = Mock()
    session.request.side_effect = [_response(200, source), _response(401)]
    auth = Mock()
    api = NativeClient(session, auth)
    api.devices = client.devices

    async def access_token(**kwargs):
        if (retry and kwargs.get("rejected_token")) or (
            not retry and session.request.call_count == 1
        ):
            if operation == "water":
                api.devices[DEVICE].raw["dhwZone"]["deviceId"] = "new zone"
            else:
                api.devices[DEVICE].location_id = "another"
        return "token"

    auth.access_token = access_token
    with pytest.raises(InvalidResponse, match="changed"):
        if operation == "status":
            await api.set_schedule_enabled(DEVICE, True, revision(source, api.devices[DEVICE]))
        elif operation == "geofence":
            await api.set_schedule_mode(
                DEVICE,
                "Geofence",
                revision(source, api.devices[DEVICE]),
                confirm_change=True,
                geofence={"home_temperature": 20, "away_temperature": 16},
            )
        else:
            await api.set_schedule(
                DEVICE,
                {"Monday": []},
                revision(source, api.devices[DEVICE], hot_water=operation == 'water'),
                hot_water=operation == "water",
            )
    assert [call.args[0] for call in session.request.call_args_list] == (
        ["GET", "PUT"] if retry else ["GET"]
    )
    if retry:
        sent = session.request.call_args.kwargs["json"]
        assert type(sent) is dict and "target" not in sent
