/* Resideo Native 0.5.4b1. Local UI; all account access stays in HA. */
import {discoverScheduleCards, scheduleRegistryRows, scheduleCardsFromStates, pickerStyle, renderScheduleMasthead, renderSchedulePicker} from "./schedule-picker.js?v=0.5.4b1";
import {renderWeek, handleWeekClick, hotWaterWeekError, retainedKey, precisionKey, copyDayValues, dualPeriodError, availableTypes, targetBounds} from "./schedule-week.js?v=0.5.4b1";

export const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
export const EDITOR_VERSION = "0.5.4b1";
export const PANEL_ELEMENT = `resideo-schedule-panel-${EDITOR_VERSION.replaceAll(".", "-")}`;
const clone = (v) => JSON.parse(JSON.stringify(v));
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const shownTemperature=(value,unit)=>typeof value==="number" && Number.isFinite(value)
  ? (unit==="Celsius"?Math.round(value*2)/2:unit==="Fahrenheit"?Math.round(value):value) : null;
const shownTime = v => /^\d{2}:\d{2}(?::00)?$/.test(v || "") ? v.slice(0, 5) : v || "";
// PR #10 by Alex-ley-scrub: use hour/minute selects instead of the native time picker,
// which crashes the Home Assistant macOS app. Retain existing off-grid minutes
// so merely opening an editor never silently changes a stored schedule.
const pad2 = n => String(n).padStart(2, "0");
export const timeSelects = (value, stepMinutes, attrs, label, disabled) => {
  const [h, m] = /^\d{2}:\d{2}$/.test(shownTime(value)) ? shownTime(value).split(":") : ["", ""];
  const step = Math.max(1, Math.min(60, Number(stepMinutes) || 1));
  const minutes = [...new Set([...Array.from({length: Math.ceil(60 / step)}, (_, i) => pad2(i * step)), ...(m ? [m] : [])])].sort();
  const opts = (vals, cur) => `<option value="" ${cur ? "" : "selected"}>--</option>` + vals.map(v => `<option value="${v}" ${v === cur ? "selected" : ""}>${v}</option>`).join("");
  return `<span class="time-pick" role="group" aria-label="${esc(label)}"><select data-part="h" ${attrs} aria-label="${esc(label)} hour" ${disabled}>${opts(Array.from({length: 24}, (_, i) => pad2(i)), h)}</select><span aria-hidden="true">:</span><select data-part="m" ${attrs} aria-label="${esc(label)} minute" ${disabled}>${opts(minutes, m)}</select></span>`;
};
// Read a combined HH:MM value from a time selector without rounding existing minutes.
const fieldValue = t => {
  if (!t.dataset.part) return t.value;
  const group = t.closest(".time-pick");
  const hour = group.querySelector('[data-part="h"]');
  const minute = group.querySelector('[data-part="m"]');
  if (hour.value && !minute.value) minute.value = "00";
  return hour.value ? `${hour.value}:${minute.value}` : "";
};
export function normalizedDays(days = {}) {
  return Object.fromEntries(DAYS.map(day => [day, (days[day] || []).map(p => ({...p, time: shownTime(p.time)}))]));
}
// Capture duplicate identities in native response order, before any sorting.
// Never infer these identities from portable backups or edited row positions.
export function nativeDraft(days) {
  const week = normalizedDays(days);
  for (const rows of Object.values(week)) {
    rows.forEach((row,index)=>{
      if(rows.some((other,i)=>i!==index && other.time===row.time)){
        row.source_time=row.time;
        row.source_index=index;
      }
    });
  }
  return week;
}
// Row provenance belongs to one native day. Display comparisons, creation and
// portable backups operate on the public schedule fields only.
function publicPeriods(periods) {
  return periods.map(({source_time, source_index, temperature_source, ...period}) => period);
}
function publicWeek(days) {
  return Object.fromEntries(Object.entries(normalizedDays(days)).map(([day, periods]) => [day, publicPeriods(periods)]));
}
// A T6 Pro response must distinguish a day with no active periods from
// a missing day. publicWeek would otherwise turn both into a deletion.
function incompleteDualWeek(b) {
  return b.dual_setpoints && !DAYS.every(day=>Array.isArray(b.days?.[day]));
}
function duplicateClockDays(days) {
  return DAYS.filter(day=>{
    const times=(days?.[day] || []).map(row=>shownTime(row.time));
    return new Set(times).size!==times.length;
  });
}
function comparablePeriods(periods, baseline, day, native) {
  return publicPeriods(periods).map((p,index)=>({
    ...p,precision:baseline.requires_conversion ? "" : native ? baseline.precision_keys?.[day]?.[index] || "" : precisionKey(baseline,day,periods[index])
  }))
    .sort((a,b)=>String(a.time ?? "").localeCompare(String(b.time ?? "")))
    .map(period=>Object.entries(period).sort(([a],[b])=>a.localeCompare(b)));
}
function orderedDays(days) {
  if(!days || typeof days!=="object" || Array.isArray(days))return days;
  return Object.fromEntries(Object.entries(days).map(([day,periods])=>[day,Array.isArray(periods)?
    [...periods].sort((a,b)=>String(a?.time ?? "").localeCompare(String(b?.time ?? ""))):periods]));
}
export function changedDays(before, after, baseline={days:before}) {
  const a=normalizedDays(before), b=normalizedDays(after);
  return Object.fromEntries(DAYS.filter(day=>JSON.stringify(comparablePeriods(a[day],baseline,day,true))!==JSON.stringify(comparablePeriods(b[day],baseline,day,false)))
    .map(day=>[day,clone(b[day])]));
}
// A change late in the week can affect Monday and any following empty days.
// A transition at midnight takes precedence over the preceding day's state.
function midnightValues(week, hot, baseline, submitted) {
  const days = DAYS.map(day => {
    const native = !Object.hasOwn(submitted,day);
    const rows = native ? baseline.days?.[day] : week?.[day];
    // Resolve native indices before sorting, including duplicate original
    // clocks and the inactive week returned during a Geofence conversion.
    return (rows || []).map((p,index) => {
      const source = native ? {...p,source_time:p.time,source_index:index} : p;
      return {
        time:String(shownTime(p.time)),
        value:hot ? p.state : baseline.dual_setpoints ? dualTargets(p,baseline.temperature_unit) : p.temperature,
        precision:precisionKey(baseline,day,source),
        settings:hot ? "" : JSON.stringify(retainedKey(baseline,day,source,true))
      };
    }).sort((a,b) => a.time.localeCompare(b.time));
  });
  // A repeated edge clock has no guaranteed winner on the device. Even
  // retaining the last returned row can change what crosses midnight.
  const edge = (rows, index) => {
    const row = rows.at(index);
    if (!row) return undefined;
    return {...row, ambiguous:rows.some(other=>other!==row && other.time===row.time)};
  };
  let prior = edge(days.filter(rows=>rows.length).at(-1) || [], -1);
  return days.map(rows => {
    const start = rows[0]?.time === "00:00" ? edge(rows,0) : prior;
    if (rows.length) prior = edge(rows,-1);
    return start;
  });
}

export function reviewScope(before, after, days, hot, unit, baseline = {days:before}) {
  const names = DAYS.filter(day => Object.hasOwn(days, day));
  const old = midnightValues(before, hot, baseline, {}), next = midnightValues(after, hot, baseline, days);
  const label = value => value == null ? "unspecified" : hot || baseline.dual_setpoints ? value :
    value + (unit === "Fahrenheit" ? " °F" : " °C");
  const carry = DAYS.flatMap((day, i) => {
    const details = [];
    if (old[i]?.ambiguous && !next[i]?.ambiguous)
      details.push("Previous setting uncertain because of duplicate times → "+label(next[i]?.value));
    else if (old[i]?.value !== next[i]?.value) details.push(label(old[i]?.value)+" → "+label(next[i]?.value));
    else if (!hot && old[i] && next[i] && old[i].precision!==next[i].precision)
      details.push("The exact inherited setpoint changes at the same displayed temperature");
    if (!hot && old[i] && next[i] && old[i].settings !== next[i].settings)
      details.push("Inherited settings, including fan or room priority, may change");
    return details.length ? [[day,...details].join(" · ")] : [];
  });
  return `<p data-affected-days><strong>Days included in this save (${names.length})</strong><br>${names.join(", ")}</p>` +
    (carry.length ? `<p class="notice" data-carry-days><strong>Changes at midnight</strong><br>Overnight settings can affect days with no edits.<br>${carry.map(esc).join("<br>")}</p>` : "");
}

function dualTargets(period,unit,compact=false) {
  // Review exact values, including non-grid setpoints returned by the device.
  const suffix = compact ? "°" : unit==="Fahrenheit" ? " °F" : " °C";
  return `Heat ${period.temperature ?? "—"}${suffix} · Cool ${period.cool_temperature ?? "—"}${suffix}`;
}
function firstDualSchedule(b) {
  return b?.dual_setpoints && b.schedule_type==="None" && b.write_supported===true;
}
const FIRST_WEEK_HELP = "Resideo did not return a template. To create the first schedule, add Wake, Away, Home and Sleep to all seven days. You can group days or copy one day to the rest of the week.";
const needsCompleteWeek = b => firstDualSchedule(b) && !b.template_days;
function hasAllDays(days) {
  return days != null && DAYS.every(day => Object.hasOwn(days, day));
}
export function validateDraft(days, hot, limits = [], maxPeriods = 6, fullWeek = false, allowEmptyDays = true, timeStep = hot ? 10 : 15, allowSourceTime = false, originalDays = null, baseline = {}) {
  const dual = !hot && baseline.dual_setpoints;
  const fields = hot ? "state,time" : dual ? "cool_temperature,period_type,temperature,time" : "temperature,time";
  if (dual) allowSourceTime = false; // Named periods identify their own destination slots.
  if (!days || typeof days !== "object" || Array.isArray(days)) return "Days must be an object.";
  if (fullWeek && !hasAllDays(days)) return "A new timed schedule requires all seven days.";
  for (const [day, periods] of Object.entries(days)) {
    if (!DAYS.includes(day)) return "Unrecognized day.";
    const minimum = allowEmptyDays ? 0 : 1;
    if (!Array.isArray(periods) || periods.length < minimum || periods.length > maxPeriods) return `${day}: enter ${minimum}–${maxPeriods} periods.`;
    let previous = "";
    for (const p of periods) {
      if (!p || typeof p !== "object") return `${day}: invalid period.`;
      if (allowSourceTime && Object.hasOwn(p,"source_time") && p.source_time !== null &&
          !/^(?:[01]\d|2[0-3]):[0-5]\d(?::00)?$/.test(p.source_time)) return `${day}: invalid original period time.`;
      if(allowSourceTime && Object.hasOwn(p,"source_index")){
        const original=originalDays?.[day]?.[p.source_index];
        if(!Number.isInteger(p.source_index) || !original || !p.source_time ||
           shownTime(original.time)!==shownTime(p.source_time))return day+": reload to identify the original row.";
      }
      if(allowSourceTime && !hot && Object.hasOwn(p,"temperature_source") && p.temperature_source!==null){
        const ref=p.temperature_source;
        if(!ref || Object.keys(ref).sort().join(",")!=="day,index" || !DAYS.includes(ref.day) ||
           !Number.isInteger(ref.index) || ref.index<0 || originalDays?.[ref.day]?.[ref.index]?.temperature!==p.temperature)
          return day+" has a changed temperature source. Reload and copy the period again.";
      }
      const keys = Object.keys(p).filter(k=>!allowSourceTime || !(["source_time","source_index"].includes(k) || !hot && k==="temperature_source")).sort().join(",");
      if (keys !== fields) return `${day}: invalid period fields.`;
      if (!/^(?:[01]\d|2[0-3]):[0-5]\d(?::00)?$/.test(p.time || "")) return `${day}: choose a valid time.`;
      const time = p.time.slice(0, 5);
      const source=Object.hasOwn(p,"source_time")?shownTime(p.source_time):time;
      const retained=source===time && originalDays?.[day]?.some(original=>shownTime(original.time)===time && (!dual || original.period_type===p.period_type));
      if (timeStep && !retained && (Number(time.slice(0,2))*60+Number(time.slice(3,5)))%timeStep) return `${day}: times must use ${timeStep}-minute increments. Choose a valid minute before saving.`;
      if (time <= previous) return `${day}: times must be in increasing order without duplicates.`;
      previous = time;
      if (hot) {
        if (!["On", "Off"].includes(p.state)) return `${day}: choose On or Off.`;
      } else {
        if (typeof p.temperature !== "number" || !Number.isFinite(p.temperature)) return `${day}: enter a temperature.`;
        if (typeof limits[0] === "number" && p.temperature < limits[0] || typeof limits[1] === "number" && p.temperature > limits[1]) return `${day}: temperature is outside the thermostat limits.`;
        if (dual) {
          const error = dualPeriodError(baseline,p,periods);
          if (error) return day+": "+error;
        }
      }
    }
  }
  return "";
}
function validateScheduleDays(days,hot,b,full=false,allowSource=true) {
  return validateDraft(days,hot,b.temperature_limits || [],b.max_periods_per_day || 6,
    full,true,b.time_step_minutes || (hot ? 10 : 15),allowSource,b.days,b);
}
export function heatingWeekError(days, b={}) {
  if (b.dual_setpoints) {
    return DAYS.some(day=>days[day]?.length) ? "" :
      "Keep at least one active period in the week. To delete the schedule, use the Resideo app.";
  }
  return DAYS.slice(0,5).some(d=>days[d]?.length) && DAYS.slice(5).some(d=>days[d]?.length) ? "" : "Keep at least one weekday (Monday–Friday) and one weekend day (Saturday or Sunday) with a period. Turn the Heating schedule switch Off to disable scheduling.";
}
export function requiresFullWeek(baseline, hot = false) {
  // Timed is an existing routine, including an empty week returned after
  // deletion. Older backends inferred creation from empty period lists.
  return !!(firstDualSchedule(baseline) || baseline?.requires_conversion || baseline?.requires_full_week && (hot || baseline?.schedule_type !== "Timed"));
}
export function makeSaveRequest(entity, baseline, draft, confirmConversion = false) {
  if (!/^(climate|water_heater)\.[a-z0-9_]+$/.test(entity || "")) throw new Error("Choose a valid Resideo entity.");
  if (!baseline?.revision || baseline.write_supported === false) throw new Error("Load a supported cloud schedule before saving.");
  const hot = entity.startsWith("water_heater.");
  const full = requiresFullWeek(baseline, hot);
  const days = baseline.requires_conversion ? normalizedDays(draft) : full ? publicWeek(draft) : changedDays(baseline.days, draft, baseline);
  if (!Object.keys(days).length) throw new Error("There are no changes to save.");
  const error = validateScheduleDays(days,hot,baseline,full);
  if (error) throw new Error(error);
  if (needsCompleteWeek(baseline) && DAYS.some(day=>availableTypes(baseline,days[day]).length))
    throw new Error(FIRST_WEEK_HELP);
  const weekError=hot ? hotWaterWeekError(draft,baseline.max_periods_per_day || 6,baseline.time_step_minutes || 10,baseline.days) : heatingWeekError(draft,baseline);
  if (weekError) throw new Error(weekError);
  if (hot && full && !Object.values(days).some(periods=>periods.length)) throw new Error("Add at least one hot-water On/Off window to the week.");
  if (baseline.requires_conversion && !confirmConversion) throw new Error("Confirm the switch from geofence to timed schedule.");
  return {type: "call_service", domain: "resideo_native", service: `set_${hot ? "hot_water" : "heating"}_schedule`,
    target: {entity_id: entity}, service_data: {days, expected_revision: baseline.revision,
      ...(baseline.requires_conversion ? {confirm_conversion: true} : {})}, return_response: true};
}
function controlRequest(entity, baseline, service, data) {
  if (!/^climate\.[a-z0-9_]+$/.test(entity || "") || !baseline?.revision || baseline.schedule_controls_supported !== true) throw new Error("Load a supported heating schedule with the current integration first.");
  return {type:"call_service",domain:"resideo_native",service,target:{entity_id:entity},service_data:{expected_revision:baseline.revision,...data},return_response:true};
}
export function makeEnabledRequest(entity, baseline, enabled) {
  const request=controlRequest(entity,baseline,"set_heating_schedule_enabled",{enabled});
  if (typeof enabled!=="boolean" || !["Timed","Geofence","None"].includes(baseline?.schedule_type)) throw new Error("Load a recognized heating schedule status before changing On/Off.");
  return request;
}
export function makeModeRequest(entity, baseline, mode, days, geofence, confirmed) {
  if (!["Timed","Geofence"].includes(mode)) throw new Error("Choose Timed or Geofence.");
  if (!confirmed) throw new Error("Confirm the schedule type change before saving.");
  const request=controlRequest(entity,baseline,"set_heating_schedule_mode",{});
  let data={mode,confirm_change:true};
  if (mode==="Timed") {
    const week=normalizedDays(days);
    const problem=validateScheduleDays(week,false,baseline,true);
    if (problem || heatingWeekError(week)) throw new Error(problem || heatingWeekError(week));
    data.days=week;
  } else {
    const input={home_temperature:geofence?.home_temperature,away_temperature:geofence?.away_temperature};
    for (const [name,value] of Object.entries(input)) {
      const problem=profileTemperatureError(value,baseline.temperature_limits,baseline.geofence_settings?.[name]);
      if (problem) throw new Error(`${name==="home_temperature"?"Home":"Away"}: enter a temperature within the thermostat limits.`);
    }
    data.geofence=input;
    if(Object.hasOwn(geofence || {},"sleep")){
      if(geofence.sleep!==null && baseline.geofence_settings?.sleep_edit_days===null){
        throw new Error("Resideo did not return an editable Sleep trigger. Edit Sleep in the Resideo app.");
      }
      if(geofence.sleep!==null){const problem=sleepDraftError(geofence.sleep,baseline.temperature_limits || [],baseline.time_step_minutes || 15,baseline.geofence_settings?.sleep);if(problem)throw new Error(problem);}
      data.geofence.sleep=geofence.sleep===null?null:clone(geofence.sleep);
    }
  }
  request.service_data={...request.service_data,...data};return request;
}

