"""Optional identity evidence must never change beta 3 DHW validation."""

import json
import logging
from copy import deepcopy
from hashlib import sha256
from unittest.mock import AsyncMock, Mock

import pytest
from dhw_fixtures import dhw_locations

from custom_components.resideo_native.protocol.client import NativeClient
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.protocol.schedule_target import ScheduleTargetChanged
from custom_components.resideo_native.protocol.schedules import revision

PARENT = "private-parent-serial-5fbbe1"
ZONE = "private-zone-serial-9ac343"
LOCATION = "private-location-0f38e9"
PARENT_INTERNAL = "734219856"
ZONE_INTERNAL = "246187953"
OTHER = "private-other-device-5f6b11"
PRIVATE_TEXT = "private-cloud-payload-b2e1ac"


def response(body):
    result = AsyncMock(status=200, headers={})
    result.__aenter__.return_value = result
    result.text.return_value = json.dumps(body)
    return result


def routine():
    return {
        "scheduleType": "Timed",
        "scheduleSubType": "EMEA",
        "timedSchedule": {"days": [{"day": "Monday", "periods": [
            {"startTime": "07:00", "dhwState": "On"},
            {"startTime": "08:00", "dhwState": "Off"},
        ]}]},
    }


@pytest.fixture
def native():
    payload = dhw_locations()
    payload[0]["locationID"] = LOCATION
    parent = payload[0]["devices"][-1]
    parent.update(deviceID=PARENT, deviceInternalID=PARENT_INTERNAL)
    parent["dhwZone"].update(deviceId=ZONE, deviceInternalID=ZONE_INTERNAL)
    auth = Mock(access_token=AsyncMock(return_value="private-token"))
    client = NativeClient(Mock(), auth)
    client.devices = parse_locations(payload)
    client.telemetry.set_dhw_identity_enabled(True)
    return client


@pytest.mark.parametrize(("container", "field", "value", "expected"), [
    ("root", "deviceIDs", PARENT, {"value_type": "string", "matches_parent": True}),
    ("root", "deviceID", [ZONE], {"value_type": "list", "matches_dhw_zone": True}),
    ("root", "deviceIDs", [ZONE, {"secret": PRIVATE_TEXT}], {"value_count": 2, "matches_dhw_zone": True, "invalid_identifier_count": 1}),
    ("timedSchedule", "deviceInternalID", OTHER, {"reason": "internal_id_mismatch", "distinct_internal_id_count": 1}),
    ("root", "deviceInternalId", False, {"value_type": "boolean", "invalid_identifier_count": 1}),
    ("geoFenceSchedule", "locationId", OTHER, {"rejected_field": "locationID", "matches_location": False}),
    ("root", "locationID", "\ud800", {"value_type": "string", "matches_known_internal_id": False}),
])
async def test_rejection_records_exact_field_without_raw_values(native, caplog, container, field, value, expected):
    raw = routine()
    raw[PRIVATE_TEXT] = {"message": PRIVATE_TEXT}
    target = raw if container == "root" else raw.setdefault(container, {})
    target[field] = value
    native.session.request.return_value = response(raw)
    with caplog.at_level(logging.DEBUG), pytest.raises(ScheduleTargetChanged, match="requested device") as error:
        await native.get_schedule(PARENT, hot_water=True)
    report = native.telemetry.dhw_identity_snapshot()
    assert report["counts"] == {"rejected": 1}
    row = report["recent_rejections"][0]
    assert row["response_container"] == container
    assert row["at"].endswith("+00:00")
    assert row["known_dhw_zone_id"] is True
    assert row["known_parent_internal_id"] is True
    assert row["known_dhw_internal_id"] is True
    assert row["schedule_absent"] is False
    for key, expected_value in expected.items():
        assert row[key] == expected_value
    assert "Resideo DHW schedule identity rejected" in caplog.text
    assert native.telemetry.snapshot()["http"]["hot_water_schedule:GET"]["status_counts"] == {"200": 1}
    for private in (PARENT, ZONE, LOCATION, PARENT_INTERNAL, ZONE_INTERNAL, OTHER, PRIVATE_TEXT,
                    "private-token", sha256(PARENT_INTERNAL.encode()).hexdigest(),
                    sha256(ZONE_INTERNAL.encode()).hexdigest()):
        assert private not in json.dumps(report)
        assert private not in caplog.text
        assert private not in str(error.value)
    native.session.request.assert_called_once()
    assert native.session.request.call_args.args[0] == "GET"
    assert native.session.request.call_args.args[1].endswith(f"/devices/{PARENT}/dhw/schedule")


