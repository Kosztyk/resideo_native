"""Grouping labels follow only the fields retained by the schedule writer."""

import json

import test_schedules

from custom_components.resideo_native.protocol.schedules import present, timed_body

client = test_schedules.client
raw = test_schedules.raw


def test_precision_key_tracks_replaced_temperature_without_losing_native_options(
    client, raw
):
    device = client.devices["T6R-parent"]
    first = [day["periods"][0] for day in raw["timedSchedule"]["days"]]
    # Force a real collision. Both 69 and 69.000001 map to 20.555556 °C.
    for row, heat in zip(first, (69, 69.0, 68, 69, 68, 69, 69.000001), strict=True):
        row["heatSetPoint"] = heat
    for row in first[3:5]:
        row.update(fanSwitch="On", priority={"selectedRooms": ["private-room"]})
    first[5].update(fanSwitch="Auto")
    week = present(raw, device, False)
    assert "private-room" not in json.dumps(week)
    keys = {d: v[0] for d, v in week["grouping_keys"].items()}
    settings = week["settings_keys"]
    assert keys["Monday"] == keys["Tuesday"] != keys["Sunday"]
    assert settings[keys["Monday"]] == keys["Wednesday"] == ""
    assert settings[keys["Thursday"]] == keys["Friday"] != ""
    assert settings[keys["Saturday"]] != keys["Friday"]

    changes = {
        d: [{**week["days"][d][0], "temperature": 20}, week["days"][d][1]]
        for d in ("Monday", "Thursday")
    }
    body = timed_body(raw, changes, device)
    assert "settings_keys" not in json.dumps(body)
    saved = present(body, device, False)["grouping_keys"]
    assert saved["Monday"] == saved["Wednesday"]
    assert saved["Thursday"] == saved["Friday"] != saved["Monday"]
