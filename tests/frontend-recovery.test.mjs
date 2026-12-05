import assert from "node:assert/strict";
import test from "node:test";
import {DAYS, ResideoScheduleEditor} from "../custom_components/resideo_native/www/schedule-editor.js";

// Drive the real discovery, request builder and save path with a simulated HA
// connection. Browser tests cover the buttons, dialogs and messages separately.
class HeadlessEditor extends ResideoScheduleEditor {
  attachShadow() {
    this.shadowRoot = {addEventListener() {}, querySelector() { return null; }};
  }
  render() {}
}

async function openEditor(action, outcome) {
  const hot = action === "hot water";
  const id = hot ? "water_heater.tank" : "climate.hall";
  const row = {
    entity_id: id, config_entry_id: "main", unique_id: "thermostat",
    device_id: "original", platform: "resideo_native",
  };
  const state = {state: "on", attributes: {schedule_supported: true}};
  const restore = action === "restore Timed";
  const cloud = {
    schedule_type: restore ? "Geofence" : "Timed",
    requires_conversion: restore,
    schedule_controls_supported: !hot,
    schedule_enabled: false,
    revision: "original-revision",
    temperature_unit: hot ? null : "Celsius",
    temperature_limits: hot ? null : [5, 30],
    days: Object.fromEntries(DAYS.map(day => [day, hot
      ? [{time: "08:00", state: "On"}, {time: "10:00", state: "Off"}]
      : [{time: "08:00", temperature: 21.111111}]])),
  };
  const writes = [];
  const respond = schedule => ({response: {[id]: structuredClone(schedule)}});
  const connection = {
    async sendMessagePromise(request) {
      if (request.type === "config/entity_registry/list") return [{...row}];
      if (request.service.startsWith("get_")) return respond(cloud);
      writes.push(structuredClone(request));
      if (outcome === "timeout") throw new Error("No response after dispatch");
      if (outcome === "unconfirmed") {
        return respond({status: "readback_unconfirmed", message: "Check the app"});
      }
      return respond({...cloud, revision: "saved-revision", verification_status: "verified"});
    },
  };
  const editor = new HeadlessEditor();
  editor.hass = {states: {[id]: state}, connection};
  editor.setConfig({config_entry: "main", entity: id});
  await editor._fetchEntities();
  return {editor, state, row, cloud, writes};
}

function prepareDraft(editor, action) {
  switch (action) {
    case "hot water":
      editor._draft.Monday[0].time = "08:10";
      break;
    case "edit Timed":
      editor._draft.Monday[0].temperature = 21;
      break;
    case "restore Timed":
      editor._chooseMode("Timed");
      break;
    case "Geofence with Sleep":
      editor._chooseMode("Geofence");
      editor._geoDraft = {
        home_temperature: 20, away_temperature: 15,
        sleep: {start_time: "23:00", end_time: "07:00", temperature: 19},
      };
      editor._sleepChanged = true;
      break;
    case "enable":
      editor._enabledReview = true;
      break;
  }
}

