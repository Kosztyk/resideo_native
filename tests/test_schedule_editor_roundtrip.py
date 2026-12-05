"""Exercise actual editor selections through the Python cloud payload builder."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import test_schedules

from custom_components.resideo_native.protocol.schedules import (
    DAYS,
    merge_days,
    present,
)

client = test_schedules.client
raw = test_schedules.raw


@pytest.mark.skipif(
    shutil.which("node") is None, reason="Requires Node for editor code"
)
@pytest.mark.parametrize("hot_water", [False, True], ids=["heating", "hot_water"])
def test_all_day_selections_preserve_other_days(client, raw, hot_water):
    device = client.devices["T6R-parent"]
    original = raw["timedSchedule"]["days"]
    for index, day in enumerate(original):
        if hot_water:
            day["periods"] = [
                {"startTime": "01:00:00", "dhwState": "Off"},
                {"startTime": "22:00:00", "dhwState": "On"},
            ]
        else:
            rooms = [1, 2] if index % 2 else [2, 1]
            day["periods"][0].update(
                fanSwitch="Auto", priority={"selectedRooms": rooms}
            )
        if index % 2:
            day["periods"].reverse()

    result = subprocess.run(
        ["node", str(Path(__file__).with_name("schedule-selection-cases.mjs"))],
        input=json.dumps([present(raw, device, hot_water), hot_water]),
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 127 * 3
    for line in lines:
        selected, operation, changes = json.loads(line)
        expected = set(selected)
        if hot_water and operation == "remove":
            expected.update(DAYS[(DAYS.index(day) + 1) % 7] for day in selected)
        assert set(changes) == expected, (selected, operation)
        for index, day in enumerate(merge_days(raw, changes, device, hot_water)):
            name, rows = day["day"], day["periods"]
            if name not in expected:
                assert day == original[index]
            if not hot_water and operation != "remove" and name in selected:
                prior = next(p for p in original[index]["periods"] if "priority" in p)
                assert rows[0]["priority"] == prior["priority"]
                assert rows[0]["fanSwitch"] == "Auto"
            if hot_water and operation == "remove":
                assert any(p["dhwState"] == "On" for p in rows) == (
                    name not in selected
                )
                assert any(p["dhwState"] == "Off" for p in rows) == (
                    DAYS[index - 1] not in selected
                )


def test_copy_across_fahrenheit_range(client, raw):
    """Sweep whole and fractional values, including both Jasper limits."""
    device = client.devices["T6R-parent"]
    original = raw["timedSchedule"]["days"]
    for tenth in range(410, 951):
        native = tenth / 10
        original[0]["periods"][0]["heatSetPoint"] = native
        week = present(raw, device, False)
        merged = merge_days(raw, {"Tuesday": week["days"]["Monday"]}, device, False)
        assert merged[1]["periods"][0]["heatSetPoint"] == native
        assert merged[0] == original[0]
        assert merged[2:] == original[2:]


@pytest.mark.skipif(
    shutil.which("node") is None, reason="Requires Node for editor code"
)
@pytest.mark.parametrize(("source", "native"), [("Monday", 69), ("Tuesday", 69.000001)])
def test_mixed_precision_chained_copy(client, raw, source, native):
    """The same public temperature can identify two different native values."""
    device = client.devices["T6R-parent"]
    original = raw["timedSchedule"]["days"]
    original[0]["periods"][0].update(heatSetPoint=69, fanSwitch="On")
    original[1]["periods"][0].update(heatSetPoint=69.000001, fanSwitch="Circulate")
    original[2]["periods"][0].update(fanSwitch="Auto", priority={"selectedRooms": [3]})
    baseline = present(raw, device, False)
    program = """
import fs from 'node:fs';
import {normalizedDays,makeSaveRequest} from './custom_components/resideo_native/www/schedule-editor.js';
import {copyDayValues} from './custom_components/resideo_native/www/schedule-week.js';
const [base, source] = JSON.parse(fs.readFileSync(0,'utf8'));
const draft = normalizedDays(base.days);
const editor = {_baseline:base, _draft:draft, hot:false};
draft.Wednesday = copyDayValues(editor, source, 'Wednesday');
draft.Thursday = copyDayValues(editor, 'Wednesday', 'Thursday');
console.log(JSON.stringify(makeSaveRequest('climate.test',base,draft).service_data));
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", program],
        cwd=Path(__file__).resolve().parents[1],
        input=json.dumps([baseline, source]),
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    request = json.loads(result.stdout)
    assert request["expected_revision"] == baseline["revision"]
    assert set(request["days"]) == {"Wednesday", "Thursday"}
    merged = merge_days(raw, request["days"], device, False)
    wed, thu = [day["periods"][0] for day in merged[2:4]]
    assert wed["heatSetPoint"] == thu["heatSetPoint"] == native
    assert wed["fanSwitch"] == "Auto"
    assert wed["priority"] == {"selectedRooms": [3]}
    assert "fanSwitch" not in thu and "priority" not in thu
    assert "temperature_source" not in json.dumps(merged)


@pytest.mark.skipif(
    shutil.which("node") is None, reason="Requires Node for editor code"
)
def test_grouping_agrees_before_and_after_native_copy(client, raw):
    """Cross the editor boundary in both directions, including Timed conversion."""
    from copy import deepcopy
    from itertools import product

    from custom_components.resideo_native.protocol.schedules import timed_body

    device = client.devices["T6R-parent"]
    cases = []
    for reverse, distinct, fan, convert, forward, chain in product(
        (True, False), repeat=6
    ):
        week = deepcopy(raw)
        monday, tuesday = week["timedSchedule"]["days"][:2]
        monday["periods"][0]["heatSetPoint"] = 69
        tuesday["periods"][0]["heatSetPoint"] = 70 if distinct else 69.000001
        if reverse:
            monday["periods"].reverse()
        if fan:
            tuesday["periods"][0].update(
                fanSwitch="On", priority={"selectedRooms": [2]}
            )
        if convert:
            week["scheduleType"] = "Geofence"
        cases.append((week, forward, chain))

    def run(action, data):
        result = subprocess.run(
            ["node", str(Path(__file__).with_name("schedule-copy-cases.mjs")), action],
            input=json.dumps(data),
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    def first(week, index):
        periods = week["timedSchedule"]["days"][index]["periods"]
        return min(periods, key=lambda p: p["startTime"])

    drafts = run(
        "copy",
        [
            [present(week, device, False), forward, chain]
            for week, forward, chain in cases
        ],
    )
    saved = []
    for (week, forward, chain), (changes, _) in zip(cases, drafts, strict=True):
        body = timed_body(week, changes, device)
        source, target = (0, 1) if forward else (1, 0)
        for index in [target, 2] if chain else [target]:
            actual = first(body, index)
            assert actual["heatSetPoint"] == first(week, source)["heatSetPoint"]
            retained = week["scheduleType"] == "Timed" or changes[DAYS[index]][0].get(
                "source_time"
            )
            original = first(week, index) if retained else {}
            for key in ("fanSwitch", "priority"):
                assert actual.get(key) == original.get(key)
        assert "temperature_source" not in json.dumps(body)
        saved.append(present(body, device, False))
    assert run("groups", saved) == [groups for _, groups in drafts]
