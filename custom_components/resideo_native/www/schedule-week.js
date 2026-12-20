/* Resideo timed schedule UI. All edits are staged in the parent editor. */
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, char =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[char]));
const timeText = value => /^\d{2}:\d{2}(:00)?$/.test(value || "") ? value.slice(0, 5) : "";
const validTime = value => /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(value);
const minutes = time => Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5));
const maximum = editor => editor._baseline.max_periods_per_day || 6;
const grid = editor => editor.hot ? 10 : editor._baseline.time_step_minutes || 15;
const unit = editor => ({Celsius:"°C", Fahrenheit:"°F"}[editor._baseline.temperature_unit] || "");
const unitStep = editor => unit(editor) === "°F" ? 1 : 0.5;
const displayTemperature = (editor, value) =>
  Number.isFinite(value) ? Math.round(value / unitStep(editor)) * unitStep(editor) : null;
const rowsFor = (week, day) => Array.isArray(week?.[day]) ? week[day] : [];
const withoutSource = ({source_time, source_index, ...values}) => values;
const hasCollision = rows => new Set(rows.map(p=>timeText(p.time))).size!==rows.length;
const originalLabel = p => Number.isInteger(p?.source_index) ? "original row "+(p.source_index+1) : "";
const validLimits = limits => Array.isArray(limits) && limits.length === 2 &&
  limits.every(Number.isFinite) && limits[0] <= limits[1];
const dualLimits = b => validLimits(b.cool_temperature_limits) &&
  Number.isFinite(b.minimum_setpoint_gap) && b.minimum_setpoint_gap >= 0 &&
  Array.isArray(b.period_types) && b.period_types.length > 0;

export function dualPeriodError(b, p, rows) {
  if (!dualLimits(b)) return "Reload the thermostat to check its cooling limits.";
  if (!b.period_types.includes(p.period_type)) return "Choose a supported period.";
  if (rows.filter(row=>row?.period_type===p.period_type).length !== 1)
    return "Each named period can appear only once per day.";
  const [min,max] = b.cool_temperature_limits;
  if (!Number.isFinite(p.cool_temperature) || p.cool_temperature < min || p.cool_temperature > max)
    return "Enter a cooling temperature within the reported limits.";
  const gap = b.minimum_setpoint_gap;
  if (p.cool_temperature <= p.temperature || p.cool_temperature - p.temperature + 1e-6 < gap)
    return gap ? "Set cooling at least "+gap+"° above heating." : "Set cooling above heating.";
  return "";
}

function editable(editor) {
  const b = editor._baseline;
  return !!b?.revision && b.write_supported !== false && !editor._busy && !editor._uncertain &&
    (editor.hot || (!!unit(editor) && validLimits(b.temperature_limits) &&
      (!b.dual_setpoints || dualLimits(b))));
}

function dayEvents(week, day) {
  // Native responses can return periods in insertion order. Keep the source
  // index for edits while using clock order for pairing and presentation.
  return rowsFor(week, day).map((period,index) => ({day,period,index}))
    .sort((a,b) => timeText(a.period.time).localeCompare(timeText(b.period.time)));
}

function weekEvents(week) {
  return DAYS.flatMap(day => dayEvents(week,day));
}

function retainedStart(period, originals) {
  const time = timeText(period.time);
  if (Object.hasOwn(period,"source_time") && timeText(period.source_time)!==time) return false;
  return !!time && originals.some(old => timeText(old.time)===time && old.period_type===period.period_type);
}

function repeatedEvents(week) {
  const events = weekEvents(week);
  return events.filter(({period}, i) => ["On","Off"].includes(period.state) &&
    period.state === events[(i+events.length-1)%events.length].period.state);
}

// A grandfathered repeat can pass save validation but still makes automatic
// window pairing unsafe. Include both ends so Sunday/Monday repairs work too.
function malformedWaterEdges(week) {
  const events = weekEvents(week);
  const edges = [];
  events.forEach((event,i) => {
    const prior = events[(i+events.length-1)%events.length];
    const {time,state} = event.period;
    if (!validTime(timeText(time)) || !["On","Off"].includes(state) ||
        state === prior.period.state ||
        (event.day === prior.day && timeText(time) === timeText(prior.period.time))) {
      edges.push([prior.day,event.day]);
    }
  });
  return edges;
}

function sameWaterDay(rows, old) {
  return rows.length === old.length && rows.every((p,i) =>
    timeText(p.time) === timeText(old[i].time) && p.state === old[i].state);
}

export function hotWaterWeekError(week, maxPeriods = 6, timeStep = 10, baselineDays = null) {
  for (const day of DAYS) {
    const rows = rowsFor(week, day), originals = rowsFor(baselineDays, day);
    if (baselineDays && sameWaterDay(rows, originals)) continue;
    if (rows.filter(p => p.state === "On").length > 3) return day + " can contain up to three On windows.";
    if (rows.length > maxPeriods) return day + " exceeds the maximum of " + maxPeriods + " transitions.";
    let previous = "";
    for (const p of rows) {
      const t = timeText(p.time);
      if (!validTime(t) || (minutes(t) % timeStep !== 0 && !retainedStart(p,originals))) return day + " requires times on the " + timeStep + "-minute grid.";
      if (t <= previous) return day + " has duplicate or unordered transition times.";
      if (!["On", "Off"].includes(p.state)) return day + " has an unrecognized hot-water state.";
      previous = t;
    }
  }
  // Old routines can contain redundant transitions. Preserve them on unrelated
  // day edits, and allow the native transition to move without creating another.
  const legacy = repeatedEvents(baselineDays);
  for (const {day, period} of repeatedEvents(week)) {
    const original = Object.hasOwn(period,"source_time") ? timeText(period.source_time) : timeText(period.time);
    const repaired = Number.isInteger(period.source_index) &&
      !sameWaterDay(rowsFor(week,day),rowsFor(baselineDays,day));
    if (repaired || !legacy.some(e => e.day===day && timeText(e.period.time)===original && e.period.state===period.state)) {
      return day + " at " + timeText(period.time) + " repeats " + period.state +
        ". On and Off must alternate, including across midnight.";
    }
  }
  return "";
}

