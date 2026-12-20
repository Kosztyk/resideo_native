import assert from "node:assert/strict";
import test from "node:test";

import {DAYS, ResideoScheduleEditor, makeSaveRequest, nativeDraft}
  from "../custom_components/resideo_native/www/schedule-editor.js";
import {availableTypes, copyDayValues, removePeriods, renderWeek, updatePeriods, weekGroups}
  from "../custom_components/resideo_native/www/schedule-week.js";
import {renderSchedulePicker, scheduleCardsFromStates}
  from "../custom_components/resideo_native/www/schedule-picker.js";

const slot=(period_type="Wake",time="06:00",temperature=68,cool_temperature=75)=>
  ({period_type,time,temperature,cool_temperature});
const week=()=>Object.fromEntries(DAYS.map(day=>[day,[slot(),slot("Sleep","22:00",65,76)]]));
const owner={id:"climate.lake",name:"Hall",available:true,supported:true,entryId:"home",deviceId:"lake",uniqueId:"lake"};
function editor(overrides={}) {
  const b={schedule_type:"Timed",revision:"one",write_supported:true,schedule_controls_supported:false,
    dual_setpoints:true,temperature_unit:"Fahrenheit",temperature_limits:[50,90],
    cool_temperature_limits:[60,99],minimum_setpoint_gap:3,time_step_minutes:15,
    period_types:["Wake","Away","Home","Sleep"],max_periods_per_day:4,days:week(),
    grouping_keys:Object.fromEntries(DAYS.map(d=>[d,["",""]])),...overrides};
  return Object.assign(Object.create(ResideoScheduleEditor.prototype),{
    _baseline:b,_draft:nativeDraft(b.days),_day:"Monday",_selected:owner.id,_owner:owner,
    _cards:[owner],_enabledReview:null,_targetMode:null,_targets:new Set(),render(){},
    shadowRoot:{querySelector(){return null;}}
  });
}
const request=e=>makeSaveRequest(e._selected,e._baseline,e._draft).service_data;

test("four identically named thermostats retain separate identities and explicit capability wins",()=>{
  const rows=["lake","city","loft","main"].map(name=>({
    entity_id:"climate."+name,config_entry_id:"acct",device_id:name,unique_id:"id-"+name
  }));
  const states=Object.fromEntries(rows.map(({entity_id})=>[entity_id,{
    state:"heat",attributes:{friendly_name:"Hall",device_type:"Jasper",hvac_modes:["heat","cool","off"]}
  }]));
  states["climate.city"].attributes.schedule_supported=false;
  states["climate.loft"].attributes.offline_grace_active=true;
  const cards=scheduleCardsFromStates({states},rows);
  assert.equal(cards.length,4);
  const html=renderSchedulePicker(cards);
  assert.match(html,/data-open="climate.city" disabled/);
  assert.match(html,/data-open="climate.loft" disabled/);
  for(const name of ["lake","main"]) {
    assert.match(html,new RegExp("aria-label=\"Hall · climate."+name+" · Open schedule\""));
    assert.match(html,new RegExp('class="entity duplicate">climate.'+name+'<'));
  }
  const e=editor();
  e._owner=cards.find(card=>card.id===e._selected);
  assert.match(e._reviewHTML(),/Hall · climate.lake/);
});

test("grouping, chart and midnight review include the cooling target and slot identity",()=>{
  const days=week();
  days.Friday[0].cool_temperature=82;
  days.Saturday[0].period_type="Home";
  const e=editor({days});
  assert.deepEqual(weekGroups(e),[["Monday","Tuesday","Wednesday","Thursday","Sunday"],["Friday"],["Saturday"]]);
  e._weekSelection={days:["Monday","Wednesday"]};
  e._draft=updatePeriods(e,1,"22:00",65,79);
  assert.deepEqual(Object.keys(request(e).days),["Monday","Wednesday"]);
  assert.match(renderWeek(e),/Cooling range.*75–79 °F/);
  assert.match(e._reviewHTML(),/Tuesday · Heat 65 °F · Cool 76 °F → Heat 65 °F · Cool 79 °F/);
  assert.match(e._reviewHTML(),/Sleep · Heat 65° · Cool 79°/);
});

test("move, remove, reactivate and copy by name without clock provenance or losing cooling edits",()=>{
  const e=editor();
  e._individualDays=true;
  e._draft=updatePeriods(e,0,"06:30",68,78);
  assert.deepEqual(request(e).days.Monday[0],slot("Wake","06:30",68,78));
  e._draft=removePeriods(e,1);
  assert.match(e._reviewHTML(),/Periods to turn off · Sleep/);
  assert.deepEqual(availableTypes(e._baseline,e._draft.Monday),["Away","Home","Sleep"]);
  e._draft=updatePeriods(e,null,"22:00",65,80,"Sleep");
  e._draft.Tuesday=copyDayValues(e,"Monday","Tuesday");
  e._draft.Wednesday=copyDayValues(e,"Tuesday","Wednesday",true);
  assert.deepEqual(request(e).days.Wednesday,[slot("Wake","06:30",68,78),slot("Sleep","22:00",65,80)]);
  e._draft=updatePeriods(e,0,"06:30",68,79);
  e._draft.Wednesday=copyDayValues(e,"Monday","Wednesday");
  assert.equal(request(e).days.Wednesday[0].cool_temperature,79);
  assert.equal(request(e).days.Tuesday[0].cool_temperature,78);
});

