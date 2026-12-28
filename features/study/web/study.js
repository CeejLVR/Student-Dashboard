/* Study page: tabs, the plan and the focus timer. Other tabs live in the study-*.js files beside this one. */
import { rich } from "./study-text.js";
import { cardsTab, reviewTab, noteDialog } from "./study-cards.js";
import { quizTab, quizRun, mistakesTab, mistakeDialog } from "./study-quiz.js";
import { topicsTab, examsTab, statsTab } from "./study-insight.js";

const { $, esc, api, post, del, toast, icon, dialog, dialogHead, field, parse, fmtTime, fmtDay, relDay, plural, courseChip, courseColor } = Hub;
const TABS = [["plan", "Plan"], ["cards", "Cards"], ["quiz", "Quiz"], ["mistakes", "Mistakes"], ["topics", "Topics"], ["exams", "Exams"], ["stats", "Stats"]];
const RENDER = { plan: planTab, cards: cardsTab, review: reviewTab, quiz: quizTab, run: quizRun, mistakes: mistakesTab, topics: topicsTab, exams: examsTab, stats: statsTab };
const PARENT = { review: "cards", run: "quiz" };
export const hours = (m) => (m < 60 ? `${Math.round(m)} min` : `${Math.floor(m / 60)} h${Math.round(m % 60) ? ` ${Math.round(m % 60)} min` : ""}`);

async function renderStudy(el, { params, path }) {
  const tab = RENDER[path[0]] ? path[0] : "plan";
  const active = PARENT[tab] || tab;
  el.innerHTML = `<nav class="st-tabs" aria-label="Study sections">${TABS.map(([id, t]) => `<a href="#/study/${id}" ${id === active ? 'aria-current="page"' : ""}>${t}</a>`).join("")}</nav><div class="st-body"></div>`;
  $('.st-tabs [aria-current]', el).scrollIntoView({ block: "nearest", inline: "center" });
  return RENDER[tab]($(".st-body", el), { params, path: path.slice(1) });
}

/* ---------- Plan */
const dayKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
function blockRow(s) {
  const a = parse(s.planned_start), b = parse(s.planned_end), mins = Math.round((b - a) / 60000);
  const missed = !s.completed && b < new Date();
  return `<li class="st-block ${s.completed ? "done" : ""}" style="--cc:${s.course ? courseColor(s.course) : "var(--accent)"}">
    <button type="button" class="st-check" data-done="${s.id}" aria-pressed="${!!s.completed}" aria-label="Mark ${esc(s.title)} done">${s.completed ? icon("check") : ""}</button>
    <button type="button" class="st-block-main" data-edit="${s.id}"><b>${esc(s.title)}</b><span class="faint small">${esc(fmtTime(a))}, ${mins} min${s.why ? ` · ${esc(s.why)}` : ""}${s.locked ? " · fixed" : ""}${missed ? " · missed" : ""}</span>${s.clash ? `<span class="small st-clash">Overlaps ${esc(s.clash)}. Re-plan or move it.</span>` : ""}</button>
    ${s.code ? courseChip(s.code, s.course) : ""}
    ${s.completed ? "" : s.kind === "cards" ? `<a class="btn small" href="#/study/review">Review</a>` : `<button type="button" class="btn small" data-start="${s.id}" data-min="${mins}">Start</button>`}</li>`;
}
const empty = (name, title, text) => `<div class="empty">${icon(name)}<div><b>${title}</b></div><div class="small">${text}</div></div>`;

function examLine(e) {
  return `<a class="st-exam" href="#/study/exams"><span class="st-days"><b>${e.days_left}</b>${e.days_left === 1 ? "day" : "days"}</span><span class="st-grow"><b>${esc(e.title)}</b><span class="faint small">${esc(fmtDay(parse(e.at)))}${e.weight ? ` · ${e.weight}% of grade` : ""}${e.ready == null ? "" : ` · ${e.ready}% ready`}</span></span>${courseChip(e.code, e.course)}</a>`;
}

