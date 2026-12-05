import assert from "node:assert/strict";
import test from "node:test";
import {reviewScope} from "../custom_components/resideo_native/www/schedule-editor.js";

test("review distinguishes written transitions from inherited water state through empty days", () => {
  const old = {Sunday:[{time:"22:00",state:"On"}], Wednesday:[{time:"06:00",state:"Off"}]};
  const change = {Sunday:[], Tuesday:[{time:"22:00",state:"On"}]};
  const html = reviewScope(old, {...old,...change}, change, true);
  assert.match(html, /\(2\).*Tuesday, Sunday<\/p>/);
  assert.match(html, /Monday · On → Off<br>Tuesday · On → Off<\/p>/);
  assert.doesNotMatch(html, /Wednesday ·/);
});

test("midnight review respects a midnight transition and unsorted source clocks", () => {
  const old = {Monday:[{time:"00:00:00",temperature:70}],
    Sunday:[{time:"23:00",temperature:66},{time:"08:00",temperature:72}]};
  const change = {Sunday:[{time:"23:00",temperature:64}]};
  assert.doesNotMatch(reviewScope(old,{...old,...change},change,false,"Fahrenheit"), /data-carry-days/);
  old.Monday[0].time = "06:00";
  assert.match(reviewScope(old,{...old,...change},change,false,"Fahrenheit"), /Monday · 66 °F → 64 °F/);
});