const style = `
.rw {--rw-accent:var(--primary-color,#92422d);--rw-tint:color-mix(in srgb,var(--rw-accent) 10%,var(--surface,var(--card-background-color,#fff)));color:var(--primary-text-color,#202724)}
.rw.hot {--rw-accent:var(--info-color,#335f74)}
.rw *,.rw-dialog *{box-sizing:border-box}.rw h2,.rw h3,.rw p,.rw dl,.rw dd,.rw-dialog h2,.rw-dialog p {margin:0}
.rw button,.rw-dialog button,.rw-dialog select,.rw-dialog input{font:inherit;color:inherit}
.rw button,.rw-dialog button,.rw-dialog select,.rw-dialog input[type=number]{border:1px solid var(--divider-color,#d7ded9);border-radius:8px;min-height:40px;padding:7px 12px;background:var(--card-background-color,#fff)}
.rw button,.rw-dialog button{cursor:pointer;font-size:.88rem;font-weight:600}.rw button:disabled,.rw-dialog button:disabled{opacity:.5;cursor:default}
.rw button:focus-visible,.rw-dialog :is(button,input,select):focus-visible{outline:3px solid var(--primary-color,#287394);outline-offset:3px}
.rw-days{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:6px;margin-bottom:16px}
.rw .rw-day {min-width:0;position:relative;padding:8px 2px;min-height:47px;font-weight:650;color:var(--secondary-text-color,#57615c)}
.rw .rw-day[aria-pressed=true]{color:var(--rw-accent);background:var(--rw-tint);border-color:var(--rw-accent)}
.rw-day.edited:after{content:'';position:absolute;top:5px;right:5px;border-radius:50%;width:5px;height:5px;background:var(--rw-accent)}
.rw-shortday{display:none}.rw-cols{display:grid;align-items:start;grid-template-columns:minmax(0,1.66fr) minmax(0,.92fr);gap:16px}
.rw-card,.rw-footer{min-width:0;border:1px solid var(--divider-color,#d7ded9);border-radius:17px;padding:clamp(14px,2.1vw,23px);background:var(--card-background-color,#fff)}
.rw-head,.rw-row,.rw-footer,.rw-actions,.rw-dialog-actions,.rw-metric {display:flex;align-items:center;justify-content:space-between;gap:10px}
.rw-head h2,.rw-dialog h2{font-size:1.45rem;font-weight:650;line-height:1.18;letter-spacing:-.04em}
.rw .rw-sub,.rw-dialog .rw-sub{color:var(--secondary-text-color,#57615c);font-size:.87rem;line-height:1.48;margin:6px 0}
.rw-periods{margin:18px 0 0;padding:0;list-style:none}.rw-row{min-height:58px;border-top:1px solid var(--divider-color,#d7ded9)}
.rw-row time,.rw-value{font-size:1.08rem;font-weight:620;font-variant-numeric:tabular-nums}.rw-leading{display:flex;align-items:center;gap:9px}
.rw-icon{width:17px;height:17px;flex-shrink:0;vertical-align:-3px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
.rw .rw-edit{width:39px;padding:0}.rw-head button,.rw-plain,.rw-primary,.rw-status{display:inline-flex;align-items:center;justify-content:center;gap:7px}
.rw-copy-row{display:flex;justify-content:flex-end;border-top:1px solid var(--divider-color,#d7ded9);padding-top:8px;margin-top:3px}
.rw button.rw-plain{color:var(--rw-accent);background:transparent;border-color:transparent}.rw .rw-primary,.rw-dialog .rw-primary{color:var(--text-primary-color,#fff);background:var(--rw-accent,var(--primary-color,#92422d));border-color:transparent}
.rw-graph{display:flex;align-items:flex-end;height:76px;margin-top:16px;border-bottom:1px solid var(--divider-color,#c4ccc6);background:repeating-linear-gradient(to top,transparent 0 24px,var(--divider-color,#e4e6e2) 25px 26px)}
.rw-seg{border-top:2px solid var(--rw-accent);border-right:1px solid var(--card-background-color,#fff);background:linear-gradient(to top,var(--rw-tint),color-mix(in srgb,var(--rw-accent) 25%,var(--card-background-color,#fff)))}
.rw-band{position:relative;height:100%}.rw-band .rw-seg{position:absolute;inset:auto 0 0;--rw-accent:var(--deep-orange-color,#c34b16)}
.rw-band .rw-cool{--rw-accent:var(--info-color,#287394)}
.rw.dual .rw-value{font-size:.94rem;text-align:right;text-wrap:balance}
.rw.dual .rw-leading{align-items:flex-start}.rw.dual .rw-leading small{display:block;color:var(--secondary-text-color,#57615c)}
.rw.dual .rw-edit{flex-shrink:0}.rw.dual .rw-metric{flex-wrap:wrap}
.rw-axis{display:flex;justify-content:space-between;font-size:.72rem;color:var(--secondary-text-color,#57615c);margin:4px 0 13px}.rw-metric{font-size:.86rem;border-top:1px solid var(--divider-color,#d7ded9);padding:7px 0}.rw-metric dt{color:var(--secondary-text-color,#57615c)}.rw-metric dd{font-weight:620}
.rw-side h3{font-size:1.15rem;letter-spacing:-.03em}.rw .rw-warning,.rw-dialog .rw-error{color:var(--error-color,#a32920);margin:9px 0;font-size:.87rem}
.rw-footer{margin:16px 0;flex-wrap:wrap;padding:14px 18px}.rw-status{font-size:.9rem;font-weight:590}.rw-footer .rw-actions{margin-left:auto;flex-wrap:wrap}
.rw-dialog{padding:21px;border:1px solid var(--divider-color,#d7ded9);border-radius:16px;width:min(460px,calc(100% - 24px));max-height:88vh;overflow:auto;background:var(--card-background-color,#fff);color:var(--primary-text-color,#202724);box-shadow:0 12px 50px #19211e40}
.rw-dialog::backdrop{background:#1b222375}.rw-dialog h2:focus{outline:none}.rw-dialog .rw-fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:17px 0}
.rw-dialog .rw-field{display:block;color:var(--secondary-text-color,#57615c);font-size:.8rem;margin-bottom:4px}
.rw-dialog .rw-pair{display:flex;align-items:center;gap:3px}.rw-dialog .rw-pair select{min-width:52px;flex:1;padding-left:4px;padding-right:2px}
.rw-dialog select,.rw-dialog input[type=number]{width:100%;padding:7px;min-height:42px}
.rw-dialog-actions{justify-content:flex-end;flex-wrap:wrap;margin-top:15px;padding-top:12px;border-top:1px solid var(--divider-color,#d7ded9)}
.rw-dialog button[data-remove]{margin-right:auto;color:var(--error-color,#a32920)}
.rw-checks,.rw-presets{display:flex;flex-wrap:wrap;gap:8px;margin:13px 0}.rw-checks label{display:flex;gap:8px;align-items:center;min-height:40px;padding-right:8px}.rw-checks input{width:16px;min-height:0;height:16px;accent-color:var(--primary-color,#92422d)}
.rw-toolbar,.rw-views{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
.rw-toolbar{justify-content:space-between;margin:0 0 12px}
.rw .rw-groups{grid-template-columns:repeat(auto-fit,minmax(min(100%,118px),1fr));gap:6px}
.rw .rw-groups .rw-day{padding:9px 12px}
.rw-views button[aria-pressed=true],.rw-selectors button[aria-pressed=true]{color:var(--rw-accent);background:var(--rw-tint);border-color:var(--rw-accent)}
.rw-head{flex-wrap:wrap}
.rw-scope{margin:12px 0}
.rw-selectors{display:grid;grid-template-columns:repeat(auto-fit,minmax(60px,1fr));gap:6px;margin-top:10px}
.rw-selectors button{width:100%;padding:5px 1px;font-variant-numeric:tabular-nums}
.rw-selectors button[aria-pressed=true]:disabled{opacity:1}
.rw-selectors button[data-week-action=only-day]{border:none;background:transparent;color:var(--rw-accent);font-size:.8rem}
@container resideo-schedule-editor (max-width:780px){.rw-longday{display:none}.rw-shortday{display:block}}
@container resideo-schedule-editor (max-width:620px){.rw-cols{grid-template-columns:minmax(0,1fr)}.rw-days{gap:3px}.rw .rw-day{font-size:.78rem;min-height:43px}.rw-card{padding:14px}}
@media(max-width:780px){.rw-longday{display:none}.rw-shortday{display:block}}
@media(max-width:620px){.rw-cols{grid-template-columns:minmax(0,1fr)}.rw-days{gap:3px}.rw .rw-day{font-size:.78rem;min-height:43px}}
@media(max-width:400px){.rw-dialog{padding:15px}.rw-dialog .rw-fields{grid-template-columns:1fr}}
`;

