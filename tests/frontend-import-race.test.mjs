import assert from "node:assert/strict";
import test from "node:test";
import {DAYS, ResideoScheduleEditor} from "../custom_components/resideo_native/www/schedule-editor.js";

const days = temperature => Object.fromEntries(DAYS.map(day => [day,[{time:"06:00",temperature}]]));
const backup = temperature => JSON.stringify({
  format:"resideo-native-schedule-v1",schedule_kind:"heating",temperature_unit:"Celsius",days:days(temperature),
});
function editor() {
  const owner={id:"climate.hall",entryId:"a",uniqueId:"u",deviceId:"d",available:true,supported:true};
  return Object.assign(Object.create(ResideoScheduleEditor.prototype),{
    _baseline:{revision:"r",schedule_type:"Geofence",requires_conversion:true,temperature_limits:[5,35],
      temperature_unit:"Celsius",days:days(20),schedule_controls_supported:true},
    _pane:"backup",_owner:owner,_cards:[owner],_selected:owner.id,_enabledReview:null,_targetMode:null,
    _draft:days(20),_targets:new Set(),_accountGeneration:1,_nonce:0,
    render(){},shadowRoot:{querySelector(){return null}},
  });
}
function delayed(e) {
  let resolve,reject;
  const pending=e._importFile({text:()=>new Promise((yes,no)=>{resolve=yes;reject=no;})});
  return {resolve,reject,pending};
}

test("a late backup cannot replace a reviewed and confirmed Geofence conversion",async()=>{
  const e=editor(), file=delayed(e);
  await e._leaveView();
  await e._openControl("timed");
  for(const d of DAYS)e._draft[d][0].temperature=23;
  e._beginReview();
  e._conversionConfirmed=true;
  const expected=structuredClone(e._buildRequest(true));
  file.resolve(backup(13));
  await file.pending;
  assert.deepEqual(e._buildRequest(true),expected);
  assert.equal(e._conversionConfirmed,true);
  assert.equal(e._review,true);
});

for(const fails of [false,true]){
  test("only the latest import can change the draft or message, stale failure = "+fails,async()=>{
    const e=editor(), first=delayed(e), second=delayed(e);
    second.resolve(backup(21));
    await second.pending;
    const message=e._message;
    if(fails)first.reject(new Error("old error"));
    else first.resolve(backup(13));
    await first.pending;
    assert.equal(e._draft.Monday[0].temperature,21);
    assert.equal(e._message,message);
    assert.equal(e._conversionConfirmed,false);
  });
}

test("leaving and reopening Backups cancels a pending read even on the same device",async()=>{
  const e=editor(), file=delayed(e);
  await e._leaveView();
  await e._openControl("backup");
  file.resolve(backup(13));
  await file.pending;
  assert.equal(e._pane,"backup");
  assert.equal(e._draft.Monday[0].temperature,20);
});

test("a changed request cannot use a prior review or conversion checkbox",async()=>{
  const e=editor();
  await e._leaveView();
  await e._openControl("timed");
  e._beginReview();
  e._conversionConfirmed=true;
  e._draft.Monday[0].temperature=18;
  let dispatches=0;
  e._confirmWriteTarget=async()=>{dispatches++;};
  e._call=async()=>{dispatches++;};
  await e.saveSchedule();
  assert.equal(dispatches,0);
  assert.equal(e._review,false);
  assert.equal(e._conversionConfirmed,false);
  assert.match(e._message,/Review it again/);
  e._beginReview();
  assert.equal(e._conversionConfirmed,false);
});