for (const action of ["hot water", "edit Timed", "restore Timed", "Geofence with Sleep", "enable"]) {
  for (const outcome of ["verified", "unconfirmed", "timeout", "changed revision", "reassigned device"]) {
    test(`offline before dispatch, ${action}, then ${outcome}`, async () => {
      const {editor, state, row, cloud, writes} = await openEditor(action, outcome);
      prepareDraft(editor, action);
      const original = structuredClone(editor._buildRequest(true));
      editor._beginReview();
      editor._conversionConfirmed = true;

      state.state = "unavailable";
      await editor.saveSchedule();
      assert.equal(writes.length, 0);
      assert.equal(editor._ownerMissing, true);
      assert.equal(editor._conversionConfirmed, false);

      state.state = "on";
      if (outcome === "changed revision") cloud.revision = "changed-elsewhere";
      if (outcome === "reassigned device") row.device_id = "replacement";
      await editor._fetchEntities();
      assert.equal(writes.length, 0, "Reconnection must never send a write");

      // On/Off is a single reviewed command. The user must select it again.
      if (action === "enable") {
        assert.equal(editor._enabledReview, null);
        editor._enabledReview = true;
      }
      if (outcome === "changed revision" || outcome === "reassigned device") {
        assert.throws(() => editor._buildRequest(true));
        await editor.saveSchedule();
        assert.equal(writes.length, 0);
        return;
      }

      assert.deepEqual(editor._buildRequest(true), original);
      editor._beginReview();
      editor._conversionConfirmed = true;
      await editor.saveSchedule();
      assert.deepEqual(writes, [original]);
      if (outcome === "verified") {
        assert.equal(editor._baseline.revision, "saved-revision");
        assert.equal(editor._uncertain, false);
      } else {
        assert.equal(editor._uncertain, true);
        await editor.saveSchedule();
        assert.equal(writes.length, 1, "An uncertain write must not be replayed");
      }
    });
  }
}

test("recovering the same draft keeps an explicit subset inside an identical group", async () => {
  const {handleWeekClick, updatePeriods} = await import("../custom_components/resideo_native/www/schedule-week.js");
  const {editor,state,cloud,writes} = await openEditor("edit Timed","verified");
  cloud.grouping_keys = Object.fromEntries(DAYS.map(day => [day, [""]]));
  await editor.loadSchedule();
  editor._draft.Sunday[0].temperature = 18;
  handleWeekClick(editor,{dataset:{weekAction:"only-day",target:"Monday"}});
  editor._beginReview();
  state.state = "unavailable";
  await editor.saveSchedule();
  state.state = "on";
  await editor._fetchEntities();
  const next = updatePeriods(editor,0,"08:00",20);
  assert.equal(next.Monday[0].temperature,20);
  assert.deepEqual(next.Tuesday,cloud.days.Tuesday);
  assert.equal(writes.length,0);
});

test("disconnect during the device check cancels dispatch and requires fresh review", async () => {
  const {editor,writes}=await openEditor("restore Timed","verified");
  prepareDraft(editor,"restore Timed");
  editor._beginReview();
  editor._conversionConfirmed=true;
  let resume;
  editor._confirmWriteTarget=()=>new Promise(resolve=>{resume=resolve;});
  const pending=editor.saveSchedule();
  assert.match(editor._reviewHTML(),/Checking the selected device/);
  editor.disconnectedCallback();
  resume();
  await pending;
  await editor._fetchEntities();
  assert.equal(editor._uncertain,false);
  assert.equal(editor._review,false);
  assert.equal(editor._conversionConfirmed,false);
  assert.equal(editor._reviewedRequest,null);
  assert.match(editor._message,/No write was sent/);
  assert.equal(writes.length,0);
  editor._beginReview();
  assert.match(editor._reviewHTML(),/Nothing has been sent/);
  editor._conversionConfirmed=true;
  editor._confirmWriteTarget=async()=>{};
  await editor.saveSchedule();
  assert.equal(writes.length,1);
});

test("stale failed preflight cannot mark a reconnected device missing",async()=>{
  const {editor,writes}=await openEditor("edit Timed","verified");
  prepareDraft(editor,"edit Timed");
  editor._beginReview();
  const connection=editor.hass.connection;
  const send=connection.sendMessagePromise;
  let release;
  connection.sendMessagePromise=()=>new Promise(resolve=>{release=resolve;});
  const pending=editor.saveSchedule();
  editor.disconnectedCallback();
  connection.sendMessagePromise=send;
  await editor._fetchEntities();
  release([]);
  await pending;
  assert.equal(editor._ownerMissing,false);
  assert.equal(writes.length,0);
  editor._beginReview();
  await editor.saveSchedule();
  assert.equal(writes.length,1);
});