test("draft validation independently rejects unsupported slots, unsafe targets and ambiguous times",()=>{
  const e=editor();
  for(const [fields,error] of [
    [{period_type:"Custom1"},/supported period/],
    [{period_type:"Sleep"},/only once/],
    [{cool_temperature:70},/at least 3°/],
    [{cool_temperature:null},/cooling temperature/],
    [{cool_temperature:102},/cooling temperature/],
    [{temperature:49},/thermostat limits/],
    [{time:"06:10"},/15-minute/],
    [{time:"22:00"},/duplicates/],
    [{temperature_source:null,cool_temperature:80},/invalid period fields/],
  ]) {
    e._draft.Monday[0]={...slot(),...fields};
    assert.throws(()=>request(e),error);
  }
  e._baseline.minimum_setpoint_gap=0;
  e._draft.Monday[0]=slot("Wake","06:00",68,68);
  assert.throws(()=>request(e),/above heating/);
  e._baseline.write_supported=false;
  assert.throws(()=>request(e),/supported cloud schedule/);
  assert.doesNotMatch(renderWeek(e),/data-week-action="edit"/);
});

test("Celsius time-only edits retain both precise native setpoints",()=>{
  const e=editor({temperature_unit:"Celsius",temperature_limits:[5,30],cool_temperature_limits:[10,35],
    minimum_setpoint_gap:1.5,days:Object.fromEntries(DAYS.map(day=>[day,[slot("Wake","06:00",20.555556,24.444444)]]))});
  e._individualDays=true;
  e._draft=updatePeriods(e,0,"06:15",20.5,24.5);
  assert.deepEqual(request(e).days.Monday,[slot("Wake","06:15",20.555556,24.444444)]);
});

test("manual T6 Pro inputs use half-degree Celsius steps even with fractional wire limits",()=>{
  const e=editor({temperature_unit:"Celsius",temperature_limits:[4.444444,32.222222],
    cool_temperature_limits:[15.555556,37.222222]});
  const p=slot("Wake","06:00",20.555556,24.444444);
  const fields=e._dualManualRow(p,0,[p],"");
  assert.match(fields,/step="0.5" min="4.5" max="32"\s+value="20.5"/);
  assert.match(fields,/step="0.5" min="16" max="37"\s+value="24.5"/);
  // A native value at the exact minimum still displays its rounded reading.
  const atMinimum=slot("Wake","06:00",4.444444,15.555556);
  assert.match(e._dualManualRow(atMinimum,0,[atMinimum],""),/min="15.5" max="37"\s+value="15.5"/);
});

test("suggested week can become a local profile before creating the first live schedule",async()=>{
  const b={days:{},schedule_type:"None",template_days:week(),profiles:{items:[]}};
  const e=editor(b);
  assert.equal(e.dirty,false);
  await e._openControl("create");
  assert.deepEqual(weekGroups(e),[DAYS]);
  assert.match(e._message,/suggested week/);
  assert.deepEqual(e._profileChanges(),{days:b.template_days});
  assert.doesNotMatch(e._profilePanel(),/data-profile="create"[^>]+disabled/);
  assert.throws(()=>e._buildRequest(false),/Confirm creating/);
  assert.deepEqual(e._buildRequest(true).service_data.days,b.template_days);
  e._draft.Monday[0].cool_temperature=77;
  assert.equal(b.template_days.Monday[0].cool_temperature,75);
});

test("a missing T6 Pro day cannot become an empty day in a restorable backup",()=>{
  const days=week();
  delete days.Sunday;
  const e=editor({days,write_supported:false});
  assert.match(e._backupHTML(),/data-action="export" disabled/);
  assert.match(e._backupHTML(),/complete seven-day schedule/);
  // A stale click must also stop before constructing a download (no document here).
  e._exportBackup();
  e._baseline.write_supported=true;
  e._exportBackup();
  assert.match(e._backupHTML(),/data-action="export" disabled/);
  days.Sunday=[]; // Explicitly empty is a valid day, even for sparse weeks.
  assert.doesNotMatch(e._backupHTML(),/data-action="export" disabled/);
});

test("backup imports require matching dual schedule fields and leave other targets unchanged",async()=>{
  const e=editor(), days=week();
  days.Monday[0].cool_temperature=80;
  const load=(schedule_kind,days)=>e._importFile({text:async()=>JSON.stringify({
    format:"resideo-native-schedule-v1",schedule_kind,temperature_unit:"Fahrenheit",days
  })});
  await load("heating",days);
  assert.equal(e.dirty,false);
  await load("heat_cool",{...days,Monday:[{time:"06:00",temperature:68}]});
  assert.equal(e.dirty,false);
  await load("heat_cool",days);
  assert.deepEqual(request(e),{expected_revision:"one",days:{Monday:days.Monday}});
});

test("first manual week needs all four slots without a location template, but existing schedules can be sparse",async()=>{
  const e=editor({schedule_type:"None",days:{}});
  await e._openControl("create");
  e._draft=week();
  assert.throws(()=>e._profileChanges(),/Wake, Away, Home and Sleep/);
  assert.throws(()=>e._buildRequest(true),/Wake, Away, Home and Sleep/);
  for (const day of DAYS) e._draft[day].splice(1,0,slot("Away","09:00"),slot("Home","17:00"));
  assert.deepEqual(e._profileChanges().days,e._buildRequest(true).service_data.days);
  const sparse=editor();
  sparse._draft=nativeDraft({Sunday:[slot()]});
  assert.deepEqual(request(sparse).days.Sunday,[slot()]);
  sparse._draft=nativeDraft({});
  assert.throws(()=>request(sparse),/one active period/);
  const fromTemplate=editor({schedule_type:"None",days:{},template_days:week()});
  await fromTemplate._openControl("create");
  fromTemplate._draft=nativeDraft({Friday:[slot()]});
  assert.deepEqual(fromTemplate._profileChanges().days,fromTemplate._draft);
});
