"""Grouping hints and multi-day writes use the same per-day native identities."""

import json
from copy import deepcopy

import pytest
import test_schedules

from custom_components.resideo_native.protocol.errors import CommandError
from custom_components.resideo_native.protocol.schedules import (
    DAYS,
    merge_days,
    present,
    revision,
)

client = test_schedules.client
raw = test_schedules.raw


def test_labels_compare_retained_options_without_disclosing_them(client, raw):
    device = client.devices["T6R-parent"]
    rows = [day["periods"][0] for day in raw["timedSchedule"]["days"]]
    rows[0].update(
        priority={"selectedRooms": ["private-room", "other"]}, fanSwitch="Auto"
    )
    rows[1].update(
        priority={"selectedRooms": ["other", "private-room"]}, fanSwitch="Auto"
    )
    rows[2].update(priority=rows[0]["priority"], fanSwitch="On")
    rows[3].update(priority={"selectedRooms": ["other"]}, fanSwitch="Auto")
    rows[4].update(vendorSetting={"private": True})
    rows[5].update(coolSetPoint=72)
    rows[6].update(periodType="ignored", isCancelled=True)
    rows[6]["heatSetpoint"] = rows[6].pop("heatSetPoint")
    rows[6].pop("coolSetPoint")
    before = deepcopy(raw)
    result = present(raw, device, False)
    keys = result["grouping_keys"]
    assert keys["Monday"] == keys["Tuesday"]
    assert len({keys[day][0] for day in DAYS}) == 6
    assert keys["Sunday"] == ["", ""]
    assert all(keys[day][1] == "" for day in DAYS)
    assert "private-room" not in json.dumps(result)
    assert "vendorSetting" not in json.dumps(result)
    assert raw == before and result["revision"] == revision(before, device)
    assert all(result["days"][day] == result["days"]["Monday"] for day in DAYS)


def test_labels_distinguish_wire_values_that_convert_to_identical_temperatures(
    client, raw
):
    device = client.devices["T6R-parent"]
    raw["timedSchedule"]["days"][0]["periods"][0]["heatSetPoint"] = 66.2000001
    result = present(raw, device, False)
    assert result["days"]["Monday"] == result["days"]["Tuesday"]
    assert result["grouping_keys"]["Monday"] != result["grouping_keys"]["Tuesday"]


def test_read_only_labels_follow_filtered_order(client, raw):
    raw["scheduleSubType"] = "NA"
    monday, tuesday = raw["timedSchedule"]["days"][:2]
    monday["periods"][0]["isCancelled"] = True
    tuesday["periods"][1]["periodType"] = "different"
    result = present(raw, client.devices["T6R-parent"], False)
    assert not result["write_supported"]
    assert result["days"]["Monday"] == result["days"]["Tuesday"][1:]
    keys = result["grouping_keys"]
    assert keys["Monday"] == keys["Wednesday"][1:]
    assert keys["Monday"] != keys["Tuesday"][1:]


async def test_multiple_days_keep_their_own_settings_in_one_verified_write(client, raw):
    days = raw["timedSchedule"]["days"]
    for i, day in enumerate(days[:2]):
        day["periods"][0].update(
            priority={"selectedRooms": [i]}, fanSwitch=["Auto", "On"][i]
        )
    changes = {
        day: [{"time": "07:00", "temperature": 20, "source_time": "06:30"}]
        for day in DAYS[:2]
    }
    written = []

    async def transport(method, path, body=None):
        if method == "PUT":
            written.append(body)
        return written[-1] if written else raw

    client._request.side_effect = transport
    result = await client.set_schedule("T6R-parent", changes, revision(raw, client.devices["T6R-parent"]))
    assert result["verification_status"] == "verified"
    assert len(written) == 1 and "grouping_keys" not in json.dumps(written)
    saved = written[0]["timedSchedule"]["days"]
    for i in range(2):
        (period,) = saved[i]["periods"]
        assert period["priority"] == {"selectedRooms": [i]}
        assert period["fanSwitch"] == ["Auto", "On"][i]
        assert period["startTime"] == "07:00:00"
    assert len(saved[2]["periods"]) == 2
    assert result["grouping_keys"]["Monday"] != result["grouping_keys"]["Tuesday"]


def test_multi_day_water_checks_wrap_across_empty_days_and_keeps_native_rows(client):
    device = client.devices["T6R-parent"]
    raw = {
        "timedSchedule": {
            "days": [
                {
                    "day": day,
                    "periods": [
                        {"startTime": "02:00", "dhwState": "Off", "vendor": day},
                        {"startTime": "23:00", "dhwState": "On"},
                    ],
                }
                for day in ("Tuesday", "Sunday")
            ]
        }
    }
    keys = present(raw, device, True)["grouping_keys"]
    assert keys["Tuesday"][0] != keys["Sunday"][0]
    assert keys["Tuesday"][1] == keys["Sunday"][1] == ""
    changes = {
        day: [
            {"time": "03:00", "state": "Off", "source_time": "02:00"},
            {"time": "22:00", "state": "On", "source_time": "23:00"},
        ]
        for day in keys
    }
    merged = merge_days(raw, changes, device, True)
    for day in merged:
        assert day["periods"][0]["vendor"] == day["day"]
    changes["Tuesday"].pop(0)
    with pytest.raises(CommandError, match="alternate"):
        merge_days(raw, changes, device, True)


def test_new_water_event_cannot_inherit_redundancy_exception_by_clock(client):
    device = client.devices["T6R-parent"]
    raw = {
        "timedSchedule": {
            "days": [
                {
                    "day": "Monday",
                    "periods": [
                        {"startTime": "01:00", "dhwState": "On"},
                        {"startTime": "02:00", "dhwState": "On"},
                        {"startTime": "03:00", "dhwState": "Off"},
                    ],
                }
            ]
        }
    }
    changes = present(raw, device, True)["days"]
    merge_days(raw, changes, device, True)  # legacy routine can still be retained
    changes["Monday"][1]["source_time"] = None
    with pytest.raises(CommandError, match="alternate"):
        merge_days(raw, changes, device, True)
