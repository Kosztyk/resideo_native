import assert from "node:assert/strict";
import test from "node:test";

import {discoverScheduleCards, renderSchedulePicker} from "../custom_components/resideo_native/www/schedule-picker.js";

function fixture() {
  const rows = [];
  const states = {};
  const devices = {t6: {id:"t6", model:"T6R"}, t10: {id:"t10", model:"FlyCatcher"}};
  function add(id, entry, hardware, attributes, {disabled = false, platform = "resideo_native", state = "heat"} = {}) {
    rows.push({entity_id:id, config_entry_id:entry, device_id:hardware, platform, disabled_by:disabled ? "user" : null, unique_id:"uid-" + id});
    states[id] = {state, attributes};
  }
  add("climate.renamed", "home", "t6", {friendly_name:"Hall <upstairs>", hvac_modes:["heat","off"], current_temperature:21.5});
  add("water_heater.zone", "home", "t6", {friendly_name:"Hot water", operation_list:["auto","on","off"]});
  add("climate.cooling", "home", "t10", {friendly_name:"Cooling", hvac_modes:["heat","cool","off"]});
  add("sensor.editor", "home", "t6", {resideo_schedule_editor:true});
  add("climate.other_account", "office", "t6", {friendly_name:"Hall <upstairs>"});
  add("climate.no_state", "home", "t6", {});
  delete states["climate.no_state"];
  add("climate.disabled", "home", "t6", {}, {disabled:true});
  add("climate.unrelated", "home", "t6", {}, {platform:"other"});
  add("climate.offline", "home", "t6", {current_temperature:20}, {state:"unavailable"});
  rows.push({...rows[0]});
  const hass = {
    devices, states, connection: {async sendMessagePromise(request) {
      assert.deepEqual(request,{type:"config/entity_registry/list"});
      return rows;
    }},
  };
  return hass;
}

test("discover targets by platform/account/entity, retaining a thermostat and DHW on the same HA device", async () => {
  const hass = fixture();
  const cards = await discoverScheduleCards(hass, "home");
  assert.deepEqual(cards.map(card => card.id).sort(), ["climate.cooling", "climate.offline", "climate.renamed", "water_heater.zone"]);
  const hall = cards.find(card => card.id === "climate.renamed");
  assert.equal(hall.name,"Hall <upstairs>");
  assert.equal(hall.model,"T6R");
  assert.equal(hall.displayTemperature,21.5);
  assert.equal(hall.supported,true);
  assert.equal(hall.uniqueId,"uid-climate.renamed");
  assert.equal(hall.deviceId,"t6");
  assert.equal(hall.entryId,"home");
  assert.equal(cards.find(card => card.kind === "Hot water").supported,true);
  assert.equal(cards.find(card => card.id === "climate.cooling").supported,false);
  const offline = cards.find(card => card.id === "climate.offline");
  assert.equal(offline.available,false);
  assert.equal(offline.displayTemperature,null);
  assert.equal((await discoverScheduleCards(hass,"absent")).length,0);
  assert.equal((await discoverScheduleCards(hass)).length,5);
});

test("incomplete older registry entries stay readable and never inherit capability from another account", async () => {
  const hass = fixture();
  delete hass.devices;
  const cards = await discoverScheduleCards(hass, "office");
  assert.equal(cards.length,1);
  assert.equal(cards[0].name,"Hall <upstairs>");
  assert.equal(cards[0].model,"");
  assert.equal(cards[0].supported,null);
  assert.doesNotMatch(renderSchedulePicker(cards),/<button[^>]+data-open="climate.other_account"[^>]+disabled/);
});

test("device names and model text are escaped, IDs optionally displayed, unavailable targets disabled", async () => {
  const hass = fixture();
  hass.devices.t6.model = '<img src=x onerror="broken()">';
  const cards = await discoverScheduleCards(hass,"home");
  const html = renderSchedulePicker(cards,{showIds:true});
  assert.match(html,/Hall &lt;upstairs&gt;/);
  assert.match(html,/&lt;img src=x onerror=&quot;broken\(\)&quot;&gt;/);
  assert.doesNotMatch(html,/<img src=x /);
  assert.match(html,/class="cards with-ids"/);
  assert.match(html,/data-open="climate.offline" disabled/);
  assert.match(html,/data-open="climate.cooling" disabled/);
  assert.match(html,/21.5°/);
  assert.match(renderSchedulePicker([]), /No enabled Resideo heating or hot-water devices/);
  assert.match(renderSchedulePicker([],{error:"Failed <request>"}),/Failed &lt;request&gt;/);
});


test("cached climate and DHW states cannot open an editable schedule", async () => {
  const hass=fixture();
  Object.assign(hass.states["climate.renamed"].attributes,{data_stale:true,cloud_connected:false,offline_grace_active:true});
  Object.assign(hass.states["water_heater.zone"].attributes,{data_stale:true,cloud_connected:false});
  let cards=await discoverScheduleCards(hass,"home");
  assert.equal(cards.find(card=>card.id==="climate.renamed").available,false);
  assert.equal(cards.find(card=>card.id==="water_heater.zone").available,false);
  assert.match(renderSchedulePicker(cards),/data-open="climate.renamed" disabled/);
  assert.match(renderSchedulePicker(cards),/Connection unconfirmed/);
  Object.assign(hass.states["climate.renamed"].attributes,{data_stale:false,cloud_connected:true,offline_grace_active:false});
  cards=await discoverScheduleCards(hass,"home");
  assert.equal(cards.find(card=>card.id==="climate.renamed").available,true);
});