@pytest.mark.parametrize("metadata", [
    {}, {"deviceID": PARENT}, {"deviceID": ZONE}, {"locationID": LOCATION},
    {"deviceIDs": [PARENT, ZONE]}, {"deviceID": None},
    {"deviceInternalID": PARENT_INTERNAL}, {"deviceInternalId": int(ZONE_INTERNAL)},
    # This mixed assignment is accepted by the existing validator; this beta
    # deliberately does not change it, or any other acceptance rule.
    {"deviceIDs": [PARENT, OTHER]},
    {"deviceIDs": []}, {"deviceID": " "}, {"deviceID": 0},
    {"locationID": 0}, {"deviceID": int(ZONE_INTERNAL)},
    {"deviceInternalID": "0"}, {"deviceIDs": [PARENT_INTERNAL, ZONE_INTERNAL]},
])
async def test_existing_accepted_identities_still_read(native, metadata):
    raw = {**routine(), **metadata}
    native.session.request.return_value = response(raw)
    result = await native.get_schedule(PARENT, hot_water=True)
    assert result["days"]["Monday"]
    assert result["revision"] == revision(raw, native.devices[PARENT], hot_water=True)
    assert native.telemetry.dhw_identity_snapshot() == {
        "enabled": True, "counts": {"accepted": 1}, "recent_rejections": [],
    }


async def test_absent_schedule_empty_assignment_remains_accepted(native):
    native.session.request.return_value = response({"scheduleType": "None", "timedSchedule": None, "deviceIDs": []})
    result = await native.get_schedule(PARENT, hot_water=True)
    assert result["days"] == {}
    assert native.telemetry.dhw_identity_snapshot()["counts"] == {"accepted": 1}


async def test_prior_unknown_internal_conflict_keeps_rejection(native):
    device = native.devices[PARENT]
    device.raw.pop("deviceInternalID")
    device.raw["dhwZone"].pop("deviceInternalID")
    raw = routine()
    raw["deviceInternalID"] = OTHER
    raw["timedSchedule"]["deviceInternalId"] = PRIVATE_TEXT
    native.session.request.return_value = response(raw)
    with pytest.raises(ScheduleTargetChanged):
        await native.get_schedule(PARENT, hot_water=True)
    row = native.telemetry.dhw_identity_snapshot()["recent_rejections"][0]
    assert row["reason"] == "conflicting_internal_ids"
    assert row["distinct_internal_id_count"] == 2
    assert not row["known_parent_internal_id"]
    assert not row["known_dhw_internal_id"]


async def test_successes_do_not_erase_rejection_history_and_snapshot_is_copy(native):
    failure = {**routine(), "deviceID": OTHER}
    native.session.request.return_value = response(failure)
    for _ in range(34):
        with pytest.raises(ScheduleTargetChanged):
            await native.get_schedule(PARENT, hot_water=True)
    native.session.request.return_value = response(routine())
    for _ in range(40):
        await native.get_schedule(PARENT, hot_water=True)
    report = native.telemetry.dhw_identity_snapshot()
    assert report["counts"] == {"rejected": 34, "accepted": 40}
    assert len(report["recent_rejections"]) == 32
    report["recent_rejections"][0].clear()
    report["counts"].clear()
    assert native.telemetry.dhw_identity_snapshot()["recent_rejections"][0]["rejected_field"] == "deviceID"
    assert native.telemetry.dhw_identity_snapshot()["counts"]["rejected"] == 34


async def test_heating_identity_rejection_does_not_count_as_dhw(native):
    raw = {"scheduleType": "Timed", "scheduleSubType": "EMEA", "timedSchedule": {"days": []}, "deviceID": OTHER}
    native.session.request.return_value = response(raw)
    with pytest.raises(ScheduleTargetChanged) as error:
        await native.get_schedule(PARENT)
    assert error.value.identity_diagnostics is None
    assert native.telemetry.dhw_identity_snapshot() == {"enabled": True, "counts": {}, "recent_rejections": []}


async def test_rejection_prevents_schedule_and_profile_writes(native):
    raw = routine()
    native.session.request.return_value = response(raw)
    _, profile = await native.read_schedule_profile(PARENT, hot_water=True)
    reviewed = revision(raw, native.devices[PARENT], hot_water=True)
    native.session.request.reset_mock()
    native.session.request.return_value = response({**raw, "deviceIDs": [OTHER]})
    with pytest.raises(ScheduleTargetChanged):
        await native.set_schedule(PARENT, {"Monday": []}, reviewed, hot_water=True)
    with pytest.raises(ScheduleTargetChanged):
        await native.apply_schedule_profile(PARENT, profile, hot_water=True)
    assert [c.args[0] for c in native.session.request.call_args_list] == ["GET", "GET"]
    assert native.telemetry.dhw_identity_snapshot()["counts"] == {"accepted": 1, "rejected": 2}


