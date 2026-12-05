import test from 'node:test';
import assert from 'node:assert/strict';
import {DAYS,makeSaveRequest,normalizedDays} from '../custom_components/resideo_native/www/schedule-editor.js';
import {
  addWindows, copiedPeriods, handleWeekClick, hotWaterWeekError, removePeriods,
  renderWeek, updatePeriods, weekGroups
} from '../custom_components/resideo_native/www/schedule-week.js';

const heat = (time,temperature=20)=>({time,temperature});
const water = (time,state)=>({time,state});
const week = rows=>Object.fromEntries(DAYS.map(d=>[d,structuredClone(rows)]));
function editor(days,hot=false) {
  const grouping_keys=Object.fromEntries(DAYS.map(d=>[d,(days[d]||[]).map(()=>"")]));
  return {hot,_day:"Monday",_draft:normalizedDays(days),
    _baseline:{days,grouping_keys,revision:"original",temperature_unit:"Celsius",temperature_limits:[5,35]},
    render(){},shadowRoot:{querySelector(){return null;}}};
}
const click = (e,weekAction,target)=>handleWeekClick(e,{dataset:{weekAction,target,day:target}});

test('group exact values in clock order, respecting each original hidden token',()=>{
  const days=week([heat("06:00:00",20.11),heat("21:00",17)]);
  days.Tuesday.reverse();
  days.Friday[0].temperature=20.12; // same display rounding
  const e=editor(days);
  e._baseline.grouping_keys.Monday=["private",""];
  e._baseline.grouping_keys.Tuesday=["","private"];
  e._baseline.grouping_keys.Sunday=["","private"];
  assert.deepEqual(weekGroups(e),[["Monday","Tuesday"],["Wednesday","Thursday","Saturday"],["Friday"],["Sunday"]]);
  assert.doesNotMatch(renderWeek(e),/private/);
  const next=updatePeriods(e,0,"06:30",20);
  assert.deepEqual(next.Monday,next.Tuesday);
  assert.equal(next.Tuesday[0].temperature,20.11);
  assert.equal(next.Tuesday[0].source_time,"06:00");
  assert.equal(next.Wednesday[0].time,"06:00");
  const payload=makeSaveRequest("climate.upstairs",e._baseline,next);
  assert.deepEqual(Object.keys(payload.service_data.days),["Monday","Tuesday"]);
  assert.doesNotMatch(JSON.stringify(payload),/private|grouping_keys/);
});

test('missing or truncated metadata cannot merge populated days, empty days can match',()=>{
  const e=editor({Monday:[heat("06:00")],Tuesday:[heat("06:00")]});
  e._baseline.grouping_keys.Tuesday=[];
  assert.deepEqual(weekGroups(e),[["Monday"],["Tuesday"],DAYS.slice(2)]);
  delete e._baseline.grouping_keys;
  assert.deepEqual(weekGroups(e),[["Monday"],["Tuesday"],DAYS.slice(2)]);
  e._baseline.write_supported=false;
  assert.deepEqual(weekGroups(e),DAYS.map(d=>[d]));
  assert.doesNotMatch(renderWeek(e),/data-week-action="edit"/);
});

test('isolate, select nonadjacent days, regroup and switch to individual editing without writing',()=>{
  const e=editor(week([heat("06:00")]));
  assert.deepEqual(weekGroups(e),[DAYS]);
  click(e,"only-day","Wednesday");
  click(e,"toggle-day","Sunday");
  const next=updatePeriods(e,0,"06:00",21);
  assert.deepEqual(DAYS.filter(d=>next[d][0].temperature===21),["Wednesday","Sunday"]);
  assert.equal(e._draft.Wednesday[0].temperature,20);
  e._draft=next;
  assert.equal(weekGroups(e).length,2);
  e._draft=updatePeriods(e,0,"06:00",20);
  assert.deepEqual(weekGroups(e),[DAYS]);
  click(e,"individual");
  click(e,"day","Sunday");
  assert.deepEqual(weekGroups(e),DAYS.map(d=>[d]));
  const added=updatePeriods(e,undefined,"12:00",19);
  assert.equal(added.Sunday[1].source_time,null);
  assert.equal(added.Monday.length,1);
  click(e,"grouped");
  assert.deepEqual(weekGroups(e),[DAYS]);
});

test('matching moved rows preserve independent source clocks across repeated edits',()=>{
  const e=editor({Monday:[heat("06:00")],Tuesday:[heat("07:00")]});
  e._draft.Monday=[{...heat("08:00"),source_time:"06:00"}];
  e._draft.Tuesday=[{...heat("08:00"),source_time:"07:00"}];
  const next=updatePeriods(e,0,"09:00",21);
  assert.equal(next.Monday[0].source_time,"06:00");
  assert.equal(next.Tuesday[0].source_time,"07:00");
  e._baseline.requires_conversion=true;
  const restored=updatePeriods(e,0,"06:00",22);
  assert.equal(restored.Monday[0].source_time,"06:00");
  assert.equal(restored.Tuesday[0].source_time,"07:00");
  e._draft=restored;
  assert.equal(updatePeriods(e,0,"06:00",23).Monday[0].source_time,"06:00");
  delete e._draft.Monday[0].source_time;
  assert.equal(updatePeriods(e,0,"08:00",21).Monday[0].source_time,null);
});

