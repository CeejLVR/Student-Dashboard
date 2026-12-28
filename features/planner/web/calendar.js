// Week, day and month calendar, class schedule, subscribed calendars and "Plan my day".
import { DOW, P, act, addDays, colorOf, hm, mins, mondayOf, options, quickBox, readRepeat, repeatSelect, taskDialog, toDate, todayStr, ymd, pad } from "./shared.js";
const { $, esc, api, post, toast, icon, dialog, dialogHead, field } = Hub;

const LAYERS = [["class", "Classes"], ["assignment", "Assignments"], ["exam", "Exams"], ["task", "Tasks"], ["event", "Events"], ["block", "Time blocks"], ["study", "Study sessions"], ["feed", "Other calendars"]];
const LS = "studyhub.planner.calendar";
const saved = () => { try { return JSON.parse(localStorage.getItem(LS)) || {}; } catch { return {}; } };
const remember = (x) => localStorage.setItem(LS, JSON.stringify({ ...saved(), ...x }));
const HOUR = 46;
const at = (day, m) => `${day}T${pad(Math.floor(m / 60))}:${pad(m % 60)}`;
const minOf = (s) => +s.slice(11, 13) * 60 + +s.slice(14, 16);
let stale = 0;
let suggestion = null;

/* Overlapping items share the width: each gets a column within its group. */
function layout(items) {
  const out = [];
  let group = [], end = -1;
  const flush = () => { const n = Math.max(1, ...group.map((g) => g.col + 1)); group.forEach((g) => { g.n = n; out.push(g); }); group = []; };
  for (const x of items.sort((a, b) => a.a - b.a || b.b - a.b)) {
    if (x.a >= end) { flush(); end = -1; }
    const used = new Set(group.filter((g) => g.b > x.a).map((g) => g.col));
    let col = 0; while (used.has(col)) col++;
    group.push({ ...x, col }); end = Math.max(end, x.b);
  }
  flush();
  return out;
}