const paths = {
  clock:'<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2"/>',
  check:'<path d="m4 12 5 5L20 6"/>', plus:'<path d="M12 5v14M5 12h14"/>',
  edit:'<path d="m4 16 11-11 4 4L8 20l-5 1zM13 7l4 4"/>',
  arrow:'<path d="m9 6 6 6-6 6"/>',
  copy:'<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M15 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h3"/>'
};
function icon(name) {
  return '<svg class="rw-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24">'+paths[name]+'</svg>';
}

function valueLabel(editor, period) {
  if (!period) return "—";
  if (editor.hot) return ["On", "Off"].includes(period.state) ? period.state : "—";
  const show = value => {
    const shown = displayTemperature(editor, value);
    return shown == null ? "—" : shown + (unit(editor) ? " " + unit(editor) : "°");
  };
  return editor._baseline.dual_setpoints
    ? "Heat "+show(period.temperature)+" · Cool "+show(period.cool_temperature)
    : show(period.temperature);
}

function incoming(week,day) {
  const index = DAYS.indexOf(day);
  let carry;
  for (let n=1; n<=7 && !carry; n++) {
    carry = dayEvents(week, DAYS[(index+7-n)%7]).at(-1)?.period;
  }
  return carry;
}

function overview(editor, days) {
  // The same programmed transitions can start from different midnight
  // values. Show a separate chart for each distinct carry-in.
  const variants = new Map();
  for (const day of days) {
    const first = dayEvents(editor._draft,day)[0]?.period;
    const start = timeText(first?.time)==="00:00" ? first : incoming(editor._draft,day);
    const key = editor.hot ? start?.state : JSON.stringify([start?.temperature, start?.cool_temperature]);
    if (!variants.has(key)) variants.set(key,[]);
    variants.get(key).push(day);
  }
  return '<aside class="rw-card rw-side"><h3>Daily overview</h3>'+
    [...variants.values()].map(group=>chart(editor,group)).join("")+"</aside>";
}

function chart(editor,days) {
  const day = days[0], week = editor._draft, carry = incoming(week,day);
  const points = dayEvents(week, day).map(e => e.period).filter(p => validTime(timeText(p.time)))
    .map(p => ({start:minutes(timeText(p.time)), p}));
  if (carry && points[0]?.start !== 0) points.unshift({start:0, p:carry});
  const level = p => editor.hot ? (p.state === "On" ? 1 : p.state === "Off" ? 0 : null) : displayTemperature(editor,p.temperature);
  const dual = editor._baseline.dual_setpoints;
  const cool = p => displayTemperature(editor,p.cool_temperature);
  const heatLevels = points.map(({p}) => level(p));
  const coolLevels = dual ? points.map(({p}) => cool(p)) : [];
  const levels = [...heatLevels,...coolLevels];
  const complete = levels.length && levels.every(Number.isFinite);
  const low = editor.hot ? 0 : Math.min(...levels), high = editor.hot ? 1 : Math.max(...levels);
  let duration = 0;
  let graph = "";
  if (complete) points.forEach(({start,p},i) => {
    const length = Math.max(0, (points[i+1]?.start ?? 1440) - start);
    if (p.state === "On") duration += length;
    const height = value => low === high ? 55 : 15+72*(value-low)/(high-low);
    graph += dual ?
      '<span class="rw-band" style="width:'+length/14.4+'%"><span class="rw-seg rw-cool" style="height:'+height(cool(p))+'%"></span>'+
      '<span class="rw-seg" style="height:'+height(level(p))+'%"></span></span>' :
      '<span class="rw-seg" style="width:'+length/14.4+'%;height:'+height(level(p))+'%"></span>';
  });
  const range = values => {
    const min = Math.min(...values), max = Math.max(...values);
    return complete ? (min===max?min:min+"–"+max)+(unit(editor)?" "+unit(editor):"°") : "—";
  };
  const metric = editor.hot && complete ? Math.floor(duration/60)+" h"+(duration%60?" "+duration%60+" min":"") : range(heatLevels);
  return `<p class="rw-sub"><strong>${dayLabel(days)}</strong> · ${editor.hot?"Programmed hot-water state":dual?"Heat and cool targets":"Scheduled temperature"} · 24 hours</p>
  <div class="rw-graph" aria-hidden="true">${graph}</div><div class="rw-axis" aria-hidden="true"><span>00:00</span><span>12:00</span><span>24:00</span></div>
  <dl><div class="rw-metric"><dt>${editor.hot?"Scheduled on":dual?"Heating range":"Temperature range"}</dt><dd>${escapeHTML(metric)}</dd></div>
  ${dual?`<div class="rw-metric"><dt>Cooling range</dt><dd>${escapeHTML(range(coolLevels))}</dd></div>`:""}
  <div class="rw-metric"><dt>At midnight</dt><dd>${escapeHTML(valueLabel(editor,points[0]?.start===0?points[0].p:null))}</dd></div></dl>`;
}

