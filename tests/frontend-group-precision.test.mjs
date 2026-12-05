import assert from "node:assert/strict";
import test from "node:test";
import {normalizedDays, reviewScope} from "../custom_components/resideo_native/www/schedule-editor.js";
import {weekGroups, updatePeriods, retainedKey} from "../custom_components/resideo_native/www/schedule-week.js";

const heat = (time, temperature=20) => ({time,temperature});
const review = (base, changed) => reviewScope(base.days, {...base.days,...changed}, changed, false, "Celsius", base);

test("a replaced 69°F setpoint rejoins 68°F in the draft while retaining independent settings", () => {
  const days = {Monday:[heat("07:00",20.555556)], Tuesday:[heat("07:00")], Wednesday:[heat("07:00")]};
  const base = {days, temperature_limits:[5,35],temperature_unit:"Celsius",
    grouping_keys:{Monday:["precise"], Tuesday:["sameRooms"], Wednesday:["otherRooms"]},
    settings_keys:{precise:"sameRooms"}};
  const e = {_baseline:base,_draft:normalizedDays(days),_day:"Monday",hot:false};
  e._draft = updatePeriods(e,0,"07:00",20);
  assert.deepEqual(weekGroups(e)[0],["Monday","Tuesday"]);
  assert.equal(retainedKey(base,"Monday",{...heat("09:00"),source_time:"07:00"}),"sameRooms");
  // Reinstating the original portable value also reinstates native precision.
  assert.equal(retainedKey(base,"Monday",days.Monday[0]),"precise");
  delete base.settings_keys;
  assert.deepEqual(weekGroups(e)[0],["Monday"]);
});

test("review follows overnight options through empty days and stops at a midnight override", () => {
  const days = {Sunday:[heat("23:00:00"),heat("07:00")], Wednesday:[heat("00:00")]};
  const base = {days,grouping_keys:{Sunday:["late","early"],Wednesday:["early"]}};
  const changed = {Sunday:[heat("07:00")]};
  const html = review(base,changed);
  for(const day of ["Monday","Tuesday"]) assert.ok(html.includes(day+" · Inherited settings"));
  assert.doesNotMatch(html,/Wednesday|late"|early"/);
  base.grouping_keys.Sunday[0]="early";
  assert.doesNotMatch(review(base,changed),/data-carry-days/);
});

test("moving the same row keeps options, replacing it warns even at the same temperature", () => {
  const base={days:{Sunday:[heat("23:00")],Monday:[heat("07:00")]},
    grouping_keys:{Sunday:["native"],Monday:[""]}};
  const move = {Sunday:[{...heat("22:00"),source_time:"23:00"}]};
  assert.doesNotMatch(review(base,move),/data-carry-days/);
  move.Sunday[0].source_time=null;
  assert.match(review(base,move),/Monday · Inherited settings/);
});

test("duplicate identity is tied to the native clock and array index", () => {
  const base={days:{Sunday:[heat("23:00"),heat("23:00")],Monday:[heat("07:00")]},
    grouping_keys:{Sunday:["first","last"],Monday:[""]}};
  const kept={...heat("23:00"),source_time:"23:00",source_index:0};
  assert.equal(retainedKey(base,"Sunday",kept),"first");
  assert.match(review(base,{Sunday:[kept]}),/Monday · Previous setting uncertain.*Inherited settings/);
  assert.match(review(base,{Sunday:[{...kept,source_index:1}]}),/Monday · Previous setting uncertain/);
  assert.notEqual(retainedKey(base,"Sunday",{...kept,source_time:"17:00"}),"first");
});

import {ResideoScheduleEditor, makeSaveRequest, validateDraft} from "../custom_components/resideo_native/www/schedule-editor.js";
import {copyDayValues} from "../custom_components/resideo_native/www/schedule-week.js";

function mixedWeek(){
  const precise=20.555556;
  const days={Monday:[heat("07:00",precise)],Tuesday:[heat("07:00",precise)],Wednesday:[heat("07:00",19)],Sunday:[heat("07:00",19)]};
  const base={days,revision:"original",schedule_type:"Timed",temperature_unit:"Celsius",temperature_limits:[5,35],
    grouping_keys:{Monday:["exact"],Tuesday:[""],Wednesday:["fan"],Sunday:[""]},
    settings_keys:{exact:""},precision_keys:{Monday:["precise"],Tuesday:[""],Wednesday:[""],Sunday:[""]}};
  return Object.assign(Object.create(ResideoScheduleEditor.prototype),{
    _baseline:base,_draft:normalizedDays(days),_selected:"climate.hall",_day:"Monday",_enabledReview:null
  });
}

test("same portable setpoint can carry a different native value through review and back",()=>{
  const e=mixedWeek(), b=e._baseline;
  assert.equal(e.dirty,false);
  assert.deepEqual(weekGroups(e)[0],["Monday"]);
  e._draft.Tuesday=copyDayValues(e,"Monday","Tuesday");
  assert.equal(e.dirty,true);
  assert.deepEqual(weekGroups(e)[0],["Monday","Tuesday"]);
  const req=makeSaveRequest(e._selected,b,e._draft).service_data;
  assert.deepEqual(Object.keys(req.days),["Tuesday"]);
  assert.deepEqual(req.days.Tuesday[0].temperature_source,{day:"Monday",index:0});
  assert.equal(req.expected_revision,"original");
  assert.match(e._reviewHTML(),/native setpoint changes/);
  assert.match(e._reviewHTML(),/Wednesday · The exact inherited setpoint changes/);
  assert.match(validateDraft(req.days,false),/invalid period fields/);
  e._draft.Tuesday=normalizedDays(b.days).Tuesday;
  e._draft.Monday=copyDayValues(e,"Tuesday","Monday");
  assert.deepEqual(e._draft.Monday[0].temperature_source,{day:"Tuesday",index:0});
  assert.deepEqual(weekGroups(e)[0],["Monday","Tuesday"]);
});

test("chained copies retain only temperature provenance and keep destination grouping settings",()=>{
  const e=mixedWeek();
  e._draft.Wednesday=copyDayValues(e,"Monday","Wednesday");
  assert.deepEqual(weekGroups(e)[0],["Monday"]);
  e._draft.Sunday=copyDayValues(e,"Wednesday","Sunday");
  assert.deepEqual(weekGroups(e)[0],["Monday","Sunday"]);
  const ref={day:"Monday",index:0};
  assert.deepEqual(e._draft.Sunday[0].temperature_source,ref);
  e._individualDays=true;e._day="Sunday";
  e._draft=updatePeriods(e,0,"08:00",20.5);
  assert.deepEqual(e._draft.Sunday[0].temperature_source,ref);
  e._draft=updatePeriods(e,0,"08:00",19);
  assert.ok(!Object.hasOwn(e._draft.Sunday[0],"temperature_source"));
  e._draft.Wednesday[0].temperature_source={day:"Monday",index:99};
  assert.throws(()=>makeSaveRequest(e._selected,e._baseline,e._draft),/changed temperature source/);
});

test("inactive mixed week is initially clean and manual conversion keeps destination identity",()=>{
  const e=mixedWeek();
  e._baseline.requires_conversion=true;
  e._baseline.schedule_type="Geofence";
  e.render=()=>{};
  assert.equal(e.dirty,false);
  e._chooseMode("Timed");
  e._draft.Tuesday=copyDayValues(e,"Monday","Tuesday",true);
  assert.equal(e._draft.Tuesday[0].source_time,"07:00");
  assert.deepEqual(e._draft.Tuesday[0].temperature_source,{day:"Monday",index:0});
  assert.equal(e.hasPopupEdits,true);
});
