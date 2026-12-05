import assert from "node:assert/strict";
import test from "node:test";
import {makeSaveRequest, normalizedDays} from "../custom_components/resideo_native/www/schedule-editor.js";
import {removePeriods, updatePeriods} from "../custom_components/resideo_native/www/schedule-week.js";

const on = time => ({time,state:"On"});
const off = time => ({time,state:"Off"});
const legacy = () => [on("00:00"),on("01:00"),off("02:00"),off("03:00")];
const valid = () => [on("00:00"),off("01:00"),on("02:00"),off("03:00")];
function editor(days) {
  const grouping_keys = Object.fromEntries(Object.entries(days).map(([day,rows])=>[day,rows.map(()=>"")]));
  return {
    hot:true, _day:"Monday", _draft:normalizedDays(days),
    _baseline:{revision:"loaded",days,grouping_keys},
  };
}
const request = (e,week) => makeSaveRequest("water_heater.tank",e._baseline,week).service_data.days;

test("repair repeated On/Off clocks across matching days, preserving each moved row's source",()=>{
  const e=editor({Monday:legacy(),Thursday:legacy().reverse()});
  const next=updatePeriods(e,1,"02:30","On");
  const repaired=[on("00:00"),off("02:00"),{...on("02:30"),source_time:"01:00"},off("03:00")];
  assert.deepEqual(request(e,next),{Monday:repaired,Thursday:repaired});
  assert.deepEqual(e._draft.Monday,legacy());
  e._draft=next;
  // After repair the ordinary window guard must take effect again.
  assert.match(updatePeriods(e,0,"02:40","On"),/crosses/);
});

test("repair may change both time and state when the resulting week alternates",()=>{
  const e=editor({Monday:[on("00:00"),on("01:00"),off("02:00"),on("03:00")]});
  const next=updatePeriods(e,3,"00:30","Off");
  assert.deepEqual(request(e,next).Monday,[
    on("00:00"),{...off("00:30"),source_time:"03:00"},on("01:00"),off("02:00"),
  ]);
});

test("a redundant transition across Sunday midnight can be repaired on Monday",()=>{
  const e=editor({Sunday:[on("23:00")],Monday:[on("00:00"),off("01:00"),off("02:00")]});
  const next=updatePeriods(e,0,"01:30","On");
  assert.deepEqual(request(e,next),{Monday:[off("01:00"),{...on("01:30"),source_time:"00:00"},off("02:00")]});
});

test("an unrelated malformed day cannot authorize a crossing that re-pairs valid windows",()=>{
  const e=editor({Monday:valid(),Thursday:legacy()});
  assert.match(updatePeriods(e,0,"02:30","On"),/crosses/);
  assert.deepEqual(e._draft.Monday,valid());
});

test("legacy repair still rejects off-grid, duplicate and non-repairing moves",()=>{
  const e=editor({Monday:legacy()});
  assert.match(updatePeriods(e,1,"02:31","On"),/grid/);
  assert.match(updatePeriods(e,1,"02:00","On"),/unique/);
  assert.match(updatePeriods(e,1,"02:30","Off"),/crosses|alternate/);
  assert.deepEqual(e._draft.Monday,legacy());
});

test("duplicate native clocks never cause automatic removal of a guessed partner",()=>{
  const e=editor({Monday:[on("00:00"),off("00:00"),on("02:00"),off("03:00")]});
  const next=removePeriods(e,1);
  assert.deepEqual(next.Monday.map(({time,state})=>({time,state})),[on("00:00"),on("02:00"),off("03:00")]);
});