// Resolve each row against its own native day before sorting. Display rounding,
// insertion order and previous edits must never transfer another day's settings.
export function retainedKey(base, day, period, settingsOnly = false) {
  if (period.source_time === null || (base.requires_conversion && !period.source_time)) return "";
  const originals = rowsFor(base.days, day);
  if (base.dual_setpoints) {
    // US Jasper keeps native settings by named period, even when the time moves.
    if (base.schedule_type==="None") return ""; // Initial template has no device settings.
    const index = originals.findIndex(p=>p.period_type===period.period_type);
    return base.grouping_keys?.[day]?.[index] ?? [day,period.period_type];
  }
  const source = timeText(period.source_time ?? period.time);
  const matches = originals.flatMap((p,i) => timeText(p.time) === source ? [i] : []);
  if (!matches.length && !period.source_time && !Object.hasOwn(period,"source_index")) return "";
  const i = Object.hasOwn(period,"source_index") ? period.source_index : matches.length===1 ? matches[0] : -1;
  if (!matches.includes(i)) return [day,source,"ambiguous",i];
  const keys = base.grouping_keys?.[day];
  if (Array.isArray(keys) && keys.length === originals.length && typeof keys[i] === "string") {
    const key = keys[i];
    const settings = base.settings_keys?.[key];
    // Only the original exact temperature keeps its native precision.
    // Older responses have no separate settings key. Keep the stricter key.
    if ((settingsOnly || period.temperature !== originals[i].temperature) && typeof settings === "string") return settings;
    return key;
  }
  // A response without reliable metadata cannot prove that two days match.
  return [day,source,i];
}

// The temperature may come from another day. Fan and room settings always
// resolve independently against the destination row through retainedKey.
function temperatureOrigin(base,day,p) {
  if (Object.hasOwn(p,"temperature_source")) return p.temperature_source;
  if (p.source_time===null || (base.requires_conversion && !p.source_time)) return null;
  const rows=rowsFor(base.days,day), clock=timeText(p.source_time ?? p.time);
  const index=p.source_index ?? rows.findIndex(row=>timeText(row.time)===clock);
  return rows[index]?.temperature===p.temperature && timeText(rows[index]?.time)===clock ? {day,index} : null;
}

export function precisionKey(base,day,p) {
  if (!base.precision_keys) return "";
  const origin=temperatureOrigin(base,day,p);
  return origin ? base.precision_keys[origin.day]?.[origin.index] || "" : "";
}

function signature(editor, week, day, settings) {
  const base=editor._baseline;
  return JSON.stringify(dayEvents(week,day).map(({period:p,index}) => [
    timeText(p.time), editor.hot ? p.state : p.temperature, p.cool_temperature, p.period_type,
    week===base.days ? base.precision_keys?.[day]?.[index] || "" : precisionKey(base,day,p),
    settings ? retainedKey(base,day,p,!!base.precision_keys) : null
  ]));
}

export function weekGroups(editor) {
  if (editor._individualDays || editor._baseline.write_supported === false) return DAYS.map(d=>[d]);
  const groups = new Map();
  for (const day of DAYS) {
    // A malformed day with missing or duplicate clocks cannot be matched
    // safely across different row orders. Keep its individual repair path.
    const clocks = rowsFor(editor._draft,day).map(p=>timeText(p.time));
    const ambiguous = clocks.some(t=>!validTime(t)) || new Set(clocks).size!==clocks.length;
    const key = ambiguous ? day : signature(editor,editor._draft,day,true);
    if (!groups.has(key)) groups.set(key,[]);
    groups.get(key).push(day);
  }
  return [...groups.values()];
}

function selection(editor, groups = weekGroups(editor)) {
  const group = groups.find(g=>g.includes(editor._day)) || groups[0];
  // _resetDevice clears this choice when the device or account changes.
  // A new draft or verified readback for the same device must not widen it.
  const saved = editor._weekSelection?.days;
  if (!saved) return {group,days:group};
  const subset = group.filter(d=>saved.includes(d));
  return {group,days:subset.includes(editor._day) ? subset : [group[0]]};
}

function selectDays(editor, days) {
  editor._day = days[0];
  editor._weekSelection = {days};
}

function dayLabel(days) {
  if (days.length === 7) return "Every day";
  if (days.length === 1) return days[0];
  if (DAYS.indexOf(days.at(-1))-DAYS.indexOf(days[0]) === days.length-1)
    return days[0].slice(0,3)+"–"+days.at(-1).slice(0,3);
  return days.map(d=>d.slice(0,3)).join(", ");
}

function weekNavigation(editor, groups, group, changed) {
  const individual = editor._individualDays || editor._baseline.write_supported === false;
  const disabled = editor._busy ? "disabled" : "";
  const views = editor._baseline.write_supported === false ? "" : `<div class="rw-toolbar">
    <strong>Weekly schedule</strong><div class="rw-views" role="group" aria-label="Week view">
      <button type="button" data-week-action="grouped" aria-pressed="${!individual}" ${disabled}>Group matching days</button>
      <button type="button" data-week-action="individual" aria-pressed="${!!individual}" ${disabled}>Individual days</button>
    </div></div>`;
  return views+`<nav class="rw-days ${individual?"":"rw-groups"}" aria-label="Choose schedule days">${groups.map(g=>{
    const edited = g.some(d=>changed.includes(d));
    const label = individual ? `<span class="rw-longday">${g[0]}</span><span class="rw-shortday">${g[0].slice(0,3)}</span>` : dayLabel(g);
    return `<button type="button" class="rw-day ${edited?"edited":""}" aria-label="${g.join(", ")}${edited?", edited":""}" aria-pressed="${g===group}" data-day="${g[0]}" data-week-action="day" ${disabled}>${label}</button>`;
  }).join("")}</nav>`;
}

function daySelectors(group, days, canEdit) {
  if (group.length < 2) return "";
  return `<div class="rw-scope" role="group" aria-label="Days to edit">
    <p class="rw-sub">Choose the days to edit together, or select Only for one day. Matching days regroup automatically. Select the group above to edit them all.</p>
    <div class="rw-selectors">${group.map(d=>`<div>
      <button type="button" data-week-action="toggle-day" data-target="${d}" aria-label="Include ${d}" aria-pressed="${days.includes(d)}" ${!canEdit || (days.length===1 && days.includes(d))?"disabled":""}>${days.includes(d)?"✓ ":""}${d.slice(0,3)}</button>
      <button type="button" data-week-action="only-day" data-target="${d}" aria-label="Edit only ${d}" ${canEdit?"":"disabled"}>Only</button>
    </div>`).join("")}</div></div>`;
}