async function planTab(el) {
  const d = await api("/api/study");
  const today = dayKey(new Date());
  const now = d.sessions.filter((s) => s.planned_start.startsWith(today));
  const later = {};
  d.sessions.filter((s) => s.planned_start.slice(0, 10) > today).forEach((s) => (later[s.planned_start.slice(0, 10)] ||= []).push(s));
  const goal = d.week.goal_hours * 60;
  el.innerHTML = `<div class="page-head"><div><h1>Study plan</h1><div class="muted small">${d.streak.days ? `${plural(d.streak.days, "day")} in a row${d.streak.today ? "" : ", study today to keep it"}` : "Study today to start a streak"}</div></div>
      <div class="row wrap"><button class="btn" data-hours>${icon("clock")}Study times</button><button class="btn" data-add>Add block</button><button class="btn primary" data-plan>${d.sessions.length ? "Re-plan" : "Plan my studying"}</button></div></div>
    <div data-short></div>
    <div class="grid cols-main"><div class="stack">
      <section class="card"><div class="card-head"><h2>Today</h2><span class="faint small">${now.length ? `${now.filter((s) => s.completed).length} of ${now.length} done` : ""}</span></div>
        ${now.length ? `<ul class="st-list">${now.map(blockRow).join("")}</ul>` : empty("clock", "Nothing planned today", "Plan my studying fills your free study times, nearest and heaviest work first.")}</section>
      <section class="card"><div class="card-head"><h2>Next days</h2></div>
        ${Object.entries(later).map(([day, list], i) => `<details class="st-day" ${i < 2 ? "open" : ""}><summary><b>${esc(relDay(parse(day)))}</b><span class="faint small">${plural(list.length, "block")}, ${hours(list.reduce((n, s) => n + (parse(s.planned_end) - parse(s.planned_start)) / 60000, 0))}</span></summary><ul class="st-list">${list.map(blockRow).join("")}</ul></details>`).join("") || `<div class="empty small">No blocks yet.</div>`}</section>
    </div><div class="stack">
      <section class="card card-pad st-due"><div class="row"><div class="st-grow"><h2>${d.due.total ? `${plural(d.due.total, "card")} to review` : "Cards are done for today"}</h2><div class="faint small">${d.due.review + d.due.learning} due, ${d.due.new} new</div></div><a class="btn ${d.due.total ? "primary" : ""}" href="#/study/${d.due.total ? "review" : "cards"}">${d.due.total ? "Review" : "Open"}</a></div></section>
      <section class="card card-pad" data-timer></section>
      <section class="card card-pad"><div class="row"><h2 class="st-grow">This week</h2><span class="small">${hours(d.week.minutes)}${goal ? ` of ${d.week.goal_hours} h` : ""}</span></div>
        ${goal ? `<div class="bar st-gap"><i style="width:${Math.min(100, d.week.minutes / goal * 100)}%"></i></div>` : ""}
        ${d.week.courses.filter((c) => c.minutes || c.goal_hours).map((c) => `<div class="row st-week">${courseChip(c.code, c.course)}<span class="st-grow"></span><span class="small muted">${hours(c.minutes)}${c.goal_hours ? ` of ${c.goal_hours} h` : ""}</span></div>`).join("")}</section>
      <section class="card"><div class="card-head"><h2>Exams</h2><a href="#/study/exams">Prepare</a></div>${d.exams.slice(0, 4).map(examLine).join("") || `<div class="empty small">No upcoming exams in the tracker.</div>`}</section>
      <section class="card"><div class="card-head"><h2>Time needed</h2></div><div class="faint small st-note">The planner uses these. It learns from time you log on finished work, and you can change any.</div>
        <ul class="st-list">${d.work.slice(0, 8).map((w) => `<li class="st-est"><span class="st-grow"><b>${esc(w.title)}</b><span class="faint small">Due ${esc(relDay(parse(w.due_at)))} · ${hours(w.left)} left${w.learned ? " · from your past work" : ""}</span></span><label><input class="input" type="number" min="5" step="5" value="${w.estimate}" data-est="${w.assignment_id}" aria-label="Minutes needed for ${esc(w.title)}"> min</label></li>`).join("") || `<li class="faint small">No open assignments.</li>`}</ul></section>
    </div></div>`;
  const again = () => planTab(el);
  const byId = Object.fromEntries(d.sessions.map((s) => [s.id, s]));
  const stop = drawTimer($("[data-timer]", el));
  $("[data-plan]", el).addEventListener("click", async (e) => {
    e.target.disabled = true;
    try {
      const r = await post("/api/study/plan", {});
      await again();
      toast(r.made ? `${plural(r.made, "block")} planned` : "No free study time to fill");
      if (r.short.length) $("[data-short]", el).innerHTML = `<div class="notice policy st-gap">${icon("alert")}<div><b>Not enough study time before these are due.</b> ${r.short.map((x) => `${esc(x.title)}: ${hours(x.minutes)} short`).join(". ")}. Add study times or lower an estimate.</div></div>`;
    } catch (err) { toast(err.message); e.target.disabled = false; }
  });
  $("[data-hours]", el).addEventListener("click", () => prefsDialog());
  $("[data-add]", el).addEventListener("click", () => blockDialog(null, again));
  el.querySelectorAll("[data-est]").forEach((i) => i.addEventListener("change", () => post(`/api/study/assignments/${i.dataset.est}/minutes`, { minutes: i.value }).then(() => toast("Saved. Re-plan to use it."), (e) => toast(e.message))));
  el.querySelectorAll(".st-list").forEach((list) => list.addEventListener("click", async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    try {
      if (b.dataset.done) { await post(`/api/study/sessions/${b.dataset.done}`, { completed: b.getAttribute("aria-pressed") !== "true" }); again(); }
      else if (b.dataset.edit) blockDialog(byId[b.dataset.edit], again);
      else if (b.dataset.start) { await startTimer({ session_id: +b.dataset.start, minutes: +b.dataset.min }); window.scrollTo({ top: 0 }); }
    } catch (err) { toast(err.message); }
  }));
  return stop;
}

