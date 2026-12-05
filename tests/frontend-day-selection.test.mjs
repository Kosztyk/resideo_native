import assert from "node:assert/strict";
import test from "node:test";
import {
  DAYS, ResideoScheduleEditor, changedDays, normalizedDays,
} from "../custom_components/resideo_native/www/schedule-editor.js";
import {
  handleWeekClick, renderWeek, updatePeriods,
} from "../custom_components/resideo_native/www/schedule-week.js";

class Editor extends ResideoScheduleEditor {
  attachShadow() {
    this.shadowRoot = {addEventListener() {}, querySelector() { return null; }};
  }
  render() {
    if (this._baseline?.revision && this._pane === "device") renderWeek(this);
  }
}

function setup() {
  const e = new Editor();
  const card = {id:"climate.hall",entryId:"account",deviceId:"hall",uniqueId:"hall",available:true};
  e._resetDevice(card.id);
  e._owner = card;
  e._cards = [card];
  const cloud = {
    revision:"first",schedule_type:"Timed",temperature_limits:[5,35],temperature_unit:"Celsius",
    days:Object.fromEntries(DAYS.map(day=>[day,[{time:"08:00",temperature:20}]])),
    grouping_keys:Object.fromEntries(DAYS.map(day=>[day,[""]])),
  };
  e._readSchedule = async () => structuredClone(cloud);
  e._baseline = structuredClone(cloud);
  e._draft = normalizedDays(cloud.days);
  return {e,cloud};
}

const click = (e,weekAction,target) => handleWeekClick(e,{dataset:{weekAction,day:target,target}});
const affected = e => Object.keys(changedDays(e._draft,updatePeriods(e,0,"08:00",23)));

test("verified readback of a rejoining day keeps the next edit limited to it", async () => {
  const {e,cloud} = setup();
  e._baseline.days.Tuesday[0].temperature = 21;
  e._draft = normalizedDays(e._baseline.days);
  click(e,"day","Tuesday");
  e._draft = updatePeriods(e,0,"08:00",20);
  e._confirmWriteTarget = async () => {};
  e._call = async request => {
    assert.deepEqual(Object.keys(request.service_data.days),["Tuesday"]);
    return {...cloud,revision:"second",verification_status:"verified"};
  };
  e._beginReview();
  await e.saveSchedule();
  assert.equal(e._baseline.revision,"second");
  assert.deepEqual(affected(e),["Tuesday"]);
  click(e,"day","Monday");
  assert.deepEqual(affected(e),DAYS);
});

test("same-device navigation, reload and view controls retain nonadjacent days", async () => {
  const {e} = setup();
  click(e,"only-day","Tuesday");
  click(e,"toggle-day","Saturday");
  await e._openControl("backup");
  await e._leaveView();
  await e.loadSchedule();
  click(e,"grouped");
  assert.deepEqual(affected(e),["Tuesday","Saturday"]);
  click(e,"individual");
  assert.deepEqual(affected(e),["Tuesday"]);
  click(e,"grouped");
  assert.deepEqual(affected(e),["Tuesday","Saturday"]);
  click(e,"individual");
  click(e,"day","Friday");
  click(e,"grouped");
  assert.deepEqual(affected(e),["Friday"]);
});

test("a refreshed split shrinks the selection until explicitly expanded", async () => {
  const {e,cloud} = setup();
  click(e,"only-day","Tuesday");
  click(e,"toggle-day","Friday");
  cloud.days.Friday[0].temperature = 19;
  await e.loadSchedule();
  assert.deepEqual(affected(e),["Tuesday"]);
  cloud.days.Friday[0].temperature = 20;
  await e.loadSchedule();
  assert.deepEqual(affected(e),["Tuesday"]);
});

test("a different device starts with its own matching group", () => {
  const {e,cloud} = setup();
  click(e,"only-day","Tuesday");
  e._resetDevice("climate.office");
  e._baseline = cloud;
  e._draft = normalizedDays(cloud.days);
  assert.deepEqual(affected(e),DAYS);
});