export function renderWeek(editor) {
  const groups = weekGroups(editor), {group,days} = selection(editor,groups);
  // If a refresh splits a selected group, keep only the still-matching
  // days. A later merge must not silently reselect the dropped days.
  if (editor._weekSelection && !editor._individualDays && editor._baseline.write_supported !== false &&
      editor._weekSelection.days.length !== days.length) selectDays(editor,days);
  const day = group.includes(editor._day) ? editor._day : days[0];
  const rows = rowsFor(editor._draft, day), hot = editor.hot;
  const changed = DAYS.filter(d => signature(editor,editor._baseline.days,d,false) !== signature(editor,editor._draft,d,false));
  const canEdit = editable(editor);
  const readonly = editor._baseline.write_supported === false;
  const full = rows.length >= maximum(editor) || (hot && rows.filter(p=>p.state==="On").length >= 3) ||
    (editor._baseline.dual_setpoints && !availableTypes(editor._baseline,rows).length);
  const warning = hot && hotWaterWeekError(editor._draft, maximum(editor), grid(editor), editor._baseline.days);
  const duplicateWarning = hasCollision(rows) && canEdit ?
    '<p class="rw-warning" role="status">Two or more rows share a start time. Move or remove the conflicting rows. Each retained row keeps its own settings. Check the original row numbers before saving.</p>' : "";
  const shortLabel = hot ? "transition" : "period";
  return `<style>${style}</style><section class="rw ${hot?"hot":editor._baseline.dual_setpoints?"dual":""}" aria-label="Weekly schedule">${weekNavigation(editor,groups,group,changed)}
  <div class="rw-cols"><section class="rw-card"><div class="rw-head"><h2>${dayLabel(days)}</h2>${readonly?"":`<button type="button" data-week-action="add" ${!canEdit||full?"disabled":""}>${icon("plus")}Add ${hot?"window":"period"}</button>`}</div>
  ${daySelectors(group,days,canEdit)}
  <p class="rw-sub">${hot?"Each window starts with On and ends with Off.":editor._baseline.dual_setpoints?"Heat and cool targets hold until the next period.":"Each temperature holds until the next period."} Times are local to the thermostat.</p>
  ${warning?`<p class="rw-warning" role="status">${escapeHTML(warning)}</p>`:""}
  ${duplicateWarning}
  <ul class="rw-periods">${dayEvents(editor._draft,day).map(({period:p,index:i})=>`<li class="rw-row"><span class="rw-leading">${icon("clock")}<span><time>${escapeHTML(timeText(p.time)||"—")}</time>${p.period_type?`<small>${escapeHTML(p.period_type)}</small>`:""}${originalLabel(p)?`<br><small>${originalLabel(p)}</small>`:""}</span></span><span class="rw-actions"><span class="rw-value">${escapeHTML(valueLabel(editor,p))}</span>${readonly?"":`<button class="rw-edit" type="button" data-week-action="edit" data-index="${i}" aria-label="Edit ${escapeHTML(timeText(p.time))} ${shortLabel}${originalLabel(p)?" · "+originalLabel(p):""}" ${canEdit?"":"disabled"}>${icon("edit")}</button>`}</span></li>`).join("")}</ul>
  ${rows.length?"":'<p class="rw-sub">No changes scheduled for '+dayLabel(days)+'.</p>'}
  ${readonly?"":`<div class="rw-copy-row"><button type="button" class="rw-plain" data-week-action="copy" ${canEdit?"":"disabled"}>${icon("copy")}Copy day…</button></div>`}</section>
  ${overview(editor,days)}</div>${readonly?"":editor._editingProfile?editor._profileFooter():`<div class="rw-footer"><span class="rw-status">${icon(editor.dirty?"edit":"check")}${changed.length?changed.length+" edited "+(changed.length===1?"day":"days"):editor.dirty?"Unsaved draft":"No unsaved changes"}</span><span class="rw-actions">${editor.dirty?`<button class="rw-plain" type="button" data-action="discard" ${editor._busy?"disabled":""}>Discard draft</button>`:""}<button type="button" class="rw-primary" data-action="review" ${!canEdit||!editor.dirty?"disabled":""}>Review changes ${icon("arrow")}</button></span></div>`}</section>`;
}

function timeFields(prefix, initial, step) {
  const [hour,minute] = timeText(initial).split(":");
  const pad = n => String(n).padStart(2, "0");
  const options = (values, selected) => '<option value="">––</option>'+values.map(v =>
    '<option value="'+v+'" '+(v===selected?"selected":"")+'>'+v+'</option>').join("");
  const hours = Array.from({length:24}, (_,i)=>pad(i));
  // Show a device's existing off-grid minute verbatim until the user edits it.
  const offered = Array.from({length:Math.ceil(60/step)}, (_,i)=>pad(i*step));
  if (minute && !offered.includes(minute)) offered.push(minute);
  return `<div><span class="rw-field">${prefix} time</span><div class="rw-pair" role="group" aria-label="${prefix} time">
  <select name="${prefix}-hour" data-part="h" aria-label="${prefix} hour" required>${options(hours,hour)}</select><span aria-hidden="true">:</span>
  <select name="${prefix}-minute" data-part="m" aria-label="${prefix} minute" required>${options(offered.sort(),minute)}</select></div></div>`;
}

function formTime(form, prefix) {
  return form.elements.namedItem(prefix+"-hour").value+":"+form.elements.namedItem(prefix+"-minute").value;
}

