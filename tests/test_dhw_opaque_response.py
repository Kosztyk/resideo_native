"""Issue #19: parent-scoped legacy DHW GET with opaque root deviceID.

The fixture reflects the reporter's sanitized evidence, not an actual response
body. An opaque ID is response metadata, never a new command address or a
learned hardware ID. The same metadata must identify the reviewed readback.
"""
from copy import deepcopy

import pytest
from test_dhw_identity_diagnostics import (
    native, response, routine, PARENT, ZONE, LOCATION, PARENT_INTERNAL,
)
from custom_components.resideo_native.protocol.errors import CommandError, InvalidResponse
from custom_components.resideo_native.protocol.schedule_target import ScheduleTarget

OPAQUE = "opaque-dhw-service-response-id"
OTHER = "T6-test"
CHANGE = {"Monday": [{"time": "07:10", "state": "On"}, {"time": "08:00", "state": "Off"}]}


@pytest.fixture
def legacy(native):
    device = native.devices[PARENT]
    device.raw["dhwZone"].pop("deviceInternalID")
    native.capabilities.apply_modes(device)
    return native


def legacy_week():
    week = routine()
    week["deviceID"] = OPAQUE
    return week


def serve(client, before, modify=lambda body: body):
    """Use the real NativeClient HTTP boundary with synthetic responses."""
    writes = []

    def reply(method, path, **kwargs):
        assert path.endswith(f"/devices/{PARENT}/dhw/schedule")
        if method == "PUT":
            writes.append(deepcopy(kwargs["json"]))
            return response({})
        observed = {**before, **writes[-1]} if writes else before
        if writes:
            observed = modify(deepcopy(observed))
        return response(observed)

    client.session.request.side_effect = reply
    return writes


@pytest.mark.parametrize("enabled", [False, True])
async def test_reported_signature_reads_edits_and_verifies(legacy, enabled):
    legacy.telemetry.set_dhw_identity_enabled(enabled)
    before = legacy_week()
    before["timedSchedule"]["days"].append({
        "day": "Sunday", "periods": [{"startTime": "10:00", "dhwState": "On"},
                                      {"startTime": "11:00", "dhwState": "Off"}],
    })
    writes = serve(legacy, before)
    original_capabilities = legacy.capabilities.snapshot()
    loaded = await legacy.get_schedule(PARENT, hot_water=True)
    assert loaded["write_supported"]
    saved = await legacy.set_schedule(PARENT, CHANGE, loaded["revision"], hot_water=True)
    assert saved["verification_status"] == "verified"
    assert saved["days"]["Sunday"] == loaded["days"]["Sunday"]
    assert saved["days"]["Monday"][0]["time"] == "07:10:00"
    assert len(writes) == 1 and set(writes[0]) == {"timedSchedule"}
    assert legacy.capabilities.snapshot() == original_capabilities
    assert OPAQUE not in str(saved)
    assert legacy.telemetry.dhw_identity_snapshot()["counts"] == ({"accepted": 3} if enabled else {})
    assert [c.args[0] for c in legacy.session.request.call_args_list] == ["GET", "GET", "PUT", "GET"]


@pytest.mark.parametrize("kind", ["parent", "zone", "internal", "cached", "rejected", "staged", "location", "casefold"])
async def test_known_other_identity_never_becomes_opaque_alias(legacy, kind):
    other = legacy.devices[OTHER]
    if kind == "parent":
        alias = OTHER
    elif kind == "zone":
        other.raw["dhwZone"] = deepcopy(legacy.devices[PARENT].raw["dhwZone"])
        other.raw["dhwZone"]["deviceId"] = OPAQUE
        alias = OPAQUE
    elif kind == "internal":
        other.raw["deviceInternalID"] = OPAQUE
        alias = OPAQUE
    elif kind == "cached":
        other.raw["deviceInternalID"] = OPAQUE
        legacy.capabilities.apply_modes(other)
        del legacy.devices[OTHER]
        alias = OPAQUE
    elif kind == "rejected":
        legacy.discovery_evidence.rejected[OPAQUE] = (LOCATION, {"deviceID": OPAQUE})
        alias = OPAQUE
    elif kind == "staged":
        other = deepcopy(other)
        other.raw["deviceInternalID"] = OPAQUE
        legacy._staged_devices = {**legacy.devices, OTHER: other}
        alias = OPAQUE
    elif kind == "casefold":
        alias = OTHER.upper()
    else:
        alias = LOCATION
    legacy.session.request.return_value = response({**legacy_week(), "deviceID": alias})
    with pytest.raises(InvalidResponse):
        await legacy.get_schedule(PARENT, hot_water=True)
    assert all(c.args[0] == "GET" for c in legacy.session.request.call_args_list)


