"""Creation and explicitly confirmed geofence conversion, using synthetic accounts."""

from copy import deepcopy

import pytest

from custom_components.resideo_native.protocol.errors import CommandError
from custom_components.resideo_native.protocol.schedules import DAYS, revision
from test_schedules import client, raw


def full_week(hot=False):
    return {
        d: (
            [{"time": "07:10", "state": "On"}, {"time": "08:20", "state": "Off"}]
            if hot
            else [
                {"time": "07:15", "temperature": 19.5},
                {"time": "22:15", "temperature": 16},
            ]
        )
        for d in DAYS
    }


async def test_get_geofence_without_timed_data_is_recognized(client):
    client._request.return_value = {
        "scheduleType": "Geofence",
        "geoFenceSchedule": {"private": "not exposed"},
    }
    result = await client.get_schedule("T6R-parent")
    assert result["requires_conversion"] is True
    assert result["requires_full_week"] is True
    assert result["write_supported"] is True
    assert result["days"] == {}
    assert "private" not in str(result)
    assert client._request.await_count == 1


@pytest.mark.parametrize(
    "confirmation,days",
    [(False, full_week()), (True, {"Monday": full_week()["Monday"]})],
)
async def test_conversion_requires_consent_and_full_week(client, confirmation, days):
    source = {"scheduleType": "Geofence", "geoFenceSchedule": {}}
    client._request.return_value = source
    with pytest.raises(CommandError):
        await client.set_schedule(
            "T6R-parent", days, revision(source, client.devices["T6R-parent"]), confirm_conversion=confirmation
        )
    assert client._request.await_count == 1


async def test_geofence_conversion_uses_selected_parent_and_emea_schema(client):
    source = {
        "scheduleType": "Geofence",
        "geoFenceSchedule": {"homePeriod": {}},
        "timedSchedule": {
            "days": [
                {
                    "day": "Monday",
                    "periods": [{"startTime": "01:00", "heatSetPoint": 95}],
                }
            ]
        },
    }
    before = deepcopy(source)
    body_seen = None

    async def request(method, path, body=None):
        nonlocal body_seen
        if method == "PUT":
            body_seen = body
            assert body["deviceIDs"] == ["T6R-parent"]
            assert body["scheduleType"] == "Timed"
            assert body["scheduleSubType"] == "EMEA"
            assert "geoFenceSchedule" not in body
            for day in body["timedSchedule"]["days"]:
                for p in day["periods"]:
                    assert p["coolSetPoint"] == 0
                    assert not {"periodType", "isCancelled"} & set(p)
            return None
        if body_seen is None:
            return source
        return {k: v for k, v in body_seen.items() if k != "deviceIDs"}

    client._request.side_effect = request
    result = await client.set_schedule(
        "T6R-parent", full_week(), revision(source, client.devices["T6R-parent"]), confirm_conversion=True
    )
    assert result["schedule_type"] == "Timed"
    assert result["requires_conversion"] is False
    assert result["days"]["Monday"][0] == {"time": "07:15:00", "temperature": 19.5}
    assert source == before
    assert client._request.await_count == 3


async def test_empty_days_cannot_be_partially_created(client):
    source = {
        "scheduleType": "None",
        "timedSchedule": {"days": [{"day": d, "periods": []} for d in DAYS]},
    }
    client._request.return_value = source
    with pytest.raises(CommandError, match="all seven"):
        await client.set_schedule(
            "T6R-parent", {"Monday": full_week()["Monday"]}, revision(source, client.devices["T6R-parent"])
        )
    assert client._request.await_count == 1


@pytest.mark.parametrize("hot", [False, True])
async def test_first_time_creation_roundtrips_complete_week(client, hot):
    source = {"timedSchedule": None} if hot else {"scheduleType": "None"}
    sent = None

    async def request(method, path, body=None):
        nonlocal sent
        if method == "PUT":
            sent = body
            assert len(body["timedSchedule"]["days"]) == 7
            assert (
                path.endswith("/dhw/schedule")
                if hot
                else path.endswith("/ThermostatSchedule")
            )
            return None
        return source if sent is None else sent

    client._request.side_effect = request
    result = await client.set_schedule(
        "T6R-parent", full_week(hot), revision(source, client.devices["T6R-parent"], hot_water=hot), hot_water=hot
    )
    assert len(result["days"]) == 7
    assert result["requires_full_week"] is False
    assert client._request.await_count == 3


