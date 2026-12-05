// Emit real editor requests for the Python round-trip test. No network access.
import fs from "node:fs";
import {DAYS, normalizedDays, makeSaveRequest} from "../custom_components/resideo_native/www/schedule-editor.js";
import {handleWeekClick, updatePeriods, removePeriods, addWindows} from "../custom_components/resideo_native/www/schedule-week.js";

const [baseline, hot] = JSON.parse(fs.readFileSync(0, "utf8"));
for (let mask = 1; mask < 128; mask++) {
  const selected = DAYS.filter((_, index) => mask & (1 << index));
  const editor = {
    hot, _baseline: baseline, _draft: normalizedDays(baseline.days), _day: "Monday",
    render() {}, shadowRoot: {querySelector() {}},
  };
  selected.forEach((target, index) => handleWeekClick(editor, {
    dataset: {weekAction: index ? "toggle-day" : "only-day", target},
  }));
  const index = editor._draft[editor._day].findIndex(p => p.time === (hot ? "22:00" : "06:30"));
  const cases = [
    ["move", updatePeriods(editor, index, hot ? "23:00" : "07:00", hot ? "On" : 20)],
    ["remove", removePeriods(editor, index)],
    ["add", hot ? addWindows(editor, "12:00", "14:00") : updatePeriods(editor, undefined, "12:00", 20)],
  ];
  for (const [operation, next] of cases) {
    const target = hot ? "water_heater.zone" : "climate.thermostat";
    const {days} = makeSaveRequest(target, baseline, next).service_data;
    console.log(JSON.stringify([selected, operation, days]));
  }
}