/* Course and topic pickers that stay in step. */
export function refFields(l, v = {}) {
  return `<div class="grid2">${field("Course", `<select class="input" name="course_id"><option value="">None</option>${l.courses.map((c) => `<option value="${c.id}" ${c.id === +v.course_id ? "selected" : ""}>${esc(c.code || c.name)}</option>`).join("")}</select>`)}
    ${field("Topic", `<select class="input" name="topic_id" data-topic="${esc(v.topic_id ?? "")}"></select>`)}</div>`;
}
export function bindRefs(form, l) {
  const c = form.elements.course_id, t = form.elements.topic_id;
  const fill = () => { t.innerHTML = `<option value="">None</option>` + l.topics.filter((x) => String(x.course_id) === c.value).map((x) => `<option value="${x.id}" ${String(x.id) === t.dataset.topic ? "selected" : ""}>${esc(x.name)}</option>`).join(""); };
  c.addEventListener("change", fill); fill();
}
export const lists = () => api("/api/study/lists");
export const formData = (f) => Object.fromEntries([...new FormData(f)].filter(([, v]) => typeof v === "string"));
/* Submit a dialog form: errors stay in the dialog, success closes it. */
export function onSubmit(dlg, fn) {
  const f = $("form", dlg);
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const b = e.submitter; if (b) b.disabled = true;
    try { if (await fn(formData(f), f, b) !== false) dlg.close(); }
    catch (err) { toast(err.message); }
    if (b) b.disabled = false;
  });
}

