"""Readback must verify the submitted native schedule before accepting it."""

from copy import deepcopy

import pytest
import test_schedules

from custom_components.resideo_native.protocol.schedules import revision

client = test_schedules.client
raw = test_schedules.raw
DEVICE = "T6R-parent"


def _serve(client, original, alter):
    """Return the actual PUT with a simulated server normalization or loss."""
    writes = []

    async def request(method, path, body=None):
        if method == "PUT":
            writes.append(deepcopy(body))
            return None
        if not writes:
            return original
        observed = deepcopy(writes[0])
        alter(observed)
        return observed

    client._request.side_effect = request
    return writes


def _unconfirmed(response, writes):
    assert len(writes) == 1
    assert response["write_accepted"] is True
    assert response["verification_status"] == "unconfirmed"
    assert response["status"] == "readback_unconfirmed"
    assert response["verification_attempts"] == 5


async def _heat(client, raw):
    return await client.set_schedule(
        DEVICE,
        {"Monday": [{"time": "06:30", "temperature": 20}]},
        revision(raw, client.devices[DEVICE]),
    )


@pytest.mark.parametrize(
    "change",
    [
        "NA",
        "unknown",
        "missing_schema",
        "name",
        "heat",
        "cool",
        "alias",
        "day",
        "duplicate",
    ],
)
async def test_incompatible_or_lossy_heat_readback_stays_unconfirmed(
    client, raw, change
):
    monday = raw["timedSchedule"]["days"][0]
    monday["nativeDayOption"] = {"active": True}
    monday["periods"][0]["periodName"] = "Morning"

    def alter(observed):
        day = observed["timedSchedule"]["days"][0]
        row = day["periods"][0]
        if change in ("NA", "unknown"):
            observed["scheduleSubType"] = change
        elif change == "missing_schema":
            observed.pop("scheduleSubType")
        elif change == "name":
            row.pop("periodName")
        elif change == "heat":
            row["heatSetPoint"] = 68.0005
        elif change == "cool":
            row["coolSetPoint"] = 72
        elif change == "alias":
            row["heatSetpoint"] = 55
        elif change == "day":
            day["nativeDayOption"]["active"] = 1
        else:
            day["periods"].append(deepcopy(row))

    writes = _serve(client, raw, alter)
    result = await _heat(client, raw)
    _unconfirmed(result, writes)
    if change in ("NA", "unknown", "missing_schema"):
        assert "schema" in result["message"]
    else:
        assert result["mismatched_days"] == ["Monday"]


async def test_legacy_readback_accepts_aliases_and_extra_fields(client, raw):
    raw.pop("scheduleSubType")
    row = raw["timedSchedule"]["days"][0]["periods"][0]
    row["priority"] = {"selectedRooms": [{"id": 1}, {"id": 2}]}

    def alter(observed):
        observed.pop("scheduleSubType")
        item = observed["timedSchedule"]["days"][0]["periods"][0]
        item.pop("coolSetPoint")
        item["heatSetpoint"] = str(item.pop("heatSetPoint"))
        item["startTime"] = "06:30"
        item["priority"]["selectedRooms"] = [{"id": 2, "name": "Room"}, {"id": 1}]
        item.update(periodType="P1", isCancelled=False)

    writes = _serve(client, raw, alter)
    result = await _heat(client, raw)
    assert len(writes) == 1
    assert result["verification_status"] == "verified"


@pytest.mark.parametrize("change", ["metadata", "schema", "mode", "extra"])
async def test_dhw_checks_transmitted_metadata_and_schema(client, change):
    periods = [
        {"startTime": "07:00", "dhwState": "On", "option": [{"enabled": True}]},
        {"startTime": "08:00", "dhwState": "Off"},
    ]
    raw = {"timedSchedule": {"days": [{"day": "Monday", "periods": periods}]}}

    def alter(observed):
        row = observed["timedSchedule"]["days"][0]["periods"][0]
        if change == "metadata":
            row.pop("option")
        elif change == "schema":
            observed["scheduleSubType"] = "NA"
        elif change == "mode":
            observed["scheduleType"] = "Geofence"
        else:
            row["option"][0]["extra"] = 42

    writes = _serve(client, raw, alter)
    result = await client.set_schedule(
        DEVICE,
        {
            "Monday": [
                {"time": "07:10", "state": "On", "source_time": "07:00"},
                {"time": "08:00", "state": "Off"},
            ]
        },
        revision(raw, client.devices[DEVICE], hot_water=True),
        hot_water=True,
    )
    if change == "extra":
        assert result["verification_status"] == "verified"
    else:
        _unconfirmed(result, writes)


@pytest.mark.parametrize("change", ["schema", "trigger", "precision"])
async def test_geofence_checks_schema_and_native_sleep_fields(client, raw, change):
    settings = {
        "homePeriod": {"heatSetPoint": 68},
        "awayPeriod": {"heatSetPoint": 59},
        "sleepMode": {
            "heatSetPoint": 62.6,
            "triggers": [
                {
                    "days": ["Monday"],
                    "startTime": "22:00",
                    "endTime": "06:00",
                    "option": 7,
                }
            ],
        },
    }
    raw["geoFenceSchedule"] = settings

    def alter(observed):
        geo = observed["geoFenceSchedule"]
        if change == "schema":
            observed["scheduleSubType"] = "NA"
        elif change == "trigger":
            geo["sleepMode"]["triggers"][0].pop("option")
        else:
            geo["homePeriod"]["heatSetPoint"] += 0.0000001

    writes = _serve(client, raw, alter)
    response = await client.set_schedule_mode(
        DEVICE, "Geofence", revision(raw, client.devices[DEVICE]), confirm_change=True
    )
    _unconfirmed(response, writes)


def test_reordered_duplicate_readback_matches_each_original_once():
    from custom_components.resideo_native.protocol.schedule_rules import (
        day_readback_matches,
    )

    plain = {"startTime": "06:00", "heatSetPoint": 68}
    specific = {**plain, "fanSwitch": "Auto"}
    sent = {"periods": [plain, specific]}
    reordered = {"periods": [specific, {**plain, "coolSetPoint": 72}]}
    assert day_readback_matches(sent, reordered, hot_water=False)
    assert not day_readback_matches(sent, {"periods": [plain, plain]}, hot_water=False)
    assert not day_readback_matches(
        {"periods": [specific, specific]}, reordered, hot_water=False
    )