// The app rounds Fahrenheit wire readings to half a Celsius degree. A
// displayed boundary can lie just outside the exact limits. The backend
// reuses and validates the native value only for that same unchanged field.
function profileTemperatureError(value,limits,original) {
  if(Number.isFinite(value) && value===original)return "";
  return validateDraft({Monday:[{time:"00:00",temperature:value}]},false,limits || []);
}

export function sleepDraftError(sleep,limits=[],step=null,original=null) {
  if(!sleep || Object.keys(sleep).sort().join(",")!=="end_time,start_time,temperature")return "Enter sleep start, end and temperature.";
  if(![sleep.start_time,sleep.end_time].every(t=>/^(?:[01]\d|2[0-3]):[0-5]\d(?::00)?$/.test(t || "")))return "Enter valid sleep start and end times.";
  if(sleep.start_time.slice(0,5)===sleep.end_time.slice(0,5))return "Sleep start and end must be different.";
  if(step && ["start_time","end_time"].some(k=>shownTime(sleep[k])!==shownTime(original?.[k]) && (Number(sleep[k].slice(0,2))*60+Number(sleep[k].slice(3,5)))%step))return `Sleep times must use ${step}-minute increments. Choose a valid minute before saving.`;
  if(profileTemperatureError(sleep.temperature,limits,original?.temperature))return "Enter a sleep temperature within the thermostat limits.";
  return null;
}

const COMPACT_STYLE = `
  .shell{padding:18px 12px 30px}
  .layout{grid-template-columns:minmax(0,1fr)}
  .week{display:flex;overflow:auto;padding:8px}
  .day{min-width:95px;flex:1;margin:0 2px;padding:9px}
  .day .summary,.day .bar{display:none}
  .day-head{display:flex;flex-direction:column;align-items:flex-start;gap:3px;margin:0}
  .day-head strong{font-size:12px}
  .panel{padding:16px}
  .week.panel{padding:8px}
  .period-row{gap:7px;grid-template-columns:20px minmax(100px,1fr) minmax(90px,1fr) 32px}
  .toolbar label{min-width:100%;flex-basis:100%}
  .review{padding:10px}
  .modal{padding:18px}
  .heading{margin-bottom:16px}
  h1{font-size:23px}
  .menu{display:block}
  .reviewgrid{grid-template-columns:1fr 1fr}
`;

const NARROW_STYLE = `
  .period-row{
    grid-template-columns:18px minmax(0,1fr) 32px;
    grid-template-areas:"number time time" ". value remove";
    gap:6px;
  }
  .period-row>.num{grid-area:number}
  .period-row>div.field{grid-area:time}
  .period-row>label.field{grid-area:value;min-width:0}
  .period-row>.delete{grid-area:remove}
  .toolbar div.field{min-width:0;flex-basis:100%}
`;

const STYLE = `
:host{container:resideo-schedule-editor / inline-size}
:host{display:block;color:var(--primary-text-color,#20232b);font:14px/1.5 var(--paper-font-body1_-_font-family,system-ui,sans-serif);--accent:var(--primary-color,#b51b2a);--surface:var(--card-background-color,#fff);--muted:var(--secondary-text-color,#69717f);--line:var(--divider-color,#e3e7ed);--soft:var(--secondary-background-color,#f3f5f8)}
*{box-sizing:border-box}button,input,select{font:inherit;color:inherit}button{cursor:pointer}button:disabled{opacity:.48;cursor:not-allowed}button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid var(--accent);outline-offset:3px}button{border:1px solid var(--line);background:var(--surface);padding:9px 14px;border-radius:10px;min-height:40px}button:hover:not(:disabled){background:var(--soft)}button.primary{background:var(--accent);border-color:var(--accent);color:var(--text-primary-color,#fff)}button.danger{color:var(--error-color,#b3261e)}button.small{padding:5px 10px;min-height:34px}h1,h2,h3,p{margin:0}h1{font-size:27px;letter-spacing:-.7px}h2{font-size:18px}h3{font-size:15px}.shell{max-width:1140px;margin:auto;padding:28px 24px 40px}.heading{display:flex;gap:14px;align-items:center;margin-bottom:24px}.mark{width:44px;height:44px;border-radius:13px;background:#b51b2a;color:white;display:grid;place-items:center;font-weight:800;font-size:23px}.sub,.muted{color:var(--muted)}.sub{font-size:13px}.panel{background:var(--surface);border:1px solid var(--line);border-radius:17px;padding:20px;margin-bottom:18px}.toolbar{display:flex;gap:12px;flex-wrap:wrap;align-items:end}.toolbar label,.toolbar div.field{flex:1;min-width:230px}.time-pick{display:flex;align-items:center;gap:4px}.time-pick select{width:auto;flex:1;min-width:52px;padding-left:8px;padding-right:4px}.toolbar label span,label.field span,div.field>span:first-child{display:block;font-size:12px;color:var(--muted);margin-bottom:5px}select,input{border:1px solid var(--line);border-radius:9px;background:var(--surface);padding:9px 10px;min-height:40px}select{width:100%}.tools{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}.badge{white-space:nowrap;display:inline-block;font-size:12px;border-radius:20px;padding:4px 10px;background:var(--soft);color:var(--muted)}.meta{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:15px}.status{padding:13px 16px;border-radius:11px;margin-bottom:18px;background:var(--soft);white-space:pre-wrap;overflow-wrap:anywhere}.status.error{background:var(--error-state-color-bg,#fcebea);color:var(--error-color,#b3261e)}.status.warning{background:var(--warning-color-bg,#fff8e1);color:var(--primary-text-color,#20232b)}.status.success{background:var(--success-state-color-bg,#e8f5eb);color:var(--success-color,#22703a)}.layout{display:grid;grid-template-columns:minmax(235px,.85fr) minmax(340px,1.6fr);gap:18px}.week{padding:10px}.day{width:100%;text-align:left;display:block;border:1px solid transparent;border-radius:11px;margin:3px 0;padding:12px}.day.active{border-color:var(--accent);background:var(--soft)}.day-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:5px}.day-head strong{font-size:14px}.dot{font-size:11px;color:var(--accent)}.summary{color:var(--muted);font-size:11px}.bar{height:6px;border-radius:4px;overflow:hidden;display:flex;background:var(--soft);margin:8px 0}.bar i{display:block;min-width:1px}.period-head>div{min-width:0;flex:1}.period-head>.badge{flex:none}.period-head{display:flex;justify-content:space-between;gap:10px;align-items:start;margin-bottom:18px}.period-row{display:grid;grid-template-columns:27px minmax(110px,1fr) minmax(105px,1fr) 36px;gap:10px;align-items:end;margin:12px 0}.num{align-self:center;color:var(--muted);font-size:12px}input{width:100%}.delete{padding:4px;font-size:19px}.empty{padding:32px 8px;text-align:center;color:var(--muted)}.copy{border-top:1px solid var(--line);margin-top:23px;padding-top:16px}.copy p{font-size:12px;color:var(--muted);margin-top:3px}.checks{display:flex;gap:12px;flex-wrap:wrap;margin:12px 0}.checks label,.confirm{display:flex;align-items:center;gap:7px}.checks input,.confirm input{width:auto;min-height:0;accent-color:var(--accent)}.footer{display:flex;justify-content:space-between;gap:14px;align-items:center;flex-wrap:wrap;border-top:1px solid var(--line);padding-top:18px;margin-top:20px}.footer p{font-size:12px;color:var(--muted)}.actions{display:flex;gap:8px;flex-wrap:wrap}.explain{margin-bottom:16px;color:var(--muted);font-size:13px}.notice{border-left:3px solid var(--accent);padding:10px 13px;background:var(--soft);margin-bottom:16px}.review{position:fixed;inset:0;z-index:20;background:#0007;display:flex;align-items:center;justify-content:center;padding:20px}.modal{background:var(--surface);border-radius:18px;max-height:90vh;overflow:auto;width:700px;max-width:100%;padding:24px;box-shadow:0 20px 80px #0004}.modal h2{margin-bottom:8px}.reviewday{border-top:1px solid var(--line);padding:13px 0}.reviewgrid{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:6px}.reviewgrid span{font-size:12px;color:var(--muted)}.reviewgrid pre{font:12px/1.65 system-ui;margin:4px 0;white-space:pre-wrap}.confirm{margin:16px 0;align-items:start}.file{display:none}code{font-size:12px;overflow-wrap:anywhere}.mobile-head{display:flex;align-items:center;gap:10px}.menu{display:none}
@media(max-width:750px){${COMPACT_STYLE}}
@container resideo-schedule-editor (max-width:750px){${COMPACT_STYLE}}
@media(max-width:480px){${NARROW_STYLE}}
@container resideo-schedule-editor (max-width:480px){${NARROW_STYLE}}
`;