async function renderCalendar(el, { params }) {
  const today = todayStr(), mem = saved();
  const mode = params.get("mode") || mem.mode || (innerWidth < 760 ? "day" : "week");
  const day = /^\d{4}-\d\d-\d\d$/.test(params.get("day") || "") ? params.get("day") : today;
  const hidden = mem.hidden || [];
  const prefs = await api(`${P}/prefs`);
  const weekOf = (d) => (prefs.week_start === 6 ? addDays(mondayOf(addDays(d, 1)), -1) : mondayOf(d));
  let start = day, n = 1;
  if (mode === "week") { start = weekOf(day); n = 7; }
  if (mode === "month") { start = weekOf(`${day.slice(0, 7)}-01`); n = 42; }
  const days = Array.from({ length: n }, (_, i) => addDays(start, i));
  if (Date.now() - stale > 3600e3) { stale = Date.now(); post(`${P}/feeds/refresh`, { stale_only: true }).then((r) => { if (r.refreshed) Hub.refresh(); }).catch(() => {}); }
  const data = await api(`${P}/calendar?start=${days[0]}&end=${days[n - 1]}`);
  if (suggestion && suggestion.day !== day) suggestion = null;
  const items = data.items.filter((x) => !hidden.includes(x.type));
  const url = (o) => `#/calendar?mode=${o.mode || mode}&day=${o.day || day}`;
  const month = new Date(+day.slice(0, 4), +day.slice(5, 7) - 1, 1);
  const step = (k) => (mode === "month" ? ymd(new Date(month.getFullYear(), month.getMonth() + k, 1)) : addDays(day, k * (mode === "week" ? 7 : 1)));
  const title = mode === "day" ? toDate(day).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" }) : (mode === "month" ? month : toDate(days[3])).toLocaleDateString([], { month: "long", year: "numeric" });

  const label = (x) => (x.type === "assignment" || x.type === "exam") ? `${x.code} ${x.title}` : x.title;
  const chip = (x) => `<button type="button" class="pl-chip ${x.type} ${x.done ? "done" : ""} ${x.ghost ? "ghost" : ""}" style="--cc:${colorOf(x)}" data-i="${items.indexOf(x)}" title="${esc(label(x))}">${x.start.length > 10 ? `${hm(x.start)} ` : ""}${esc(label(x))}</button>`;
  // Multi-day all-day events cover every day they span.
  const allDay = (d) => items.filter((x) => (x.start.length === 10 || x.type === "assignment" || x.type === "task") && x.start.slice(0, 10) <= d && (x.end && x.end.length === 10 ? x.end : x.start.slice(0, 10)) >= d);
  const timed = (d) => layout(items.filter((x) => x.start.length > 10 && x.end && x.start.slice(0, 10) <= d && x.end > `${d}T00:00`)
    .map((x) => { const a = x.start.slice(0, 10) < d ? 0 : minOf(x.start); return { x, a, b: Math.max(a + 20, x.end.slice(0, 10) > d ? 1440 : minOf(x.end)) }; }));
  const pos = (g) => `top:${(g.a / 60) * HOUR}px;height:${((g.b - g.a) / 60) * HOUR - 2}px;left:${(100 * g.col) / g.n}%;width:calc(${100 / g.n}% - 3px)`;
  const now = new Date();
  const breakOn = (d) => data.breaks.find((b) => b.starts_on <= d && b.ends_on >= d);
  let body;
  if (mode === "month") {
    body = `<section class="card" style="overflow:hidden"><div class="pl-month">${days.slice(0, 7).map((d) => `<div class="pl-dh">${toDate(d).toLocaleDateString([], { weekday: "short" })}</div>`).join("")}${days.map((d) => {
      const list = items.filter((x) => x.type !== "class" && x.type !== "block" && x.type !== "study" && x.start.slice(0, 10) <= d && (x.end || x.start).slice(0, 10) >= d);
      return `<div class="pl-md ${d.slice(0, 7) === day.slice(0, 7) ? "" : "out"} ${d === today ? "now" : ""}"><button type="button" class="n" data-day="${d}" aria-label="Open ${esc(toDate(d).toDateString())}">${+d.slice(8)}</button>${breakOn(d) ? `<span class="faint small">${esc(breakOn(d).title)}</span>` : ""}${list.slice(0, 4).map(chip).join("")}${list.length > 4 ? `<span class="faint small">+${list.length - 4} more</span>` : ""}</div>`;
    }).join("")}</div></section>`;
  } else {
    body = `<section class="card pl-week"><div class="pl-grid ${n === 1 ? "one" : ""}" style="--n:${n};--hh:${HOUR}px"><div class="pl-dh"></div>${days.map((d) => `<div class="pl-dh ${d === today ? "now" : ""}">${esc(toDate(d).toLocaleDateString([], { weekday: "short", day: "numeric" }))}</div>`).join("")}
      <div class="pl-corner"></div>${days.map((d) => `<div class="pl-ad">${breakOn(d) ? `<span class="faint small">${esc(breakOn(d).title)}</span>` : ""}${allDay(d).map(chip).join("")}</div>`).join("")}
      <div class="pl-hours">${Array.from({ length: 23 }, (_, h) => `<span style="top:${(h + 1) * HOUR}px">${(h + 1) % 12 || 12}${h + 1 < 12 ? "a" : "p"}</span>`).join("")}</div>
      ${days.map((d) => `<div class="pl-day" data-col="${d}">${timed(d).map((g) => `<button type="button" class="pl-ev ${g.x.type} ${g.x.type === "block" || (g.x.type === "event" && !g.x.recur) ? "size" : ""} ${g.x.cancelled ? "off" : ""} ${g.x.done ? "done" : ""}" style="--cc:${colorOf(g.x)};${pos(g)}" data-i="${items.indexOf(g.x)}"><b>${esc(label(g.x))}</b>${hm(g.x.start)}${g.x.location ? ` · ${esc(g.x.location)}` : ""}</button>`).join("")}
        ${suggestion && d === day ? suggestion.blocks.map((b, i) => `<button type="button" class="pl-ev suggest" style="--cc:var(--accent);${pos({ a: minOf(b.start_at), b: minOf(b.end_at), col: 0, n: 1 })}" data-drop="${i}" title="Tap to leave this out"><b>${esc(b.title)}</b>${hm(b.start_at)}, ${mins(b.minutes)} · ${esc(b.why)}</button>`).join("") : ""}
        ${d === today ? `<div class="pl-nowline" style="top:${((now.getHours() * 60 + now.getMinutes()) / 60) * HOUR}px"></div>` : ""}</div>`).join("")}</div></section>`;
  }
  el.innerHTML = `<div class="page-head"><div><div class="eyebrow">Plan</div><h1>Calendar</h1></div><div class="head-btns wrap"><button class="btn" data-sched>Class schedule</button><button class="btn" data-feeds>Other calendars</button><button class="btn primary" data-plan>${icon("clock")}Plan ${day === today || mode !== "day" ? "my day" : "this day"}</button></div></div>
    <div data-quick></div>
    <div class="pl-calbar"><a class="btn small" href="${url({ day: today })}">Today</a><a class="btn small" href="${url({ day: step(-1) })}" aria-label="Earlier">‹</a><a class="btn small" href="${url({ day: step(1) })}" aria-label="Later">›</a><h2>${esc(title)}</h2><span class="spacer"></span>
      <div class="seg" role="group">${["day", "week", "month"].map((m) => `<button type="button" data-mode="${m}" aria-pressed="${m === mode}">${Hub.cap(m)}</button>`).join("")}</div></div>
    <div class="tabs">${LAYERS.map(([k, l]) => `<button type="button" class="chip" data-layer="${k}" aria-pressed="${!hidden.includes(k)}">${l}</button>`).join("")}</div>
    ${suggestion ? `<div class="notice info" style="margin-bottom:12px">${icon("clock")}<div><b>${suggestion.blocks.length ? `Suggested plan: ${suggestion.blocks.length} blocks` : suggestion.no_room.length ? "Not enough free time left on this day." : "Nothing needs a time block on this day."}</b>${suggestion.blocks.length ? " Tap a block to leave it out." : ""}${suggestion.no_room.length ? `<div>No room for: ${suggestion.no_room.map((x) => `${esc(x.title)} (${mins(x.minutes)}, ${esc(x.why)})`).join("; ")}</div>` : ""}
      <div class="row" style="margin-top:8px">${suggestion.blocks.length ? '<button class="btn small primary" data-accept>Save plan</button>' : ""}<button class="btn small" data-next>Plan the next day</button><button class="btn small" data-nope>Dismiss</button></div></div></div>` : ""}${body}`;

  quickBox($("[data-quick]", el), { placeholder: "Add an event: study group thu 3-5pm", onAdd: (text) => act(() => post(`${P}/events/quick`, { text }), "Event added") });
  const wk = $(".pl-week", el);
  if (wk) wk.scrollTop = 7.5 * HOUR;
  const plan = async (d) => { try { const s = await post(`${P}/plan-day`, { day: d }); suggestion = s; const u = `#/calendar?mode=day&day=${d}`; if (location.hash === u) Hub.refresh(); else Hub.go(u); } catch (e) { toast(e.message); } };
  if (params.get("plan")) { history.replaceState(null, "", `#/calendar?mode=day&day=${today}`); plan(today); }

  let moved = false;
  el.addEventListener("click", (e) => {
    const b = e.target.closest("button, .pl-day"); if (!b) return;
    const d = b.dataset;
    if (moved) { moved = false; return; }
    if (d.mode) { remember({ mode: d.mode }); Hub.go(url({ mode: d.mode })); }
    else if (d.layer) { remember({ hidden: hidden.includes(d.layer) ? hidden.filter((x) => x !== d.layer) : [...hidden, d.layer] }); Hub.refresh(); }
    else if (d.day) Hub.go(url({ mode: "day", day: d.day }));
    else if (d.i) open(items[+d.i]);
    else if (d.drop) { suggestion.blocks.splice(+d.drop, 1); Hub.refresh(); }
    else if ("plan" in d) plan(mode === "day" && day > today ? day : today);
    else if ("next" in d) plan(addDays(suggestion.day, 1));
    else if ("accept" in d) act(async () => { await post(`${P}/plan-day/accept`, { blocks: suggestion.blocks }); suggestion = null; }, "Plan saved");
    else if ("nope" in d) { suggestion = null; Hub.refresh(); }
    else if ("sched" in d) scheduleDialog().catch((err) => toast(err.message));
    else if ("feeds" in d) feedsDialog();
    else if (d.col) { const m = Math.floor(((e.clientY - b.getBoundingClientRect().top) / HOUR) * 2) * 30; timeDialog("event", { start: at(d.col, Math.min(m, 1380)), end: at(d.col, Math.min(m + 60, 1439)) }); }
  });
  // Drag a block or a one-off event to another time or day (mouse only; tap opens the form on a phone).
  el.addEventListener("pointerdown", (e) => {
    const b = e.target.closest(".pl-ev[data-i]"); if (!b || e.button || e.pointerType !== "mouse") return;
    const x = items[+b.dataset.i]; if (!(x.type === "block" || (x.type === "event" && !x.recur)) || x.start.slice(0, 10) !== x.end.slice(0, 10)) return;
    const len = minOf(x.end) - minOf(x.start), grab = e.clientY - b.getBoundingClientRect().top, sx = e.clientX, sy = e.clientY, resize = b.getBoundingClientRect().bottom - e.clientY < 9;
    let to = null;
    const move = (ev) => {
      if (!moved && Math.hypot(ev.clientX - sx, ev.clientY - sy) < 5) return;
      moved = true;
      if (resize) { // the bottom edge changes the length, in 15 minute steps
        const end = Math.min(1439, Math.max(minOf(x.start) + 15, Math.round((minOf(x.end) + ((ev.clientY - sy) / HOUR) * 60) / 15) * 15));
        b.style.height = `${((end - minOf(x.start)) / 60) * HOUR - 2}px`;
        to = { start_at: x.start, end_at: at(x.start.slice(0, 10), end) };
        return;
      }
      b.style.pointerEvents = "none";
      const c = document.elementFromPoint(ev.clientX, ev.clientY)?.closest(".pl-day"); if (!c) return;
      const m = Math.max(0, Math.min(1439 - len, Math.round((((ev.clientY - grab - c.getBoundingClientRect().top) / HOUR) * 60) / 15) * 15));
      c.appendChild(b); Object.assign(b.style, { top: `${(m / 60) * HOUR}px`, left: "0", width: "calc(100% - 3px)" });
      to = { start_at: at(c.dataset.col, m), end_at: at(c.dataset.col, m + len) };
    };
    const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); b.style.pointerEvents = ""; if (to) act(() => post(`${P}/${x.type}s/${x.id}`, to)); setTimeout(() => { moved = false; }, 0); };
    addEventListener("pointermove", move); addEventListener("pointerup", up);
  });
}

