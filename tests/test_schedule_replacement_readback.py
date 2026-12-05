"""A successful HTTP response does not prove omitted options were cleared."""

from copy import deepcopy

import pytest
import test_schedules

client = test_schedules.client
raw = test_schedules.raw
DEVICE = "T6R-parent"


@pytest.mark.parametrize("start", ["06:30", "07:15"])
@pytest.mark.parametrize(
    ("returned", "retained"),
    [
        ({"fanSwitch": "On"}, True),
        ({"priority": {"selectedRooms": [5, 9]}}, True),
        (
            {"priority": {"selectedRooms": [{"id": 5, "name": "private"}, {"id": 3}]}},
            True,
        ),
        ({"priority": {"priorityType": "PickARoom"}}, True),
        ({"fanSwitch": "Auto", "priority": {"selectedRooms": []}}, False),
        ({"periodType": "P1", "isCancelled": False}, False),
        ({}, False),
    ],
)
async def test_replacement_checks_removed_options(
    client, raw, start, returned, retained
):
    original = raw["timedSchedule"]["days"][0]["periods"][0]
    original.update(
        fanSwitch="On", priority={"priorityType": "PickARoom", "selectedRooms": [3, 5]}
    )
    writes = []

    async def request(method, path, body=None):
        if method == "PUT":
            writes.append(deepcopy(body))
        elif not writes:
            return raw
        else:
            observed = deepcopy(writes[0])
            period = observed["timedSchedule"]["days"][0]["periods"][0]
            period.update(returned, startTime=start)
            return observed

    client._request.side_effect = request
    loaded = await client.get_schedule(DEVICE)
    rows = deepcopy(loaded["days"]["Monday"])
    rows[0].update(time=start, source_time=None)
    result = await client.set_schedule(DEVICE, {"Monday": rows}, loaded["revision"])
    assert len(writes) == 1
    submitted = writes[0]["timedSchedule"]["days"][0]["periods"][0]
    assert "fanSwitch" not in submitted and "priority" not in submitted
    if retained:
        assert result["verification_status"] == "unconfirmed"
        assert result["verification_attempts"] == 5
        assert (
            result["mismatched_days"] == result["retained_settings_days"] == ["Monday"]
        )
        assert "fan or room priority" in result["message"]
        assert "private" not in result["message"]
    else:
        assert result["verification_status"] == "verified"
        assert "retained_settings_days" not in result


async def test_ignored_replacement_then_correct_response_retries_reads_only(
    client, raw
):
    raw["timedSchedule"]["days"][0]["periods"][0].update(
        fanSwitch="On", priority={"selectedRooms": [5]}
    )
    saved = deepcopy(raw)
    period = saved["timedSchedule"]["days"][0]["periods"][0]
    del period["fanSwitch"], period["priority"]
    client._request.side_effect = [raw, raw, None, raw, saved]
    loaded = await client.get_schedule(DEVICE)
    rows = deepcopy(loaded["days"]["Monday"])
    rows[0]["source_time"] = None
    result = await client.set_schedule(DEVICE, {"Monday": rows}, loaded["revision"])
    assert result["verification_status"] == "verified"
    assert result["verification_attempts"] == 2
    assert [c.args[0] for c in client._request.call_args_list] == [
        "GET",
        "GET",
        "PUT",
        "GET",
        "GET",
    ]


@pytest.mark.parametrize("fresh", [True, False])
async def test_deleted_row_options_reappear_on_another_clock(client, raw, fresh):
    """Check explicit replacements without imposing deletion on untouched rows."""
    rows = raw["timedSchedule"]["days"][0]["periods"]
    rows[0]["priority"] = {"selectedRooms": [5]}
    observed = deepcopy(raw)
    remaining = observed["timedSchedule"]["days"][0]["periods"]
    remaining.pop(0)
    remaining[0]["priority"] = {"selectedRooms": [{"roomId": "5"}]}
    client._request.side_effect = [raw, raw, None, *([observed] * 5)]
    loaded = await client.get_schedule(DEVICE)
    replacement = dict(loaded["days"]["Monday"][1])
    if fresh:
        replacement["source_time"] = None
    result = await client.set_schedule(
        DEVICE, {"Monday": [replacement]}, loaded["revision"]
    )
    assert result["verification_status"] == ("unconfirmed" if fresh else "verified")
    if fresh:
        assert result["retained_settings_days"] == ["Monday"]