const DEVICE_STYLE = `
.device-intro>div,.modal .explain,.reviewgrid pre{min-width:0;overflow-wrap:anywhere}
.device-shell .period-row.dual-row{grid-template-columns:repeat(2,minmax(0,1fr));grid-template-areas:none;border-top:1px solid var(--line);padding-top:12px}
.device-shell .dual-row>.field,.device-shell .dual-row>.delete{grid-area:auto;min-width:0}
.device-shell .dual-row>.delete{grid-column:1/-1;justify-self:end}
@container resideo-schedule-editor (max-width:440px){.device-shell .period-row.dual-row{grid-template-columns:1fr}}

.schedule-page .device-shell{padding-block:26px 40px;min-width:0}
.device-shell .crumb{color:var(--secondary-text-color,#586360);background:none;border:0;padding:7px 0;margin:0 0 16px}
.device-shell .device-intro{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:22px}
.device-shell .device-intro h1{font-size:clamp(28px,4.2vw,52px);letter-spacing:-.05em;line-height:1.04}
.device-shell .desc{color:var(--secondary-text-color,#586360);margin:7px 0}
.device-shell .profile-values{display:grid;grid-template-columns:max-content 1fr;gap:9px 22px}
.device-shell .profile-values dd{margin:0}.device-shell .tools{align-items:center}
.device-shell .status{margin-top:10px}.device-shell .week{min-width:0}
.device-shell .leave-dialog{background:var(--card-background-color,#fff);color:var(--primary-text-color,#1f2726);border:1px solid var(--divider-color,#dce1dc);border-radius:16px;max-width:min(420px,90%);padding:24px}
.device-shell .leave-dialog::backdrop,.profile-dialog::backdrop{background:#0007}
.saved-profiles,.profile-dialog{overflow-wrap:anywhere}
.saved-heading{display:flex;gap:12px;align-items:center}
.saved-heading svg{width:42px;height:42px;flex:none;fill:none;stroke:var(--accent);stroke-width:1.7;stroke-linejoin:round;stroke-linecap:round;background:var(--soft);border-radius:12px;padding:9px}
.profile-choice select{flex:1 1 230px;min-width:0;max-width:100%;text-overflow:ellipsis}
.saved-profiles .profile-tools{gap:4px;margin-top:6px}
.profile-tools button{background:transparent;border:none;padding:7px 10px}
.saved-profiles>.sub{margin-top:6px}
.saved-profiles.editing{border-inline-start:4px solid var(--accent)}
.profile-dialog{color:var(--primary-text-color,#20232b);background:var(--surface);border:1px solid var(--line);border-radius:18px;width:min(600px,94%);max-height:88vh;padding:22px}
.profile-dialog h3,.profile-dialog p,.profile-dialog label{display:block;margin:8px 0}
.profile-dialog label input{margin-top:5px}
.profile-dialog [role=alert]{color:var(--error-color,#b3261e)}
.profile-dialog .tools{justify-content:flex-end}
@container resideo-schedule-editor (max-width:600px){
  .saved-profiles .profile-choice select{flex-basis:100%}
  .saved-profiles .profile-choice button{flex:1 1 max-content}
  .profile-dialog .reviewgrid{grid-template-columns:1fr}
}
.popup .device-shell{padding:0;width:100%}.popup .review{position:static;background:none;padding:0;display:block}.popup .modal{max-width:100%;max-height:none;box-shadow:none;padding:6px}
@media(max-width:480px){.device-shell .panel,.device-shell .layout{min-width:0}.device-shell .layout{grid-template-columns:minmax(0,1fr)}}
`;
const ElementBase = globalThis.HTMLElement || class {};
export class ResideoScheduleEditor extends ElementBase {
  constructor() {
    super();
    this.attachShadow({mode: "open"});
    this._entities = []; this._selected = new URLSearchParams(globalThis.location?.search || "").get("entity") || ""; this._day = DAYS[0]; this._targets = new Set();
    this._baseline = null; this._draft = {}; this._busy = false; this._message = "";
    this._messageType = ""; this._review = false; this._conversionConfirmed = false;
    this._newDraft = false; this._nonce = 0; this._loadedEntities = false;
    this._targetMode=null; this._geoDraft={}; this._enabledReview=null; this._uncertain=false;
    this._sleepEditing=false;this._sleepDraft={};
    this._entryByEntity=new Map(); this._entryFilter=new URLSearchParams(globalThis.location?.search || "").get("config_entry") || "";
    this._optionsForm=null; this._optionsValues={};
    this._registryRows=null; this._cards=[]; this._owner=null; this._ownerMissing=false; this._writePending=false; this._unsentDraft=false;
    this._discoveryNonce=0; this._showIds=false; this._pane="device";
    this._sleepChanged=false; this._leavePrompt=false;
    this._sidebarByEntry=new Map(); this._accountGeneration=0; this._optionsContext=null;
    const requestedMode=new URLSearchParams(globalThis.location?.search || "").get("mode");
    this._requestedMode=["Timed","Geofence"].includes(requestedMode)?requestedMode:null;
    this.shadowRoot.addEventListener("click", e => this._onClick(e));
    this.shadowRoot.addEventListener("change", e => this._onChange(e));
    this.shadowRoot.addEventListener("input", e => {
      if (e.target.dataset.option && e.target.type==="number") this._readOption(e.target);
      if (e.target.dataset.field) this._updatePeriod(e.target);
      if (e.target.dataset.geo) this._geoDraft[e.target.dataset.geo]=e.target.value.trim()===""?null:Number(e.target.value);
      if (e.target.dataset.sleep) this._updateSleep(e.target);
    });
    this.shadowRoot.addEventListener("keydown", e => {
      if (!this._review) return;
      if (e.key === "Escape" && !this._busy) {e.preventDefault();e.stopPropagation();this._review = false; this._enabledReview=null; this.render(); return;}
      if (e.key === "Tab") {
        const elements = [...this.shadowRoot.querySelectorAll('.modal button:not(:disabled), .modal input:not(:disabled)')];
        const first = elements[0], last = elements.at(-1), active = this.shadowRoot.activeElement;
        if (e.shiftKey && (active === first || !elements.includes(active))) {e.preventDefault(); last?.focus();}
        else if (!e.shiftKey && (active === last || !elements.includes(active))) {e.preventDefault(); first?.focus();}
      }
    });
  }
  setConfig(config) {
    if (!config || typeof config !== "object") throw new Error("Editor configuration is required.");
    const previous=this._config, query=new URLSearchParams(globalThis.location?.search || "");
    const entry=config.config_entry || query.get("config_entry") || "";
    const sameRoute=!config.config_entry || !query.has("config_entry") || config.config_entry===query.get("config_entry");
    const entity=config.entity || (sameRoute && query.get("entity")) || "";
    const mode=config.mode || (sameRoute && entity===query.get("entity") && query.get("mode")) || null;
    const scopeChanged=!previous || previous.entity!==config.entity || previous.config_entry!==config.config_entry;
    this._config=config;
    if (scopeChanged) {
      this._discoveryNonce++; this._loadingEntities=false; this._loadedEntities=false;
      this._registryRows=null;this._cards=[];this._entities=[];this._entryByEntity.clear();
      this._resetDevice(entity); this._entryFilter=entry;
    }
    if(scopeChanged || previous?.mode!==config.mode) {
      this._requestedMode=["Timed","Geofence"].includes(mode)?mode:null;
    }
    if(scopeChanged && this.isConnected && this._hass)void this._fetchEntities();
    this.render();
  }
  get canClose(){return !this._busy;}
  getCardSize() {return 10;}
  set hass(value) {
    this._hass = value;
    if (this.isConnected && !this._loadedEntities && !this._loadingEntities) this._fetchEntities();
    else if(this.isConnected && !this._selected && this._refreshCards()){
      const focused=this.shadowRoot.activeElement;
      this.render();
      const target=focused?.id==="ids" ? this.shadowRoot.getElementById("ids") :
        focused?.dataset.action==="entities" ? this.shadowRoot.querySelector('[data-action="entities"]') :
        [...this.shadowRoot.querySelectorAll("[data-open]")].find(el=>el.dataset.open===focused?.dataset.open);
      target?.focus({preventScroll:true});
    }
  }
  get hass() {return this._hass;}
  connectedCallback() {this.render(); if (this._hass && !this._loadedEntities) this._fetchEntities();}
  _interruptReview() {
    // Closing during the device check cancels dispatch. Once dispatched the
    // request may still succeed, even if this view never receives a response.
    if(!this._review && !this._writePending)return;
    if(this._writePending)this._uncertain=true;
    this._review=false;this._reviewedRequest=null;this._conversionConfirmed=false;this._enabledReview=null;
    this._writePending=false;
    this._message=this._uncertain
      ? "The save was interrupted. Check the Resideo app and reload before another write."
      : "Review interrupted. No write was sent. Review your draft again before saving.";
    this._messageType="warning";
  }
  disconnectedCallback() {
    this._interruptReview();
    this._nonce++; this._discoveryNonce++; this._busy = false; this._loadingEntities = false; this._loadedEntities=false;
    this._resetOptions();
  }
  get hot() {return this._selected.startsWith("water_heater.");}
  get fullWeek() {return requiresFullWeek(this._baseline, this.hot) || this._targetMode==="Timed" && this._baseline?.schedule_type!=="Timed";}
  get dirty() {return !!this._baseline?.revision && (this._targetMode && this._targetMode!==this._baseline.schedule_type || this._targetMode==="Geofence" && JSON.stringify(this._geoDraft)!==JSON.stringify(this._geoValues(this._baseline.geofence_settings)) || this._newDraft || Object.keys(changedDays(this._baseline.days, this._draft, this._baseline)).length > 0);}
  _geoValues(profile){return {home_temperature:profile?.home_temperature ?? null,away_temperature:profile?.away_temperature ?? null,...(profile?.sleep?{sleep:clone(profile.sleep)}:{})};}
  _stateName(id) {
    if (this._owner?.duplicateName && this._owner.id===id) return this._owner.name+" · "+id;
    return this._hass?.states?.[id]?.attributes?.friendly_name || id;
  }
  _resetDevice(id="") {
    this._editingProfile=null;this._profileName=null;
    this._resetOptions();this._nonce++;this._requestedMode=null;
    this._selected=id; this._owner=null; this._ownerMissing=false; this._writePending=false; this._unsentDraft=false;
    this._baseline=null; this._draft={}; this._day=DAYS[0]; this._targets.clear();
    this._busy=false; this._newDraft=false; this._targetMode=null; this._enabledReview=null;
    this._review=false; this._conversionConfirmed=false; this._uncertain=false;
    this._geoDraft={}; this._sleepDraft={}; this._sleepEditing=false; this._sleepChanged=false;
    this._manualWeek=false; this._weekSelection=null; this._pane="device"; this._leavePrompt=false; this._message=""; this._messageType="";
  }
  _refreshCards() {
    if(!this._registryRows || !this._hass)return false;
    const cards=scheduleCardsFromStates(this._hass,this._registryRows);
    if(JSON.stringify(cards)===JSON.stringify(this._cards))return false;
    this._cards=cards;
    this._entities=cards.map(card=>card.id);
    this._entryByEntity=new Map(cards.map(card=>[card.id,card.entryId]));
    return true;
  }
  async _fetchEntities() {
    if (!this._hass?.connection || this._loadingEntities) return;
    const nonce=++this._discoveryNonce;
    this._loadingEntities=true;
    try {
      const rows=await scheduleRegistryRows(this._hass,this._entryFilter);
      if (nonce!==this._discoveryNonce) return;
      this._registryRows=rows;
      this._refreshCards();
      const cards=this._cards;
      this._loadedEntities=true;
      const card=cards.find(card=>card.id===this._selected);
      if(this._selected){
        const sameOwner=card && (!this._owner ||
          this._sameOwner(this._owner,card));
        if (!sameOwner || !card.available || card.supported===false) {
          this._interruptReview();
          this._nonce++; this._busy=false; this._ownerMissing=true;
          this._message=!sameOwner?"This device is no longer available under the selected account.":card.supported===false?"This device does not support this scheduler.":"This device is currently unavailable.";
          this._messageType="warning";
        } else {
          if(this._ownerMissing && this._unsentDraft && card.entryId && card.uniqueId && card.deviceId && !this._uncertain && !this._writePending){
            await this._recoverUnsentDraft(card,nonce);
            return;
          }
          if(this._ownerMissing){this._uncertain=true;this._message="Device available again. Reload its schedule before editing.";this._messageType="warning";}
          this._ownerMissing=false; this._owner=card;
          if (!this._baseline) await this.loadSchedule();
        }
      }
    } catch (e) {
      if(nonce===this._discoveryNonce){
        this._loadedEntities=true; this._message=`Could not list Resideo devices: ${e.message || e}`; this._messageType="error";
      }
    } finally {
      if(nonce===this._discoveryNonce){this._loadingEntities=false;this.render();}
    }
  }
  _readSchedule() {
    return this._call({type:"call_service", domain:"resideo_native", service:`get_${this.hot ? "hot_water" : "heating"}_schedule`, target:{entity_id:this._selected}, service_data:{}, return_response:true});
  }
  async _recoverUnsentDraft(card,discoveryNonce) {
    // Only a failed device check before dispatch can enter this path. Never
    // replay a request or replace the draft while checking the cloud revision.
    const nonce=this._nonce, baseline=this._baseline;
    const active=()=>nonce===this._nonce && discoveryNonce===this._discoveryNonce &&
      this._unsentDraft && this._ownerMissing && !this._writePending && !this._uncertain &&
      this._baseline===baseline && this._sameOwner(this._owner,card);
    try {
      const fresh=await this._readSchedule();
      if(!active())return;
      await this._confirmWriteTarget(card);
      if(!active())return;
      this._owner=card; this._ownerMissing=false; this._unsentDraft=false;
      if(!fresh.revision || fresh.revision!==baseline?.revision || fresh.status==="unrecognized_response" ||
          fresh.write_supported===false || fresh.schedule_type!==baseline.schedule_type ||
          fresh.temperature_unit!==baseline.temperature_unit ||
          !!fresh.dual_setpoints!==!!baseline.dual_setpoints ||
          (this._targetMode && !fresh.schedule_controls_supported && !firstDualSchedule(fresh))){
        this._uncertain=true;
        this._message="The cloud schedule changed or is no longer editable. No write was sent. Check the draft, then discard and reload.";
        this._messageType="warning";
        return;
      }
      this._baseline=clone(fresh);
      this._message="Device and cloud revision confirmed. No write was sent. Review your draft again before saving.";
      this._messageType="";
    } catch(e) {
      if(active()){
        this._message=`Could not confirm the device and schedule. Your draft is retained. Refresh the device list to retry. ${e.message || e}`;
        this._messageType="warning";
      }
    }
  }
  async _openDevice(id) {
    const card=this._cards.find(c=>c.id===id);
    if (this._loadingEntities || !this._loadedEntities || !card || !card.available || card.supported===false ||
        this._entryFilter && card.entryId!==this._entryFilter) return;
    this._resetDevice(id); this._owner=card;
    await this.loadSchedule();
    this.shadowRoot.querySelector("h1")?.focus({preventScroll:true});
  }
  _sameOwner(original,current) {
    return !!original && !!current && current.id===original.id && current.entryId===original.entryId &&
      current.uniqueId===original.uniqueId && current.deviceId===original.deviceId;
  }
  async _confirmWriteTarget(owner) {
    const nonce=this._nonce;
    let cards;
    try {
      cards=await discoverScheduleCards(this._hass,this._entryFilter);
    } catch {
      throw new Error("Could not verify the selected device in Home Assistant; no write was sent.");
    }
    const current=cards.find(card=>card.id===owner.id);
    if (!this._sameOwner(owner,current) || !current.available || current.supported===false) {
      if(nonce===this._nonce && this._owner===owner)this._ownerMissing=true;
      throw new Error("The selected device changed or is unavailable. Refresh the device list; no write was sent.");
    }
  }
  async _call(request) {
    const result = await this._hass.connection.sendMessagePromise(request);
    const response = result?.response?.[request.target.entity_id];
    if (!response || typeof response !== "object") throw new Error("Home Assistant returned no schedule response. Check the integration version and log.");
    return response;
  }
  async loadSchedule(discard = false) {
    if (!this._selected || this._busy || this._ownerMissing || !this._owner) return;
    if (this.dirty && !discard) {this._message = "You have unsaved edits. Use Discard & reload to fetch the cloud schedule."; this._messageType = "error"; this.render(); return;}
    const nonce = ++this._nonce;
    this._busy = true; this._message = ""; this._review = false; this.render();
    try {
      const schedule = await this._readSchedule();
      if (nonce !== this._nonce) return;
      this._unsentDraft=false;
      this._editingProfile=null;this._profileName=null;
      this._baseline = clone(schedule); this._draft = nativeDraft(schedule.days);
      this._newDraft = false; this._conversionConfirmed = false;
      this._targetMode=null; this._enabledReview=null; this._uncertain=false;
      this._geoDraft=this._geoValues(schedule.geofence_settings);this._sleepEditing=false;this._sleepChanged=false;this._pane="device";
      if (!schedule.revision || schedule.status === "unrecognized_response") {
        this._message = `${schedule.message || "The cloud returned an unsupported schedule."}\n${JSON.stringify(schedule.response_structure || {})}`;
        this._messageType = "error";
      } else if (schedule.write_supported===false) {
        this._message = "Loaded a read-only schedule from Resideo."; this._messageType = "";
      } else {this._message = "Loaded from Resideo. Changes stay in this draft until you save."; this._messageType = "";}
    } catch (e) {if (nonce === this._nonce) {this._message = `${e.message || e}`; this._messageType = "error";}return;}
    finally {if (nonce === this._nonce) {this._busy = false; this.render();}}
    if(discard && this._config?.dialog)this._requestedMode=this._config.mode;
    if(nonce===this._nonce && this._requestedMode && !this.hot && this._baseline?.revision && this._baseline.schedule_controls_supported && this._baseline.write_supported!==false){
      const mode=this._requestedMode;this._requestedMode=null;this._pane=mode==="Geofence"?"geofence":"timed";this._chooseMode(mode);
    }
  }
  _summary(periods) {
    const b=this._baseline;
    return (periods || []).map(p => {
      const value = this.hot ? p.state || "—" : b?.dual_setpoints
        ? p.period_type+" · "+dualTargets(p,b.temperature_unit,true)
        : (shownTemperature(p.temperature,b?.temperature_unit) ?? "—")+"°";
      return shownTime(p.time)+" "+value;
    }).join(" · ") || "No timed periods";
  }
  _bar(periods) {
    const items = (periods || []).filter(p => /^(?:[01]\d|2[0-3]):[0-5]\d/.test(p.time || ""));
    if (!items.length) return "";
    const at = p => Number(p.time.slice(0,2))*60 + Number(p.time.slice(3,5));
    let html = "";
    if (at(items[0]) > 0) html += `<i style="width:${at(items[0])/14.4}%;background:var(--soft)"></i>`;
    items.forEach((p,i) => {const span = Math.max(0,(i+1 < items.length ? at(items[i+1]) : 1440)-at(p));
      const alpha = this.hot ? (p.state === "On" ? .9 : .14) : Math.min(.95,Math.max(.2,(Number(p.temperature)||0)/35));
      html += `<i style="width:${span/14.4}%;background:var(--accent);opacity:${alpha}"></i>`;
    }); return `<div class="bar" aria-hidden="true">${html}</div>`;
  }
  render() {
    const root=this.shadowRoot;
    if (!root) return;
    if (!this._selected && !this._config?.dialog) {
      root.innerHTML=renderSchedulePicker(this._cards,{
        showIds:this._showIds,loading:!this._loadedEntities || this._loadingEntities,
        error:this._message, showMenu:!this._config, title:this._config?.title
      });
      return;
    }
    const b=this._baseline, popup=this._config?.dialog;
    const onDevice=this._pane==="device";
    const card=this._owner;
    const titles={device:card?.name || this._stateName(this._selected),geofence:"Geofencing",timed:"Timed schedule",create:"Create a timed schedule",backup:"Schedule backups",settings:"Integration settings"};
    const showBack=!popup && (!onDevice || !this._config?.entity);
    const recovery=this._uncertain && !onDevice && !this._ownerMissing?
      `<div class="tools"><button data-action="discard" ${this._busy?"disabled":""}>Discard &amp; reload</button></div>`:"";
    const notice=this._message || (this._uncertain ? "Check the Resideo app and reload before making more changes." : "");
    const message=notice ? `<div role="status" aria-live="polite" class="status ${esc(this._messageType)}">${esc(notice)}${recovery}</div>` : "";
    let content="";
    if(this._ownerMissing || !b?.revision) {
      content=`<section class="panel"><p>${this._busy || this._loadingEntities ? "Loading schedule…" : this._ownerMissing?"Refresh the device list to check availability.":"Load a recognized cloud schedule to edit the routine."}</p>
        <div class="tools"><button data-action="${this._ownerMissing?"entities":"load"}" ${this._busy?"disabled":""}>${this._ownerMissing?"Refresh device list":"Load from Resideo"}</button></div></section>`;
    } else if(this._pane==="settings") {
      content=this._accountHTML();
    } else if(this._pane==="backup") {
      content=this._backupHTML();
    } else if(this._pane==="geofence") {
      content=this._profilePanel()+this._controlsHTML();
    } else if(this._pane==="create" || this._pane==="timed") {
      const switchView = this._manualWeek ? "visual-week" : "manual-week";
      const label = this._manualWeek ? "Return to weekly editor" : "Enter individual periods manually";
      const help=needsCompleteWeek(b)?`<p class="notice">${FIRST_WEEK_HELP}</p>`:"";
      content=this._profilePanel()+help+(this._manualWeek ? this._timedCreationHTML() : renderWeek(this)) +
        `<div class="tools"><button data-action="${switchView}" ${this._busy || this._uncertain?"disabled":""}>${label}</button></div>`;
    } else {
      const editable=b.write_supported!==false && !this._uncertain;
      const isGeo=!this.hot && b.schedule_type==="Geofence";
      const hasPeriods=Object.values(b.days || {}).some(periods=>periods.length);
      const empty=!hasPeriods && !Object.values(this._draft).some(periods=>periods.length) && !this.dirty && !isGeo && editable;
      const routine=isGeo ? this._profileHTML() : empty ?
        '<section class="panel"><h2>Create a timed schedule</h2><p class="desc">This device has no programmed periods.</p><div class="tools"><button data-control="create" class="primary">Create timed schedule</button><button data-control="backup">Import backup</button></div></section>' :
        renderWeek(this);
      content=this._profilePanel()+this._deviceControlsHTML()+routine;
    }
    const sub=onDevice ? [card?.model,card?.kind,card?.duplicateName && card.id].filter(Boolean).join(" · ") : card?.name || this._stateName(this._selected);
    root.innerHTML=`<style>${STYLE}${pickerStyle}${DEVICE_STYLE}</style><div class="schedule-page ${popup?"popup":""}">
      ${popup?"":renderScheduleMasthead({showMenu:!this._config})}
      <main class="wrap device-shell">
        ${showBack?`<button class="crumb" data-action="back" ${this._busy?"disabled":""}>← ${onDevice?"All devices":"Back to "+esc(card?.name || this._stateName(this._selected))}</button>`:""}
        ${popup?"":`<header class="device-intro"><div><h1 tabindex="-1">${esc(titles[this._pane])}</h1><p class="desc">${esc(sub)}</p></div>
        ${b?.revision && onDevice?`<span class="badge">${esc(b.schedule_type || (this.hot?"Timed":"Unknown"))} schedule</span>`:""}</header>`}
        ${message}${popup && this._review?"":content}
        ${this._review?this._reviewHTML():""}
      </main></div>`;
    if(this._leavePrompt)this._showLeavePrompt();
  }

