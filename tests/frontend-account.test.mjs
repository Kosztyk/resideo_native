import assert from "node:assert/strict";
import test from "node:test";
import {ResideoScheduleEditor} from "../custom_components/resideo_native/www/schedule-editor.js";

const optionsPath = "config/config_entries/options/flow";
const entity = "climate.hall";

class HeadlessEditor extends ResideoScheduleEditor {
  attachShadow() { this.shadowRoot = {addEventListener() {}, querySelector() { return null; }}; }
  render() {}
}

function optionsForm(entry) {
  const defaults = {poll_interval: 90, default_hold: "TemporaryHold", show_schedule_sidebar: false};
  return {
    type: "form", flow_id: "flow-" + entry,
    data_schema: Object.entries(defaults).map(([name, value]) => ({name, default: value})),
  };
}

async function openFirstAccount(openFlow) {
  const editor = new HeadlessEditor();
  const requests = [];
  const payloads = [];
  editor.hass = {
    states: {[entity]: {state: "heat", attributes: {hvac_modes: ["heat", "off"]}}},
    connection: {async sendMessagePromise(request) {
      assert.equal(request.type, "config/entity_registry/list", "A stale device issued a schedule read");
      return [{entity_id: entity, platform: "resideo_native", config_entry_id: "A", unique_id: "hall"}];
    }},
    async callApi(method, path, data) {
      if (path === optionsPath) return openFlow(data.handler);
      requests.push([method, path]);
      payloads.push(data);
      return {type: method === "DELETE" ? "abort" : "create_entry"};
    },
  };
  editor.setConfig({config_entry: "A"});
  await editor._fetchEntities();
  assert.equal(editor._cards[0].id, entity);
  return {editor, requests, payloads};
}

test("switching accounts discards the old settings form even when the new account fails to open", async () => {
  const {editor, requests} = await openFirstAccount(entry => {
    if (entry === "B") throw new Error("Cannot open account B settings");
    return optionsForm(entry);
  });
  await editor._openOptions();
  editor.setConfig({config_entry: "B"});
  assert.deepEqual(editor._cards, []);
  await editor._openDevice(entity);
  assert.equal(editor._selected, "");
  await editor._openOptions();
  await editor._saveOptions();
  assert.deepEqual(requests, [["DELETE", optionsPath + "/flow-A"]]);
});

test("a late settings response from the previous account cannot replace the current account's form", async () => {
  let releaseFirst;
  const oldResponse = new Promise(resolve => { releaseFirst = resolve; });
  const {editor, requests} = await openFirstAccount(entry => entry === "A" ? oldResponse : optionsForm(entry));
  const firstOpen = editor._openOptions();
  editor.setConfig({config_entry: "B"});
  await editor._openOptions();
  releaseFirst(optionsForm("A"));
  await firstOpen;
  await editor._saveOptions();
  assert.deepEqual(requests, [
    ["DELETE", optionsPath + "/flow-A"],
    ["POST", optionsPath + "/flow-B"],
  ]);
});


test("offline grace setting is editable, validated and preserved in sidebar-only saves", async () => {
  const {editor, requests, payloads} = await openFirstAccount(entry=>{
    const form=optionsForm(entry);
    form.data_schema.push({name:"offline_grace_period",default:90});
    return form;
  });
  await editor._toggleSidebar();
  assert.equal(payloads[0].offline_grace_period,90);
  assert.equal(payloads[0].show_schedule_sidebar,true);
  await editor._openOptions();
  assert.equal(editor._optionsValues.offline_grace_period,90);
  assert.match(editor._optionsHTML(),/data-option="offline_grace_period"/);
  await editor._onChange({target:{dataset:{option:"offline_grace_period"},type:"number",value:"301"}});
  await editor._saveOptions();
  assert.equal(requests.length,1);
  assert.match(editor._message,/0 to 300/);
  await editor._onChange({target:{dataset:{option:"offline_grace_period"},type:"number",value:"120"}});
  await editor._saveOptions();
  assert.equal(payloads[1].offline_grace_period,120);
});


test("optional DHW diagnostics checkbox preserves grace and account settings", async () => {
  const {editor, requests, payloads} = await openFirstAccount(entry=>{
    const form=optionsForm(entry);
    form.data_schema.push({name:"offline_grace_period",default:120},{name:"dhw_identity_diagnostics",default:true});
    return form;
  });
  await editor._toggleSidebar();
  assert.equal(payloads[0].dhw_identity_diagnostics,true);
  assert.equal(payloads[0].offline_grace_period,120);
  await editor._openOptions();
  assert.match(editor._optionsHTML(),/data-option="dhw_identity_diagnostics" checked/);
  await editor._onChange({target:{dataset:{option:"dhw_identity_diagnostics"},type:"checkbox",checked:false}});
  await editor._saveOptions();
  assert.equal(payloads[1].dhw_identity_diagnostics,false);
  assert.equal(payloads[1].offline_grace_period,120);
  assert.equal(payloads[1].poll_interval,90);
});