async def test_conversion_rejects_stale_revision_even_with_consent(client):
    client._request.return_value = {"scheduleType": "Geofence", "geoFenceSchedule": {}}
    with pytest.raises(CommandError, match="changed"):
        await client.set_schedule(
            "T6R-parent", full_week(), "stale", confirm_conversion=True
        )
    assert client._request.await_count == 1


@pytest.mark.parametrize("action", ["mode", "schedule"])
@pytest.mark.parametrize("retain", [False, True])
async def test_inactive_metadata_requires_explicit_row_identity(client, raw, action, retain):
    raw["scheduleType"] = "Geofence"
    raw["geoFenceSchedule"] = {}
    old = raw["timedSchedule"]["days"][0]["periods"][0]
    old.update(fanSwitch={"position": "On"}, priority={"selectedRooms": [4]})
    before = deepcopy(raw)
    days = full_week()
    first = days["Monday"][0]
    first["time"] = "06:30"
    if retain:
        # Keep the old row while moving it, then reuse its time for a new row.
        days["Monday"].insert(1, {"time": "08:00", "temperature": 21, "source_time": "06:30"})
    sent = None

    async def request(method, path, body=None):
        nonlocal sent
        if method == "PUT":
            sent = body
        return sent or raw

    client._request.side_effect = request
    if action == "mode":
        result = await client.set_schedule_mode(
            "T6R-parent", "Timed", revision(raw, client.devices["T6R-parent"]), confirm_change=True, days=days
        )
    else:
        result = await client.set_schedule(
            "T6R-parent", days, revision(raw, client.devices["T6R-parent"]), confirm_conversion=True
        )
    assert result["verification_status"] == "verified"
    rows = sent["timedSchedule"]["days"][0]["periods"]
    assert not {"fanSwitch", "priority", "source_time"} & rows[0].keys()
    if retain:
        assert rows[1]["fanSwitch"] == old["fanSwitch"]
        assert rows[1]["priority"] == old["priority"]
        assert "source_time" not in rows[1]
    assert raw == before


async def test_restore_inactive_week_keeps_native_rows_and_off_grid_times(client, raw):
    raw["scheduleType"] = "Geofence"
    raw["geoFenceSchedule"] = {}
    first = raw["timedSchedule"]["days"][0]["periods"][0]
    first.update(startTime="06:07:00", heatSetPoint=70, priority={"selectedRooms": [4]})
    raw["timedSchedule"]["days"][0]["periods"].reverse()
    sent = None

    async def request(method, path, body=None):
        nonlocal sent
        if method == "PUT":
            sent = body
        return sent or raw

    client._request.side_effect = request
    result = await client.set_schedule_mode(
        "T6R-parent", "Timed", revision(raw, client.devices["T6R-parent"]), confirm_change=True
    )
    assert result["verification_status"] == "verified"
    assert sent["timedSchedule"]["days"][0]["periods"][0] == {
        "startTime": "06:07:00", "heatSetPoint": 70, "coolSetPoint": 0,
        "priority": {"selectedRooms": [4]},
    }


@pytest.mark.parametrize("action", ["mode", "schedule"])
async def test_import_legacy_clock_without_borrowing_inactive_settings(client, raw, action):
    raw.update(scheduleType="Geofence", geoFenceSchedule={})
    first = raw["timedSchedule"]["days"][0]["periods"][0]
    first.update(startTime="06:07:00", priority={"selectedRooms": [4]}, fanSwitch="On")
    days = full_week()
    days["Monday"][0]["time"] = "06:07"
    sent = None

    async def request(method, path, body=None):
        nonlocal sent
        if method == "PUT":
            sent = body
        return sent or raw

    async def submit(week):
        if action == "mode":
            return await client.set_schedule_mode(
                "T6R-parent", "Timed", revision(raw, client.devices["T6R-parent"]), confirm_change=True, days=week
            )
        return await client.set_schedule("T6R-parent", week, revision(raw, client.devices["T6R-parent"]), confirm_conversion=True)

    client._request.side_effect = request
    for day, fields in (
        ("Tuesday", {"time": "06:07"}),
        ("Monday", {"time": "06:08", "source_time": "06:07"}),
        ("Monday", {"time": "06:07", "source_time": None}),
    ):
        invalid = deepcopy(days)
        invalid[day][0].update(fields)
        with pytest.raises(CommandError, match="minute increments.*no write was sent"):
            await submit(invalid)
        assert sent is None
    result = await submit(days)
    assert result["verification_status"] == "verified"
    row = sent["timedSchedule"]["days"][0]["periods"][0]
    assert row["startTime"] == "06:07:00"
    assert not {"priority", "fanSwitch", "source_time"} & row.keys()