  // A saved profile has its own revision and native row identities. While
  // editing one, keep the device snapshot separate and disable cloud saves.
  _profilePanel() {
    const b=this._baseline, editing=this._editingProfile;
    const catalog=(editing?.live || b)?.profiles;
    if(!Array.isArray(catalog?.items) || this._config?.dialog)return "";
    const blocked=this._busy || this._uncertain;
    const button=(key,title,disabled=false,style="")=>
      `<button data-profile="${key}" class="${style}" ${blocked || disabled?"disabled":""}>${title}</button>`;
    if(editing)return `<section class="panel saved-profiles editing">
      <p class="sub">Editing a saved profile</p><h2>${esc(editing.item.name)}</h2>
      <p>Changes stay in Home Assistant. Apply the profile separately to change the device.</p>
      <div class="tools">${button("update","Save profile",this._sleepEditing,"primary")}
      ${button("create","Save as profile",this._sleepEditing)}
      <button data-action="back" ${this._busy?"disabled":""}>Return to device</button></div></section>`;
    const item=this._selectedProfile();
    const first=firstDualSchedule(b);
    const converting=!first && this._targetMode && this._targetMode!==b.schedule_type;
    const mismatch=item && !this.hot && item.schedule_type!==(first?"Timed":b.schedule_type);
    const canSave=b.write_supported!==false && !converting && (first || this.hot || ["Timed","Geofence"].includes(b.schedule_type));
    const pending=this.dirty || this._sleepEditing;
    const locked=!item || pending;
    return `<section class="panel saved-profiles" aria-label="Schedule profiles">
      <div class="saved-heading"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h12v18l-6-4-6 4zM9 8h6M9 11h4"/></svg>
      <div><h2>Schedule profiles</h2><p class="sub">Last reported match · <strong data-profile-active>${esc(catalog.active || "Unknown")}</strong></p></div></div>
      <div class="tools profile-choice"><select data-profile-picker aria-label="Saved schedule profile" ${blocked || !catalog.items.length?"disabled":""}>
        ${catalog.items.length?"":'<option>No profiles saved yet</option>'}
        ${catalog.items.map(p=>`<option value="${esc(p.name)}" ${p===item?"selected":""}>${esc(p.name)} · ${this.hot?"Hot water":p.schedule_type==="Geofence"?"Geofencing":"Timed"}</option>`).join("")}</select>
        ${catalog.items.length?button("apply","Review &amp; apply",locked || mismatch || !canSave,"primary"):""}
        ${button("create","Save as profile",!canSave || this._sleepEditing || (first && !pending),catalog.items.length?"":"primary")}
      </div>
      ${catalog.items.length?`<div class="tools profile-tools">${button("edit","Edit",locked || mismatch || !canSave)}
        ${button("rename","Rename",locked)}${button("duplicate","Duplicate",locked)}${button("delete","Delete",locked,"danger")}</div>`:""}
      <p class="sub">${converting?"Finish changing the schedule type before saving a profile.":mismatch?"This profile uses another schedule type. Applying a profile never switches modes.":pending?"Save this draft as a profile or finish editing before switching profiles.":first?"Create a timed draft to save your first profile, or apply an existing timed profile.":"Save a copy for this device in Home Assistant. Choose a profile and review it before applying."}</p></section>`;
  }

  _selectedProfile() {
    const catalog=this._baseline?.profiles, items=catalog?.items || [];
    return items.find(p=>p.name===this._profileName) || items.find(p=>p.name===catalog.active) || items[0];
  }

  _profileFooter() {
    return `<div class="panel footer"><p>Editing a saved profile in Home Assistant</p>
      <button class="primary" data-profile="update" ${this._busy || this._uncertain || this._sleepEditing?"disabled":""}>Save profile</button></div>`;
  }

  _setProfileDraft(schedule) {
    this._baseline=schedule;
    this._draft=nativeDraft(schedule.days);
    this._geoDraft=this._geoValues(schedule.geofence_settings);
    this._sleepEditing=false;this._sleepChanged=false;this._sleepDraft={};
    this._manualWeek=false;this._newDraft=false;this._targets.clear();
    this._targetMode=null;this._enabledReview=null;this._conversionConfirmed=false;
    this._pendingImport=null;this._review=false;this._reviewedRequest=null;
    this._pane="device";
  }

  _returnFromProfile() {
    const editing=this._editingProfile;
    if(!editing)return;
    this._editingProfile=null;
    this._setProfileDraft(editing.live);
    this._day=editing.day;
    this._weekSelection=editing.selection;
  }

  _profileChanges() {
    const b=this._baseline;
    if(this._sleepEditing)throw new Error("Finish editing Sleep before saving the profile.");
    if(!firstDualSchedule(b) && this._targetMode && this._targetMode!==b.schedule_type)throw new Error("Profiles cannot change the schedule type.");
    if(!this.dirty)return {};
    if(!this.hot && b.schedule_type==="Geofence"){
      const geo=clone(this._geoDraft);
      if(!this._sleepChanged)delete geo.sleep;
      const {geofence}=makeModeRequest(this._selected,b,"Geofence",{},geo,true).service_data;
      return {geofence};
    }
    return {days:makeSaveRequest(this._selected,b,this._draft).service_data.days};
  }

  _profileComparison(after) {
    const before=this._baseline;
    const unit=before.temperature_unit==="Fahrenheit"?"°F":"°C";
    const pair=(title,left,right)=>`<div class="reviewday"><strong>${title}</strong><div class="reviewgrid">
      <div><span>Current schedule</span><pre>${esc(left)}</pre></div><div><span>Saved profile</span><pre>${esc(right)}</pre></div></div></div>`;
    if(!this.hot && before.schedule_type==="Geofence"){
      const describe=g=>{
        const sleep=g?.sleep;
        const night=sleep?`${shownTime(sleep.start_time)}–${shownTime(sleep.end_time)} · ${sleep.temperature} ${unit}`:g?.has_sleep?"Details unreported":"Off";
        const days=g?.has_sleep || sleep?"\n"+(g.sleep_days?.join(", ") || "Sleep days unreported"):"";
        return `Home ${g?.home_temperature ?? "—"} ${unit}\nAway ${g?.away_temperature ?? "—"} ${unit}\nSleep ${night}${days}`;
      };
      return pair("Geofencing",describe(before.geofence_settings),describe(after.geofence_settings))+
        "<p>Geofencing stays enabled. Phone and location settings stay in the official app.</p>"+
        '<p class="notice">Saved fan and room priority settings may replace newer app settings. A Sleep rule with unreported details may prevent applying this profile.</p>';
    }
    // Grouping labels are local to each response. Comparing labels across
    // snapshots could hide fan or priority changes. Show the complete week.
    const describe=rows=>rows?.length?[...rows].sort((a,b)=>a.time.localeCompare(b.time))
      .map(p=>shownTime(p.time)+" · "+(this.hot?p.state:before.dual_setpoints?
        p.period_type+" · "+dualTargets(p,before.temperature_unit):p.temperature+" "+unit)).join("\n"):"No periods";
    const midnight=schedule=>midnightValues(schedule.days,this.hot,schedule,{});
    const old=midnight(before), next=midnight(after);
    return `<p class="notice">${firstDualSchedule(before)?"Creates a timed schedule on this thermostat. ":""}Applies the full week, including empty days. ${this.hot?"Check overnight windows.":"Saved fan and room priority settings can replace newer app settings even when the temperatures look identical. Overnight settings can carry into the next day."}</p>`+
      DAYS.map((day,i)=>pair(day,describe(before.days?.[day]),describe(after.days?.[day]))+
        (old[i]?.value!==next[i]?.value?`<p class="sub">At midnight · ${esc(old[i]?.value ?? "Unspecified")} → ${esc(next[i]?.value ?? "Unspecified")}</p>`:"")).join("");
  }

  _profileDialog(operation,item,schedule) {
    const root=this.shadowRoot, b=this._baseline, nonce=this._nonce;
    const naming=["create","duplicate","rename"].includes(operation);
    const titles={create:"Save as profile",update:"Save profile changes",rename:"Rename profile",duplicate:"Duplicate profile",delete:"Delete profile",apply:"Review profile"};
    const labels={create:"Save profile",update:"Save changes",rename:"Rename",duplicate:"Duplicate",delete:"Delete profile",apply:"Apply profile"};
    const help={
      create:this.dirty?"Save this draft in Home Assistant and return to the device. The live schedule stays unchanged.":"Save a copy in Home Assistant for this device.",
      update:"Replace the saved profile with your edits. Automations using it will use the updated schedule.",
      rename:"Update any automations that refer to the old profile name.",
      duplicate:"Save a separate copy for this device.",
      delete:"This removes the saved copy permanently. The current device schedule stays unchanged. Check automations that use this name.",
      apply:"Review the schedule before sending it to Resideo. An identical schedule needs no write."
    };
    const dialog=document.createElement("dialog");
    dialog.className="profile-dialog";
    dialog.setAttribute("aria-label",titles[operation]);
    dialog.innerHTML=`<form><h2 tabindex="-1">${titles[operation]}</h2>
      <p class="sub">${esc(this._stateName(this._selected))}</p>
      ${item?`<h3>${esc(item.name)}</h3>`:""}<p>${help[operation]}</p>
      ${naming?`<label>Profile name<input name="profile" required autocomplete="off" placeholder="Cold weather" value="${operation==="rename"?esc(item.name):""}"></label>`:""}
      ${operation==="apply"?this._profileComparison(schedule):""}
      ${["create","update"].includes(operation) && this.dirty?
        this._reviewChanges(this.fullWeek?this._draft:changedDays(b.days,this._draft,b),true):""}
      <p role="alert"></p><div class="tools"><button type="button" data-profile-cancel>Cancel</button>
      <button type="submit" class="${operation==="delete"?"danger":"primary"}" data-profile-confirm>${labels[operation]}</button></div></form>`;
    const trigger=root.activeElement;
    dialog.querySelector("[data-profile-cancel]").onclick=()=>dialog.close();
    dialog.onclose=()=>{dialog.remove();trigger?.focus({preventScroll:true});};
    dialog.querySelector("form").onsubmit=e=>{
      e.preventDefault();
      if(!dialog.open || !dialog.isConnected || nonce!==this._nonce || b!==this._baseline)return;
      const name=dialog.querySelector("input")?.value.trim();
      if(naming && (!name || [...name].length>80 || /^(custom|unknown|unavailable)$/i.test(name))){
        dialog.querySelector('[role="alert"]').textContent="Choose a name of 1 to 80 characters. Custom, unknown and unavailable are reserved.";
        return;
      }
      dialog.close();
      void this._runProfile(operation,item,name);
    };
    root.querySelector("main").append(dialog);
    dialog.showModal();
    (dialog.querySelector("input") || dialog.querySelector("h2")).focus();
  }

