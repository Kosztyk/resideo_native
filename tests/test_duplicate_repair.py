"""Clock collision repair must retain the selected row in the checked revision."""

from copy import deepcopy

import pytest
import test_schedules

from custom_components.resideo_native.protocol.errors import CommandError
from custom_components.resideo_native.protocol.schedules import (
    DAYS,
    merge_days,
    revision,
    timed_body,
)

client = test_schedules.client
raw = test_schedules.raw


def collision(raw):
    rows = raw["timedSchedule"]["days"][0]["periods"]
    rows[0].update(fanSwitch="Auto", priority={"selectedRooms": [1]})
    rows[1].update(startTime="06:30", fanSwitch="On", priority={"selectedRooms": [2]})
    return raw


def keep(index, time="06:30"):
    return {
        "time": time,
        "temperature": 19,
        "source_time": "06:30",
        "source_index": index,
    }


async def test_move_keeps_both_rows_and_revision_guards_order(client, raw):
    device = client.devices["T6R-parent"]
    collision(raw)
    changes = {"Monday": [keep(1), keep(0, "07:45")]}
    snapshot = deepcopy(raw)
    body = timed_body(raw, changes, device)
    assert raw == snapshot
    rows = body["timedSchedule"]["days"][0]["periods"]
    assert [p["fanSwitch"] for p in rows] == ["On", "Auto"]
    assert [p["priority"]["selectedRooms"] for p in rows] == [[2], [1]]
    assert all(not {"source_index", "source_time"} & p.keys() for p in rows)
    reordered = deepcopy(raw)
    reordered["timedSchedule"]["days"][0]["periods"].reverse()
    client._request.side_effect = [reordered, raw, None, body]
    with pytest.raises(CommandError, match="revision"):
        await client.set_schedule(device.device_id, changes, revision(raw, device))
    assert client._request.call_count == 1
    result = await client.set_schedule(device.device_id, changes, revision(raw, device))
    assert result["verification_status"] == "verified"


@pytest.mark.parametrize("conversion", [True, False])
def test_remove_keeps_only_requested_row_even_on_conversion(client, raw, conversion):
    collision(raw)
    changes = {"Monday": [keep(1)]}
    if conversion:
        raw["scheduleType"] = "Geofence"
        changes.update(
            {day: [{"time": "07:00", "temperature": 18}] for day in DAYS[1:]}
        )
    result = timed_body(raw, changes, client.devices["T6R-parent"])
    rows = result["timedSchedule"]["days"][0]["periods"]
    assert len(rows) == 1
    assert rows[0]["fanSwitch"] == "On"
    assert rows[0]["priority"] == {"selectedRooms": [2]}


@pytest.mark.parametrize(
    "rows",
    [
        [{"time": "06:30", "temperature": 19}],
        [{"time": "06:30", "temperature": 19, "source_time": "06:30"}],
        [{"time": "06:30", "temperature": 19, "source_index": 1}],
        [{**keep(0), "source_time": None}],
        [{**keep(0), "source_time": "07:30"}],
        [keep(-1)],
        [keep(2)],
        [keep(True)],
        [keep(1.0)],
        [keep("1")],
        [keep(1), keep(1, "08:00")],
        [keep(0), keep(1)],
    ],
)
def test_invalid_or_ambiguous_identity_rejected(client, raw, rows):
    with pytest.raises(CommandError):
        timed_body(collision(raw), {"Monday": rows}, client.devices["T6R-parent"])


def test_explicit_fresh_replacement_does_not_borrow_settings(client, raw):
    result = timed_body(
        collision(raw),
        {"Monday": [{"time": "06:30", "temperature": 20, "source_time": None}]},
        client.devices["T6R-parent"],
    )
    assert "priority" not in result["timedSchedule"]["days"][0]["periods"][0]


def test_water_repairs_keep_exact_identity_and_require_alternation(client):
    device = client.devices["T6R-parent"]
    original = [
        {"startTime": "06:30", "dhwState": "On", "extra": 1},
        {"startTime": "06:30:00", "dhwState": "On", "extra": 2},
        {"startTime": "08:00", "dhwState": "Off", "extra": 3},
    ]
    raw = {"timedSchedule": {"days": [{"day": "Monday", "periods": original}]}}
    selected = {
        "time": "06:30",
        "state": "On",
        "source_time": "06:30",
        "source_index": 1,
    }
    off = {"time": "08:00", "state": "Off"}
    saved = merge_days(raw, {"Monday": [selected, off]}, device, True)
    assert [row["extra"] for row in saved[0]["periods"]] == [2, 3]
    with pytest.raises(CommandError, match="alternate"):
        merge_days(raw, {"Monday": [selected]}, device, True)