async function blockDialog(s, done) {
  const l = await lists();
  const start = s ? s.planned_start.slice(0, 16) : `${dayKey(new Date())}T${String(Math.min(23, new Date().getHours() + 1)).padStart(2, "0")}:00`;
  const mins = s ? Math.round((parse(s.planned_end) - parse(s.planned_start)) / 60000) : 50;
  dialog(`<form class="sheet-body">${dialogHead(s ? "Edit block" : "Add study block")}
    ${field("What", `<input class="input" name="title" maxlength="200" value="${esc(s?.title || "")}" ${s ? "" : 'placeholder="Practice problems, reading"'}>`)}
    ${s ? "" : refFields(l) + field("Assignment", `<select class="input" name="assignment_id"><option value="">None</option>${l.assignments.map((a) => `<option value="${a.id}">${esc(a.title)}</option>`).join("")}</select>`)}
    <div class="grid2">${field("Start", `<input class="input" type="datetime-local" name="start" value="${start}" required>`)}${field("Minutes", `<input class="input" type="number" name="minutes" min="5" max="600" value="${mins}" required>`)}</div>
    <div class="sheet-foot">${s ? `<button type="button" class="btn danger" data-del>Delete</button>` : ""}<span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => {
    if (!s) bindRefs($("form", dlg), l);
    $("[data-del]", dlg)?.addEventListener("click", async () => { await del(`/api/study/sessions/${s.id}`); dlg.close(); done(); });
    onSubmit(dlg, async (v) => {
      if (s && v.start === start && +v.minutes === mins) { delete v.start; delete v.minutes; }
      await post(`/api/study/sessions${s ? `/${s.id}` : ""}`, v); done();
    });
  });
}

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
async function prefsDialog() {
  const { prefs: p } = await lists();
  const n = (label, name, min, max, hint = "", step = 1, value = p[name]) => field(label, `<input class="input" type="number" name="${name}" min="${min}" max="${max}" step="${step}" value="${value}" required>`, hint);
  dialog(`<form class="sheet-body">${dialogHead("Study times and goals")}
    <h3>When you can study</h3><div class="faint small">Separate times with commas. Leave a day empty to keep it free. Classes and events on your calendar are skipped by themselves.</div>
    ${DAYS.map((d, i) => `<label class="st-win"><span>${d}</span><input class="input" name="w${i}" value="${esc(p.windows[i])}" placeholder="16:00-18:00, 19:00-21:00"></label>`).join("")}
    <h3>Plan</h3><div class="grid3">${n("Block length", "block_min", 15, 180, "minutes")}${n("Break between", "gap_min", 0, 60, "minutes")}${n("Plan ahead", "horizon_days", 3, 60, "days")}</div>
    <h3>Timer and goal</h3><div class="grid3">${n("Focus", "focus_min", 5, 180, "minutes")}${n("Break", "break_min", 1, 60, "minutes")}${n("Weekly goal", "weekly_goal_hours", 0, 100, "hours", 0.5)}</div>
    <h3>Flashcards</h3><div class="grid3">${n("New cards", "new_per_day", 0, 500, "a day")}${n("Reviews", "reviews_per_day", 0, 5000, "a day at most")}${n("Aim to remember", "retention", 70, 97, "percent; higher means more reviews", 1, Math.round(p.retention * 100))}</div>
    <div class="sheet-foot"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => onSubmit(dlg, async (v) => {
    const windows = {};
    DAYS.forEach((_, i) => { windows[i] = v[`w${i}`]; delete v[`w${i}`]; });
    await post("/api/study/prefs", { ...v, retention: v.retention / 100, windows });
    toast("Saved. Re-plan to use new study times."); Hub.refresh();
  }));
}

/* ---------- Focus timer: state comes from the server, the ticking happens here */
let active = null, syncedAt = 0, ticker = null, rang = false;
const pill = document.createElement("a");
pill.className = "st-pill"; pill.href = "#/study/plan"; pill.hidden = true;
document.body.append(pill);
const elapsed = () => active.elapsed_sec + (active.paused_at ? 0 : (Date.now() - syncedAt) / 1000);
function clock() {
  const e = elapsed(), s = Math.max(0, Math.round(active.planned_min ? active.planned_min * 60 - e : e));
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60;
  return `${h ? `${h}:${String(m).padStart(2, "0")}` : m}:${String(s % 60).padStart(2, "0")}`;
}
const over = () => active?.planned_min && elapsed() >= active.planned_min * 60;
function setActive(a) {
  active = a; syncedAt = Date.now(); rang = false;
  clearInterval(ticker);
  if (a) ticker = setInterval(tick, 500);
  tick();
  Hub.emit("study.timer", a);
}
function tick() {
  pill.hidden = !active || /^#\/study(\/plan)?$/.test(location.hash.split("?")[0]);
  if (!active) return;
  const t = over() ? "Done" : clock();
  pill.innerHTML = `${icon("clock")}<b>${t}</b>${active.paused_at ? " paused" : ""}`;
  document.querySelectorAll("[data-clock]").forEach((x) => { x.textContent = t; });
  if (over() && !rang) { rang = true; chime(); toast("Focus time is up"); Hub.emit("study.timer", active); }
}
async function chime() {
  try {
    if (!(await lists()).prefs.sound) return;
    const ctx = new AudioContext();
    [660, 880].forEach((f, i) => { const o = ctx.createOscillator(), g = ctx.createGain(); o.frequency.value = f; g.gain.setValueAtTime(0.15, ctx.currentTime + i * 0.25); g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.25 + 0.5); o.connect(g).connect(ctx.destination); o.start(ctx.currentTime + i * 0.25); o.stop(ctx.currentTime + i * 0.25 + 0.5); });
  } catch { /* the browser may refuse sound before a click */ }
}
export async function startTimer(body) { setActive((await post("/api/study/focus", body)).active); toast("Timer started"); }
async function timerAction(body) { const r = await post("/api/study/focus/active", body); setActive(r.active); return r; }

