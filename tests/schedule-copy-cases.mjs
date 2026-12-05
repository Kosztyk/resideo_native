// Batch real editor operations so the round-trip suite starts Node only twice.
import fs from "node:fs";
import {normalizedDays, makeSaveRequest} from "../custom_components/resideo_native/www/schedule-editor.js";
import {copyDayValues, weekGroups} from "../custom_components/resideo_native/www/schedule-week.js";

function editor(base) {
  return {hot: false, _baseline: base, _draft: normalizedDays(base.days)};
}

function copy([base, forward, chain]) {
  const view = editor(base);
  const draft = view._draft;
  if (base.requires_conversion) {
    for (const rows of Object.values(draft)) {
      for (const row of rows) row.source_time = row.time;
    }
  }
  const [from, to] = forward ? ["Monday", "Tuesday"] : ["Tuesday", "Monday"];
  draft[to] = copyDayValues(view, from, to);
  if (chain) draft.Wednesday = copyDayValues(view, to, "Wednesday");
  const groups = weekGroups(view);
  for (const rows of Object.values(draft)) rows.sort((a, b) => a.time.localeCompare(b.time));
  return [makeSaveRequest("climate.test", base, draft, true).service_data.days, groups];
}

const cases = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(cases.map(process.argv[2] === "copy" ? copy : base => weekGroups(editor(base)))));
