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
const withoutSource = ({source_time, ...values}) => values;

function editable(editor) {
  const b = editor._baseline;
  return !!b?.revision && b.write_supported !== false && !editor._busy && !editor._uncertain &&
    (editor.hot || (!!unit(editor) && b.temperature_limits?.length === 2 &&
      b.temperature_limits.every(Number.isFinite) && b.temperature_limits[0] <= b.temperature_limits[1]));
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
  return !!time && originals.some(old => timeText(old.time)===time);
}

function repeatedEvents(week) {
  const events = weekEvents(week);
  return events.filter(({period}, i) => ["On","Off"].includes(period.state) &&
    period.state === events[(i+events.length-1)%events.length].period.state);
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
    if (!legacy.some(e => e.day===day && timeText(e.period.time)===original && e.period.state===period.state)) {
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
  const value = displayTemperature(editor, period.temperature);
  return value == null ? "—" : value + (unit(editor) ? " " + unit(editor) : "°");
}

function overview(editor, day) {
  const week = editor._draft;
  const index = DAYS.indexOf(day);
  let carry;
  for (let n=1; n<=7 && !carry; n++) {
    carry = dayEvents(week, DAYS[(index+7-n)%7]).at(-1)?.period;
  }
  const points = dayEvents(week, day).map(e => e.period).filter(p => validTime(timeText(p.time)))
    .map(p => ({start:minutes(timeText(p.time)), p}));
  if (carry && points[0]?.start !== 0) points.unshift({start:0, p:carry});
  const level = p => editor.hot ? (p.state === "On" ? 1 : p.state === "Off" ? 0 : null) : displayTemperature(editor,p.temperature);
  const levels = points.map(({p}) => level(p));
  const complete = levels.length && levels.every(Number.isFinite);
  const low = editor.hot ? 0 : Math.min(...levels), high = editor.hot ? 1 : Math.max(...levels);
  let duration = 0;
  let graph = "";
  if (complete) points.forEach(({start,p},i) => {
    const length = Math.max(0, (points[i+1]?.start ?? 1440) - start);
    if (p.state === "On") duration += length;
    const height = low === high ? 55 : 15+72*(level(p)-low)/(high-low);
    graph += '<span class="rw-seg" style="width:'+length/14.4+'%;height:'+height+'%"></span>';
  });
  const metric = !complete ? "—" : editor.hot ? Math.floor(duration/60)+" h"+(duration%60?" "+duration%60+" min":"") :
    (low===high?low:low+"–"+high)+(unit(editor)?" "+unit(editor):"°");
  return `<aside class="rw-card rw-side"><h3>Daily overview</h3><p class="rw-sub">${editor.hot?"Programmed hot-water state":"Scheduled temperature"} · 24 hours</p>
  <div class="rw-graph" aria-hidden="true">${graph}</div><div class="rw-axis" aria-hidden="true"><span>00:00</span><span>12:00</span><span>24:00</span></div>
  <dl><div class="rw-metric"><dt>${editor.hot?"Scheduled on":"Temperature range"}</dt><dd>${escapeHTML(metric)}</dd></div>
  <div class="rw-metric"><dt>At midnight</dt><dd>${escapeHTML(valueLabel(editor,points[0]?.start===0?points[0].p:null))}</dd></div></dl></aside>`;
}

export function renderWeek(editor) {
  const day = DAYS.includes(editor._day) ? editor._day : DAYS[0];
  const rows = rowsFor(editor._draft, day), hot = editor.hot;
  const changed = DAYS.filter(d => {
    const simplify = items => items.map(p => ({time:timeText(p.time), value:hot?p.state:p.temperature}));
    return JSON.stringify(simplify(rowsFor(editor._baseline.days,d))) !== JSON.stringify(simplify(rowsFor(editor._draft,d)));
  });
  const canEdit = editable(editor);
  const readonly = editor._baseline.write_supported === false;
  const full = rows.length >= maximum(editor) || (hot && rows.filter(p=>p.state==="On").length >= 3);
  const warning = hot && hotWaterWeekError(editor._draft, maximum(editor), grid(editor), editor._baseline.days);
  const shortLabel = hot ? "transition" : "period";
  return `<style>${style}</style><section class="rw ${hot?"hot":""}" aria-label="Weekly schedule"><nav class="rw-days" aria-label="Choose schedule day">${DAYS.map(d=>
    `<button type="button" class="rw-day ${changed.includes(d)?"edited":""}" aria-label="${d}${changed.includes(d)?", edited":""}" aria-pressed="${d===day}" data-day="${d}" data-week-action="day" ${editor._busy?"disabled":""}><span class="rw-longday">${d}</span><span class="rw-shortday">${d.slice(0,3)}</span></button>`).join("")}</nav>
  <div class="rw-cols"><section class="rw-card"><div class="rw-head"><h2>${day}</h2>${readonly?"":`<button type="button" data-week-action="add" ${!canEdit||full?"disabled":""}>${icon("plus")}Add ${hot?"window":"period"}</button>`}</div>
  <p class="rw-sub">${hot?"Each window starts with On and ends with Off.":"Each temperature holds until the next period."} Times are local to the thermostat.</p>
  ${warning?`<p class="rw-warning" role="status">${escapeHTML(warning)}</p>`:""}
  <ul class="rw-periods">${dayEvents(editor._draft,day).map(({period:p,index:i})=>`<li class="rw-row"><span class="rw-leading">${icon("clock")}<time>${escapeHTML(timeText(p.time)||"—")}</time></span><span class="rw-actions"><span class="rw-value">${escapeHTML(valueLabel(editor,p))}</span>${readonly?"":`<button class="rw-edit" type="button" data-week-action="edit" data-index="${i}" aria-label="Edit ${escapeHTML(timeText(p.time))} ${shortLabel}" ${canEdit?"":"disabled"}>${icon("edit")}</button>`}</span></li>`).join("")}</ul>
  ${rows.length?"":'<p class="rw-sub">No changes scheduled on '+day+'.</p>'}
  ${readonly?"":`<div class="rw-copy-row"><button type="button" class="rw-plain" data-week-action="copy" ${canEdit?"":"disabled"}>${icon("copy")}Copy day…</button></div>`}</section>
  ${overview(editor,day)}</div>${readonly?"":`<div class="rw-footer"><span class="rw-status">${icon(editor.dirty?"edit":"check")}${changed.length?changed.length+" edited "+(changed.length===1?"day":"days"):editor.dirty?"Unsaved draft":"No unsaved changes"}</span><span class="rw-actions">${editor.dirty?`<button class="rw-plain" type="button" data-action="discard" ${editor._busy?"disabled":""}>Discard draft</button>`:""}<button type="button" class="rw-primary" data-action="review" ${!canEdit||!editor.dirty?"disabled":""}>Review changes ${icon("arrow")}</button></span></div>`}</section>`;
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
  const dialog = document.createElement("dialog");
  dialog.className = "rw-dialog";
  dialog.setAttribute("aria-label", title);
  dialog.innerHTML = `<h2 tabindex="-1">${escapeHTML(title)}</h2><p class="rw-sub">${escapeHTML(editor._day)} · ${escapeHTML(editor._stateName(device))}</p>
  <form>${body}<p class="rw-error" role="alert"></p><div class="rw-dialog-actions">
  ${remove?`<button type="button" data-remove>${escapeHTML(remove.label)}</button>`:""}
  <button type="button" data-close>Cancel</button><button type="button" class="rw-primary" data-apply>${escapeHTML(primary)}</button></div></form>`;
  const form = dialog.querySelector("form"), error = dialog.querySelector(".rw-error");
  // Only the parent review flow can send a request. Discard a detached editor's
  // form if its device, cloud revision, or draft changes while it is open.
  function current() {
    return editable(editor) && editor._selected === device && editor._baseline.revision === revision && editor._draft === baseDraft;
  }
  function finish(result) {
    if (typeof result === "string") {
      error.textContent=result;
      return;
    }
    dialog.close();
    if (!result) return;
    editor._draft = result;
    editor._message = "";
    editor._messageType = "";
    editor.render();
    root.querySelector('[data-day="'+editor._day+'"]')?.focus({preventScroll:true});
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
    previous=time;
  }
  return "";
}

function addWindow(editor, button) {
  const week = editor._draft, day = editor._day;
  const tomorrow = DAYS[(DAYS.indexOf(day)+1)%7], step = grid(editor);
  const fields = '<div class="rw-fields">'+timeFields("Start","",step)+timeFields("End","",step)+'</div>'+
    '<p class="rw-sub">An end time earlier than the start falls on '+tomorrow+'. Times use '+step+'-minute increments.</p>';
  openDialog(editor,button,"Add hot-water window",fields,"Add to draft",form=>{
    const start = formTime(form,"Start"), end = formTime(form,"End");
    if (start===end) return "Choose different start and end times.";
    const endDay = end < start ? tomorrow : day;
    const next = {...week, [day]:[...rowsFor(week,day), {time:start,state:"On",source_time:null}]};
    next[endDay] = [...rowsFor(next,endDay), {time:end,state:"Off",source_time:null}];
    next[day] = sorted(next[day]);
    if (endDay!==day) next[endDay] = sorted(next[endDay]);
    return hotWaterWeekError(next,maximum(editor),step,editor._baseline.days) || next;
  });
}

function eventPartner(editor, index) {
  // A malformed native week can be repaired one transition at a time. Never
  // guess that two transitions form a removable pair in such a schedule.
  if (!editor.hot || repeatedEvents(editor._draft).length || hotWaterWeekError(editor._draft,maximum(editor),grid(editor),editor._baseline.days)) return null;
  const events = weekEvents(editor._draft);
  const pos = events.findIndex(e => e.day===editor._day && e.index===index);
  const direction = events[pos].period.state==="On" ? 1 : -1;
  return events[(pos+direction+events.length)%events.length];
}

function periodEditor(editor, button, index) {
  const week = editor._draft, day = editor._day, rows = rowsFor(week,day);
  const existing = Number.isInteger(index);
  if (existing && !rows[index]) return;
  const old = existing ? rows[index] : null;
  const hot = editor.hot, step = grid(editor);
  const [min,max] = editor._baseline.temperature_limits || [];
  const shown = displayTemperature(editor, old?.temperature);
  // HTML number inputs measure steps relative to min. Wire-derived bounds can
  // be fractional (e.g. 40°F in Celsius), so align displayed bounds to the
  // device's display grid and retain a returned value right on either edge.
  const increment = unitStep(editor);
  const inputMin = Math.min(Math.ceil(min/increment)*increment, shown ?? Infinity);
  const inputMax = Math.max(Math.floor(max/increment)*increment, shown ?? -Infinity);
  const target = hot ?
    `<label><span class="rw-field">Hot water</span><select name="value" aria-label="Hot water" required><option value="">Choose…</option>${["On","Off"].map(s=>'<option '+(s===old?.state?"selected":"")+'>'+s+'</option>').join("")}</select></label>` :
    `<label><span class="rw-field">Temperature (${unit(editor)})</span><input type="number" aria-label="Temperature" name="value" step="${unitStep(editor)}" min="${inputMin}" max="${inputMax}" value="${escapeHTML(shown)}" required></label>`;
  const partner = existing ? eventPartner(editor,index) : null;
  const pairNote = partner ? " Paired with "+partner.day+" at "+timeText(partner.period.time)+" ("+partner.period.state+")." : "";
  const fields = '<div class="rw-fields">'+timeFields("Start",old?.time,step)+target+'</div><p class="rw-sub">'+
    step+'-minute increments.'+escapeHTML(pairNote)+(hot?"":" "+inputMin+"–"+inputMax+" "+unit(editor)+".")+'</p>';
  const remove = existing ? {label:partner?"Remove window":hot?"Remove transition":"Remove period",run:()=>{
    const result = {...week, [day]:sorted(rows.filter(p=>p!==old))};
    if (partner) result[partner.day] = sorted(rowsFor(result,partner.day).filter(p=>p!==partner.period));
    return result;
  }} : null;
  openDialog(editor,button,(existing?"Edit ":"Add ")+(hot?"transition":"period"),fields,existing?"Update draft":"Add to draft",form=>{
    const time = formTime(form,"Start"), rawValue = form.elements.namedItem("value").value;
    // Moving a 70°F period displayed as 21°C keeps its exact underlying
    // setpoint. Only a genuinely changed temperature goes through the input.
    const entered = Number(rawValue);
    const replacement = hot ? {time,state:rawValue} : {time,temperature:old && entered===shown ? old.temperature : entered};
    // A native period can carry fan/priority metadata. Tie a moved row to its
    // original time even if it is moved twice before the user reviews it.
    if (!old || old.source_time===null) replacement.source_time = null;
    else {
      const original = timeText(old.source_time ?? old.time);
      if (time !== original) replacement.source_time = original;
    }
    const updated = sorted([...rows.filter((_,i)=>!(existing && i===index)), replacement]);
    if (updated.filter(p=>timeText(p.time)===time).length>1) return "Choose a unique start time.";
    if (!validTime(time) || (minutes(time)%step!==0 && !retainedStart(replacement,rowsFor(editor._baseline.days,day)))) return "Choose a start time on the "+step+"-minute grid.";
    const next = {...week, [day]:updated};
    const problem = hot ? hotWaterWeekError(next,maximum(editor),step,editor._baseline.days) : heatingDayError(editor,updated,day);
    return problem || next;
  },remove);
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
    const source = sorted(rowsFor(week,day));
    for (const input of selected) {
      const current = sorted(rowsFor(week,input.value));
      if (current.length===source.length && current.every((p,i) =>
        timeText(p.time)===timeText(source[i].time) && p.temperature===source[i].temperature && p.state===source[i].state)) {
        continue;
      }
      const originals = rowsFor(editor._baseline.days,input.value);
      next[input.value] = source.map(period => {
        const values = withoutSource(period);
        return originals.some(p => timeText(p.time)===timeText(values.time)) ? values : {...values,source_time:null};
      });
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
  if (action==="day" && DAYS.includes(button.dataset.day)) {
    editor._day=button.dataset.day;
    editor._targets?.clear();
    editor.render();
    editor.shadowRoot.querySelector('[data-day="'+editor._day+'"]')?.focus({preventScroll:true});
  } else if (editable(editor)) {
    if (action==="add") editor.hot ? addWindow(editor,button) : periodEditor(editor,button);
    if (action==="edit") periodEditor(editor,button,Number(button.dataset.index));
    if (action==="copy") copyDay(editor,button);
  }
  return true;
}