@pytest.mark.parametrize("change", ["other_root", "missing_root", "foreign_location", "foreign_nested", "foreign_list", "foreign_internal", "known_root"])
async def test_changed_or_conflicting_readback_is_never_verified(legacy, change):
    def alter(observed):
        if change == "other_root":
            observed["deviceID"] = "different-opaque-id"
        elif change == "missing_root":
            observed.pop("deviceID")
        elif change == "foreign_location":
            observed["locationID"] = "foreign-location"
        elif change == "foreign_nested":
            observed["timedSchedule"]["deviceID"] = "foreign-device"
        elif change == "foreign_list":
            observed["deviceIDs"] = [PARENT, "foreign-device"]
        elif change == "foreign_internal":
            observed["deviceInternalID"] = "foreign-internal"
        else:
            observed["deviceID"] = PARENT
        return observed
    writes = serve(legacy, legacy_week(), alter)
    loaded = await legacy.get_schedule(PARENT, hot_water=True)
    result = await legacy.set_schedule(PARENT, CHANGE, loaded["revision"], hot_water=True)
    assert result["verification_status"] == "unconfirmed"
    assert len(writes) == 1
    assert result["verification_attempts"] == 5


@pytest.mark.parametrize("metadata", [
    {"locationID": "foreign-location"}, {"deviceIDs": [PARENT, "foreign-device"]},
    {"deviceInternalID": "foreign-internal"}, {"deviceId": "contradictory-case-alias"},
    {"geoFenceSchedule": {}}, {"scheduleType": "Geofence"}, {"scheduleSubType": "NA"},
    {"timedSchedule": None}, {"deviceID": 123456}, {"deviceID": [OPAQUE]},
    {"deviceID": "\ud800"},
])
async def test_exception_is_narrow_and_does_not_accept_other_invalid_metadata(legacy, metadata):
    legacy.session.request.return_value = response({**legacy_week(), **metadata})
    with pytest.raises(InvalidResponse):
        await legacy.get_schedule(PARENT, hot_water=True)


async def test_known_zone_internal_or_unknown_parent_internal_stays_strict(legacy):
    d = legacy.devices[PARENT]
    d.raw["dhwZone"]["deviceInternalID"] = "different-known-id"
    legacy.session.request.return_value = response(legacy_week())
    with pytest.raises(InvalidResponse):
        await legacy.get_schedule(PARENT, hot_water=True)
    d.raw["dhwZone"].pop("deviceInternalID")
    # No separate discovery evidence for the parent: no relaxed compatibility.
    d.raw.pop("deviceInternalID")
    d.retained_internal_hash = None
    from custom_components.resideo_native.protocol.capabilities import DeviceCapabilities
    legacy.capabilities = DeviceCapabilities()
    with pytest.raises(InvalidResponse):
        await legacy.get_schedule(PARENT, hot_water=True)


def test_direct_validator_and_heating_remain_strict(legacy):
    for water in (False, True):
        with pytest.raises(InvalidResponse):
            ScheduleTarget(legacy.devices[PARENT], water).check_response(legacy_week())