  _openProfile(operation) {
    if(this._busy || this._uncertain || this._review || this._ownerMissing)return;
    const editing=this._editingProfile;
    const item=editing?.item || (operation==="create"?null:this._selectedProfile());
    if(operation!=="create" && !item)return;
    if(!["create","update"].includes(operation) && (this.dirty || this._sleepEditing || editing)){
      this._message="Finish editing this draft before switching profiles.";
      this._messageType="warning";this.render();return;
    }
    this._pendingImport=null;
    if(["edit","apply"].includes(operation))return this._runProfile("get",item,null,operation);
    this._profileDialog(operation,item);
  }

  async _runProfile(operation,item,name,next) {
    if(this._busy || this._uncertain || this._review || this._ownerMissing)return;
    const b=this._baseline, owner=this._owner, applying=operation==="apply";
    const nonce=++this._nonce;
    const current=()=>nonce===this._nonce && this._sameOwner(owner,this._owner) && !this._ownerMissing;
    this._pendingImport=null;this._busy=true;this._message="";this._messageType="";
    let preview;
    try{
      const data={operation};
      if(item)Object.assign(data,{profile:item.name,version:item.revision});
      if(name)data.new_name=name;
      if(operation==="create" || operation==="update")Object.assign(data,{expected_revision:b.revision},this._profileChanges());
      if(applying)data.expected_revision=b.revision;
      this.render();
      await this._confirmWriteTarget(owner);
      if(!current())return;
      if(applying){
        this._writePending=true;
        this._message="Checking the live schedule and applying changes if needed…";
        this.render();
      }
      const result=await this._call({type:"call_service",domain:"resideo_native",service:"manage_schedule_profile",
        target:{entity_id:this._selected},service_data:data,return_response:true});
      if(!current())return;
      if(applying){
        if(!result.revision || result.status==="readback_unconfirmed" || result.verification_status!=="verified" ||
           (result.write_accepted===false && result.write_skipped!==true)){
          throw new Error(result.message || "Resideo did not confirm this profile.");
        }
        this._writePending=false;
        this._setProfileDraft(clone(result));
        this._message=result.write_skipped?"The schedule already matches. No cloud write was needed.":"Profile applied and verified with Resideo.";
        this._messageType="success";
        return;
      }
      if(!Array.isArray(result.profiles?.items))throw new Error("Reload the schedule to refresh saved profiles.");
      const live=this._editingProfile?.live || b;
      live.profiles=clone(result.profiles);
      if(operation==="get"){
        const saved=result.schedule;
        if(!saved?.revision || (!this.hot && saved.schedule_type!==(firstDualSchedule(b)?"Timed":b.schedule_type)) ||
           saved.temperature_unit!==b.temperature_unit || !!saved.dual_setpoints!==!!b.dual_setpoints)
          throw new Error("The profile and current schedule must use the same schedule format and units.");
        if(next==="apply"){preview=saved;return;}
        this._editingProfile={item,live,day:this._day,selection:this._weekSelection};
        this._setProfileDraft(clone(saved));
        // Keep explicit single-day and subset choices when opening a local copy.
        this._pane=!this.hot && saved.schedule_type==="Geofence"?"geofence":"timed";
        this._targetMode=this._pane==="geofence"?"Geofence":null;
        return;
      }
      if(this._editingProfile)this._returnFromProfile();
      else if(operation==="create")this._setProfileDraft(live);
      this._profileName=operation==="delete"?null:name?.normalize() || item?.name;
      this._message=operation==="delete"?"Profile deleted. The device schedule is unchanged.":"Profile saved in Home Assistant. The device schedule is unchanged.";
      this._messageType="success";
    }catch(err){
      if(nonce!==this._nonce)return;
      this._message=String(err.message || err);this._messageType="error";
      if(this._writePending && !/no write was sent/i.test(this._message)){
        this._uncertain=true;
        this._message+=" Check the app and reload before applying another profile.";
      }
    }finally{
      if(nonce===this._nonce){
        this._writePending=false;this._busy=false;this.render();
        if(preview)this._profileDialog("apply",item,preview);
        else this.shadowRoot.querySelector(".status, .saved-profiles h2")?.scrollIntoView?.({block:"nearest"});
      }
    }
  }

  _deviceControlsHTML() {
    const b=this._baseline;
    const editing=this.dirty || this._busy || this._uncertain;
    const change=(action,label)=>`<button data-control="${action}" ${editing?"disabled":""}>${label}</button>`;
    const native=!this.hot && b.schedule_controls_supported && b.write_supported!==false;
    const on=b.schedule_enabled===true?"On":b.schedule_enabled===false?"Paused":"Unreported";
    return `<section class="panel schedule-tools"><div class="period-head"><h2>Schedule controls</h2>${native?`<span class="badge">Schedule ${on}</span>`:""}</div><div class="tools">
      ${native?change("geofence",b.schedule_type==="Geofence"?"Edit Geofencing &amp; Sleep":"Set up Geofencing"):""}
      ${native && b.schedule_type==="Geofence"?change("timed","Switch to timed schedule"):""}
      ${native && typeof b.schedule_enabled==="boolean"?change("status",b.schedule_enabled?"Pause schedule":"Resume schedule"):""}
      ${native && typeof b.schedule_enabled!=="boolean"?change("enable","Turn schedule on")+change("disable","Turn schedule off"):""}
      ${change("backup","Backups")}${change("settings","Account settings")}
      <button data-action="${this.dirty || this._uncertain?"discard":"load"}" ${this._busy?"disabled":""}>${this.dirty || this._uncertain?"Discard &amp; reload":"Reload from Resideo"}</button>
      </div>${b.write_supported===false?`<p class="desc">Read-only schedule. ${esc(b.read_only_reason || "This routine cannot be edited here.")}</p>`:""}</section>`;
  }

  _profileHTML() {
    const profile=this._baseline.geofence_settings;
    if (!profile) return '<section class="panel"><h2>Geofencing routine</h2><p>The device returned a profile the editor cannot display.</p></section>';
    const unit=this._baseline.temperature_unit==="Fahrenheit"?"°F":"°C";
    const rows=[["Home",profile.home_temperature],["Away",profile.away_temperature]].map(([label,temp])=>
      `<dt>${label}</dt><dd>${typeof temp==="number"?esc(temp)+" "+unit:"Unreported"}</dd>`);
    const sleep=profile.sleep;
    if(sleep)rows.push(`<dt>Sleep while home</dt><dd>${esc(sleep.temperature)} ${unit} · ${esc(shownTime(sleep.start_time))}–${esc(shownTime(sleep.end_time))}</dd>`);
    if(profile.has_sleep) {
      if(!sleep)rows.push("<dt>Sleep</dt><dd>Existing device profile</dd>");
      rows.push(`<dt>Sleep starts on</dt><dd>${esc(profile.sleep_days?.join(", ") || "Days unreported")}</dd>`);
    }
    return `<section class="panel"><h2>Geofencing routine</h2><dl class="profile-values">${rows.join("")}</dl><p class="desc">Phone location is configured in the Resideo app.</p></section>`;
  }

  _backupHTML() {
    const b=this._baseline, duplicates=duplicateClockDays(b.days);
    const incomplete=incompleteDualWeek(b);
    const canExport=!incomplete && !b.requires_conversion && !duplicates.length && Object.values(b.days || {}).some(periods=>periods.length);
    return `<section class="panel"><h2>Timed schedule backup</h2><p class="desc">Export the loaded cloud routine as JSON or import a backup into a local draft for review.</p>
      ${incomplete && b.schedule_type==="Timed"?'<p class="notice">Reload a complete seven-day schedule from Resideo before exporting a backup. A missing day could erase existing periods when restored.</p>':""}
      ${duplicates.length?`<p class="notice" data-duplicate-warning>Repeated start times on ${duplicates.join(", ")} prevent a restorable backup. Move or remove the duplicate periods in the weekly editor or Resideo app. Save and reload the schedule before exporting. You can download the current times and values for reference only. This file cannot be imported.</p>
      <button data-action="reference" ${this._busy?"disabled":""}>Download reference only</button>`:""}
      <div class="tools"><button data-action="export" ${!canExport || this._busy?"disabled":""}>Export cloud backup</button>
      <button data-action="import" ${b.write_supported===false || this._busy || this._uncertain?"disabled":""}>Import backup into draft</button>
      <input id="file" class="file" type="file" accept="application/json,.json"></div></section>`;
  }

  _accountHTML() {
    const entry=this._settingsEntry(), active=this._sidebarByEntry.get(entry);
    return `${this._optionsForm?this._optionsHTML():`<section class="panel"><h2>Account preferences</h2>
      <div class="tools"><button data-action="settings" ${this._busy || !this._hass?.callApi?"disabled":""}>Edit integration settings</button></div></section>`}
      <section class="panel"><h2>Home Assistant sidebar</h2><p class="desc">Show the scheduler shortcut when any account enables it.</p><div class="tools">
      <button data-action="sidebar" role="switch" aria-label="Add scheduler to sidebar" aria-checked="${active===true}" ${this._busy||this._optionsForm||!entry||!this._hass?.callApi?"disabled":""}>Add scheduler to sidebar · ${active===true?"On":active===false?"Off":"Check setting"}</button></div></section>`;
  }

