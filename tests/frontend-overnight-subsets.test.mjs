import assert from "node:assert/strict";
import test from "node:test";
import {DAYS, normalizedDays, makeSaveRequest} from "../custom_components/resideo_native/www/schedule-editor.js";
import {addWindows, removePeriods, hotWaterWeekError} from "../custom_components/resideo_native/www/schedule-week.js";

test("All 127 weekday selections preserve overnight hot-water boundaries", () => {
  const days = normalizedDays({});
  const baseline = {revision: "r", days, requires_full_week: true};
  const daily = normalizedDays(Object.fromEntries(DAYS.map(day => [day, [
    {time: "01:00", state: "Off"}, {time: "23:30", state: "On"},
  ]])));
  const full = {
    days: daily, revision: "r",
    grouping_keys: Object.fromEntries(DAYS.map(day => [day, ["", ""]])),
  };
  for (let mask = 1; mask < 128; mask++) {
    const selected = DAYS.filter((_, index) => mask & (1 << index));
    const editor = week => ({
      hot: true, _day: selected[0], _draft: week.days, _baseline: week,
      _weekSelection: {days: selected, draft: week.days, baseline: week},
    });
    const added = addWindows(editor(baseline), "23:30", "01:00");
    assert.equal(hotWaterWeekError(added), "");
    const payload = makeSaveRequest("water_heater.tank", baseline, added).service_data.days;
    const remaining = removePeriods(editor(full), 1);
    assert.equal(hotWaterWeekError(remaining), "");
    makeSaveRequest("water_heater.tank", full, remaining);
    for (const [index, day] of DAYS.entries()) {
      const expected = [];
      if (selected.includes(DAYS[(index + 6) % 7])) expected.push({time: "01:00", state: "Off"});
      if (selected.includes(day)) expected.push({time: "23:30", state: "On"});
      assert.deepEqual(payload[day], expected);
      const restored = [...payload[day], ...remaining[day]].sort((a, b) => a.time.localeCompare(b.time));
      assert.deepEqual(restored, daily[day]);
    }
  }
});