function drawTimer(box) {
  const draw = async () => {
    if (!box.isConnected && box.dataset.drawn) return;
    box.dataset.drawn = "1";
    if (active) {
      box.innerHTML = `<div class="row"><h2 class="st-grow">Focus timer</h2>${active.code ? courseChip(active.code, active.course) : ""}</div>
        <div class="st-clock" data-clock>${over() ? "Done" : clock()}</div><div class="muted small st-center">${esc(active.label || active.assignment || active.topic || "Focus")}</div>
        <div class="row wrap st-center">${over() ? `<button class="btn small" data-a="extend">5 more minutes</button>` : `<button class="btn small" data-a="${active.paused_at ? "resume" : "pause"}">${active.paused_at ? "Resume" : "Pause"}</button>`}
        <button class="btn small primary" data-a="finish">Finish and log</button><button class="btn small danger" data-a="discard">Discard</button></div>`;
      box.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", async () => {
        try {
          const had = active;
          const r = await timerAction({ action: b.dataset.a, minutes: 5, done: b.dataset.a === "finish" && over() });
          if (r.logged) { toast(`${hours(r.logged.minutes)} logged`); if (had.session_id) Hub.refresh(); }
        } catch (err) { toast(err.message); }
      }));
      return;
    }
    const l = await lists();
    box.innerHTML = `<form><div class="row"><h2 class="st-grow">Focus timer</h2><button type="button" class="btn small" data-log>Log time</button></div>
      <div class="seg st-gap" role="group" aria-label="Length">${[l.prefs.focus_min, 50, 90, 0].filter((x, i, a) => a.indexOf(x) === i).map((m, i) => `<button type="button" data-len="${m}" aria-pressed="${!i}">${m ? `${m} min` : "Open"}</button>`).join("")}</div>
      ${refFields(l)}<button class="btn primary st-wide">Start focus</button></form>`;
    const f = $("form", box); bindRefs(f, l);
    f.addEventListener("click", (e) => { const b = e.target.closest("[data-len]"); if (b) f.querySelectorAll("[data-len]").forEach((x) => x.setAttribute("aria-pressed", x === b)); });
    f.addEventListener("submit", (e) => { e.preventDefault(); startTimer({ ...formData(f), minutes: +$('[data-len][aria-pressed="true"]', f).dataset.len }).catch((err) => toast(err.message)); });
    $("[data-log]", f).addEventListener("click", logDialog);
  };
  draw();
  return Hub.on("study.timer", draw);
}
async function logDialog() {
  const [l, { recent }] = await Promise.all([lists(), api("/api/study/focus")]);
  dialog(`<form class="sheet-body">${dialogHead("Log study time")}${refFields(l)}
    <div class="grid2">${field("Started", `<input class="input" type="datetime-local" name="started_at" value="${dayKey(new Date())}T12:00">`)}${field("Minutes", `<input class="input" type="number" name="minutes" min="1" max="1440" value="50" required>`)}</div>
    ${field("Note", `<input class="input" name="note" maxlength="500">`)}
    <div class="sheet-foot"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Log time</button></div>
    <h3>Recent</h3><ul class="st-list">${recent.slice(0, 12).map((r) => `<li class="row"><span class="st-grow small">${esc(fmtDay(parse(r.started_at)))}, ${hours(r.minutes)} ${esc(r.label || r.topic || "")}</span>${r.code ? courseChip(r.code, r.course) : ""}<button type="button" class="btn small danger" data-rm="${r.id}">Delete</button></li>`).join("") || `<li class="faint small">Nothing logged yet.</li>`}</ul></form>`, (dlg) => {
    bindRefs($("form", dlg), l);
    dlg.addEventListener("click", async (e) => { const b = e.target.closest("[data-rm]"); if (b) { await del(`/api/study/focus/${b.dataset.rm}`); b.closest("li").remove(); } });
    onSubmit(dlg, async (v) => { await post("/api/study/focus/log", v); toast("Time logged"); Hub.refresh(); });
  });
}
api("/api/study/focus").then((r) => setActive(r.active)).catch(() => {});
window.addEventListener("hashchange", tick);
document.addEventListener("visibilitychange", () => { if (!document.hidden && active) api("/api/study/focus").then((r) => setActive(r.active)).catch(() => {}); });