  _dualManualRow(p,i,periods,disabled) {
    const b=this._baseline, unit=b.temperature_unit==="Fahrenheit"?"°F":"°C";
    const choices=availableTypes(b,periods.filter(row=>row!==p));
    const input=(key,label,limits)=>{
      const {increment,inputMin,inputMax,shown}=targetBounds(this,limits,p[key]);
      return `<label class="field"><span>${label} ${unit}</span>
        <input type="number" step="${increment}" min="${inputMin}" max="${inputMax}"
          value="${esc(shown)}" data-index="${i}" data-field="${key}"
          aria-label="Period ${i+1} ${label.toLowerCase()} temperature" ${disabled}></label>`;
    };
    return `<div class="period-row dual-row">
      <label class="field"><span>Period</span><select data-index="${i}" data-field="period_type" aria-label="Period ${i+1} name" ${disabled}>
        ${choices.map(type=>`<option ${type===p.period_type?"selected":""}>${esc(type)}</option>`).join("")}</select></label>
      <div class="field"><span>Start time</span>${timeSelects(p.time,b.time_step_minutes || 15,`data-index="${i}" data-field="time"`,`Period ${i+1} start time`,disabled)}</div>
      ${input("temperature","Heat",b.temperature_limits)}${input("cool_temperature","Cool",b.cool_temperature_limits)}
      <button class="delete danger" data-action="delete" data-index="${i}" aria-label="Remove period ${i+1}" ${disabled}>×</button></div>`;
  }
  _timedCreationHTML() {
    const b=this._baseline;
    const changed=changedDays(b.days,this._draft,b);
    const periods=this._draft[this._day] || [];
    const unit=b.temperature_unit==="Fahrenheit"?"°F":"°C";
    const disabled=this._busy || this._uncertain?"disabled":"";
    return `<div class="layout"><nav class="panel week" aria-label="Days">${DAYS.map(d=>`<button class="day ${d===this._day ? "active" : ""}" aria-pressed="${d===this._day}" data-day="${d}" ${disabled}><div class="day-head"><strong>${d}</strong>${this._newDraft || changed[d] ? `<span class="dot">Edited</span>` : ""}</div>${this._bar(this._draft[d])}<div class="summary">${esc(this._summary(this._draft[d]))}</div></button>`).join("")}</nav>
      <section class="panel"><div class="period-head"><div><h2>${this._day}</h2><p class="sub">${this.hot ? "On/Off transitions in 10-minute increments; each state lasts until the next transition." : "Temperature takes effect at each time until the next period."}</p></div><span class="badge">${periods.length} / ${b.max_periods_per_day || 6}</span></div>
      ${!periods.length ? `<p class="empty">No timed changes on this day. Add a period or copy another day.</p>` : ""}
      ${periods.map((p,i)=>b.dual_setpoints?this._dualManualRow(p,i,periods,disabled):`<div class="period-row"><span class="num">${i+1}</span><div class="field"><span>Start time</span>${timeSelects(p.time, b.time_step_minutes || (this.hot ? 10 : 15), `data-index="${i}" data-field="time"`, `Period ${i+1} start time`, disabled)}</div>${this.hot ? `<label class="field"><span>Hot water</span><select data-index="${i}" data-field="state" aria-label="Period ${i+1} state" ${disabled}><option value="">Choose…</option><option value="On" ${p.state==="On" ? "selected" : ""}>On</option><option value="Off" ${p.state==="Off" ? "selected" : ""}>Off</option></select></label>` : `<label class="field"><span>Temperature ${unit}</span><input type="number" step="${b.temperature_unit==="Fahrenheit" ? "1" : "0.5"}" ${typeof b.temperature_limits?.[0] === "number" ? `min="${esc(b.temperature_limits[0])}"` : ""} ${typeof b.temperature_limits?.[1] === "number" ? `max="${esc(b.temperature_limits[1])}"` : ""} value="${esc(shownTemperature(p.temperature,b.temperature_unit))}" data-index="${i}" data-field="temperature" aria-label="Period ${i+1} temperature" ${disabled}></label>`}<button class="delete danger" data-action="delete" data-index="${i}" aria-label="Remove period ${i+1}" ${disabled}>×</button></div>`).join("")}
      <button data-action="add" ${this._busy || this._uncertain || periods.length >= (b.max_periods_per_day || 6) || (b.dual_setpoints && !availableTypes(b,periods).length) ? "disabled" : ""}>+ Add period</button>
      <div class="copy"><h3>Copy ${this._day} to other days</h3><p>Replaces only the selected days in your draft. Review before saving.</p><div class="tools"><button class="small" data-action="weekdays" ${disabled}>Weekdays</button><button class="small" data-action="weekend" ${disabled}>Weekend</button><button class="small" data-action="all" ${disabled}>All other days</button></div><div class="checks">${DAYS.filter(d=>d!==this._day).map(d=>`<label><input type="checkbox" data-copy="${d}" ${this._targets.has(d) ? "checked" : ""} ${disabled}>${d.slice(0,3)}</label>`).join("")}</div><button data-action="copy" ${this._busy || this._uncertain || !this._targets.size ? "disabled" : ""}>Copy periods</button></div>
      </section></div>${this._editingProfile?this._profileFooter():`<div class="panel footer"><p>Changes are local until saved.<br>Saving updates the same cloud schedule used by the Resideo app.</p><button class="primary" data-action="review" ${!this.dirty || this._busy || this._uncertain ? "disabled" : ""}>Review & save</button></div>`}`;
  }
  _sleepCoverage() {
    const profile=this._baseline?.geofence_settings;
    const editing=this._sleepEditing || (this._sleepChanged && this._geoDraft?.sleep);
    if(!editing && (!profile?.has_sleep || this._geoDraft?.sleep===null))return "";
    const format=days=>days?.length===7 ? "Every day" : days?.join(", ") || "Days unreported";
    const current=Array.isArray(profile?.sleep_days) ? profile.sleep_days : null;
    const proposed=profile?.sleep_edit_days;
    if(editing && profile?.has_sleep && Array.isArray(proposed) && format(proposed)!==format(current)){
      return `<p class="notice" data-sleep-coverage>Current Sleep days: ${esc(format(current))}.<br>After saving, Sleep starts on: <strong>${esc(format(proposed))}</strong>.</p>`;
    }
    const label=profile?.has_sleep ? format(current) : "Every day";
    return `<p class="sub">Sleep starts on: ${esc(label)}</p>`;
  }
  _sleepHTML() {
    const b=this._baseline,sleep=this._geoDraft.sleep,existing=b.geofence_settings?.has_sleep && !Object.hasOwn(this._geoDraft,"sleep"),disabled=this._busy || this._uncertain?"disabled":"";
    if(this._sleepEditing)return `<section class="panel" role="group" aria-label="Sleep settings"><h3>Sleep settings</h3>${this._sleepCoverage()}<div class="toolbar">${[["start_time","Sleep start"],["end_time","Sleep end"]].map(([key,label])=>`<div class="field"><span>${label}</span>${timeSelects(this._sleepDraft[key], b.time_step_minutes || 15, `data-sleep="${key}"`, label, disabled)}</div>`).join("")}<label class="field"><span>Night temperature (${b.temperature_unit==="Fahrenheit"?"°F":"°C"})</span><input type="number" step="${b.temperature_unit==="Fahrenheit"?1:.5}" data-sleep="temperature" aria-label="Night temperature" value="${esc(this._sleepDraft.temperature)}" ${disabled}></label></div><p class="sub">Sleep can continue past midnight. It applies while you are home.</p><div class="tools"><button data-action="sleep-cancel" ${disabled}>Cancel sleep edit</button><button data-action="sleep-save" ${disabled}>Save sleep settings</button></div></section>`;
    const readOnly=b.geofence_settings?.sleep_edit_days===null;
    const description=sleep
      ? `<p>Sleep start ${esc(shownTime(sleep.start_time))} · Sleep end ${esc(shownTime(sleep.end_time))} · Heat to ${esc(sleep.temperature)}°</p>`
      : existing
        ? '<p class="sub">Existing sleep settings are preserved.</p>'
        : '<p class="sub">No sleep settings in this draft.</p>';
    const guidance=readOnly
      ? '<p class="notice">Resideo did not return an editable Sleep trigger. Use the Resideo app to edit Sleep. You can still change Home and Away here.</p>'
      : "";
    return `<section class="panel"><h3>Sleep settings</h3>${this._sleepCoverage()}${description}${guidance}
      <div class="tools"><button data-action="${sleep?"sleep-edit":"sleep-create"}" ${readOnly?"disabled":disabled}>${sleep?"Edit sleep settings":"Create Sleep Settings"}</button>${sleep || existing?`<button data-action="sleep-remove" ${disabled}>Remove sleep settings</button>`:""}</div></section>`;
  }
  _controlsHTML() {
    const b=this._baseline,disabled=this._busy || this._uncertain?"disabled":"",unit=b.temperature_unit==="Fahrenheit"?"°F":"°C";
    return `<section class="panel"><h2>Home and Away temperatures</h2><p class="desc">Phone geofencing is configured in the Resideo app.</p><div class="toolbar">
      ${[["home_temperature","Home"],["away_temperature","Away"]].map(([key,label])=>`<label class="field"><span>${label} temperature (${unit})</span><input type="number" step="${unit==="°F"?"1":"0.5"}" data-geo="${key}" aria-label="${label} geofence temperature" value="${esc(this._geoDraft[key])}" ${disabled}></label>`).join("")}</div></section>
      ${this._sleepHTML()}${this._editingProfile?this._profileFooter():`<div class="panel footer"><p>Review the profile before applying it to the thermostat.</p><button class="primary" data-action="review" ${this._busy || this._uncertain || this._sleepEditing?"disabled":""}>Review &amp; save</button></div>`}`;
  }
  _precisionNote(day) {
    if(this.hot || this._baseline.dual_setpoints)return "";
    const unit=this._baseline.temperature_unit, old=this._baseline.days?.[day] || [];
    const detail=[];
    for(const period of this._draft[day] || []){
      const previous=Number.isInteger(period.source_index) ? old[period.source_index] :
        old.find(p=>shownTime(p.time)===shownTime(period.time));
      const priorPrecision=this._baseline.precision_keys?.[day]?.[old.indexOf(previous)] || "";
      if(previous && previous.temperature===period.temperature && priorPrecision!==precisionKey(this._baseline,day,period)){
        detail.push(esc(shownTime(period.time))+" · The native setpoint changes at the same displayed temperature"+
          (period.temperature_source ? " using "+esc(period.temperature_source.day)+" row "+(period.temperature_source.index+1) : ""));
      }
      if(previous && Number.isFinite(previous.temperature) && Number.isFinite(period.temperature) &&
         previous.temperature!==period.temperature && shownTemperature(previous.temperature,unit)===shownTemperature(period.temperature,unit)){
        detail.push(`${esc(shownTime(period.time))} · ${esc(previous.temperature)} → ${esc(period.temperature)} ${unit==="Fahrenheit"?"°F":"°C"}`);
      }
    }
    return detail.length?`<p class="sub">Exact setpoint change: ${detail.join(" · ")}</p>`:"";
  }
  _periodSettingsNote(day,local=false) {
    const originals=this._baseline.days?.[day] || [];
    if(this._baseline.dual_setpoints) {
      const active=this._draft[day] || [];
      const removed=originals.filter(old=>!active.some(p=>p.period_type===old.period_type));
      return removed.length ? `<p class="notice">Periods to turn off · ${esc(removed.map(p=>p.period_type).join(", "))}</p>` : "";
    }
    const clocks=originals.map(p=>shownTime(p.time));
    const collisions=new Set(clocks.filter((t,i)=>clocks.indexOf(t)!==i));
    const repairs=[];
    originals.forEach((row,index)=>{
      if(!collisions.has(clocks[index]))return;
      const retained=this._draft[day]?.find(p=>p.source_index===index);
      const label="Original row "+(index+1)+" ("+this._summary([row])+")";
      repairs.push(label+(retained?" keeps its settings at "+shownTime(retained.time)+".":" and its settings will be removed from the request."));
    });
    const warning=repairs.length?'<p class="notice" data-duplicate-repair><strong>Duplicate times</strong><br>'+repairs.map(esc).join("<br>")+'</p>':"";
    if(this.hot || this._baseline.schedule_type!=="Timed")return warning;
    const removed=new Set(clocks.filter(t=>!collisions.has(t)));
    const fresh=[], kept=[];
    let moved=false;
    for(const period of this._draft[day] || []){
      const time=shownTime(period.time);
      const source=Object.hasOwn(period,"source_time")?shownTime(period.source_time):time;
      if(Number.isInteger(period.source_index) && collisions.has(source))continue;
      if(source && removed.delete(source)){
        if(source!==time)moved=true;
        kept.push(source===time?time:source+" → "+time);
      }else fresh.push(time);
    }
    if(!fresh.length && !removed.size && !moved)return warning;
    const notes=[];
    if(kept.length)notes.push(kept.join(", ")+" will keep any existing settings.");
    if(fresh.length)notes.push(fresh.join(", ")+" will start without saved settings in the request.");
    if(removed.size)notes.push("Settings for "+[...removed].join(", ")+" will be removed from the request.");
    if(fresh.length || removed.size)notes.push(local?"Check fan and room priority after applying this profile.":"Resideo may retain or assign settings. Check the result after saving.");
    return warning+'<p class="notice" data-period-settings><strong>Fan and room priority</strong><br>'+esc(notes.join(" "))+'</p>';
  }
  _reviewChanges(days,local=false) {
    const b=this._baseline;
    let content;
    if(this._enabledReview!==null) content=`<p class="notice">${this._enabledReview?"Turn this thermostat’s native schedule On.":"Turn this thermostat’s native schedule Off."} The saved routine is retained.</p>`;
    else if(this._targetMode==="Geofence") content=`<div class="reviewday"><strong>Geofence temperatures</strong><p>Home: ${esc(this._geoDraft.home_temperature)}° · Away: ${esc(this._geoDraft.away_temperature)}°</p><p class="sub">${this._geoDraft.sleep?`Sleep: ${esc(shownTime(this._geoDraft.sleep.start_time))} → ${esc(shownTime(this._geoDraft.sleep.end_time))}, ${esc(this._geoDraft.sleep.temperature)}°.`:Object.hasOwn(this._geoDraft,"sleep")?"Sleep settings will be removed.":b.geofence_settings?.has_sleep?"Existing sleep settings are preserved.":"No sleep period is added."} Phone geofencing continues to use the official app.</p>${this._sleepCoverage()}</div>`;
    else content=reviewScope(b.days,this._draft,days,this.hot,b.temperature_unit,b)+DAYS.filter(d=>Object.hasOwn(days,d)).map(d=>`<div class="reviewday"><strong>${d}</strong><div class="reviewgrid"><div><span>${local && this._editingProfile?"Saved profile":"Cloud before"}</span><pre>${esc(this._summary(b.days?.[d]))}</pre></div><div><span>Draft after</span><pre>${esc(this._summary(days[d]))}</pre></div></div>${this._precisionNote(d)}${this._periodSettingsNote(d,local)}${!days[d].length && b.days?.[d]?.length ? `<p class="notice">All periods on ${d} will be removed. ${this.hot || b.dual_setpoints?"Check the overnight effect on the following days.":"The remaining week keeps a weekday and a weekend day."}</p>` : ""}</div>`).join("");
    return content;
  }
  _reviewHTML() {
    const b = this._baseline, days = this.fullWeek ? this._draft : changedDays(b.days, this._draft, b);
    const changing=!!this._targetMode && this._targetMode!==b.schedule_type;
    let content=this._reviewChanges(days);
    if(changing && b.schedule_type==="Geofence" && this._targetMode==="Timed"){
      const kept=DAYS.flatMap(day=>{
        const times=(days[day] || []).filter(p=>p.source_time).map(p=>shownTime(p.time));
        return times.length ? [day+" "+times.join(", ")] : [];
      });
      const note=kept.length
        ? "These periods keep any stored fan and room priority settings. "+kept.join(" · ")+". Other periods start without those settings."
        : "This replacement week will not carry over fan or room priority settings from the inactive schedule.";
      content='<p class="notice" data-retained-settings>'+esc(note)+'</p>'+content;
    }
    const status=this._writePending?"Save requested. Waiting for confirmation from Resideo.":
      this._busy?"Checking the selected device before sending changes.":"Nothing has been sent yet.";
    return `<div class="review"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="review-title" tabindex="-1"><h2 id="review-title">Review cloud changes</h2><p class="explain" role="status">${esc(this._stateName(this._selected))}${changing?` · ${esc(b.schedule_type)} → ${esc(this._targetMode)}`:""}. ${status}</p>${content}
      ${changing ? `<label class="confirm"><input id="confirm-conversion" type="checkbox" ${this._conversionConfirmed ? "checked" : ""} ${this._busy ? "disabled" : ""}><span>I confirm changing this thermostat to ${esc(this._targetMode)} scheduling.</span></label>` : ""}
      <p class="sub">The cloud revision is checked again before saving. Avoid editing in the app while this request is running.</p><div class="footer"><button data-action="close-review" ${this._busy ? "disabled" : ""}>Back to draft</button><button class="primary" data-action="save" ${this._busy || this._uncertain || this._ownerMissing || changing && !this._conversionConfirmed ? "disabled" : ""}>${this._busy ? "Saving…" : "Save to Resideo"}</button></div></section></div>`;
  }
  _chooseMode(mode) {
    if(this._busy || this._uncertain)return;
    if(this.dirty){this._message="Save or discard the draft before changing schedule type.";this._messageType="error";this.render();return;}
    if(mode===this._baseline.schedule_type && mode!=="Geofence")return;
    this._targetMode=mode;this._conversionConfirmed=false;
    if(mode==="Timed"){
      this._manualWeek=false;this._draft=orderedDays(nativeDraft(this._baseline.days));
      // Restoring an inactive week retains each original row, including after
      // a time edit. Newly entered, copied and imported periods start fresh.
      if(this._baseline.schedule_type==="Geofence"){
        for(const periods of Object.values(this._draft))for(const p of periods)p.source_time=p.time;
      }
      this._newDraft=true;
    }
    this._message=mode===this._baseline.schedule_type
      ? "Review your Geofencing changes before saving."
      : "Schedule type changed in your draft only. Review before saving.";
    this._messageType="";this.render();
  }
  async _openControl(action) {
    const b=this._baseline;
    if (!b?.revision || this._busy || this.dirty || this._uncertain || this._ownerMissing) return;
    if(action==="backup"){
      this._pane="backup";this._message="";this.render();
      this.shadowRoot.querySelector('[data-action="reference"]:not(:disabled),[data-action="export"]:not(:disabled),[data-action="import"]:not(:disabled)')?.focus();return;
    }
    if(action==="settings"){
      this._pane="settings";this._message="";this.render();await this._openOptions();
      this.shadowRoot.querySelector("[data-option]")?.focus();return;
    }
    if(b.write_supported===false)return;
    if(action==="create"){
      if(Object.values(b.days || {}).some(periods=>periods.length))return;
      const template=firstDualSchedule(b) && b.template_days;
      this._manualWeek=false;this._pane="create";this._draft=normalizedDays(template || {});this._newDraft=true;
      if(!this.hot && b.schedule_type!=="Timed")this._targetMode="Timed";
      this._message=template?"Resideo’s suggested week is loaded as a draft. You can edit it, save a local profile or review it before sending it to the thermostat.":
        b.dual_setpoints ? (needsCompleteWeek(b)?"":"Add at least one period to the week.") :
        this.hot?"Add an On and an Off for each window. Days without transitions can stay empty.":"Add periods to at least one weekday and one weekend day.";
      this._messageType="";this.render();this.shadowRoot.querySelector('[data-week-action="add"]')?.focus();return;
    }
    if(this.hot || !b.schedule_controls_supported)return;
    if(action==="geofence" || action==="timed"){
      this._pane=action;this._chooseMode(action==="geofence"?"Geofence":"Timed");this.render();
      this.shadowRoot.querySelector(action==="geofence"?"[data-geo]":"[data-day]")?.focus();return;
    }
    if(["status","enable","disable"].includes(action)){
      this._enabledReview=action==="status"?!b.schedule_enabled:action==="enable";
      try{this._beginReview();}
      catch(err){this._enabledReview=null;this._message=err.message;this._messageType="error";}
      this.render();this.shadowRoot.querySelector(".modal")?.focus();
    }
  }