function openDialog(editor, trigger, title, body, primary, apply, remove) {
  const root = editor.shadowRoot;
  if (root.querySelector(".rw-dialog[open]")) return;
  const device = editor._selected, revision = editor._baseline.revision, baseDraft = editor._draft;
  const scope = selection(editor).days, baseline = editor._baseline;
  const dialog = document.createElement("dialog");
  dialog.className = "rw-dialog";
  dialog.setAttribute("aria-label", title);
  dialog.innerHTML = `<h2 tabindex="-1">${escapeHTML(title)}</h2><p class="rw-sub">${escapeHTML(trigger.dataset.weekAction==="copy" ? editor._day : scope.join(", "))} · ${escapeHTML(editor._stateName(device))}</p>
  <form>${body}<p class="rw-error" role="alert"></p><div class="rw-dialog-actions">
  ${remove?`<button type="button" data-remove>${escapeHTML(remove.label)}</button>`:""}
  <button type="button" data-close>Cancel</button><button type="button" class="rw-primary" data-apply>${escapeHTML(primary)}</button></div></form>`;
  const form = dialog.querySelector("form"), error = dialog.querySelector(".rw-error");
  // Only the parent review flow can send a request. Discard a detached editor's
  // form if its device, cloud revision, or draft changes while it is open.
  function current() {
    return dialog.isConnected && editor._baseline === baseline && editable(editor) && editor._selected === device && editor._baseline.revision === revision && editor._draft === baseDraft;
  }
  function finish(result) {
    if (typeof result === "string") {
      error.textContent=result;
      return;
    }
    dialog.close();
    if (!result) return;
    // The save protocol skips days whose public values returned to the
    // original week. Drop stale provenance there too, so a later edit cannot
    // accidentally delete settings after removing and recreating a row.
    if (!baseline.requires_conversion) {
      for (const day of DAYS) {
        if (result[day] !== baseDraft[day] && !hasCollision(rowsFor(baseline.days,day)) && signature(editor,result,day,false) === signature(editor,baseline.days,day,false))
          result[day] = rowsFor(result,day).map(({temperature_source,...p})=>withoutSource(p));
      }
    }
    editor._draft = result;
    // A newly matching day appears in the group, but joining the group must
    // never silently expand the user's next edit to an unselected day.
    const group = weekGroups(editor).find(g=>g.includes(scope[0]));
    selectDays(editor,scope.filter(d=>group.includes(d)));
    editor._message = "";
    editor._messageType = "";
    editor.render();
    root.querySelector('[data-week-action="day"][aria-pressed="true"]')?.focus({preventScroll:true});
  }
  function save() {
    if (!current()) {dialog.close();return;}
    if (form.reportValidity()) finish(apply(form));
  }
  dialog.querySelector("[data-apply]").onclick = save;
  dialog.querySelector("[data-close]").onclick = () => dialog.close();
  if (remove) dialog.querySelector("[data-remove]").onclick = () => {
    if (current()) finish(remove.run());
    else dialog.close();
  };
  form.addEventListener("submit", event => {event.preventDefault();save();});
  dialog.addEventListener("keydown", event => {
    event.stopPropagation();
    if (!event.isComposing && event.key==="Enter" && event.target.matches("input[type=number]")) {
      event.preventDefault();save();
    }
  });
  for (const name of ["click", "change", "input"]) dialog.addEventListener(name, event => event.stopPropagation());
  dialog.addEventListener("close", () => {
    dialog.remove();
    if (trigger.isConnected) trigger.focus({preventScroll:true});
  }, {once:true});
  root.appendChild(dialog);
  dialog.showModal();
  dialog.querySelector("h2").focus({preventScroll:true});
  return form;
}

function sorted(rows) {
  return [...rows].sort((a,b) => timeText(a.time).localeCompare(timeText(b.time)));
}

function heatingDayError(editor, rows, day) {
  if (rows.length > maximum(editor)) return "This day has too many periods.";
  const step = grid(editor), [min,max] = editor._baseline.temperature_limits;
  let previous = "";
  for (const p of rows) {
    const time = timeText(p.time);
    if (!validTime(time) || (minutes(time)%step !== 0 && !retainedStart(p,rowsFor(editor._baseline.days,day)))) return "Choose a start time on the "+step+"-minute grid.";
    if (time <= previous) return "Periods must have unique start times.";
    if (!Number.isFinite(p.temperature) || p.temperature < min || p.temperature > max) {
      return "Enter a temperature within the reported thermostat limits.";
    }
    if (editor._baseline.dual_setpoints) {
      const error = dualPeriodError(editor._baseline,p,rows);
      if (error) return error;
    }
    previous=time;
  }
  return "";
}

const tomorrow = day => DAYS[(DAYS.indexOf(day)+1)%7];
const waterError = (editor,week) => hotWaterWeekError(week,maximum(editor),grid(editor),editor._baseline.days);

// Stage all starts and ends first. Adjacent selections can both touch the
// same calendar day, including the wrap from Sunday back into Monday.
export function addWindows(editor, start, end) {
  if (!validTime(start) || !validTime(end)) return "Choose valid start and end times.";
  if (start === end) return "Choose different start and end times.";
  const next = {...editor._draft};
  for (const day of selection(editor).days) {
    const endDay = end < start ? tomorrow(day) : day;
    // Alternation alone accepts a new window enclosing an existing full
    // On/Off cycle. That would change the pairings and leave a gap.
    const inside = (d,t) => day === endDay ? d===day && t>=start && t<=end :
      (d===day && t>=start) || (d===endDay && t<=end);
    const conflict = [day,endDay].flatMap(d=>dayEvents(next,d)).find(e=>inside(e.day,timeText(e.period.time)));
    if (conflict) return day+" overlaps a transition on "+conflict.day+" at "+timeText(conflict.period.time)+".";
    next[day] = sorted([...rowsFor(next,day), {time:start,state:"On",source_time:null}]);
    next[endDay] = sorted([...rowsFor(next,endDay), {time:end,state:"Off",source_time:null}]);
  }
  return waterError(editor,next) || next;
}

function addWindow(editor, button) {
  const days = selection(editor).days, step = grid(editor);
  const fields = '<div class="rw-fields">'+timeFields("Start","",step)+timeFields("End","",step)+'</div>'+
    '<p class="rw-sub">An earlier end time adds Off on the following day ('+days.map(tomorrow).join(", ")+'). Times use '+step+'-minute increments.</p>';
  openDialog(editor,button,"Add hot-water window",fields,"Add to draft",form=>
    addWindows(editor,formTime(form,"Start"),formTime(form,"End")));
}

// Match by clock time, never by array index across days. The source day can
// arrive in a different order and each row may already have moved in the draft.
function editTargets(editor,index) {
  const old = Number.isInteger(index) ? rowsFor(editor._draft,editor._day)[index] : null;
  const events = weekEvents(editor._draft);
  const paired = old && editor.hot && !malformedWaterEdges(editor._draft).length && !waterError(editor,editor._draft);
  return selection(editor).days.map(day=>{
    if (!old) return {day};
    const pos = events.findIndex(e=>e.day===day && (day===editor._day ? e.index===index : timeText(e.period.time)===timeText(old.time)));
    const event = events[pos];
    const direction = event.period.state==="On" ? 1 : -1;
    const partner = paired ? events[(pos+direction+events.length)%events.length] : null;
    return {...event,partner};
  });
}

export function removePeriods(editor,index) {
  const next = {...editor._draft};
  for (const event of editTargets(editor,index)) {
    for (const row of [event,event.partner].filter(Boolean)) {
      next[row.day] = sorted(rowsFor(next,row.day).filter(p=>p!==row.period));
    }
  }
  // Legacy malformed weeks can still be repaired one transition at a time.
  // A valid week must stay valid after removing paired windows.
  if (editor.hot && !malformedWaterEdges(editor._draft).length && !waterError(editor,editor._draft)) return waterError(editor,next) || next;
  return next;
}