function open(x) {
  if (x.type === "task") return taskDialog(x.id).catch((e) => toast(e.message));
  if (x.type === "assignment" || x.type === "exam") return Hub.go(`#/tracker?course=${encodeURIComponent(x.course)}`);
  if (x.type === "study") return Hub.go("#/study");
  if (x.type === "event" || x.type === "block") return timeDialog(x.type, x);
  const when = x.start.length > 10 ? `${Hub.whenText(x.start)} to ${hm(x.end)}` : Hub.whenText(x.start);
  dialog(`<div class="sheet-body">${dialogHead(esc(x.title), esc(x.feed || x.code || ""))}<div>${esc(when)}</div>${x.location ? `<div class="muted">${esc(x.location)}</div>` : ""}${x.notes ? `<p class="small" style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(x.notes)}</p>` : ""}
    <div class="sheet-foot">${x.type === "class" ? `<button class="btn" data-skip>${x.cancelled ? "Class is back on" : "This one is cancelled"}</button><button class="btn" data-editclass>Edit class</button>` : '<span class="faint small">Read-only</span>'}<span class="spacer"></span><button class="btn" data-close>Close</button></div></div>`, (dlg) => {
    $("[data-editclass]", dlg)?.addEventListener("click", () => { dlg.close(); scheduleDialog(x.id).catch((err) => toast(err.message)); });
    $("[data-skip]", dlg)?.addEventListener("click", () => act(async () => { await post(`${P}/classes/${x.id}/skip`, { day: x.start.slice(0, 10), undo: x.cancelled }); dlg.close(); }));
  });
}