  get hasPopupEdits() {
    if(!this._baseline?.revision)return false;
    const geoChanged=this._targetMode==="Geofence" &&
      JSON.stringify(this._geoDraft)!==JSON.stringify(this._geoValues(this._baseline.geofence_settings));
    const pendingSleep=this._sleepEditing && JSON.stringify(this._sleepDraft)!==
      JSON.stringify(this._geoDraft.sleep || {start_time:"",end_time:"",temperature:null});
    const lostSource=this._targetMode==="Timed" && this._baseline.schedule_type==="Geofence" &&
      DAYS.some(day=>this._draft[day]?.some(p=>(shownTime(p.source_time)!==shownTime(p.time) || Object.hasOwn(p,"temperature_source"))));
    return geoChanged || pendingSleep || lostSource || Object.keys(changedDays(this._baseline.days,this._draft,this._baseline)).length>0;
  }
  async _leaveView() {
    this._pendingImport=null;
    const from=this._pane, previous=this._selected;
    const generation=this._accountGeneration;
    if(this._optionsForm) await this._cancelOptions();
    if(generation!==this._accountGeneration)return;
    const picker=from==="device";
    if(this._editingProfile)this._returnFromProfile();
    if(picker){
      this._resetDevice();
      this._refreshCards();
    } else {
      this._pane="device"; this._draft=nativeDraft(this._baseline?.days);
      this._geoDraft=this._geoValues(this._baseline?.geofence_settings);this._sleepChanged=false;
      this._newDraft=false;this._sleepEditing=false;this._targetMode=null;this._enabledReview=null;
      this._leavePrompt=false;this._review=false;this._conversionConfirmed=false;this._targets.clear();
      if(!this._uncertain){this._message="";this._messageType="";}
    }
    this.render();
    const focus=picker?[...this.shadowRoot.querySelectorAll("[data-open]")].find(el=>el.dataset.open===previous):
      this.shadowRoot.querySelector('[data-control="'+from+'"]:not(:disabled)');
    (focus || this.shadowRoot.querySelector("h1"))?.focus();
  }
  _showLeavePrompt() {
    const root=this.shadowRoot;
    if(root.querySelector("dialog.leave-dialog"))return;
    const dialog=document.createElement("dialog");
    dialog.className="leave-dialog";dialog.setAttribute("aria-label","Discard unsaved changes?");
    const reloading=this._leavePrompt==="reload";
    dialog.innerHTML=`<h2>Discard unsaved changes?</h2><p>${reloading?"Load the latest schedule from Resideo.":"Leave this view and discard unapplied edits."}</p>
      <div class="tools"><button type="button" data-keep>Keep editing</button><button type="button" class="primary" data-leave>${reloading?"Discard and reload":"Discard and return"}</button></div>`;
    (root.querySelector("main") || root).append(dialog);
    const close=(restore)=>{
      this._leavePrompt=false;dialog.close();dialog.remove();
      if(restore)root.querySelector('[data-action="'+(reloading?"discard":"back")+'"]')?.focus();
    };
    dialog.querySelector("[data-keep]").onclick=()=>close(true);
    dialog.oncancel=e=>{e.preventDefault();e.stopPropagation();close(true);};
    dialog.querySelector("[data-leave]").onclick=()=>{
      close(false);
      if(reloading){void this.loadSchedule(true);}else{void this._leaveView();}
    };
    dialog.showModal();
  }
  _readOption(input) {
    // An empty or malformed number must never become an explicit zero.
    let value=input.value;
    if(input.type==="checkbox")value=input.checked;
    else if(input.type==="number")value=input.value.trim()===""?null:Number(input.value);
    this._optionsValues[input.dataset.option]=value;
  }
  async _onChange(e) {
    const t = e.target;
    if(t.hasAttribute?.("data-profile-picker") && !this._busy){this._profileName=t.value;this.render();this.shadowRoot.querySelector("[data-profile-picker]")?.focus({preventScroll:true});return;}
    if(t.id==="ids"){
      this._showIds=t.checked;this.shadowRoot.querySelector(".cards")?.classList.toggle("with-ids",t.checked);return;
    }
    if(t.dataset.geo && !this._busy)this._geoDraft[t.dataset.geo]=t.value.trim()===""?null:Number(t.value);
    if(t.dataset.option){this._readOption(t);return;}
    if (t.id === "file") {await this._importFile(t.files?.[0]); return;}
    if (t.id === "confirm-conversion") {this._conversionConfirmed=t.checked; this.render(); this.shadowRoot.getElementById("confirm-conversion")?.focus({preventScroll:true}); return;}
    if (t.dataset.copy) {t.checked ? this._targets.add(t.dataset.copy) : this._targets.delete(t.dataset.copy); this.render(); return;}
    if (t.dataset.field && !this._busy) this._updatePeriod(t);
    // Some native WebKit dropdowns dispatch change without input.
    if(t.dataset.sleep) this._updateSleep(t);
  }
  _updateSleep(t) {
    if (this._busy || !this._sleepEditing) return;
    this._sleepDraft[t.dataset.sleep] = t.dataset.sleep === "temperature"
      ? (t.value.trim() === "" ? null : Number(t.value))
      : fieldValue(t);
  }
  _updatePeriod(t) {
    if (this._busy || this._uncertain) return;
    const p = this._draft[this._day]?.[Number(t.dataset.index)]; if (!p) return;
    if (["temperature","cool_temperature"].includes(t.dataset.field)) {
      const value=t.value.trim()===""?null:Number(t.value);
      const key=t.dataset.field;
      if(value!==shownTemperature(p[key],this._baseline?.temperature_unit)){p[key]=value;delete p.temperature_source;}
    } else if(t.dataset.field==="period_type"){
      if(t.value!==p.period_type){
        p.period_type=t.value;
        this.render(); // Refresh the other menus to offer only unused periods.
        this.shadowRoot.querySelector('[data-field="period_type"][data-index="'+t.dataset.index+'"]')?.focus();
      }
      return;
    } else {p[t.dataset.field]=fieldValue(t);}
    // Update indicators without replacing the focused input while typing.
    this.shadowRoot.querySelectorAll("[data-draft-status]").forEach(el => {el.textContent = this.dirty ? "Unsaved draft" : "Cloud data loaded";});
    const review = this.shadowRoot.querySelector('[data-action="review"]'); if (review) review.disabled = this._busy || this._uncertain || !this.dirty;
    const load = this.shadowRoot.querySelector('[data-action="load"]'); if (load) load.disabled = this.dirty;
    const sidebar = this.shadowRoot.querySelector('[data-action="sidebar"]'); if (sidebar) sidebar.disabled = this.dirty || this._uncertain || !!this._optionsForm;
    const discard = this.shadowRoot.querySelector('[data-action="discard"]'); if (discard) discard.hidden = !this.dirty;
    const day = this.shadowRoot.querySelector(`[data-day="${this._day}"]`);
    if(day) {
      const summary = day.querySelector('.summary'); if(summary) summary.textContent=this._summary(this._draft[this._day]);
      day.querySelector('.bar')?.remove();
      const summaryEl=day.querySelector('.summary'); if(summaryEl) summaryEl.insertAdjacentHTML('beforebegin',this._bar(this._draft[this._day]));
      const head=day.querySelector('.day-head'); const dot=head?.querySelector('.dot');
      const changed=this._newDraft || changedDays(this._baseline.days,this._draft,this._baseline)[this._day];
      if(changed && !dot) head?.insertAdjacentHTML('beforeend','<span class="dot">Edited</span>');
      if(!changed) dot?.remove();
    }
  }