test('copy keeps destination moves without claiming an original twice, conversion copies start fresh',()=>{
  const source=[heat("06:00"),{...heat("07:00"),source_time:"10:00"}];
  const target=[{...heat("07:00"),source_time:"06:00"}];
  const original=[heat("06:00")];
  assert.deepEqual(copiedPeriods(source,target,original,false).map(p=>p.source_time),[null,"06:00"]);
  assert.deepEqual(copiedPeriods(source,target,original,true).map(p=>p.source_time),[undefined,null]);
});

test('overnight windows accumulate adjacent starts and ends and remove their own pairs across Sunday',()=>{
  const e=editor(week([]),true);
  click(e,"only-day","Sunday");
  click(e,"toggle-day","Saturday");
  const next=addWindows(e,"22:00","01:00");
  assert.deepEqual(next.Monday.map(p=>p.state),["Off"]);
  assert.deepEqual(next.Sunday.map(p=>p.state),["Off","On"]);
  assert.deepEqual(next.Saturday.map(p=>p.state),["On"]);
  assert.equal(hotWaterWeekError(next),"");
  assert.deepEqual(Object.keys(makeSaveRequest("water_heater.tank",e._baseline,next).service_data.days),["Monday","Saturday","Sunday"]);
  const daily=editor(addWindows(editor(week([]),true),"22:00","01:00"),true);
  assert.deepEqual(removePeriods(daily,1),week([]));
  click(daily,"only-day","Sunday");
  const removed=removePeriods(daily,1);
  assert.deepEqual(removed.Monday.map(p=>p.state),["On"]);
  assert.deepEqual(removed.Sunday.map(p=>p.state),["Off"]);
  assert.equal(hotWaterWeekError(removed),"");
});

test('reject a single overnight conflict atomically, including enclosing or crossing a complete pair',()=>{
  const e=editor({Monday:[water("00:20","On"),water("00:40","Off")]},true);
  click(e,"day","Tuesday");
  const before=structuredClone(e._draft);
  assert.match(addWindows(e,"23:00","01:00"),/Sunday.*Monday/);
  assert.deepEqual(e._draft,before);
  assert.match(addWindows(e,"23:00","23:00"),/different/);
  assert.match(addWindows(e,"23:00","00:20"),/overlaps/);
  assert.match(addWindows(e,"23:01","00:10"),/grid/);
  const f=editor(week([water("01:00","On"),water("02:00","Off"),water("03:00","On"),water("04:00","Off")]),true);
  assert.match(updatePeriods(f,0,"03:30","On"),/crosses/);
});

test('DHW respects hidden differences and distinct midnight carry even for identical empty days',()=>{
  const e=editor({Monday:[water("11:00","On")],Thursday:[water("12:00","Off")]},true);
  click(e,"day","Tuesday");
  const html=renderWeek(e);
  assert.match(html,/24 h</);
  assert.match(html,/0 h</);
  const daily=editor(week([water("06:00","On"),water("07:00","Off")]),true);
  daily._baseline.grouping_keys.Sunday[1]="extra";
  assert.deepEqual(weekGroups(daily),[DAYS.slice(0,6),["Sunday"]]);
});

test('conversion allows an unlinked imported or copied legacy clock without claiming inactive settings',()=>{
  const days=week([heat("07:07")]);
  const e=editor(days);
  e._baseline.requires_conversion=true;
  const copy=copiedPeriods([{...heat("07:07"),source_time:"08:00"}],[],days.Monday,true);
  assert.deepEqual(copy,days.Monday);
  const next=updatePeriods(e,0,"07:07",21);
  assert.deepEqual(next.Monday,[heat("07:07",21)]);
  assert.deepEqual(makeSaveRequest("climate.upstairs",e._baseline,next,true).service_data.days,next);
  assert.match(updatePeriods(e,0,"07:08",21),/grid/);
});

test('legacy repeated water transitions can be removed one at a time, but intermediate drafts cannot save',()=>{
  const e=editor({Monday:[water("00:00","On"),water("01:00","On"),water("02:00","Off"),
    water("03:00","On"),water("04:00","Off")]},true);
  e._draft=removePeriods(e,3);
  assert.throws(()=>makeSaveRequest("water_heater.tank",e._baseline,e._draft),/alternate/);
  e._draft=removePeriods(e,3);
  const payload=makeSaveRequest("water_heater.tank",e._baseline,e._draft);
  assert.deepEqual(payload.service_data.days.Monday,e._baseline.days.Monday.slice(0,3));
});

test('ambiguous duplicate clocks stay separate and removal targets the exact chosen row',()=>{
  const e=editor(week([heat("07:00",17),heat("07:00",20)]));
  assert.deepEqual(weekGroups(e),DAYS.map(d=>[d]));
  const next=removePeriods(e,1);
  assert.deepEqual(next.Monday,[heat("07:00",17)]);
  assert.deepEqual(next.Tuesday,e._draft.Tuesday);
});