export function updatePeriods(editor,index,time,value,cool,periodType) {
  const next = {...editor._draft};
  const crossings = [];
  let resolvingCollision = false;
  for (const {day,period:old} of editTargets(editor,index)) {
    const rows = rowsFor(editor._draft,day);
    const target = (input,stored) => old && Number(input)===displayTemperature(editor,stored) ? stored : Number(input);
    const replacement = editor.hot ? {time,state:value} : {time,temperature:target(value,old?.temperature)};
    // During conversion an omitted link means a fresh row. It can still
    // keep an inactive legacy clock, whereas explicit null requires the grid.
    if (old && Object.hasOwn(old,"temperature_source") && replacement.temperature===old.temperature)
      replacement.temperature_source=old.temperature_source;
    if (editor._baseline.dual_setpoints) {
      replacement.period_type=old?.period_type ?? periodType;
      replacement.cool_temperature=target(cool,old?.cool_temperature);
    } else if (editor._baseline.requires_conversion && !old?.source_time) {
      if (!rowsFor(editor._baseline.days,day).some(p=>timeText(p.time)===time)) replacement.source_time = null;
    } else if (!old || old.source_time===null) replacement.source_time = null;
    else {
      const original = timeText(old.source_time ?? old.time);
      if (Number.isInteger(old.source_index)) replacement.source_index = old.source_index;
      if (time !== original || editor._baseline.requires_conversion || Number.isInteger(old.source_index)) replacement.source_time = original;
    }
    const others = rows.filter(p=>p!==old);
    if (others.some(p=>timeText(p.time)===time)) return day+": choose a unique start time.";
    // Moving one of two colliding rows resolves its ambiguous clock. For
    // ordinary rows, check crossings after staging all selected days.
    if (editor.hot && old && !others.some(p=>timeText(p.time)===timeText(old.time)) &&
        others.some(p=>(timeText(p.time)<time)!==(timeText(p.time)<timeText(old.time)))) {
      crossings.push(day);
    }
    if (!validTime(time) || (minutes(time)%grid(editor)!==0 && !retainedStart(replacement,rowsFor(editor._baseline.days,day))))
      return day+": choose a start time on the "+grid(editor)+"-minute grid.";
    next[day] = sorted([...others,replacement]);
    // A day may contain several collisions. Let each move resolve one.
    // Review and the backend still validate the complete repaired schedule.
    if (old && others.some(p=>timeText(p.time)===timeText(old.time))) resolvingCollision=true;
    if (!editor.hot && !(resolvingCollision && hasCollision(next[day]))) {
      const error = heatingDayError(editor,next[day],day);
      if (error) return day+": "+error;
    }
  }
  if (crossings.length) {
    // A crossing can silently re-pair valid windows even if the resulting
    // week alternates. Allow it only when it repairs the affected day.
    const before = malformedWaterEdges(editor._draft), after = malformedWaterEdges(next);
    for (const day of crossings) {
      const touches = edge => edge.includes(day);
      if (after.filter(touches).length >= before.filter(touches).length) {
        return day+": this time crosses another transition. Remove the window and add it at the new time.";
      }
    }
  }
  return (editor.hot && !resolvingCollision && waterError(editor,next)) || next;
}

export function availableTypes(base,rows) {
  return (base.period_types || []).filter(type=>!rows.some(p=>p.period_type===type));
}

export function targetBounds(editor, limits, original) {
  const [min,max] = limits, shown = displayTemperature(editor,original);
  // Align fractional bounds to displayed steps. Retain the rounded value
  // of an existing native setpoint that is right on either boundary.
  const increment = unitStep(editor);
  const retained = original >= min && original <= max ? shown : null;
  const inputMin = Math.min(Math.ceil(min/increment)*increment, retained ?? Infinity);
  const inputMax = Math.max(Math.floor(max/increment)*increment, retained ?? -Infinity);
  return {increment,inputMin,inputMax,shown};
}

function targetField(editor, name, label, limits, original) {
  const {increment,inputMin,inputMax,shown} = targetBounds(editor,limits,original);
  return {
    html: `<label><span class="rw-field">${label} (${unit(editor)})</span><input type="number" aria-label="${label}" name="${name}" step="${increment}" min="${inputMin}" max="${inputMax}" value="${escapeHTML(shown)}" required></label>`,
    range: inputMin+"–"+inputMax+" "+unit(editor)
  };
}

function periodEditor(editor, button, index) {
  const week = editor._draft, day = editor._day, rows = rowsFor(week,day);
  const existing = Number.isInteger(index);
  if (existing && !rows[index]) return;
  const old = existing ? rows[index] : null;
  const hot = editor.hot, step = grid(editor), base = editor._baseline;
  let fields = timeFields("Start",old?.time,step), hint = "";
  if (hot) {
    fields += `<label><span class="rw-field">Hot water</span><select name="value" aria-label="Hot water" required><option value="">Choose…</option>${["On","Off"].map(s=>'<option '+(s===old?.state?"selected":"")+'>'+s+'</option>').join("")}</select></label>`;
  } else if (base.dual_setpoints) {
    const types = existing ? [old.period_type] : availableTypes(base,rows);
    fields += `<label><span class="rw-field">Period</span><select name="period" aria-label="Period" required ${existing?"disabled":""}>${types.map(name=>'<option>'+escapeHTML(name)+'</option>').join("")}</select></label>`;
    const heat = targetField(editor,"value","Heat temperature",base.temperature_limits,old?.temperature);
    const cool = targetField(editor,"cool","Cool temperature",base.cool_temperature_limits,old?.cool_temperature);
    fields += heat.html+cool.html;
    hint = " Heat "+heat.range+" · Cool "+cool.range+".";
    hint += base.minimum_setpoint_gap
      ? " Keep at least "+base.minimum_setpoint_gap+"° between heat and cool targets."
      : " Set cooling above heating.";
  } else {
    const heat = targetField(editor,"value","Temperature",base.temperature_limits,old?.temperature);
    fields += heat.html;
    hint = " "+heat.range+".";
  }
  const pairs = existing ? editTargets(editor,index).map(e=>e.partner).filter(Boolean) : [];
  const rowNote = originalLabel(old) ? " This is "+originalLabel(old)+" at "+timeText(old.source_time)+". Moving it keeps its settings. Removing it drops its settings." : "";
  const pairNote = pairs.length ? " Removing a window also removes its paired transition. Paired with "+
    pairs.map(p=>p.day+" at "+timeText(p.period.time)+" ("+p.period.state+")").join(", ")+ "." : "";
  fields = '<div class="rw-fields">'+fields+'</div><p class="rw-sub">'+
    step+'-minute increments.'+escapeHTML(rowNote+pairNote+hint)+'</p>';
  const remove = existing ? {label:pairs.length?"Remove window":hot?"Remove transition":"Remove period",
    run:()=>removePeriods(editor,index)} : null;
  openDialog(editor,button,(existing?"Edit ":"Add ")+(hot?"transition":"period"),fields,existing?"Update draft":"Add to draft",form=>
    updatePeriods(editor,index,formTime(form,"Start"),form.elements.namedItem("value").value,
      form.elements.namedItem("cool")?.value,form.elements.namedItem("period")?.value),remove);
}