function timeDialog(type, x) {
  const ev = type === "event", s = x.first_start || x.start, e = x.first_end || x.end, whole = s.length === 10;
  dialog(`<form class="sheet-body">${dialogHead(x.id ? (ev ? "Edit event" : "Time block") : "New event", x.recur ? "Changes apply to every repeat" : "")}
    ${field("Name", `<input class="input" name="title" ${ev ? "required" : ""} maxlength="200" value="${esc(ev ? x.title || "" : x.own_title || "")}" placeholder="${esc(ev ? "" : x.title || "")}">`)}
    <div class="grid2">${field("Starts", `<span class="dt"><input class="input" type="date" name="sd" required value="${s.slice(0, 10)}"><input class="input" type="time" name="st" aria-label="Start time" ${ev ? "" : "required"} value="${whole ? "" : s.slice(11, 16)}"></span>`, ev ? "No time means all day" : "")}
      ${field("Ends", `<span class="dt"><input class="input" type="date" name="ed" required value="${e.slice(0, 10)}"><input class="input" type="time" name="et" aria-label="End time" value="${whole ? "" : e.slice(11, 16)}"></span>`)}</div>
    ${ev ? `<div class="grid2">${field("Place", `<input class="input" name="location" value="${esc(x.location || "")}">`)}${field("Repeats", repeatSelect(x.recur, x.recur_text))}</div>${field("Notes", `<textarea class="input" name="notes" rows="2">${esc(x.notes || "")}</textarea>`)}`
      : `<label class="row"><input type="checkbox" name="done" ${x.done ? "checked" : ""}> I did this</label>`}
    <div class="sheet-foot">${x.id ? `<button type="button" class="btn danger" data-delete>Delete${x.recur ? " all" : ""}</button>${x.recur ? '<button type="button" class="btn" data-one>Remove this one</button>' : ""}` : ""}<span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => {
    const f = $("form", dlg);
    f.addEventListener("submit", (evn) => {
      evn.preventDefault();
      const body = { title: f.title.value, start_at: f.st.value ? `${f.sd.value}T${f.st.value}` : f.sd.value, end_at: f.st.value ? (f.et.value ? `${f.ed.value}T${f.et.value}` : null) : f.ed.value };
      if (ev) { body.location = f.location.value; body.notes = f.notes.value; readRepeat(f, body); } else body.done = f.done.checked;
      act(async () => { await post(`${P}/${type}s${x.id ? `/${x.id}` : ""}`, body); dlg.close(); }, "Saved");
    });
    $("[data-delete]", dlg)?.addEventListener("click", () => act(async () => { await post(`${P}/${type}s/${x.id}/delete`, {}); dlg.close(); }, "Deleted"));
    $("[data-one]", dlg)?.addEventListener("click", () => act(async () => { await post(`${P}/events/${x.id}`, { skip_day: x.start.slice(0, 10) }); dlg.close(); }, "Removed"));
  });
}

async function scheduleDialog(editId = null) {
  const s = await api(`${P}/schedule`), c0 = s.classes.find((c) => c.id === editId) || { days: [] };
  dialog(`<div class="sheet-body">${dialogHead("Class schedule", "Repeats every week on the calendar")}
    <ul class="pl-subs">${s.classes.map((c) => `<li><span><b>${esc(c.label)}</b> <span class="muted small">${c.days.map((d) => DOW[d]).join(" ")} ${hm(`2000-01-01T${c.start_time}`)} to ${hm(`2000-01-01T${c.end_time}`)}${c.location ? ` · ${esc(c.location)}` : ""}</span></span><span class="spacer"></span><button type="button" class="btn small" data-editclass="${c.id}" aria-label="Edit ${esc(c.label)}">Edit</button><button type="button" class="icon-btn sm" data-del="classes/${c.id}" aria-label="Delete ${esc(c.label)}">✕</button></li>`).join("") || '<li class="muted">No classes yet.</li>'}</ul>
    <form data-class style="display:grid;gap:12px"><h3>${editId ? `Edit ${esc(c0.label)}` : "Add a class"}</h3><div class="grid2">${field("Course", `<select class="input" name="course_id">${options(s.courses, c0.course_id, "code", "Not a course")}</select>`)}${field("Kind", `<select class="input" name="kind">${s.kinds.map((k) => `<option value="${k}" ${k === c0.kind ? "selected" : ""}>${Hub.cap(k.replace("_", " "))}</option>`).join("")}</select>`)}</div>
      ${field("Name (optional for a course)", `<input class="input" name="title" value="${esc(c0.title || "")}">`)}
      <div class="row wrap">${DOW.map((d, i) => `<label class="chip"><input type="checkbox" name="days" value="${i}" ${c0.days.includes(i) ? "checked" : ""}>${d}</label>`).join("")}</div>
      <div class="grid3">${field("From", `<input class="input" type="time" name="start_time" required value="${esc(c0.start_time || "")}">`)}${field("To", `<input class="input" type="time" name="end_time" required value="${esc(c0.end_time || "")}">`)}${field("Room", `<input class="input" name="location" value="${esc(c0.location || "")}">`)}</div>
      <div class="grid2">${field("First day (optional)", `<input class="input" type="date" name="starts_on" value="${esc(c0.starts_on || "")}">`)}${field("Last day (optional)", `<input class="input" type="date" name="ends_on" value="${esc(c0.ends_on || "")}">`)}</div><div class="row">${editId ? '<button type="button" class="btn" data-canceledit>Cancel</button>' : ""}<button class="btn primary" style="flex:1">${editId ? "Save class" : "Add class"}</button></div></form>
    <form data-break style="display:grid;gap:12px"><h3>Days with no classes</h3><ul class="pl-subs">${s.breaks.map((b) => `<li><span>${esc(b.title)} <span class="muted small">${b.starts_on} to ${b.ends_on}</span></span><button type="button" class="icon-btn sm" data-del="breaks/${b.id}" aria-label="Delete">✕</button></li>`).join("")}</ul>
      <div class="grid3">${field("Name", '<input class="input" name="title" placeholder="Spring break">')}${field("First day", '<input class="input" type="date" name="starts_on" required>')}${field("Last day", '<input class="input" type="date" name="ends_on">')}</div><button class="btn">Add break</button></form></div>`, (dlg) => {
    const again = (fn) => act(async () => { await fn(); dlg.close(); scheduleDialog(); });
    $("[data-class]", dlg).addEventListener("submit", (e) => { e.preventDefault(); const f = new FormData(e.target); again(() => post(`${P}/classes${editId ? `/${editId}` : ""}`, { ...Object.fromEntries(f), days: f.getAll("days").map(Number) })); });
    $("[data-break]", dlg).addEventListener("submit", (e) => { e.preventDefault(); again(() => post(`${P}/breaks`, Object.fromEntries(new FormData(e.target)))); });
    dlg.addEventListener("click", (e) => { const b = e.target.closest("[data-del], [data-editclass], [data-canceledit]"); if (!b) return;
      if (b.dataset.del) again(() => post(`${P}/${b.dataset.del}/delete`, {})); else { dlg.close(); scheduleDialog(+b.dataset.editclass || null).catch((err) => toast(err.message)); } });
    if (editId) $("[data-class]", dlg).scrollIntoView();
  });
}

async function feedsDialog() {
  const { feeds } = await api(`${P}/feeds`);
  dialog(`<div class="sheet-body">${dialogHead("Other calendars", "Read-only. Nothing is ever written back.")}
    <ul class="pl-subs">${feeds.map((f) => `<li><label><input type="checkbox" data-on="${f.id}" ${f.enabled ? "checked" : ""}><span>${esc(f.name)} <span class="muted small">${Hub.plural(f.events, "event")}${f.url ? "" : ", from a file"}</span>${f.error ? `<div class="chip bad">Could not update: ${esc(f.error)}</div>` : ""}</span></label><button type="button" class="icon-btn sm" data-del="${f.id}" aria-label="Remove ${esc(f.name)}">✕</button></li>`).join("") || '<li class="muted">None yet.</li>'}</ul>
    <form style="display:grid;gap:12px"><h3>Add a calendar</h3><div class="grid2">${field("Name", '<input class="input" name="name" required placeholder="Personal">')}${field("Colour", '<input type="color" name="color" value="#6b7280">')}</div>
      ${field("Calendar link (.ics)", '<input class="input" name="url" placeholder="https://…/basic.ics">', "Google: calendar settings, Secret address in iCal format. UB Learns: Calendar, Subscribe. The link stays on this PC.")}
      ${field("Or a file", '<input class="input file" type="file" name="file" accept=".ics,text/calendar">')}<button class="btn primary">Add calendar</button></form></div>`, (dlg) => {
    const again = (fn) => act(async () => { await fn(); dlg.close(); feedsDialog(); });
    $("form", dlg).addEventListener("submit", async (e) => { e.preventDefault(); const f = e.target; const text = f.file.files[0] ? await f.file.files[0].text() : ""; again(() => post(`${P}/feeds`, { name: f.name.value, color: f.color.value, url: f.url.value.trim(), text })); });
    dlg.addEventListener("change", (e) => { if (e.target.dataset.on) act(() => post(`${P}/feeds/${e.target.dataset.on}`, { enabled: e.target.checked })); });
    dlg.addEventListener("click", (e) => { const b = e.target.closest("[data-del]"); if (b) again(() => post(`${P}/feeds/${b.dataset.del}/delete`, {})); });
  });
}

Hub.feature("planner", {
  pages: [{ id: "calendar", title: "Calendar", icon: "today", group: "plan", render: renderCalendar }],
  widgets: [{ id: "planner.agenda", title: "Schedule", icon: "today", size: "m", default: true, link: "#/calendar?mode=day", async render(el) {
    const { agenda, next } = await api(`${P}/today`), now = `${todayStr()}T${pad(new Date().getHours())}:${pad(new Date().getMinutes())}`;
    el.innerHTML = agenda.length ? `<ul class="pl-list">${agenda.map((x) => `<li class="pl-row ${x.end <= now ? "done" : ""}" style="--cc:${colorOf(x)}"><i class="dot" style="margin-top:7px"></i><div class="pl-main"><span class="pl-title">${esc(x.title)}</span><div class="pl-meta">${hm(x.start)} to ${hm(x.end)}${x.location ? ` · ${esc(x.location)}` : ""}${next && x.start === next.start && x.id === next.id ? `<span class="chip accent">${x.start <= now ? "Now" : "Next"}</span>` : ""}</div></div></li>`).join("")}</ul>` : '<div class="empty">Nothing scheduled today.</div>';
  } }],
  settings: { title: "Planning", async render(el) {
    const p = await api(`${P}/prefs`);
    el.innerHTML = `<form class="card-pad" style="display:grid;gap:12px"><p class="muted small" style="margin:0">Used by the calendar and Plan my day.</p>
      <div class="grid2">${field("Plan work from", `<input class="input" type="time" name="day_start" required value="${esc(p.day_start)}">`)}${field("Until", `<input class="input" type="time" name="day_end" required value="${esc(p.day_end)}">`)}</div>
      <div class="grid3">${field("Longest block (min)", `<input class="input" type="number" min="25" max="240" name="max_block" required value="${p.max_block}">`)}${field("Break between (min)", `<input class="input" type="number" min="0" max="60" name="break_min" required value="${p.break_min}">`)}
      ${field("Week starts on", `<select class="input" name="week_start"><option value="0">Monday</option><option value="6" ${p.week_start === 6 ? "selected" : ""}>Sunday</option></select>`)}</div><div><button class="btn primary">Save</button></div></form>`;
    $("form", el).addEventListener("submit", async (e) => { e.preventDefault(); try { await post(`${P}/prefs`, Object.fromEntries(new FormData(e.target))); toast("Saved"); } catch (err) { toast(err.message); } });
  } },
  actions: [{ id: "planner.event", title: "New event", icon: "today", keywords: "calendar meeting", run: () => Hub.capture({ type: "event" }) }],
  captures: [{ id: "event", label: "Event", icon: "today", prefixes: ["event", "meet"], placeholder: "study group thu 3-5pm", async submit(text) {
    const e = await post(`${P}/events/quick`, { text });
    return { message: `Event saved: ${e.title}`, url: `#/calendar?day=${e.start_at.slice(0, 10)}` };
  } }],
});