async def test_changed_alias_between_review_and_save_stops_before_put(legacy):
    legacy.session.request.return_value = response(legacy_week())
    loaded = await legacy.get_schedule(PARENT, hot_water=True)
    legacy.session.request.return_value = response({**legacy_week(), "deviceID": "new-opaque-id"})
    with pytest.raises(CommandError, match="Schedule changed"):
        await legacy.set_schedule(PARENT, CHANGE, loaded["revision"], hot_water=True)
    assert all(c.args[0] == "GET" for c in legacy.session.request.call_args_list)


async def test_profiles_bind_opaque_metadata_and_preserve_local_privacy(legacy):
    legacy.session.request.return_value = response(legacy_week())
    _, profile = await legacy.read_schedule_profile(PARENT, hot_water=True)
    assert OPAQUE not in str(profile)
    assert len(profile["reported"]) == 1 and len(profile["reported"][0]) == 64
    changed = deepcopy(legacy_week())
    changed["timedSchedule"]["days"][0]["periods"][0]["startTime"] = "07:10"
    writes = serve(legacy, changed)
    result = await legacy.apply_schedule_profile(PARENT, profile, hot_water=True)
    assert result["verification_status"] == "verified"
    assert len(writes) == 1
    assert OPAQUE not in str(writes)
    legacy.session.request.side_effect = None
    legacy.session.request.return_value = response({**legacy_week(), "deviceID": "new-opaque-id"})
    legacy.session.request.reset_mock()
    with pytest.raises(CommandError, match="identity changed"):
        await legacy.apply_schedule_profile(PARENT, profile, hot_water=True)
    assert all(c.args[0] == "GET" for c in legacy.session.request.call_args_list)


async def test_new_conflict_after_review_before_dispatch_blocks_write(legacy):
    legacy.session.request.return_value = response(legacy_week())
    loaded = await legacy.get_schedule(PARENT, hot_water=True)
    auth = legacy.auth.access_token
    calls = 0

    async def token(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:  # authorization await for the PUT
            legacy.devices[OTHER].raw["deviceInternalID"] = OPAQUE
        return "private-token"

    auth.side_effect = token
    with pytest.raises(InvalidResponse, match="identity changed"):
        await legacy.set_schedule(PARENT, CHANGE, loaded["revision"], hot_water=True)
    assert all(c.args[0] == "GET" for c in legacy.session.request.call_args_list)


async def test_consistent_metadata_may_repeat_in_nested_timed_schedule(legacy):
    before = legacy_week()
    before["timedSchedule"].update(deviceID=OPAQUE, deviceIDs=[PARENT, OPAQUE])
    legacy.session.request.return_value = response(before)
    result = await legacy.get_schedule(PARENT, hot_water=True)
    assert result["write_supported"] and OPAQUE not in str(result)


@pytest.mark.parametrize("row", [{"startTime": "07:00", "heatSetPoint": 63},
                                 {"startTime": "99:00", "dhwState": "On"},
                                 {"startTime": "07:00", "dhwState": "unknown"}])
async def test_opaque_metadata_requires_recognized_dhw_rows(legacy, row):
    before = legacy_week()
    before["timedSchedule"]["days"][0]["periods"] = [row]
    legacy.session.request.return_value = response(before)
    with pytest.raises(InvalidResponse):
        await legacy.get_schedule(PARENT, hot_water=True)


async def test_clearing_last_window_still_verifies_if_opaque_metadata_remains(legacy):
    before = legacy_week()
    writes = serve(legacy, before, lambda observed: {**observed, "scheduleType": "None", "timedSchedule": None})
    loaded = await legacy.get_schedule(PARENT, hot_water=True)
    result = await legacy.set_schedule(PARENT, {"Monday": []}, loaded["revision"], hot_water=True)
    assert result["verification_status"] == "verified"
    assert len(writes) == 1


async def test_explicit_empty_dhw_routine_can_be_reopened(legacy):
    empty = {**legacy_week(), "scheduleType": "None", "timedSchedule": None}
    legacy.session.request.return_value = response(empty)
    result = await legacy.get_schedule(PARENT, hot_water=True)
    assert result["write_supported"] and result["requires_full_week"]
