/** Discover the account's Resideo entities and render the scheduler's device picker. */
const text = value => typeof value === "string" ? value.trim() : "";
const escape = value => String(value ?? "").replace(/[&<>"']/g, char => (
  {"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[char]
));

function scheduleSupport(isWater, attrs, model, parentModel, hasEditor) {
  if (typeof attrs.schedule_supported === "boolean") return attrs.schedule_supported;
  const modes = Array.isArray(attrs.hvac_modes) && attrs.hvac_modes.length ? attrs.hvac_modes : null;
  if (!isWater && modes && !modes.includes("heat")) return false;
  if (isWater && Array.isArray(attrs.operation_list)) return attrs.operation_list.length > 0;
  const models = [attrs.device_type, attrs.device_model, model, parentModel].map(value => text(value).toLowerCase());
  if (models.some(name => name.startsWith("flycatcher") || ["storm", "focus pro", "houdini", "blackbeard"].includes(name))) return false;
  if (!isWater && hasEditor) return true;
  if (models.includes("jasper")) return isWater || modes ? true : null;
  // Older entities may have only a friendly name. A schedule GET determines support.
  return null;
}

export async function scheduleRegistryRows(hass, configEntry = "") {
  const rows = await hass.connection.sendMessagePromise({type: "config/entity_registry/list"});
  return rows.filter(row => row.platform === "resideo_native" && !row.disabled_by &&
    (!configEntry || row.config_entry_id === configEntry));
}

export async function discoverScheduleCards(hass, configEntry = "") {
  return scheduleCardsFromStates(hass, await scheduleRegistryRows(hass, configEntry));
}

export function scheduleCardsFromStates(hass, rows) {
  const states = hass.states || {};
  const devices = Array.isArray(hass.devices)
    ? Object.fromEntries(hass.devices.map(device => [device.id, device]))
    : (hass.devices || {});
  const scoped = rows.filter(row => Object.hasOwn(states, row.entity_id));
  const editors = new Set(scoped
    .filter(row => row.device_id && row.entity_id.startsWith("sensor.") && states[row.entity_id]?.attributes?.resideo_schedule_editor === true)
    .map(row => row.config_entry_id + "/" + row.device_id));
  const cards = new Map();
  for (const row of scoped) {
    const id = row.entity_id;
    const isWater = id.startsWith("water_heater.");
    if ((!isWater && !id.startsWith("climate.")) || cards.has(id)) continue;
    const state = states[id];
    if (!state) continue;
    const attrs = state.attributes || {};
    const device = devices[row.device_id];
    const parentModel = text(devices[device?.via_device_id]?.model);
    const model = text(device?.model) || text(attrs.model) || text(attrs.device_model) || parentModel;
    const name = text(row.name) || text(attrs.friendly_name) || text(row.original_name) ||
      text(device?.name_by_user) || text(device?.name) || id;
    const stale = attrs.data_stale === true || attrs.offline_grace_active === true;
    const available = !stale && attrs.cloud_connected !== false && !["unknown", "unavailable"].includes(state.state);
    cards.set(id, {
      id, name, model, available, stale,
      kind: isWater ? "Hot water" : Array.isArray(attrs.hvac_modes) && attrs.hvac_modes.includes("cool")
        ? "Heating and cooling" : "Heating",
      entryId: text(row.config_entry_id), uniqueId: text(row.unique_id) || text(row.id), deviceId: text(row.device_id),
      displayTemperature: available && Number.isFinite(attrs.current_temperature) ? attrs.current_temperature : null,
      supported: scheduleSupport(isWater, attrs, model, parentModel, editors.has(row.config_entry_id + "/" + row.device_id)),
    });
  }
  // Two properties can expose the same thermostat name. Keep the local HA
  // entity visible in the picker and in the final confirmation for both.
  const counts = new Map();
  for (const {name} of cards.values()) counts.set(name,(counts.get(name) || 0)+1);
  for (const card of cards.values()) if (counts.get(card.name)>1) card.duplicateName=true;
  return [...cards.values()].sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
}

const paths = {
  calendar: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18m-14 4h3m3 0h3"/>',
  arrow: '<path d="m9 6 6 6-6 6"/>',
  flame: '<path d="M13 3c1 5-2 6-2 9-2-1-3-3-3-4-3 3-4 5-3 8a7 7 0 0 0 14-1c0-5-3-8-6-12Z"/>',
  drop: '<path d="M12 2C10 6 5 11 5 15a7 7 0 0 0 14 0c0-4-5-9-7-13Z"/>',
  home: '<path d="m3 11 9-8 9 8m-3-2v11H6V9m4 11v-6h4v6"/>',
  menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
  refresh: '<path d="M20 5v5h-5"/><path d="M19.3 10A7.5 7.5 0 1 0 19 16"/>',
};
const icon = name => '<svg class="ico" aria-hidden="true" focusable="false" viewBox="0 0 24 24">' + paths[name] + '</svg>';

export function renderScheduleMasthead({showMenu = true} = {}) {
  return `<header class="mast"><div class="wrap"><div class="brand">
    ${showMenu ? '<button type="button" class="picker-menu" data-action="menu" aria-label="Open Home Assistant menu">' + icon("menu") + '</button>' : ""}
    <img alt="Resideo" src="/resideo_native/schedule-logo.png"><span class="divider" aria-hidden="true"></span>
    <span class="mast-label">Schedule editor</span></div></div></header>`;
}

function cardHTML(card) {
  const water = card.kind === "Hot water";
  const disabled = !card.available || card.supported === false;
  const action = card.stale ? "Connection unconfirmed" : !card.available ? "Unavailable" : card.supported === false ? "Scheduling unsupported" : "Open schedule";
  const temperature = Number.isFinite(card.displayTemperature) ? Math.round(card.displayTemperature * 10) / 10 + "°" : "–";
  const art = water
    ? '<span class="tank"><i class="gauge"></i><i class="pipes"></i></span>'
    : '<span class="thermo"><span class="glass"><span class="digits">' + temperature + '</span></span><i class="points"></i></span>';
  return `<button type="button" class="card ${water ? "dhw" : "heat"}" data-open="${escape(card.id)}" ${disabled ? "disabled" : ""} aria-label="${escape(card.name)}${card.duplicateName?" · "+escape(card.id):""} · ${action}">
    <span class="art" aria-hidden="true"><span class="emblem">${icon(water ? "drop" : "home")}</span>${art}</span>
    <span class="card-body"><span class="kind">${icon(water ? "drop" : "flame")}${escape(card.kind)}</span>
    <strong class="card-name">${escape(card.name)}</strong>${card.model ? '<span class="model">' + escape(card.model) + '</span>' : ""}
    <code class="entity${card.duplicateName?" duplicate":""}">${escape(card.id)}</code><span class="open">${icon("calendar")}${action}${disabled ? "" : icon("arrow")}</span></span></button>`;
}

export function renderSchedulePicker(cards, {showIds = false, loading = false, error = "", showMenu = true, title = ""} = {}) {
  const message = error || (loading ? "Loading devices…" : !cards.length ? "No enabled Resideo heating or hot-water devices were found." : "");
  return `<style>${pickerStyle}</style><div class="schedule-page schedule-picker">${renderScheduleMasthead({showMenu})}
    <main class="wrap picker-main"><div class="intro"><div><h1 tabindex="-1">${escape(text(title) || "Device schedules")}</h1>
    <p>Choose a device to edit its weekly routine.</p></div><label class="picker-toggle">
    <input id="ids" type="checkbox" ${showIds ? "checked" : ""}><span class="track" aria-hidden="true"></span>Show entity IDs</label></div>
    ${message ? '<p class="picker-status" role="status">' + escape(message) + '</p>' : ''}
    <div class="cards ${showIds ? "with-ids" : ""}" role="group" aria-label="Resideo devices" aria-busy="${loading}">${cards.map(cardHTML).join("")}</div>
    <button class="picker-refresh" type="button" data-action="entities" ${loading ? "disabled" : ""}>${icon("refresh")}Refresh device list</button></main></div>`;
}

export const pickerStyle = `
.schedule-page {
  --ink: var(--primary-text-color, #1f2726);
  --muted: var(--secondary-text-color, #586360);
  --line: var(--divider-color, #dce1dc);
  --paper: var(--card-background-color, #fff);
  --bg: var(--primary-background-color, #f6f7f4);
  --focus: var(--primary-color, #226897);
  --radius: 19px;
  color: var(--ink);
  background: var(--bg);
  container-type: inline-size;
  font: 16px/1.5 var(--ha-font-family-body, Inter, "Helvetica Neue", Arial, sans-serif);
}
.schedule-page *, .schedule-page *::before, .schedule-page *::after { box-sizing: border-box }
.schedule-page .wrap { width: min(1080px, calc(100% - clamp(40px, 10%, 128px))); margin-inline: auto }
.schedule-page .mast { border-bottom: 1px solid var(--line); background: #fff; color: #333e3a }
.schedule-page .mast .wrap, .schedule-page .brand {
  display:flex; align-items:center; gap:19px;
}
.schedule-page .mast .wrap { min-height:74px }
.schedule-page .brand img { width:134px; height:auto; display:block }
.schedule-page .brand .divider { height:20px; border-left:1px solid #dce1dc }
.schedule-page .mast-label { font-size:.87rem; font-weight:580; color:#586360 }
.schedule-page .ico { width:18px; height:18px; display:inline-block; stroke:currentColor; fill:none; stroke-width:1.75; stroke-linecap:round; stroke-linejoin:round; flex:none }
.schedule-page .picker-menu, .schedule-picker .picker-refresh {
  display:inline-flex; align-items:center; justify-content:center; gap:8px;
  min-height:44px; padding:6px 12px; border:1px solid var(--line); border-radius:8px;
  background:var(--paper); color:var(--ink); font:inherit; font-size:.86rem;
  font-weight:600; cursor:pointer; touch-action:manipulation;
}
.schedule-page .picker-menu { min-width:44px; border-color:#dce1dc; color:#35413b; background:white }
.schedule-page .picker-menu .ico { width:21px; height:21px }
.schedule-picker .picker-main { padding:clamp(35px, 5.2%, 70px) 0 }
.schedule-picker .intro { display:flex; align-items:flex-end; justify-content:space-between; gap:20px; margin-bottom:28px }
.schedule-picker .intro h1 { margin:0; font-size:clamp(2.35rem, 4.35cqw, 3.8rem); letter-spacing:-.061em; line-height:1.02; font-weight:630 }
.schedule-picker .intro h1:focus { outline:none }
.schedule-picker .intro p { margin:12px 0 0; color:var(--muted); font-size:1.02rem }
.schedule-picker .picker-toggle { position:relative; display:inline-flex; align-items:center; gap:9px; color:var(--muted); font-size:.86rem; min-height:44px; cursor:pointer }
.schedule-picker .picker-toggle input { position:absolute; inset-inline-start:0; width:32px; height:32px; margin:0; opacity:0; z-index:1; cursor:pointer }
.schedule-picker .track { width:32px; height:19px; display:block; background:#d6dcd7; border:1px solid #aeb8b0; border-radius:20px; padding:2px }
.schedule-picker .track::after { content:''; display:block; width:13px; height:13px; background:white; border-radius:50%; box-shadow:0 1px 3px #0003 }
.schedule-picker .picker-toggle input:checked + .track { background:#557362; border-color:#557362 }
.schedule-picker .picker-toggle input:checked + .track::after { transform:translateX(12px) }
.schedule-picker .picker-toggle input:focus-visible + .track, .schedule-page button:focus-visible { outline:3px solid var(--focus); outline-offset:3px }
.schedule-picker .cards { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:22px }
.schedule-picker .card {
  --tint:#87442e; --light:#f8ede5;
  display:flex; flex-direction:column; min-width:0; align-items:stretch; border:1px solid var(--line); border-radius:var(--radius);
  background:var(--paper); color:var(--ink); padding:0; text-align:left; font:inherit;
  box-shadow:0 2px 6px #232b2510; overflow:hidden; cursor:pointer; touch-action:manipulation;
  transition:box-shadow .16s ease, transform .16s ease;
}
.schedule-picker .card.dhw { --tint:#365c70; --light:#e9f1f4 }
.schedule-picker .card:disabled, .schedule-picker .picker-refresh:disabled { opacity:.63; cursor:default }
@media (hover:hover) {
  .schedule-picker .card:not(:disabled):hover { transform:translateY(-3px); box-shadow:0 13px 22px -12px #313d344f }
  .schedule-picker .card:not(:disabled):hover .open { background:var(--tint); color:#fff }
}
.schedule-picker .art {
  width:100%; aspect-ratio:2.33/1; position:relative;
  overflow:hidden; isolation:isolate;
}
.schedule-picker .heat .art { background:linear-gradient(110deg,#f3e4d1,#dcc4a8 62%,#d1b294) }
.schedule-picker .dhw .art { background:linear-gradient(110deg,#dce8e7,#b8cbcf 64%,#9fb5bb) }
.schedule-picker .art::before {
  content:''; position:absolute; inset:-15%;
  z-index:-1; pointer-events:none;
}
.schedule-picker .heat .art::before { background:linear-gradient(120deg,transparent 11%,#fff5 11.6% 21%,transparent 21.6% 25%,#fff4 25.6% 36%,transparent 36.6%),linear-gradient(174deg,#fff1,transparent 70%); filter:blur(1.7px) }
.schedule-picker .dhw .art::before { background:repeating-linear-gradient(130deg,transparent 0 29px,#ffffff31 31px 41px,transparent 45px 74px); mask-image:linear-gradient(95deg,transparent 14%,#000); filter:blur(1.3px) }
.schedule-picker .art::after {
  content:''; position:absolute; inset:auto 0 0;
  height:8px; z-index:-1; background:linear-gradient(#fff4,#ffffff20);
  border-top:1px solid #ffffff72; box-shadow:0 -1px 0 #0001;
}
.schedule-picker .emblem {
  position:absolute; left:17px; top:17px;
  display:grid; place-items:center; width:34px;
  height:34px; color:var(--tint); border-radius:10px;
  background:#ffffffa8; border:1px solid #ffffff66;
}
.schedule-picker .thermo {
  position:absolute; width:31%; aspect-ratio:1.03;
  left:52%; top:48%; transform:translate(-50%,-50%) perspective(580px) rotateY(-12deg) rotateZ(-3deg);
  border-radius:14%; background:linear-gradient(120deg,#8b8880 1%,#55554f 6%,#6a665b 72%,#4b4c45); border:1px solid #6c6a5e;
  box-shadow:4px 5px 2px #62513e6e,9px 13px 12px #4c3b2945,19px 25px 28px #5c483841,inset 1px 1px 1px #fffd;
}
.schedule-picker .thermo::before {
  content:''; position:absolute; inset:1.3% 3.4% 2.8% 1.2%;
  border-radius:13%; background:linear-gradient(136deg,#3b3e39 3%,#202322 52%,#20221f 90%); box-shadow:inset 0 0 2px #a5a9a0,1px 2px 1px #222a;
}
.schedule-picker .glass {
  position:absolute; inset:13% 13% 19% 10%; border-radius:6%;
  color:#e9efdf; display:flex; align-items:center;
  justify-content:center; flex-direction:column; font-size:clamp(8px,1cqw,12px);
  background:linear-gradient(135deg,#4c5149,#353a34 70%); border:1px solid #242825; box-shadow:inset 1px 2px 4px #1f241fb0;
}
.schedule-picker .glass .digits { font:300 clamp(23px,3.5cqw,47px)/1 Arial,sans-serif; letter-spacing:-.06em }
.schedule-picker .thermo .points {
  position:absolute; bottom:9%; left:28%;
  right:30%; height:2px; background:radial-gradient(circle at center, #b5baac 0 1px, transparent 2px) 0 0/25% 2px;
}
.schedule-picker .tank {
  position:absolute; height:74%; width:20%;
  top:12%; left:52%; transform:translateX(-50%) rotate(-2deg);
  isolation:isolate; border-radius:42% 42% 40% 40%/12% 12% 10% 10%; background:linear-gradient(90deg,#aebbbd 0%,#d9e2e1 9%,#f2f5ee 29%,#fafbf5 40%,#d5e0dc 75%,#9daeb0 100%);
  box-shadow:6px 6px 3px #3a515752,13px 15px 20px #354d5452; border:1px solid #89999a;
}
.schedule-picker .tank::before {
  content:''; position:absolute; left:0;
  right:0; height:17%; top:-1%;
  border-radius:50%; border:1px solid #9faeac; background:linear-gradient(158deg,#eff4ef,#c7d4d1);
  box-shadow:inset 0 2px 1px #fffa;
}
.schedule-picker .tank::after {
  content:''; position:absolute; bottom:5%;
  left:3%; right:3%; height:10%;
  border-bottom:1px solid #98a7a5; border-radius:45%; box-shadow:0 1px #fff9;
}
.schedule-picker .tank .gauge {
  position:absolute; top:33%; left:35%;
  width:27%; aspect-ratio:1; border:2px solid #a5b0aa;
  border-radius:50%; background:conic-gradient(from 220deg,#f0ece4 37%,#bd8273 38% 60%,#efede4 61%); box-shadow:0 1px 3px #62716d44;
}
.schedule-picker .gauge::after {
  content:''; position:absolute; inset:18% 44% 40%;
  background:#697068; transform-origin:50% 100%; transform:rotate(36deg);
}
.schedule-picker .tank .pipes {
  position:absolute; top:97%; left:27%;
  width:46%; height:9%; border-left:5px solid #839695;
  border-right:5px solid #9aaca9; z-index:-1;
}
.schedule-picker .card-body {
  padding:24px 27px 25px; display:flex; align-items:flex-start;
  flex-direction:column; flex:1;
}
.schedule-picker .kind {
  display:flex; align-items:center; gap:6px;
  color:var(--tint); font-size:.76rem; font-weight:690;
  letter-spacing:.015em;
}
.schedule-picker .kind .ico { width:15px; height:15px }
.schedule-picker .card-name {
  font-size:clamp(1.6rem,2.7cqw,2.1rem); letter-spacing:-.055em; font-weight:640;
  line-height:1.14; margin-top:7px;
}
.schedule-picker .model { font-size:.95rem; color:var(--muted); margin-top:5px }
.schedule-picker .open {
  display:inline-flex; align-items:center; gap:8px;
  color:var(--tint); background:var(--light); padding:8px 11px;
  border-radius:7px; font-size:.88rem; font-weight:650;
  margin-top:20px;
}
.schedule-picker .open .ico:last-child { width:14px; height:14px }
.schedule-picker .entity {
  display:none; margin-top:9px; color:var(--muted);
  overflow-wrap:anywhere; font-size:.76rem;
}
.schedule-picker .with-ids .entity, .schedule-picker .entity.duplicate { display:block }
.schedule-picker .card-body { max-width:100%; min-width:0 }
.schedule-picker .card-name, .schedule-picker .model { overflow-wrap:anywhere }
.schedule-picker .kind { color:color-mix(in srgb,var(--ink) 55%,var(--tint)) }
.schedule-picker .picker-refresh { margin-top:24px }
.schedule-picker .picker-status { margin:0 0 16px; color:var(--muted) }
@container (max-width:780px) {
  .schedule-page .wrap { width:calc(100% - 42px) }
}
@container (max-width:640px) {
  .schedule-page .wrap { width:calc(100% - 32px); max-width:525px }
  .schedule-page .mast .wrap { min-height:60px }
  .schedule-page .brand { gap:10px }
  .schedule-page .brand img { width:103px }
  .schedule-page .mast-label { font-size:.77rem }
  .schedule-picker .intro { display:block; margin-bottom:14px }
  .schedule-picker .picker-toggle { margin-top:6px }
  .schedule-picker .cards { grid-template-columns:1fr; gap:12px }
  .schedule-picker .card { display:grid; grid-template-columns:37% minmax(0,1fr); border-radius:15px }
  .schedule-picker .art { height:100%; min-height:152px; aspect-ratio:auto }
  .schedule-picker .card-body { padding:16px 14px }
  .schedule-picker .card-name { font-size:1.43rem }
  .schedule-picker .kind { font-size:.71rem }
  .schedule-picker .model { font-size:.81rem }
  .schedule-picker .open { margin-top:12px; font-size:.78rem; padding:6px 9px }
  .schedule-picker .open .ico { width:14px }
  .schedule-picker .emblem { top:9px; left:9px; width:26px; height:26px; border-radius:8px }
  .schedule-picker .emblem .ico { width:15px; height:15px }
  .schedule-picker .thermo { width:63%; top:54% }
  .schedule-picker .glass .digits { font-size:clamp(20px,5.3cqw,30px) }
  .schedule-picker .tank { height:62%; width:43%; top:22% }
}
@container (max-width:360px) {
  .schedule-page .wrap { width:calc(100% - 24px) }
  .schedule-page .brand .divider, .schedule-page .mast-label { display:none }
  .schedule-picker .card { grid-template-columns:32% minmax(0,1fr) }
  .schedule-picker .card-body { padding:14px 11px }
}
@media (prefers-reduced-motion:reduce) {
  .schedule-picker .card { transition:none }
}
`;
