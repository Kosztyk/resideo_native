"""Check Sleep proposals against the native payload, including legacy profiles."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import test_schedules

from custom_components.resideo_native.protocol.errors import CommandError
from custom_components.resideo_native.protocol.schedule_rules import (
    DAYS,
    geofence_profile,
    geofence_settings,
)

client = test_schedules.client
CLOCK = {"startTime": "22:00:00", "endTime": "06:00:00"}
EDIT = {"start_time": "22:00", "end_time": "06:00", "temperature": 18}
HOME = {"home_temperature": 21, "away_temperature": 15}


def _raw(sleep):
    return {
        "geoFenceSchedule": {
            "homePeriod": {"heatSetPoint": 68},
            "awayPeriod": {"heatSetPoint": 59},
            "sleepMode": {"heatSetPoint": 62.6, "fanSwitch": "Auto", **sleep},
        }
    }


@pytest.mark.parametrize(
    "triggers",
    [
        None,
        [],
        [CLOCK],
        [{**CLOCK, "days": []}],
        [{**CLOCK, "days": ["Monday", "Monday"]}],
        [{**CLOCK, "days": ["Monday"]}, {**CLOCK, "days": ["Friday"]}],
    ],
)
def test_unsupported_sleep_stays_intact_during_home_change(client, triggers):
    device = client.devices["T6R-parent"]
    raw = _raw({"triggers": triggers})
    profile = geofence_profile(raw, device)
    assert profile["sleep_edit_days"] is None
    assert "sleep_days" not in profile
    saved = geofence_settings(raw, device, HOME)
    assert saved["sleepMode"] == raw["geoFenceSchedule"]["sleepMode"]
    assert "sleep_edit_days" not in json.dumps(saved)
    with pytest.raises(CommandError, match="Cannot safely edit"):
        geofence_settings(raw, device, {**HOME, "sleep": EDIT})
    removed = geofence_settings(raw, device, {**HOME, "sleep": None})
    assert "sleepMode" not in removed


@pytest.mark.skipif(
    shutil.which("node") is None, reason="Requires Node for editor code"
)
@pytest.mark.parametrize("shape", ["flat", "subset", "unsupported"])
def test_review_matches_native_sleep_days(client, shape):
    device = client.devices["T6R-parent"]
    sleep = CLOCK if shape == "flat" else {"triggers": [dict(CLOCK)]}
    if shape == "subset":
        sleep["triggers"][0]["days"] = ["Friday", "Monday"]
    raw = _raw(sleep)
    profile = geofence_profile(raw, device)
    assert "sleep_edit_days" not in geofence_profile(raw, device, display=False)
    program = """
import fs from 'node:fs';
import {ResideoScheduleEditor,makeModeRequest} from './custom_components/resideo_native/www/schedule-editor.js';
const [profile,draft] = JSON.parse(fs.readFileSync(0,'utf8'));
const base = {days:{},revision:'r',temperature_unit:'Celsius',schedule_type:'Geofence',
  geofence_settings:profile,schedule_controls_supported:true};
const editor = Object.assign(Object.create(ResideoScheduleEditor.prototype), {
  _draft:{},_selected:'climate.test',_baseline:base,_targetMode:'Geofence',
  _enabledReview:null,_geoDraft:draft,_sleepChanged:true,_stateName:()=>'Test',
});
try {
  const request = makeModeRequest('climate.test',base,'Geofence',{},draft,true);
  console.log(JSON.stringify({review:editor._reviewHTML(), changes:request.service_data.geofence}));
} catch (error) {
  console.log(JSON.stringify({error:error.message}));
}
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", program],
        cwd=Path(__file__).resolve().parents[1],
        input=json.dumps([profile, {**HOME, "sleep": EDIT}]),
        text=True,
        capture_output=True,
        timeout=10,
        check=True,
    )
    proposal = json.loads(result.stdout)
    if shape == "unsupported":
        assert "editable Sleep trigger" in proposal["error"]
        return
    changes = proposal["changes"]
    assert changes == {**HOME, "sleep": EDIT}
    native = geofence_settings(raw, device, changes)["sleepMode"]
    assert native["fanSwitch"] == "Auto"
    assert set(native["triggers"][0]["days"]) == set(profile["sleep_edit_days"])
    if shape == "flat":
        assert "sleep_days" not in profile
        assert profile["sleep_edit_days"] == list(DAYS)
        assert "Current Sleep days: Days unreported" in proposal["review"]
        assert "Every day" in proposal["review"]
    else:
        assert (
            profile["sleep_days"] == profile["sleep_edit_days"] == ["Monday", "Friday"]
        )
        assert "Monday, Friday" in proposal["review"]
        assert "Every day" not in proposal["review"]


def test_missing_away_temperature_does_not_hide_existing_sleep(client):
    device = client.devices["T6R-parent"]
    raw = _raw({"triggers": [CLOCK]})
    del raw["geoFenceSchedule"]["awayPeriod"]
    profile = geofence_profile(raw, device)
    assert profile["home_temperature"] == 20
    assert profile["away_temperature"] is None
    assert profile["has_sleep"] and profile["sleep_edit_days"] is None
    assert geofence_profile(raw, device, display=False) is None
    with pytest.raises(CommandError, match="Enter both"):
        geofence_settings(raw, device)
    saved = geofence_settings(raw, device, HOME)
    assert saved["sleepMode"] == raw["geoFenceSchedule"]["sleepMode"]