  async _onClick(e) {
    const button=e.target.closest("button"); if(!button || button.disabled) return;
    if(button.closest(".profile-dialog"))return;
    if(button.dataset.profile)return this._openProfile(button.dataset.profile);
    if(button.dataset.weekAction && handleWeekClick(this,button))return;
    if(button.dataset.open)return this._openDevice(button.dataset.open);
    if(button.dataset.control)return this._openControl(button.dataset.control);
    if(button.dataset.day) {this._day=button.dataset.day; this._weekSelection={days:[this._day]}; this._targets.clear(); this.render(); return;}
    const a=button.dataset.action;
    if(a==="manual-week" || a==="visual-week"){
      if(this._busy || this._uncertain)return;
      if(a==="visual-week"){
        const b=this._baseline, week=orderedDays(this._draft);
        const problem=validateScheduleDays(week,this.hot,b,true);
        if(problem){this._message=problem;this._messageType="error";this.render();return;}
        this._draft=week;
        // Keep manual edits scoped to the last day until the user selects more.
        this._weekSelection={days:[this._day]};
      }
      this._manualWeek=a==="manual-week";this._targets.clear();
      this._message="";this._messageType="";this.render();
      this.shadowRoot.querySelector('[data-day][aria-pressed="true"]')?.focus();
      return;
    }
    if(a==="menu") {this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:true,composed:true})); return;}
    if(a==="back"){
      if(this._busy)return;
      if(this.hasPopupEdits || this._optionsForm || this._sleepEditing || this._newDraft){
        this._leavePrompt="back";this._showLeavePrompt();return;
      }
      return this._leaveView();
    }
    if(a==="load") return this.loadSchedule();
    if(a==="discard") {
      if(!this.dirty)return this.loadSchedule(true);
      this._leavePrompt="reload";this._showLeavePrompt();return;
    }
    if(a==="entities") {this._loadedEntities=false; return this._fetchEntities();}
    if(a==="settings")return this._openOptions();
    if(a==="sidebar")return this._toggleSidebar();
    if(a==="settings-cancel")return this._cancelOptions();
    if(a==="settings-save")return this._saveOptions();
    if(["sleep-create","sleep-edit","sleep-save"].includes(a) && this._baseline?.geofence_settings?.sleep_edit_days===null)return;
    if(a==="sleep-create" || a==="sleep-edit"){this._sleepDraft=clone(this._geoDraft.sleep || {start_time:"",end_time:"",temperature:null});this._sleepEditing=true;this.render();return;}
    if(a==="sleep-cancel"){this._sleepEditing=false;this.render();return;}
    if(a==="sleep-remove"){this._sleepChanged=true;this._geoDraft.sleep=null;this._sleepEditing=false;this.render();return;}
    if(a==="sleep-save"){
      const problem=sleepDraftError(this._sleepDraft,this._baseline.temperature_limits || [],this._baseline.time_step_minutes || 15,this._baseline.geofence_settings?.sleep);
      if(problem){this._message=problem;this._messageType="error";}else{
        // Opening and accepting the same legacy settings must not create an
        // all-week trigger when the user only meant to change Home or Away.
        const original=this._baseline.geofence_settings?.sleep;
        const unchanged=original && original.temperature===this._sleepDraft.temperature &&
          ["start_time","end_time"].every(key=>shownTime(original[key])===shownTime(this._sleepDraft[key]));
        this._sleepChanged=!unchanged;
        this._geoDraft.sleep=clone(unchanged ? original : this._sleepDraft);
        this._sleepEditing=false;
        this._message=unchanged ? "Sleep settings are unchanged." : "Sleep settings saved in your draft. Review and save the profile to apply them.";
        this._messageType="";
      }
      this.render();return;
    }
    if(a==="add") {
      const rows=this._draft[this._day], b=this._baseline;
      if (b.dual_setpoints) {
        const [type]=availableTypes(b,rows);
        if (!type) return;
        rows.push({time:"",period_type:type,temperature:null,cool_temperature:null});
      } else rows.push(this.hot ? {time:"",state:""} : {time:"",temperature:null});
    }
    if(a==="delete") this._draft[this._day].splice(Number(button.dataset.index),1);
    if(["weekdays","weekend","all"].includes(a)) this._targets=new Set(DAYS.filter((d,i)=>d!==this._day && (a==="all" || a==="weekdays" && i<5 || a==="weekend" && i>=5)));
    if(a==="copy") {
      const problem=validateScheduleDays({[this._day]:this._draft[this._day]},this.hot,this._baseline);
      if(problem) {this._message=problem; this._messageType="error";} else {

        let copied=false;
        for(const d of this._targets){
          // Keep destination row identities when the precise values already match.
          const rows=copyDayValues(this,this._day,d,true);
          if(rows===this._draft[d])continue;
          this._draft[d]=clone(rows); copied=true;
        }
        this._targets.clear(); this._message=copied?"Updated the selected days that differed.":"Selected days already match. No changes made."; this._messageType="";
      }
    }
    if(a==="review") {
      try {this._beginReview();}
      catch(err) {this._message=err.message; this._messageType="error";}
    }
    if(a==="close-review") {this._review=false;this._enabledReview=null;}
    if(a==="save") return this.saveSchedule();
    if(a==="export" || a==="reference") {this._exportBackup(a==="reference"); return;}
    if(a==="import") {this.shadowRoot.getElementById("file").click(); return;}
    this.render();
    if(this._review) this.shadowRoot.querySelector(".modal")?.focus();
  }
  _buildRequest(confirmed) {
    if(this._editingProfile)throw new Error("Use Save profile to update this local copy.");
    const owner=this._cards.find(c=>c.id===this._selected);
    if(!this._sameOwner(this._owner,owner) || this._ownerMissing || owner.supported===false || !owner.available)throw new Error("Reload the selected device before saving.");
    if(this._uncertain)throw new Error("Check the app and reload before sending another write.");
    if(this._sleepEditing)throw new Error("Save or cancel the sleep settings before reviewing the profile.");
    if(this._enabledReview!==null)return makeEnabledRequest(this._selected,this._baseline,this._enabledReview);
    if(firstDualSchedule(this._baseline) && this._targetMode==="Timed"){
      if(!confirmed)throw new Error("Confirm creating the timed schedule before saving.");
      return makeSaveRequest(this._selected,this._baseline,this._draft);
    }
    if(this._targetMode && (this._targetMode==="Geofence" || this._targetMode!==this._baseline.schedule_type)){
      const profile={...this._geoDraft};
      if(!this._sleepChanged)delete profile.sleep;
      return makeModeRequest(this._selected,this._baseline,this._targetMode,this._draft,profile,confirmed || this._targetMode===this._baseline.schedule_type);
    }
    return makeSaveRequest(this._selected,this._baseline,this._draft,confirmed);
  }
  _beginReview() {
    this._pendingImport=null;
    this._conversionConfirmed=false;
    this._reviewedRequest=JSON.stringify(this._buildRequest(true));
    this._review=true;
    this._message="";
  }
  async saveSchedule() {
    if(this._busy) return;
    let request;
    try {
      request=this._buildRequest(this._conversionConfirmed);
      if(!this._review || this._reviewedRequest!==JSON.stringify(request)){
        throw new Error("The draft has changed. Review it again before saving.");
      }
      // Send a detached snapshot even if a field changes during the device check.
      request=JSON.parse(this._reviewedRequest);
    } catch(err) {
      this._message=err.message; this._messageType="error"; this._review=false;
      this._conversionConfirmed=false; this._enabledReview=null; this.render(); return;
    }
    const nonce=++this._nonce, owner=this._owner; this._busy=true; this.render();
    try {
      await this._confirmWriteTarget(owner);
      if(nonce!==this._nonce || !this._sameOwner(owner,this._owner))return;
      this._writePending=true;this.render();
      if(nonce!==this._nonce)return;
      const result=await this._call(request);
      if(nonce!==this._nonce) return;
      if(result.status==="readback_unconfirmed") {
        this._uncertain=true;this._review=false;this._enabledReview=null;
        this._message=`${result.message}\n${result.mismatched_days?.length?`Not yet confirmed: ${result.mismatched_days.join(", ")}. `:""}Your draft is retained. Discard & reload after checking the app.`;
        this._messageType="warning";return;
      }
      if(!result.revision || result.status==="unrecognized_response" || result.verification_status!=="verified" || result.write_accepted===false) throw new Error("No confirmed schedule readback. Check the app and load again before retrying.");
      this._baseline=clone(result); this._draft=nativeDraft(result.days); this._newDraft=false;
      this._targetMode=null;this._enabledReview=null;this._geoDraft=this._geoValues(result.geofence_settings);this._sleepEditing=false;this._sleepChanged=false;this._pane="device";
      this._review=false; this._conversionConfirmed=false; this._message=result.schedule_content_refreshed===false?result.message:"Saved to Resideo and read back successfully. Refresh the schedule in the official app to confirm."; this._messageType=result.schedule_content_refreshed===false?"warning":"success";
      // A verified mode save synchronously closes and detaches the popup.
      this._writePending=false;
      if(this._config?.dialog && result.verification_status==="verified")this.dispatchEvent(new CustomEvent("resideo-mode-saved",{bubbles:true,composed:true,detail:{mode:result.schedule_type}}));
    } catch(err) {if(nonce===this._nonce) {this._review=false;this._enabledReview=null;
      const reason=String(err.message || err);
      const rejected=/no write was sent|rejected the command \(HTTP 4\d\d\)/i.test(reason);
      this._unsentDraft=this._ownerMissing && !this._writePending && this._sameOwner(owner,this._owner);
      this._conversionConfirmed=false;
      this._uncertain=!rejected;
      this._message=rejected?`${reason}\nYour draft is retained. Correct the input or reload the cloud schedule.`:
        `${reason}\nDelivery could not be confirmed. Your draft is retained. Check the app and reload before another write.`;
      this._messageType="error";}}
    finally {if(nonce===this._nonce) {this._writePending=false; this._busy=false; this.render();}}
  }
  _exportBackup(reference=false) {
    const b=this._baseline;
    if(this._busy || !b?.days || !Object.values(b.days).some(periods=>periods.length))return;
    const duplicates=duplicateClockDays(b.days);
    if(reference ? !duplicates.length : b.requires_conversion || duplicates.length || incompleteDualWeek(b))return;
    const data={format:reference?"resideo-native-reference-v1":"resideo-native-schedule-v1",schedule_kind:this.hot ? "hot_water" : b.dual_setpoints ? "heat_cool" : "heating",temperature_unit:b.temperature_unit, schedule_type:b.schedule_type,days:orderedDays(publicWeek(b.days)),exported_at:new Date().toISOString()};
    const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
    const a=document.createElement("a"); a.href=url; a.download=`resideo-${data.schedule_kind}-${reference?"reference-only":"schedule"}.json`; a.click(); setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  async _importFile(file) {
    // Ignore late results and failures from a previous import or editor view.
    const token=this._pendingImport=Symbol();
    const entity=this._selected, baseline=this._baseline, draft=this._draft;
    const pane=this._pane, nonce=this._nonce, mode=this._targetMode;
    const current=()=>this._pendingImport===token && this._nonce===nonce &&
      this._selected===entity && this._baseline===baseline && this._draft===draft &&
      this._pane===pane && this._targetMode===mode && !this._ownerMissing &&
      !this._busy && !this._uncertain && !this._review && !this._writePending;
    if(!file || !baseline?.revision || baseline.write_supported===false || !current())return;
    try {
      if(this._targetMode==="Geofence")throw new Error("Choose a Timed draft before importing a timed backup.");
      if(file.size>100000) throw new Error("Backup is too large (maximum 100 KB).");
      const text=await file.text();
      if(!current())return;
      const data=JSON.parse(text);
      if(data.format==="resideo-native-reference-v1")throw new Error("This reference file cannot be imported. Repair the repeated start times and export a new cloud backup.");
      if(data.format!=="resideo-native-schedule-v1" || data.schedule_kind!==(this.hot ? "hot_water" : baseline.dual_setpoints ? "heat_cool" : "heating")) throw new Error("Choose an editor backup for this type of device.");
      if(!this.hot && data.temperature_unit!==this._baseline.temperature_unit) throw new Error("Backup temperature unit differs from this thermostat.");
      const step=baseline.time_step_minutes || (this.hot?10:15), max=baseline.max_periods_per_day || 6;
      // Normalization fills missing days with empty lists. Only an explicit
      // empty list in a backup may clear that day during a reviewed restore.
      if(!hasAllDays(data.days))throw new Error("Backup must include all seven days. Use an empty list for a day without periods.");
      const inputDays=orderedDays(data.days);
      const originals=baseline.days;
      const invalid=validateScheduleDays(inputDays,this.hot,baseline,false,false);
      if(invalid)throw new Error(invalid);
      const week=normalizedDays(inputDays);
      const issue=validateScheduleDays(week,this.hot,baseline,true,false) ||
        (this.hot?hotWaterWeekError(week,max,step,baseline.days):heatingWeekError(week,baseline));
      if(issue)throw new Error(issue);
      if(this.hot && this.fullWeek && !Object.values(week).some(periods=>periods.length))throw new Error("Add at least one hot-water On/Off window to the week.");
      if(!baseline.dual_setpoints && (this.hot || baseline.schedule_type!=="Geofence")){
        // Portable backups contain no period identity. Exact destination
        // clocks already match by day. Mark every other row as new so the
        // legacy API cannot infer a move from a deleted period.
        for(const day of DAYS){
          const originalTimes=(originals?.[day] || []).map(p=>shownTime(p.time));
          const clocks=new Set(originalTimes);
          for(const period of week[day]){
            if(originalTimes.filter(t=>t===period.time).length>1){
              throw new Error(day+" has several original rows at "+period.time+". Move or remove duplicate rows in the weekly editor and save before importing.");
            }
            if(!clocks.has(period.time))period.source_time=null;
          }
        }
      }
      this._manualWeek=false; this._draft=week; this._newDraft=this.fullWeek; this._pane=this._newDraft?"create":"device";
      this._conversionConfirmed=false; this._reviewedRequest=null;
      this._message="Backup imported into draft only. Review before saving to this device."; this._messageType="";
      if(!this.hot && this.fullWeek && baseline.schedule_type!=="Timed")this._targetMode="Timed";
    } catch(err) {
      if(!current())return;
      this._message=err.message || String(err); this._messageType="error";
    } finally {
      if(this._pendingImport===token)this._pendingImport=null;
    }
    this.render();
  }
  _settingsEntry() {
    if(this._entryFilter)return this._entryFilter;
    if(this._entryByEntity.get(this._selected))return this._entryByEntity.get(this._selected);
    const ids=[...new Set([...this._entryByEntity.values()].filter(Boolean))];return ids.length===1?ids[0]:null;
  }
  _resetOptions() {
    this._accountGeneration++;
    const form=this._optionsForm;
    this._optionsForm=null;this._optionsContext=null;this._optionsValues={};
    if(form?.flow_id && this._hass?.callApi)void this._deleteFlow(this._hass,form);
  }
  async _deleteFlow(hass, flow) {
    if(flow?.flow_id)await hass.callApi("DELETE",`config/config_entries/options/flow/${flow.flow_id}`).catch(()=>{});
  }
  _currentAccount(context) {
    return context.generation===this._accountGeneration && context.entry===this._settingsEntry();
  }
  async _getOptions(context) {
    const {hass,entry}=context;
    const flow=await hass.callApi("POST","config/config_entries/options/flow",{handler:entry});
    const fields=Object.fromEntries((flow.data_schema || []).map(field=>[field.name,field]));
    const names=["poll_interval","default_hold","show_schedule_sidebar"];
    // Older HA installations expose only the original fields. Retain the
    // grace setting in both full saves and sidebar-only writes if advertised.
    if(Object.hasOwn(fields,"offline_grace_period"))names.push("offline_grace_period");
    if(Object.hasOwn(fields,"dhw_identity_diagnostics"))names.push("dhw_identity_diagnostics");
    if(flow.type!=="form" || !flow.flow_id || Object.keys(fields).some(k=>!names.includes(k)) || names.some(k=>!Object.hasOwn(fields,k))){
      await this._deleteFlow(hass,flow);
      throw new Error("Integration settings differ from this editor. Reload after updating the integration.");
    }
    return {flow,values:Object.fromEntries(names.map(k=>[k,fields[k].default]))};
  }
  async _toggleSidebar() {
    const entry=this._settingsEntry();
    if(!entry || this._busy || this._optionsForm || this.dirty || this._uncertain || !this._hass?.callApi)return;
    const context={entry,generation:this._accountGeneration,hass:this._hass};
    this._busy=true;this.render();
    let flow;
    try{
      const options=await this._getOptions(context);flow=options.flow;
      if(!this._currentAccount(context))return;
      const enabled=!options.values.show_schedule_sidebar;
      const result=await context.hass.callApi("POST",`config/config_entries/options/flow/${flow.flow_id}`,{...options.values,show_schedule_sidebar:enabled});
      if(result.type!=="create_entry")throw new Error("Home Assistant did not accept the sidebar setting.");
      flow=null;
      if(!this._currentAccount(context))return;
      this._sidebarByEntry.set(entry,enabled);
      this._message=enabled?"Scheduler added to the sidebar.":"Sidebar shortcut disabled for this account. It remains visible if another account has it enabled.";this._messageType="success";
    }catch(err){
      if(this._currentAccount(context)){this._message=`Could not change the sidebar setting: ${err.message || err}`;this._messageType="error";}
    }finally{
      if(flow)await this._deleteFlow(context.hass,flow);
      if(this._currentAccount(context)){this._busy=false;this.render();}
    }
  }
  async _openOptions() {
    if(this._busy || this._optionsForm || this.dirty)return;
    const entry=this._settingsEntry();
    if(!entry || !this._hass?.callApi){this._message="Choose a device from the account whose settings you want to edit.";this._messageType="error";this.render();return;}
    const context={entry,generation:this._accountGeneration,hass:this._hass};
    this._busy=true;this.render();
    try{
      const {flow,values}=await this._getOptions(context);
      if(!this._currentAccount(context)){await this._deleteFlow(context.hass,flow);return;}
      this._optionsValues=values;this._optionsForm=flow;this._optionsContext=context;
      this._sidebarByEntry.set(entry,values.show_schedule_sidebar===true);
    }catch(err){
      if(this._currentAccount(context)){this._message=err.message || String(err);this._messageType="error";}
    }finally{
      if(this._currentAccount(context)){this._busy=false;this.render();}
    }
  }
  _optionsHTML() {
    const v=this._optionsValues,disabled=this._busy?"disabled":"";
    const grace=Object.hasOwn(v,"offline_grace_period")?`<label class="field"><span>Offline grace period (seconds; 0 = disabled)</span><input type="number" min="0" max="300" step="1" data-option="offline_grace_period" aria-label="Offline grace period" value="${esc(v.offline_grace_period)}" ${disabled}><small>Retain the last known thermostat and hot-water states briefly, marked stale. Commands require a fresh connection.</small></label>`:"";
    const dhwDiagnostics=Object.hasOwn(v,"dhw_identity_diagnostics")?`<label class="confirm"><input type="checkbox" data-option="dhw_identity_diagnostics" ${v.dhw_identity_diagnostics?"checked":""} ${disabled}><span>Enable hot-water schedule identity diagnostics (optional; sanitized, cleared on reload)</span></label>`:"";
    return `<section class="panel"><h2>Integration settings</h2><div class="toolbar"><label class="field"><span>Refresh interval (seconds)</span><input type="number" min="30" max="600" step="1" data-option="poll_interval" aria-label="Refresh interval" value="${esc(v.poll_interval)}" ${disabled}></label>${grace}<label class="field"><span>Default hold for temperature changes</span><select data-option="default_hold" aria-label="Default hold" ${disabled}><option value="TemporaryHold" ${v.default_hold==="TemporaryHold"?"selected":""}>Until the next period</option><option value="PermanentHold" ${v.default_hold==="PermanentHold"?"selected":""}>Permanent hold</option></select></label></div><label class="confirm"><input type="checkbox" data-option="show_schedule_sidebar" ${v.show_schedule_sidebar?"checked":""} ${disabled}><span>Show Resideo schedules in the sidebar</span></label>${dhwDiagnostics}<div class="actions"><button data-action="settings-cancel" ${disabled}>Cancel settings</button><button class="primary" data-action="settings-save" ${disabled}>Save integration settings</button></div></section>`;
  }
  async _cancelOptions() {
    if(!this._optionsForm || this._busy)return;
    const form=this._optionsForm,context=this._optionsContext;
    this._optionsForm=null;this._optionsContext=null;this._optionsValues={};
    this._busy=true;this.render();
    await this._deleteFlow(context.hass,form);
    if(this._currentAccount(context)){this._busy=false;this.render();}
  }
  async _saveOptions() {
    const flow=this._optionsForm,context=this._optionsContext;
    if(!flow || !context || !this._currentAccount(context) || this._busy)return;
    const values=clone(this._optionsValues);
    if(!Number.isInteger(values.poll_interval) || values.poll_interval<30 || values.poll_interval>600 || !["TemporaryHold","PermanentHold"].includes(values.default_hold) || typeof values.show_schedule_sidebar!=="boolean"){this._message="Choose a refresh interval from 30 to 600 seconds and valid hold/sidebar settings.";this._messageType="error";this.render();return;}
    if(Object.hasOwn(values,"offline_grace_period") && (!Number.isInteger(values.offline_grace_period) || values.offline_grace_period<0 || values.offline_grace_period>300)){this._message="Choose an offline grace period from 0 to 300 seconds.";this._messageType="error";this.render();return;}
    if(Object.hasOwn(values,"dhw_identity_diagnostics") && typeof values.dhw_identity_diagnostics!=="boolean"){this._message="Choose a valid hot-water diagnostics setting.";this._messageType="error";this.render();return;}
    this._optionsForm=null;this._busy=true;this.render();
    try{
      const result=await context.hass.callApi("POST",`config/config_entries/options/flow/${flow.flow_id}`,values);
      if(!this._currentAccount(context)){if(result.type==="form")await this._deleteFlow(context.hass,result);return;}
      if(result.type!=="create_entry"){if(result.type==="form" && result.flow_id)this._optionsForm=result;throw new Error("Home Assistant did not accept these integration settings.");}
      this._optionsContext=null;this._optionsValues={};
      this._sidebarByEntry.set(context.entry,values.show_schedule_sidebar);
      this._message="Integration settings saved. Sidebar-only changes apply immediately; other changes reload the account.";this._messageType="success";
    }catch(err){
      if(this._currentAccount(context)){if(!this._optionsForm)this._optionsForm=flow;this._message=err.message || String(err);this._messageType="error";}
      else await this._deleteFlow(context.hass,flow);
    }finally{
      if(this._currentAccount(context)){this._busy=false;this.render();}
    }
  }

}
if(globalThis.customElements) {
  // A previously imported module may already own the legacy element name.
  // HA's sidebar uses this version's name so that old class cannot win.
  if(!customElements.get(PANEL_ELEMENT)) customElements.define(PANEL_ELEMENT,class extends ResideoScheduleEditor {});
  if(!customElements.get("resideo-schedule-panel")) customElements.define("resideo-schedule-panel",class extends ResideoScheduleEditor {});
  if(!customElements.get("resideo-schedule-card")) customElements.define("resideo-schedule-card",class extends ResideoScheduleEditor {});
  globalThis.customCards=globalThis.customCards || [];
  if(!globalThis.customCards.some(c=>c.type==="resideo-schedule-card")) globalThis.customCards.push({type:"resideo-schedule-card",name:"Resideo schedule editor",description:"Read, edit and create Resideo timed schedules."});
}