async def test_rejected_readback_never_confirms_or_replays_write(native):
    raw = routine()
    rejected = deepcopy(raw)
    rejected["timedSchedule"]["locationID"] = OTHER
    native._request = AsyncMock(side_effect=[raw, None] + [rejected] * 5)
    result = await native.set_schedule(PARENT, {"Monday": [
        {"time": "07:10", "state": "On"}, {"time": "08:00", "state": "Off"},
    ]}, revision(raw, native.devices[PARENT], hot_water=True), hot_water=True)
    assert result["verification_status"] == "unconfirmed"
    assert [c.args[0] for c in native._request.call_args_list] == ["GET", "PUT"] + ["GET"] * 5
    assert native.telemetry.dhw_identity_snapshot()["counts"] == {"accepted": 1, "rejected": 5}


def test_telemetry_default_disabled_and_strict_opt_in():
    from custom_components.resideo_native.protocol.telemetry import RequestTelemetry
    telemetry = RequestTelemetry()
    assert telemetry.dhw_identity_enabled is False
    for value in (None, False, 0, 1, "true"):
        telemetry.set_dhw_identity_enabled(value)
        telemetry.dhw_identity({"rejected_field": "deviceID"})
        telemetry.dhw_identity()
        assert telemetry.dhw_identity_snapshot() == {
            "enabled": False, "counts": {}, "recent_rejections": [],
        }


async def test_disabled_does_not_collect_or_compute_evidence(native, monkeypatch, caplog):
    from custom_components.resideo_native.protocol.schedule_target import ScheduleTarget
    native.telemetry.set_dhw_identity_enabled(False)
    evidence = Mock(side_effect=AssertionError("disabled diagnostics computed evidence"))
    monkeypatch.setattr(ScheduleTarget, "_identity_evidence", evidence)
    with caplog.at_level(logging.DEBUG):
        native.session.request.return_value = response({**routine(), "deviceIDs": []})
        await native.get_schedule(PARENT, hot_water=True)
        native.session.request.return_value = response({**routine(), "deviceID": OTHER})
        with pytest.raises(ScheduleTargetChanged) as error:
            await native.get_schedule(PARENT, hot_water=True)
    assert error.value.identity_diagnostics is None
    evidence.assert_not_called()
    assert native.telemetry.dhw_identity_snapshot() == {
        "enabled": False, "counts": {}, "recent_rejections": [],
    }
    assert "Resideo DHW schedule identity rejected" not in caplog.text
    assert native.telemetry.snapshot()["http"]["hot_water_schedule:GET"]["status_counts"] == {"200": 2}
    assert native.session.request.call_count == 2


async def test_disabling_discards_prior_history_and_reenabling_starts_fresh(native):
    native.session.request.return_value = response({**routine(), "deviceID": OTHER})
    with pytest.raises(ScheduleTargetChanged):
        await native.get_schedule(PARENT, hot_water=True)
    assert native.telemetry.dhw_identity_snapshot()["counts"] == {"rejected": 1}
    native.telemetry.set_dhw_identity_enabled(False)
    assert native.telemetry.dhw_identity_snapshot() == {
        "enabled": False, "counts": {}, "recent_rejections": [],
    }
    native.telemetry.set_dhw_identity_enabled(True)
    assert native.telemetry.dhw_identity_snapshot() == {
        "enabled": True, "counts": {}, "recent_rejections": [],
    }


@pytest.mark.parametrize("metadata", [
    {"deviceIDs": []}, {"deviceID": 0}, {"deviceID": " "},
    {"locationID": 0}, {"deviceID": int(ZONE_INTERNAL)},
    {"deviceInternalID": 0}, {"deviceIDs": [PARENT_INTERNAL, ZONE_INTERNAL]},
    {"deviceID": OTHER}, {"locationID": OTHER}, {"deviceIDs": [OTHER]},
    {"deviceInternalID": OTHER}, {"deviceID": [ZONE]},
])
async def test_toggle_keeps_outcome_revision_and_request_identical(native, metadata):
    raw = {**routine(), **metadata}
    outcomes = []
    for enabled in (False, True):
        native.telemetry.set_dhw_identity_enabled(enabled)
        native.session.request.reset_mock()
        native.session.request.return_value = response(raw)
        try:
            value = await native.get_schedule(PARENT, hot_water=True)
        except ScheduleTargetChanged as err:
            value = (type(err), str(err))
        call = native.session.request.call_args
        outcomes.append((value, call.args, call.kwargs.get("json")))
        native.session.request.assert_called_once()
    assert outcomes[0] == outcomes[1]