// A copy replaces public values. A retained row at the same destination
// clock keeps its own provenance, including a move staged before this copy.
// Never claim an original twice or inherit the source day's native settings.
export function copiedPeriods(source,current,originals,conversion) {
  const at = (rows,time) => rows.find(p=>timeText(p.time)===timeText(time));
  const moved = new Set(current.filter(p=>p.source_time && at(source,p.time)).map(p=>timeText(p.source_time)));
  return source.map(period=>{
    const values = withoutSource(period);
    if (conversion) return at(originals,period.time) ? values : {...values,source_time:null};
    const target = at(current,period.time);
    if (target && Object.hasOwn(target,"source_time")) return {
      ...values,source_time:target.source_time,
      ...(Number.isInteger(target.source_index)?{source_index:target.source_index}:{})
    };
    if (originals.filter(p=>timeText(p.time)===timeText(period.time)).length>1) return {...values,source_time:null};
    return at(originals,period.time) && !moved.has(timeText(period.time)) ? values : {...values,source_time:null};
  });
}

export function copyDayValues(editor,from,to,manual=false) {
  const base=editor._baseline, week=editor._draft;
  if (signature(editor,week,from,false)===signature(editor,week,to,false)) return week[to];
  if (base.dual_setpoints) return sorted(rowsFor(week,from)).map(withoutSource);
  const current=sorted(rowsFor(week,to));
  const source=sorted(rowsFor(week,from)).map(p=>{
    // Only mixed native values that collapse to the same public temperature
    // need a hint. A chained copy continues to refer to the loaded revision.
    const ambiguous=base.precision_keys && DAYS.some(day=>rowsFor(base.days,day).some(
      (row,i)=>row.temperature===p.temperature && base.precision_keys[day]?.[i]));
    return ambiguous ? {...p,temperature_source:temperatureOrigin(base,from,p)} : p;
  });
  if (current.length===source.length && current.every((p,i)=>
    timeText(p.time)===timeText(source[i].time) && p.temperature===source[i].temperature && p.state===source[i].state)) {
    // Changing only native precision must never detach destination settings.
    return current.map((p,i)=>Object.hasOwn(source[i],"temperature_source")
      ? {...p,temperature_source:source[i].temperature_source} : p);
  }
  return manual ? source.map(withoutSource) :
    copiedPeriods(source,current,rowsFor(base.days,to),base.requires_conversion);
}

function copyDay(editor, button) {
  const week = editor._draft, day = editor._day;
  const targets = DAYS.filter(d=>d!==day);
  const fields = `<p class="rw-sub">Replace the selected days in this draft with ${day}’s ${editor.hot?"transitions":"periods"}.</p>
    <div class="rw-presets">${[["weekdays","Weekdays"],["weekend","Weekend"],["all","All other days"]].map(([value,label])=>
      `<button type="button" data-preset="${value}">${label}</button>`).join("")}</div>
    <div class="rw-checks">${targets.map(d=>`<label><input type="checkbox" name="target" value="${d}">${d}</label>`).join("")}</div>`;
  const form = openDialog(editor,button,"Copy "+day,fields,"Copy into draft",form=>{
    const selected = [...form.querySelectorAll("input:checked")];
    if (!selected.length) return "Choose at least one day.";
    const next = {...week};
    for (const input of selected) {
      const current = sorted(rowsFor(week,input.value));
      if (hasCollision(current)) return input.value+" has duplicate times. Move or remove those rows before copying into this day.";
      next[input.value] = copyDayValues(editor,day,input.value);
    }
    // Untouched native days may arrive out of order. Only validate newly
    // copied heating rows. Hot-water transitions still span the entire week.
    const changed = selected.map(input=>input.value).filter(day=>next[day]!==week[day]);
    const problem = editor.hot
      ? hotWaterWeekError(next,maximum(editor),grid(editor),editor._baseline.days)
      : changed.map(day=>heatingDayError(editor,next[day],day)).find(Boolean);
    return problem || next;
  });
  if (!form) return;
  for (const preset of form.querySelectorAll("[data-preset]")) {
    preset.onclick = () => {
      for (const checkbox of form.querySelectorAll("input")) {
        const weekday = DAYS.indexOf(checkbox.value) < 5;
        checkbox.checked = preset.dataset.preset==="all" || (preset.dataset.preset==="weekdays") === weekday;
      }
    };
  }
}

export function handleWeekClick(editor, button) {
  const action = button?.dataset.weekAction;
  if (!action) return false;
  if (button.disabled || !editor._baseline?.revision || editor._busy) return true;
  const {day,target} = button.dataset;
  let focus = '[data-week-action="day"][aria-pressed="true"]';
  if (action==="individual" || action==="grouped") {
    editor._individualDays = action==="individual";
    focus = '[data-week-action="'+action+'"]';
  } else if (action==="day" && DAYS.includes(day)) {
    selectDays(editor,weekGroups(editor).find(group=>group.includes(day)));
    editor._targets?.clear();
  } else if ((action==="toggle-day" || action==="only-day") && editable(editor)) {
    const {group,days} = selection(editor);
    if (!group.includes(target)) return true;
    const chosen = action==="only-day" ? [target] :
      group.filter(d=>d===target ? !days.includes(d) : days.includes(d));
    if (!chosen.length) return true;
    selectDays(editor,chosen);
    focus = '[data-week-action="'+action+'"][data-target="'+target+'"]';
  } else {
    if (editable(editor)) {
      if (action==="add") editor.hot ? addWindow(editor,button) : periodEditor(editor,button);
      if (action==="edit") periodEditor(editor,button,Number(button.dataset.index));
      if (action==="copy") copyDay(editor,button);
    }
    return true;
  }
  editor.render();
  editor.shadowRoot.querySelector(focus)?.focus({preventScroll:true});
  return true;
}