/* ---------- Registration */
Hub.feature("study", {
  icons: { mistake: '<circle cx="12" cy="12" r="8.5"/><path d="M9 9l6 6M15 9l-6 6"/>' },
  pages: [{ id: "study", title: "Study", icon: "study", group: "study", render: renderStudy, badge: async () => (await api("/api/study/decks")).due.total }],
  widgets: [
    { id: "plan", title: "Today's plan", icon: "clock", size: "m", default: true, link: "#/study", async render(el) {
      const d = await api("/api/study"), today = dayKey(new Date());
      const list = d.sessions.filter((s) => s.planned_start.startsWith(today));
      el.innerHTML = list.length ? `<ul class="st-list">${list.map(blockRow).join("")}</ul>` : `<div class="empty small">Nothing planned today.<br><button class="btn small st-gap" data-plan>Plan my studying</button></div>`;
      el.onclick = async (e) => {
        const b = e.target.closest("button"); if (!b) return;
        try {
          if (b.dataset.done) await post(`/api/study/sessions/${b.dataset.done}`, { completed: b.getAttribute("aria-pressed") !== "true" });
          else if (b.dataset.edit) return Hub.go("#/study");
          else if (b.dataset.start) await startTimer({ session_id: +b.dataset.start, minutes: +b.dataset.min });
          else await post("/api/study/plan", {});
          Hub.refreshWidget("plan");
        } catch (err) { toast(err.message); }
      };
    } },
    { id: "study.cards", title: "Flashcards", icon: "cards", size: "s", default: true, link: "#/study/cards", async render(el) {
      const { due } = await api("/api/study/decks");
      el.innerHTML = `<div class="card-pad"><div class="st-big">${due.total}</div><div class="faint small">${due.learning + due.review} due, ${due.new} new</div><a class="btn small ${due.total ? "primary" : ""} st-gap" href="#/study/${due.total ? "review" : "cards"}">${due.total ? "Review now" : "Browse cards"}</a></div>`;
    } },
    { id: "study.exams", title: "Exam countdown", icon: "alert", size: "s", link: "#/study/exams", async render(el) {
      el.innerHTML = (await api("/api/study")).exams.slice(0, 4).map(examLine).join("") || `<div class="empty small">No upcoming exams.</div>`;
    } },
  ],
  actions: [
    { id: "study.review", title: "Review flashcards", icon: "cards", keywords: "study cards due", run: () => Hub.go("#/study/review") },
    { id: "study.card", title: "New flashcard", icon: "cards", keywords: "add card cloze", run: () => noteDialog(null, () => Hub.refresh()) },
    { id: "study.quiz", title: "Start a practice quiz", icon: "check", keywords: "test exam questions", run: () => Hub.go("#/study/quiz") },
    { id: "study.mistake", title: "Log a mistake", icon: "mistake", keywords: "error wrong", run: () => mistakeDialog(null, () => Hub.refresh()) },
    { id: "study.focus", title: "Start a focus timer", icon: "clock", keywords: "pomodoro time", run: async () => { try { await startTimer({ minutes: (await lists()).prefs.focus_min }); } catch (e) { toast(e.message); } } },
    { id: "study.plan", title: "Plan my studying", icon: "clock", keywords: "schedule planner", run: async () => { const r = await post("/api/study/plan", {}); toast(`${plural(r.made, "block")} planned`); Hub.go("#/study"); } },
  ],
  captures: [{ id: "flashcard", label: "Flashcard", icon: "cards", prefixes: ["card"], placeholder: "Question :: answer, or a sentence with {{c1::hidden}} words",
    async submit(text) {
      const r = await post("/api/study/notes/bulk", { text });
      if (!r.added) throw new Error("Write it as: question :: answer");
      return { message: `${plural(r.added, "card")} added`, url: "#/study/cards" };
    } }],
});
