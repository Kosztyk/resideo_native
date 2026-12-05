import assert from 'node:assert/strict';
import test from 'node:test';
import {ResideoScheduleEditor, changedDays, makeSaveRequest, nativeDraft, validateDraft}
  from '../custom_components/resideo_native/www/schedule-editor.js';
import {copiedPeriods, removePeriods, renderWeek, updatePeriods}
  from '../custom_components/resideo_native/www/schedule-week.js';

const heating = (time,temperature=20) => ({time,temperature});
const water = (time,state) => ({time,state});
function setup(rows,hot=false) {
  const days = {Monday:rows, Sunday:hot ? [] : [heating("07:00")]};
  return Object.assign(Object.create(ResideoScheduleEditor.prototype), {
    _selected:hot?"water_heater.zone":"climate.hall",_day:"Monday",
    _baseline:{days,revision:"loaded",temperature_limits:[5,35],temperature_unit:"Celsius",
      schedule_type:"Timed",write_supported:true},
    _draft:nativeDraft(days),_targetMode:null,_enabledReview:null
  });
}
const save = e => makeSaveRequest(e._selected,e._baseline,e._draft).service_data.days.Monday;

test("unsorted duplicate clocks keep native indices across repeated moves, review and copying",()=>{
  const e=setup([heating("22:00"),heating("07:00:00",18),heating("07:00",21)]);
  assert.deepEqual(changedDays(e._baseline.days,e._draft),{});
  assert.match(renderWeek(e),/original row 3/);
  e._draft=updatePeriods(e,2,"06:00",20);
  e._draft=updatePeriods(e,0,"08:00",20);
  assert.deepEqual(save(e),[
    {...heating("07:00",18),source_time:"07:00",source_index:1},
    {...heating("08:00"),source_time:"07:00",source_index:2},heating("22:00")
  ]);
  assert.match(e._reviewHTML(),/Original row 3 .*keeps its settings at 08:00/);
  assert.match(validateDraft({Monday:save(e)},false),/invalid period fields/);
  const copied=copiedPeriods(e._draft.Monday,[],[],false);
  assert.ok(copied.every(p=>p.source_time===null && !Object.hasOwn(p,"source_index")));
  const returned=copiedPeriods(copied,e._draft.Monday,e._baseline.days.Monday,false);
  assert.equal(returned[1].source_index,2);
});

test("removal identifies the precise row lost in review",()=>{
  const e=setup([heating("07:00"),heating("07:00")]);
  e._draft=removePeriods(e,0);
  assert.equal(save(e)[0].source_index,1);
  assert.match(e._reviewHTML(),/Original row 1 .*settings will be removed/);
  assert.match(e._reviewHTML(),/Original row 2 .*keeps its settings/);
});

test("several duplicate clocks can be repaired in stages, never saved halfway",()=>{
  const e=setup([heating("07:00"),heating("07:00"),heating("21:00"),heating("21:00")]);
  e._draft=updatePeriods(e,1,"08:00",19);
  assert.throws(()=>save(e),/duplicates/);
  e._draft=updatePeriods(e,3,"22:00",18);
  assert.deepEqual(save(e).map(p=>p.source_index),[0,1,2,3]);
});

test("water collisions cannot trigger a guessed pair removal or inherit a repeat exception",()=>{
  const e=setup([water("07:00","On"),water("07:00","Off")],true);
  e._draft=removePeriods(e,1);
  assert.equal(e._draft.Monday.length,1);
  assert.throws(()=>save(e),/alternate/);
  const f=setup([water("07:00","On"),water("07:00","Off")],true);
  f._draft=updatePeriods(f,1,"08:00","Off");
  assert.deepEqual(save(f).map(p=>p.source_index),[0,1]);
});

test("water repairs can resolve two collisions before alternating across the whole day",()=>{
  const e=setup([water("07:00","On"),water("07:00","On"),water("10:00","Off"),water("10:00","Off")],true);
  e._draft=updatePeriods(e,1,"09:00","On");
  assert.throws(()=>save(e),/duplicates/);
  e._draft=updatePeriods(e,2,"08:00","Off");
  assert.deepEqual(save(e).map(p=>p.source_index),[0,2,1,3]);
});

test("conversion captures original indices before sorting an inactive routine",()=>{
  const e=setup([heating("22:00"),heating("07:00",18),heating("07:00",21)]);
  e._baseline.schedule_type="Geofence";
  e._baseline.requires_conversion=true;
  e._chooseMode("Timed");
  e._draft=removePeriods(e,0);
  const rows=makeSaveRequest(e._selected,e._baseline,e._draft,true).service_data.days.Monday;
  assert.equal(rows[0].source_index,2);
  assert.equal(rows[0].source_time,"07:00");
  assert.equal(rows[0].temperature,21);
});

test("portable restore cannot guess which original row to retain",async()=>{
  const e=setup([heating("07:00",18),heating("07:00",21)]);
  const draft=e._draft;
  e.render=()=>{};
  const days={...e._draft,Monday:[heating("07:00")]};
  await e._importFile({text:async()=>JSON.stringify({
    format:"resideo-native-schedule-v1",schedule_kind:"heating",temperature_unit:"Celsius",days
  })});
  assert.equal(e._draft,draft);
  assert.match(e._message,/several original rows/);
});

test("backup guard uses stored clocks even with a repaired draft, including hot water",()=>{
  const e=setup([water("07:00:00","On"),water("07:00","Off")],true);
  e._baseline.days.Sunday=[water("19:00","On"),water("19:00","Off")];
  e._draft=nativeDraft(e._baseline.days);
  e._draft.Monday[1].time="08:00";
  e._draft.Sunday[1].time="20:00";
  const html=e._backupHTML();
  assert.match(html,/Repeated start times on Monday, Sunday/);
  assert.match(html,/data-action="export" disabled/);
  assert.match(html,/data-action="reference"/);
  // This headless test has no document. The handler must return before download.
  e._exportBackup();
  e._baseline.days=e._draft;
  assert.doesNotMatch(e._backupHTML(),/data-action="export" disabled|data-action="reference"/);
  e._exportBackup(true);
});
