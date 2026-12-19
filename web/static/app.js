/* Study Hub dashboard: plain JavaScript, hash routing, no build step.
   All text from the database goes through esc() before it reaches innerHTML. */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const view = $("#view");
const state = { courses: [], colors: {}, overview: null, chat: {}, cardIndex: 0 };

const ICON = {
  today: '<path d="M4 6h16v14H4z"/><path d="M4 10h16M9 3v4M15 3v4"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2"/>',
  tracker: '<path d="M9 6h11M9 12h11M9 18h11"/><path d="M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2"/>',
  chat: '<path d="M5 5h14v10H9l-4 4z"/>',
  study: '<path d="M4 5h7a2 2 0 012 2v12a2 2 0 00-2-2H4zM20 5h-7a2 2 0 00-2 2v12a2 2 0 012-2h7z"/>',
  library: '<path d="M4 5h4v14H4zM10 5h4v14h-4zM16 6l3.5-1 2.5 13.5-3.5 1z"/>',
  file: '<path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5"/>',
  cards: '<rect x="3" y="7" width="14" height="12" rx="2"/><path d="M7 4h12a2 2 0 012 2v9"/>',
  cloud: '<path d="M7 18a4 4 0 01-.5-8 6 6 0 0111.5 1.5A3.3 3.3 0 0117.5 18z"/>',
  clock: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
  shield: '<path d="M12 3l7 3v6c0 4-3 7.5-7 9-4-1.5-7-5-7-9V6z"/>',
  alert: '<path d="M12 4l9 16H3z"/><path d="M12 10v4M12 17v.5"/>',
  open: '<path d="M14 4h6v6M20 4l-9 9M18 14v6H4V6h6"/>',
  send: '<path d="M4 12l16-8-6 16-2-7z"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8v.5"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 01-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 010-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 014 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 010 4h-.1a1.7 1.7 0 00-1.5 1z"/>',
  up: '<path d="M6 15l6-6 6 6"/>',
  down: '<path d="M6 9l6 6 6-6"/>',
};
const icon = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true">${ICON[name] || ""}</svg>`;
const LABELS = { today: "Today", search: "Search", tracker: "Tracker", chat: "Chat", study: "Study", library: "Library" };

/* ---------- Settings: saved in the Study Hub database (so phone and PC share them) and
   cached in localStorage (so the look applies before the first paint). */
const DEFAULTS = {
  theme: "system", accent: "", density: "comfortable", text: "m", radius: "round", nav: "full", side: "left",
  width: "normal", motion: "on", name: "Christian", startPage: "today",
  tabs: ["today", "search", "tracker", "chat", "study", "library"], hidden: [],
  today: { ask: true, stats: true, upcoming: true, plan: true, courses: true, gaps: true },
  courseColors: {},
};
const THEMES = [
  ["system", "Match system"], ["paper", "Paper"], ["midnight", "Midnight"], ["ocean", "Ocean"],
  ["sunset", "Sunset"], ["forest", "Forest"], ["graphite", "Graphite"], ["contrast", "High contrast"],
];
const ACCENTS = ["#315efb", "#0b84a5", "#0f8f86", "#1d8a5b", "#e0592a", "#d9822b", "#c2416b", "#7c4dff", "#a78bfa", "#1b1d22"];
const LS_KEY = "studyhub.settings";
let saveTimer = null;
state.savedAt = null;

function readLocal() { try { return JSON.parse(localStorage.getItem(LS_KEY) || "{}"); } catch { return {}; } }
const HEX = /^#[0-9a-f]{6}$/i;
const CHOICES = {
  theme: THEMES.map((t) => t[0]), density: ["comfortable", "compact"], text: ["s", "m", "l", "xl"],
  radius: ["round", "soft", "square"], nav: ["full", "icons"], side: ["left", "right"],
  width: ["normal", "wide", "full"], motion: ["on", "off"],
};
function mergeSettings(raw) {
  // Only known keys and allowed values survive, so an imported or stale file can't break the page.
  raw = raw && typeof raw === "object" ? raw : {};
  const out = structuredClone(DEFAULTS);
  for (const [k, allowed] of Object.entries(CHOICES)) if (allowed.includes(raw[k])) out[k] = raw[k];
  if (raw.accent === "" || HEX.test(raw.accent)) out.accent = raw.accent;
  if (typeof raw.name === "string") out.name = raw.name.slice(0, 40);
  if (typeof raw.startPage === "string") out.startPage = raw.startPage;
  if (Array.isArray(raw.tabs)) out.tabs = raw.tabs;
  if (Array.isArray(raw.hidden)) out.hidden = raw.hidden;
  for (const k of Object.keys(out.today)) if (typeof raw.today?.[k] === "boolean") out.today[k] = raw.today[k];
  for (const [course, color] of Object.entries(raw.courseColors || {})) if (HEX.test(color)) out.courseColors[course] = color;
  // Keep the tab list valid even if a saved copy is from an older version.
  const known = Object.keys(LABELS);
  out.tabs = [...new Set([...(out.tabs || []).filter((t) => known.includes(t)), ...known])];
  out.hidden = (out.hidden || []).filter((t) => known.includes(t) && t !== "today");
  if (!known.includes(out.startPage) || out.hidden.includes(out.startPage)) out.startPage = "today";
  return out;
}
let settings = mergeSettings(readLocal());

function applySettings() {
  const d = document.documentElement;
  d.dataset.theme = settings.theme;
  for (const k of ["density", "text", "radius", "nav", "side", "width", "motion"]) d.dataset[k] = settings[k];
  if (settings.accent) d.style.setProperty("--accent", settings.accent); else d.style.removeProperty("--accent");
  // Pick readable text for buttons on the accent colour (white on dark accents, near-black on light).
  const acc = getComputedStyle(d).getPropertyValue("--accent").trim();
  d.style.setProperty("--on-accent", luminance(acc) > 0.45 ? "#111318" : "#ffffff");
  d.style.setProperty("--tabs", String(visibleTabs().length));
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = getComputedStyle(d).getPropertyValue("--bg").trim();
}
function luminance(color) {
  const m = /^#?([0-9a-f]{6})$/i.exec(color || "");
  if (!m) return 0;
  const n = parseInt(m[1], 16);
  const ch = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
}
function setSetting(patch, { rerender = false } = {}) {
  settings = mergeSettings({ ...settings, ...patch });
  localStorage.setItem(LS_KEY, JSON.stringify(settings));
  applySettings();
  setCourses(state.courses);
  renderNav(currentPage());
  clearTimeout(saveTimer);
  saveTimer = setTimeout(async () => {
    try { state.savedAt = (await post("/api/settings", { settings })).updated_at; markSaved(); }
    catch (err) { toast(`Not saved: ${err.message}`); }
  }, 400);
  if (rerender) { const y = window.scrollY; Promise.resolve(ROUTES[currentPage()]?.(new URLSearchParams())).then(() => window.scrollTo(0, y)); }
}
function markSaved() {
  const el = $("#saved-at");
  if (el) el.innerHTML = `${icon("check")}Saved to your Study Hub database`;
}
async function loadServerSettings() {
  try {
    const r = await api("/api/settings");
    if (r.updated_at) {
      settings = mergeSettings(r.settings);
      state.savedAt = r.updated_at;
      localStorage.setItem(LS_KEY, JSON.stringify(settings));
    }
  } catch { /* offline or old server: keep the local copy */ }
  applySettings();
}
const visibleTabs = () => settings.tabs.filter((t) => !settings.hidden.includes(t));
const currentPage = () => location.hash.replace(/^#\/?/, "").split("?")[0] || settings.startPage;

function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
async function api(path, opts) {
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
function toast(msg) {
  const t = document.createElement("div");
  t.className = "toast"; t.textContent = msg;
  document.body.appendChild(t); setTimeout(() => t.remove(), 2200);
}

/* ---------- Dates */
const DAY = 86400000;
const parse = (s) => (s ? new Date(s) : null);
const fmtTime = (d) => d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const fmtDay = (d) => d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
function relDay(d) {
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const that = new Date(d); that.setHours(0, 0, 0, 0);
  const n = Math.round((that - today) / DAY);
  if (n === 0) return "Today";
  if (n === 1) return "Tomorrow";
  if (n === -1) return "Yesterday";
  if (n > 1 && n < 7) return d.toLocaleDateString([], { weekday: "long" });
  return fmtDay(d);
}
const pct = (v) => (v == null ? "–" : `${Math.round(v)}%`);

/* ---------- Courses and colours */
function setCourses(list) {
  state.courses = list;
  list.forEach((c, i) => {
    state.colors[c.name] = settings.courseColors[c.name] || `var(--c${(i % 4) + 1})`;
    state.colors[c.code] = state.colors[c.name];
  });
}
const cc = (course) => state.colors[course] || "var(--c5)";
const courseChip = (code, name) => `<span class="chip cc" style="--cc:${cc(name || code)}">${esc(code)}</span>`;

/* ---------- Shell */
function renderNav(active) {
  const counts = { tracker: state.overview?.due_this_week, study: state.overview?.cards_due };
  const tabs = visibleTabs();
  $("#nav").innerHTML = tabs.map((k) =>
    `<a href="#/${k}" class="${k === active ? "active" : ""}" title="${LABELS[k]}">${icon(k)}<span>${LABELS[k]}</span>${counts[k] ? `<span class="count">${counts[k]}</span>` : ""}</a>`).join("")
    + `<div class="nav-sep"></div><a href="#/settings" class="${active === "settings" ? "active" : ""}" title="Settings">${icon("settings")}<span>Settings</span></a>`;
  $("#tabbar").innerHTML = tabs.map((k) =>
    `<a href="#/${k}" class="${k === active ? "active" : ""}">${icon(k)}<span>${LABELS[k]}</span>${counts[k] ? `<span class="badge">${counts[k]}</span>` : ""}</a>`).join("");
  const cloud = state.overview?.cloud;
  if (cloud) {
    $("#side-foot").innerHTML = `
      <div class="meter">
        <div class="row"><span class="row" style="gap:6px">${icon("cloud")}Cloud models</span>${cloudSwitch(cloud.enabled)}</div>
        <div class="faint" style="margin-top:6px">${cloud.enabled ? "On for handwriting, syllabus and long summaries" : "Off: everything runs locally"}</div>
        <div class="faint">Via ${cloud.provider === "api" ? "API key" : "Claude Code"} · ${plural(cloud.calls, "call")} this month</div>
      </div>`;
    bindCloudSwitches($("#side-foot"));
  }
}
const PROVIDER_LABEL = { claude_code: "Claude Code (your Claude plan)", api: "API key (billed per use)" };
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
function usageLine(c) {
  const cc = c.calls_by_provider?.claude_code || 0, api = c.calls_by_provider?.api || 0;
  const parts = [];
  if (cc || !api) parts.push(`${plural(cc, "call")} via Claude Code`);
  if (api) parts.push(`${plural(api, "API call")} ~$${c.spent_usd.toFixed(2)}`);
  return `This month: ${parts.join(" · ")}`;
}
function cloudSection(c, st) {
  if (!c) return "";
  const seg = (key, options, cur) => `<div class="seg" role="group">${options.map(([v, l]) =>
    `<button type="button" data-cloud-${key}="${v}" aria-pressed="${cur === v}">${l}</button>`).join("")}</div>`;
  const ready = (x) => (x ? `<span class="chip ${x.ready ? "good" : "warn"}">${x.ready ? "Ready" : "Needs setup"}</span>` : `<span class="faint small">Checking…</span>`);
  const row = (label, hint, control) => `<div class="set-row"><div><div class="lbl">${label}</div>${hint ? `<div class="hint">${hint}</div>` : ""}</div>${control}</div>`;
  return `<div class="card-head"><h2>Cloud models</h2></div>
    <div class="desc">Used only for handwriting transcription, syllabus parsing and long summaries, and those results carry a cloud marker. When off, nothing leaves your PC.</div>
    ${row("Use cloud models", usageLine(c), cloudSwitch(c.enabled))}
    ${row("Run cloud jobs with", c.provider === "claude_code"
      ? "Runs <span class=\"mono\">claude -p</span> on this PC with your Claude sign-in, so it uses your Pro plan's limits. No API key needed."
      : "Uses an Anthropic API key (ANTHROPIC_API_KEY). Billed per use to your Console account, not your Pro plan.",
      seg("provider", [["claude_code", "Claude Code (Pro plan)"], ["api", "API key"]], c.provider))}
    ${c.provider === "claude_code" ? row("Fall back to the API", "If Claude Code is signed out or hits a usage limit, retry once with your API key.",
      `<button type="button" class="sw" role="switch" data-cloud-fallback aria-checked="${c.fallback_to_api}" aria-label="Fall back to the API"></button>`) : ""}
    ${row("Claude Code", esc(st?.claude_code?.message || ""), ready(st?.claude_code))}
    ${row("API key", esc(st?.api?.message || ""), ready(st?.api))}
    ${(c.by_job || []).map((j) => row(`<span class="muted">${esc(cap(j.job_type))}</span>`, "",
      `<span class="small muted">${plural(j.calls, "call")} · ${j.provider === "api" ? `API ~$${Number(j.cost || 0).toFixed(2)}` : "Claude Code"}</span>`)).join("")}`;
}
async function refreshCloudStatus() {
  try {
    state.cloudStatus = await api("/api/cloud/status");
    state.overview.cloud = { ...state.overview.cloud, ...state.cloudStatus };
    const sec = $("#cloud-sec");
    if (sec) { sec.innerHTML = cloudSection(state.overview.cloud, state.cloudStatus); bindCloudControls(sec); }
  } catch { /* status is informational only */ }
}
function bindCloudControls(root) {
  bindCloudSwitches(root);
  const change = async (body) => {
    try {
      state.overview.cloud = await post("/api/cloud", body);
      renderNav(currentPage());
      const sec = $("#cloud-sec");
      if (sec) { sec.innerHTML = cloudSection(state.overview.cloud, state.cloudStatus); bindCloudControls(sec); }
    } catch (err) { toast(err.message); }
  };
  root.querySelectorAll("[data-cloud-provider]").forEach((b) => b.addEventListener("click", () => change({ provider: b.dataset.cloudProvider })));
  root.querySelectorAll("[data-cloud-fallback]").forEach((b) => b.addEventListener("click", () =>
    change({ fallback_to_api: b.getAttribute("aria-checked") !== "true" })));
}
const cloudSwitch = (on) => `<button type="button" class="sw" role="switch" data-cloud aria-checked="${on}" aria-label="Use cloud models"></button>`;
function bindCloudSwitches(root) {
  root.querySelectorAll("[data-cloud]").forEach((b) => b.addEventListener("click", async () => {
    const enabled = b.getAttribute("aria-checked") !== "true";
    try {
      state.overview.cloud = await post("/api/cloud", { enabled });
      toast(enabled ? "Cloud models on" : "Cloud models off: fully local");
      renderNav(currentPage());
      if (["today", "settings"].includes(currentPage())) setSetting({}, { rerender: true });
    } catch (err) { toast(err.message); }
  }));
}

async function loadOverview() {
  state.overview = await api("/api/overview");
  setCourses(state.overview.courses);
  return state.overview;
}

/* ---------- Deadline row (shared) */
function deadlineRow(d) {
  const at = parse(d.at);
  const isExam = d.type === "exam";
  const cls = isExam ? "exam" : d.overdue ? "late" : d.days_left <= 2 ? "soon" : "";
  const status = d.overdue ? '<span class="chip bad">Overdue</span>'
    : d.status === "submitted" ? '<span class="chip good">Submitted</span>'
    : d.status === "graded" ? `<span class="chip good">${pct(d.score)}</span>`
    : isExam ? `<span class="chip">${icon("clock")}${esc(fmtTime(at))}</span>` : "";
  const bar = !isExam && d.status !== "graded" && d.status !== "submitted"
    ? `<div class="bar" title="${Math.round((d.progress || 0) * 100)}% done"><i style="width:${(d.progress || 0) * 100}%;--cc:${cc(d.course)}"></i></div>` : "";
  return `<li class="drow">
    <div class="when ${cls}" style="--cc:${cc(d.course)}"><span>${esc(at.toLocaleDateString([], { month: "short" }))}</span><b>${at.getDate()}</b></div>
    <div style="min-width:0">
      <div class="dtitle">${esc(d.title)}</div>
      <div class="dmeta">${courseChip(d.code, d.course)}<span>${esc(isExam ? "Exam" : cap(d.kind))}</span><span class="sep">·</span><span>${esc(relDay(at))}${isExam ? "" : ", " + esc(fmtTime(at))}</span></div>
    </div>
    <div class="dright">${status}${d.weight ? `<span class="weight">${d.weight}% of grade</span>` : ""}${bar}</div>
  </li>`;
}
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1).replace("_", " ") : "");

function planSlots(plan) {
  if (!plan.length) return `<div class="empty">${icon("clock")}<div>Nothing planned today.</div></div>`;
  const now = new Date();
  let nowPlaced = false;
  return `<ol class="timeline">${plan.map((s) => {
    const a = parse(s.planned_start), b = parse(s.planned_end);
    const done = s.completed || b < now;
    let isNow = false;
    if (!nowPlaced && a > now) { isNow = true; nowPlaced = true; }
    const mins = Math.round((b - a) / 60000);
    return `<li class="slot ${done ? "done" : ""} ${isNow ? "now" : ""}" style="--cc:${cc(s.course)}">
      <time>${esc(fmtTime(a))}</time>
      <div class="block"><div class="t">${esc(s.assignment || s.topic)}</div>
      <div class="m">${esc(s.code || "")} · ${mins} min · ${s.assignment ? "assignment work" : "review topic"}</div></div></li>`;
  }).join("")}</ol>`;
}

/* ---------- Today */
async function renderToday() {
  const o = await loadOverview();
  renderNav("today");
  const now = new Date();
  const hour = now.getHours();
  const greet = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  const upcoming = o.upcoming.filter((d) => d.status !== "graded").slice(0, 7);
  const nextExam = o.upcoming.find((d) => d.type === "exam");
  view.innerHTML = `
    <div class="page-head"><div><div class="eyebrow">${esc(now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" }))}</div>
      <h1>${greet}${settings.name ? ", " + esc(settings.name) : ""}</h1></div>
      ${nextExam ? `<span class="chip accent">${icon("alert")}${esc(nextExam.code)} ${esc(nextExam.title)} in ${nextExam.days_left} days</span>` : ""}</div>
    <form class="askbox" id="ask" data-sec="ask">${icon("search")}<input class="input" name="q" placeholder="Ask your notes, e.g. why does a load-use hazard stall?" autocomplete="off"><button class="btn primary">Search</button></form>
    <div class="stats" data-sec="stats">
      <div class="card stat"><div class="label">${icon("tracker")}Due this week</div><div class="value">${o.due_this_week}</div><div class="sub">${o.upcoming.filter((d) => d.overdue).length} overdue</div></div>
      <div class="card stat"><div class="label">${icon("cards")}Cards to review</div><div class="value">${o.cards_due}</div><div class="sub">about ${Math.max(1, Math.round(o.cards_due * 0.6))} min</div></div>
      <div class="card stat"><div class="label">${icon("file")}Indexed</div><div class="value">${o.counts.files}<small>files</small></div><div class="sub">${o.counts.pages} pages · ${o.counts.chunks} passages</div></div>
      <div class="card stat"><div class="label">${icon("cloud")}Cloud models</div><div class="value">${o.cloud.enabled ? "On" : "Off"}</div>
        <div class="sub">${o.cloud.provider === "api" ? "via API key" : "via Claude Code"} · ${plural(o.cloud.calls, "call")} this month</div></div>
    </div>
    <div class="grid cols-main">
      <div class="stack">
        <section class="card o1" data-sec="upcoming"><div class="card-head"><h2>Coming up</h2><a href="#/tracker">All deadlines</a></div>
          ${upcoming.length ? `<ul class="list">${upcoming.map(deadlineRow).join("")}</ul>` : `<div class="empty">Nothing due in the next two weeks.</div>`}</section>
        <section class="card o3" data-sec="courses"><div class="card-head"><h2>Courses</h2><span class="faint small">Spring 2027</span></div>
          <div class="courses">${o.courses.map(courseCard).join("") || `<div class="empty">No courses yet. Ingest a folder to start.</div>`}</div></section>
      </div>
      <div class="stack">
        <section class="card o2" data-sec="plan"><div class="card-head"><h2>Today's plan</h2><a href="#/study">Study</a></div>${planSlots(o.plan)}</section>
        <section class="card o4" data-sec="gaps"><div class="card-head"><h2>Gaps in your notes</h2><span class="faint small">syllabus topics with no notes</span></div>
          <div class="gaps">${o.gaps.length ? o.gaps.map((g) => `<div class="gap">${courseChip(g.code, g.course)}<span>${esc(g.name)}</span><span class="spacer"></span><span class="faint small">wk ${esc(g.week)}</span></div>`).join("") : `<div class="faint small">Every syllabus topic has notes.</div>`}</div></section>
      </div>
    </div>`;
  // Sections switched off in Settings > Today page.
  view.querySelectorAll("[data-sec]").forEach((el) => { if (!settings.today[el.dataset.sec]) el.remove(); });
  view.querySelectorAll(".cols-main > .stack").forEach((st) => { if (!st.children.length) st.remove(); });
  const cols = view.querySelector(".cols-main");
  if (cols && cols.children.length < 2) cols.style.gridTemplateColumns = "1fr";
  if (cols && !cols.children.length) cols.innerHTML = `<div class="card empty">${icon("settings")}<div>Every Today section is switched off. <a href="#/settings">Settings</a></div></div>`;
  $("#ask")?.addEventListener("submit", (e) => { e.preventDefault(); const q = e.target.q.value.trim(); if (q) location.hash = `#/search?q=${encodeURIComponent(q)}`; });
}

function courseCard(c) {
  const g = c.grade;
  let need = g.current == null ? "No grades yet" : "";
  if (g.final) {
    const [t, n] = Object.entries(g.final.needed).sort((a, b) => b[0] - a[0]).find(([, n]) => n <= 100) || [];
    need = t ? (n <= 0 ? `${t}% is already safe` : `${n}% on final for ${t}`) : "Final can't reach 80";
  }
  return `<div class="course" style="--cc:${cc(c.name)}">
    <div class="row"><span class="code">${esc(c.code)}</span><span class="spacer"></span>${c.ai_policy ? `<span title="${esc(c.ai_policy)}" class="faint">${icon("shield")}</span>` : ""}</div>
    <div class="name">${esc(c.name.replace(c.code, "").trim() || c.name)}</div>
    <div class="grade">${g.current == null ? "–" : pct(g.current)} <small>${g.current == null ? "" : `${g.graded_weight}% graded`}</small></div>
    <div class="need">${esc(need)}</div></div>`;
}

/* ---------- Search */
async function renderSearch(params) {
  if (!state.courses.length) await loadOverview();
  renderNav("search");
  const q = params.get("q") || "";
  const course = params.get("course") || "";
  view.innerHTML = `
    <div class="page-head"><div><div class="eyebrow">Ask</div><h1>Search your material</h1></div></div>
    <div class="search-head">
      <form class="askbox" id="ask">${icon("search")}<input class="input" name="q" value="${esc(q)}" placeholder="Question or keywords" autocomplete="off"><button class="btn primary">Search</button></form>
      <div class="filters" id="filters">
        <button class="chip" data-course="" aria-pressed="${!course}">All courses</button>
        ${state.courses.map((c) => `<button class="chip" data-course="${esc(c.name)}" aria-pressed="${course === c.name}"><span class="dot" style="--cc:${cc(c.name)}"></span>${esc(c.code)}</button>`).join("")}
      </div>
    </div>
    <div id="results">${q ? '<div class="skeleton"></div>' : searchHints()}</div>`;
  const go = (nq, nc) => { location.hash = `#/search?q=${encodeURIComponent(nq)}${nc ? `&course=${encodeURIComponent(nc)}` : ""}`; };
  $("#ask").addEventListener("submit", (e) => { e.preventDefault(); go(e.target.q.value.trim(), course); });
  $("#filters").addEventListener("click", (e) => { const b = e.target.closest("[data-course]"); if (b) go($("#ask").q.value.trim(), b.dataset.course); });
  view.querySelectorAll("[data-q]").forEach((b) => b.addEventListener("click", () => go(b.dataset.q, course)));
  if (!q) return;
  const data = await api(`/api/search?q=${encodeURIComponent(q)}&course=${encodeURIComponent(course)}`);
  $("#results").innerHTML = resultsHtml(data);
}

function searchHints() {
  const ex = ["load-use hazard stall", "integrating factor", "Thevenin resistance", "exchange argument greedy"];
  return `<div class="card card-pad"><h3>Try</h3><div class="suggest" style="justify-content:flex-start">${ex.map((x) => `<button class="chip" data-q="${esc(x)}">${esc(x)}</button>`).join("")}</div>
    <p class="muted small" style="margin:14px 0 0">Every result cites the course, file and page, and opens the original at that page. If nothing matches, it says so instead of guessing.</p></div>`;
}

function highlight(text, terms) {
  let html = esc(text);
  (terms || []).filter((t) => t.length > 2).forEach((t) => {
    const re = new RegExp(`\\b(${t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\w*)`, "gi");
    html = html.replace(re, "<mark>$1</mark>");
  });
  return html;
}

function resultsHtml(data) {
  if (!data.results.length) return `<div class="card empty">${icon("search")}<div><b>${esc(data.message)}</b></div><div class="small">Try different words or another course.</div></div>`;
  const top = data.results[0];
  return `
    <div class="card summary">${icon("spark")}<div><div class="row wrap" style="gap:8px"><h3>Summary</h3><span class="chip">${esc(data.method)} search</span><span class="chip good">${icon("shield")}local</span></div>
      <div class="muted small" style="margin-top:4px">A written summary arrives with the chat model (Phase 3). Best match: <b>${esc(top.citation)}</b>.</div></div></div>
    ${data.results.map((r) => `
      <article class="card result">
        <a class="thumb" href="${esc(r.open_url)}" target="_blank" rel="noopener" style="background-image:url('${esc(r.thumb_url)}')" aria-label="Open page ${esc(r.page)}"><span class="pg">p.${esc(r.page)}</span></a>
        <div style="min-width:0">
          <div class="cite"><span class="rank">#${r.rank}</span>${courseChip(r.course.match(/^[A-Z]{2,4} ?\d{3}/)?.[0] || r.course, r.course)}<span class="src">${esc(r.source_name)}</span><span class="faint">page ${esc(r.page)}</span></div>
          <p>${highlight(r.snippet, data.terms)}</p>
          <div class="actions"><a href="${esc(r.open_url)}" target="_blank" rel="noopener" class="row" style="gap:6px">${icon("open")}Open page</a>
            <a href="#/chat?course=${encodeURIComponent(r.course)}&q=${encodeURIComponent(data.query)}">Ask about this</a></div>
        </div>
      </article>`).join("")}`;
}

/* ---------- Tracker */
async function renderTracker(params) {
  await loadOverview();
  renderNav("tracker");
  const data = await api("/api/tracker");
  const filter = params.get("course") || "";
  const shown = data.courses.filter((c) => !filter || c.name === filter);
  const now = new Date();
  // Open and upcoming work first (soonest at top), then finished work (most recent first).
  const isOpen = (d) => parse(d.at) >= now || d.status === "todo" || d.status === "in_progress";
  const all = shown.flatMap((c) => c.items);
  const items = [...all.filter(isOpen).sort((a, b) => a.at.localeCompare(b.at)),
                 ...all.filter((d) => !isOpen(d)).sort((a, b) => b.at.localeCompare(a.at))];
  view.innerHTML = `
    <div class="page-head"><div><div class="eyebrow">Tracker</div><h1>Deadlines and grades</h1></div>
      <span class="chip">${icon("today")}Calendar sync arrives in Phase 2</span></div>
    <div class="grade-cards">${data.courses.map((c) => {
      const g = c.grade;
      return `<div class="card grade-card" style="--cc:${cc(c.name)}"><div class="row">${courseChip(c.code, c.name)}<span class="spacer"></span><span class="faint small">${g.graded_weight}% graded</span></div>
        <div class="big">${g.current == null ? "–" : pct(g.current)}</div>
        ${g.final ? Object.entries(g.final.needed).map(([t, n]) => `<div class="need-row"><span>For ${t}% overall</span><b>${n > 100 ? "out of reach" : n <= 0 ? "already safe" : `${n}% on final`}</b></div>`).join("") : `<div class="need-row"><span>No grades yet</span></div>`}
      </div>`; }).join("")}</div>
    <div class="tabs" id="tabs"><button class="chip" data-course="" aria-pressed="${!filter}">All</button>
      ${data.courses.map((c) => `<button class="chip" data-course="${esc(c.name)}" aria-pressed="${filter === c.name}"><span class="dot" style="--cc:${cc(c.name)}"></span>${esc(c.code)}</button>`).join("")}</div>
    ${shown.filter((c) => filter && c.ai_policy).map((c) => `<div class="notice policy" style="margin-bottom:10px">${icon("shield")}<div><b>${esc(c.code)} AI policy:</b> ${esc(c.ai_policy)}</div></div>`).join("")}
    <section class="card" style="margin-top:12px;overflow:hidden">
      <table class="trk"><thead><tr><th>Item</th><th>Course</th><th>Due</th><th class="c-weight">Weight</th><th>Status</th><th class="c-score">Score</th></tr></thead>
      <tbody>${items.map((d) => {
        const at = parse(d.at);
        const past = at < now && d.status !== "todo" && d.status !== "in_progress";
        const statusCell = d.type === "exam" ? `<span class="chip" style="--cc:${cc(d.course)}">Exam${d.location ? " · " + esc(d.location) : ""}</span>`
          : `<select data-id="${d.id}" aria-label="Status">${data.statuses.map((s) => `<option value="${s}" ${s === d.status ? "selected" : ""}>${cap(s)}</option>`).join("")}</select>${d.overdue ? ' <span class="chip bad">Overdue</span>' : ""}`;
        return `<tr class="${past ? "past" : ""}">
          <td class="c-title"><div class="t">${esc(d.title)}</div><div class="faint small">${esc(d.type === "exam" ? (d.description || "") : cap(d.kind))}</div></td>
          <td>${courseChip(d.code, d.course)}</td>
          <td><span class="small">${esc(relDay(at))}, ${esc(fmtTime(at))}</span></td>
          <td class="c-weight">${d.weight ? d.weight + "%" : "–"}</td>
          <td>${statusCell}</td>
          <td class="c-score">${pct(d.score)}</td></tr>`; }).join("")}</tbody></table>
    </section>`;
  $("#tabs").addEventListener("click", (e) => { const b = e.target.closest("[data-course]"); if (b) location.hash = `#/tracker${b.dataset.course ? `?course=${encodeURIComponent(b.dataset.course)}` : ""}`; });
  view.querySelectorAll("select[data-id]").forEach((s) => s.addEventListener("change", async () => {
    try { await post(`/api/assignments/${s.dataset.id}`, { status: s.value }); toast("Saved"); }
    catch (err) { toast(err.message); }
  }));
}

/* ---------- Chat (Phase 3 preview) */
async function renderChat(params) {
  await loadOverview();
  renderNav("chat");
  const tracker = await api("/api/tracker");
  let course = params.get("course") ?? state.chat.course ?? "";
  const firstQ = params.get("q");
  const draw = () => {
    const c = tracker.courses.find((x) => x.name === course);
    const open = (c?.items || []).filter((i) => i.type === "assignment" && (i.status === "todo" || i.status === "in_progress"));
    view.innerHTML = `
      <div class="page-head"><div><div class="eyebrow">Chat</div><h1>Study chat</h1></div><span class="chip warn">${icon("info")}Preview: sources only until Phase 3</span></div>
      <div class="chat">
        <aside class="card chat-side">
          <label>Course<select class="input" id="c-course"><option value="" ${course ? "" : "selected"}>All courses</option>${state.courses.map((x) => `<option value="${esc(x.name)}" ${x.name === course ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
          <label>Assignment (optional)<select class="input" id="c-asg"><option value="">None</option>${open.map((a) => `<option value="${a.id}" ${String(a.id) === String(state.chat.assignment) ? "selected" : ""}>${esc(a.title)}</option>`).join("")}</select></label>
          ${c?.ai_policy ? `<div class="notice policy">${icon("shield")}<div>${esc(c.ai_policy)}</div></div>` : ""}
          <div class="notice">${icon("info")}<div>Guide-first: I point to your lecture material and check your reasoning. I won't write answers to graded work.</div></div>
        </aside>
        <section class="card chat-main">
          <div class="msgs" id="msgs">${state.chat.msgs?.length ? state.chat.msgs.map(msgHtml).join("") : chatEmpty()}</div>
          <form class="composer" id="composer"><textarea name="m" placeholder="Ask about ${esc(c?.code || "any course")}…" rows="1"></textarea><button class="btn primary" aria-label="Send">${icon("send")}</button></form>
        </section>
      </div>`;
    $("#c-course").addEventListener("change", (e) => { course = e.target.value; state.chat = { course, msgs: [] }; draw(); });
    $("#c-asg").addEventListener("change", (e) => { state.chat.assignment = e.target.value; });
    $("#composer").addEventListener("submit", (e) => { e.preventDefault(); send(e.target.m.value); });
    $("#composer textarea").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(e.target.value); } });
    view.querySelectorAll("[data-q]").forEach((b) => b.addEventListener("click", () => send(b.dataset.q)));
    const m = $("#msgs"); m.scrollTop = m.scrollHeight;
  };
  const send = async (text) => {
    text = text.trim(); if (!text) return;
    state.chat.course = course;
    state.chat.msgs = [...(state.chat.msgs || []), { me: true, text }];
    draw();
    const r = await post("/api/chat", { message: text, course, assignment_id: state.chat.assignment || null });
    state.chat.msgs.push({ me: false, text: r.reply, sources: r.sources });
    draw();
  };
  if (state.chat.course !== course) state.chat = { course, msgs: [] };
  if (!course) tracker.courses.push({ name: "", items: tracker.courses.flatMap((c) => c.items) });
  draw();
  if (firstQ) { history.replaceState(null, "", "#/chat"); send(firstQ); }
}
function chatEmpty() {
  const ex = ["Why does a load-use hazard need a stall?", "How do I find the integrating factor?", "When do I use a supernode?"];
  return `<div class="empty" style="margin:auto">${icon("chat")}<div><b>Ask about a course or an assignment</b></div><div class="small">Answers cite your notes and slides.</div>
    <div class="suggest">${ex.map((x) => `<button class="chip" data-q="${esc(x)}">${esc(x)}</button>`).join("")}</div></div>`;
}
function msgHtml(m) {
  if (m.me) return `<div class="msg me">${esc(m.text)}</div>`;
  return `<div class="msg ai">${esc(m.text)}
    ${m.sources?.length ? `<div class="srcs">${m.sources.map((s) => `<a href="${esc(s.open_url)}" target="_blank" rel="noopener">${icon("file")}<span><b>${esc(s.source_name)}</b> · p.${esc(s.page)}</span></a>`).join("")}</div>` : ""}
    <div class="tag">${icon("shield")}Local · retrieval only</div></div>`;
}

/* ---------- Study */
async function renderStudy() {
  await loadOverview();
  renderNav("study");
  const s = await api("/api/study");
  const byCourse = {};
  s.topics.forEach((t) => { (byCourse[t.course] ||= []).push(t); });
  view.innerHTML = `
    <div class="page-head"><div><div class="eyebrow">Study</div><h1>Plan and review</h1></div><span class="chip">${icon("info")}Planner and spaced repetition arrive in Phase 5</span></div>
    <div class="grid cols-main">
      <div class="stack">
        <section class="card"><div class="card-head"><h2>Flashcards</h2><span class="faint small" id="card-count"></span></div><div class="card-pad" id="flash-area" style="padding-top:8px"></div></section>
        <section class="card"><div class="card-head"><h2>Syllabus coverage</h2>
          <div class="legend"><span><i style="background:var(--good)"></i>covered</span><span><i style="background:var(--warn)"></i>thin</span><span><i style="background:var(--bad)"></i>gap</span></div></div>
          <div class="cov">${Object.entries(byCourse).map(([course, ts]) => `<div class="cov-course"><div class="row">${courseChip(ts[0].code, course)}<span class="faint small">${ts.filter((t) => t.level !== "gap").length} of ${ts.length} topics have notes</span></div>
            <div class="chips">${ts.map((t) => `<span class="chip ${t.level === "good" ? "good" : t.level === "thin" ? "warn" : "bad"}" title="${t.passages} passage(s)">wk ${esc(t.week)} · ${esc(t.name)}</span>`).join("")}</div></div>`).join("") || '<div class="faint small">No syllabus topics yet (Phase 2 parses them).</div>'}</div></section>
      </div>
      <div class="stack"><section class="card"><div class="card-head"><h2>Today's plan</h2></div>${planSlots(s.plan)}</section></div>
    </div>`;
  drawCard(s.cards_due);
}
function drawCard(cards) {
  const area = $("#flash-area");
  const i = state.cardIndex;
  $("#card-count").textContent = cards.length ? `${Math.min(i + 1, cards.length)} of ${cards.length} due` : "";
  if (i >= cards.length) {
    area.innerHTML = `<div class="empty">${icon("check")}<div><b>All caught up</b></div><div class="small">No cards due right now.</div></div>`;
    return;
  }
  const c = cards[i];
  area.innerHTML = `
    <div class="flash" id="flash" role="button" tabindex="0" aria-label="Flip card">
      <div class="flash-inner">
        <div class="face"><span class="topic">${courseChip(c.code || "", c.course)}</span>${esc(c.front)}<span class="hint">Tap to flip</span></div>
        <div class="face back">${esc(c.back)}<span class="hint">${esc(c.topic || "")}</span></div>
      </div></div>
    <div class="rate">${[["Again", "<1m"], ["Hard", "1d"], ["Good", "3d"], ["Easy", "7d"]].map(([l, d]) => `<button class="btn" data-r="${l}">${l}<small>${d}</small></button>`).join("")}</div>`;
  const flip = () => $("#flash").classList.toggle("flipped");
  $("#flash").addEventListener("click", flip);
  $("#flash").addEventListener("keydown", (e) => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); flip(); } });
  area.querySelectorAll("[data-r]").forEach((b) => b.addEventListener("click", () => { state.cardIndex++; drawCard(cards); }));
}

/* ---------- Library */
async function renderLibrary() {
  await loadOverview();
  renderNav("library");
  const lib = await api("/api/library");
  const o = lib.ollama;
  view.innerHTML = `
    <div class="page-head"><div><div class="eyebrow">Library</div><h1>Indexed material</h1></div></div>
    <div class="notice ${o.ready ? "info" : ""}" style="margin-bottom:16px">${icon(o.ready ? "check" : "info")}<div><b>${esc(o.message)}</b>
      <div class="small">Embedding model <span class="mono">${esc(o.embedding_model)}</span> · chat model <span class="mono">${esc(o.chat_model)}</span>. Keyword search works without Ollama.</div></div></div>
    <section class="card" style="overflow:hidden">
      ${lib.items.length ? `<table class="trk lib"><thead><tr><th>File</th><th>Course</th><th class="num">Pages</th><th class="num">Passages</th><th class="num">Embedded</th><th>Notes</th></tr></thead>
      <tbody>${lib.items.map((i) => `<tr>
        <td class="c-title"><a href="/files/${i.id}" target="_blank" rel="noopener" class="t">${esc(i.name)}</a><div class="faint small">${esc(i.item_date)} · ${esc(i.parser)} · ${i.page_count ?? 0} pages · ${i.chunks} passages</div></td>
        <td>${courseChip(i.code || i.course, i.course)}</td>
        <td class="num">${i.page_count ?? "–"}</td><td class="num">${i.chunks}</td>
        <td class="num">${i.embedded ? `<span class="chip good">${i.embedded}</span>` : '<span class="faint">0</span>'}</td>
        <td>${i.status !== "ok" ? `<span class="chip bad">${esc(i.error || "error")}</span>` : i.ocr_pages.length ? `<span class="chip warn">p.${esc(i.ocr_pages.join(", "))} needs OCR</span>` : '<span class="chip good">ok</span>'}</td></tr>`).join("")}</tbody></table>`
        : `<div class="empty">${icon("library")}<div><b>Nothing indexed yet</b></div><div class="small">Run <span class="mono">python cli.py ingest "D:\\Courses"</span>, then reload.</div></div>`}
    </section>`;
}

/* ---------- Settings page */
async function renderSettings() {
  if (!state.courses.length) await loadOverview().catch(() => {});
  renderNav("settings");
  const seg = (key, options) => `<div class="seg" role="group">${options.map(([v, l]) =>
    `<button type="button" data-set="${key}" data-val="${v}" aria-pressed="${settings[key] === v}">${l}</button>`).join("")}</div>`;
  const sw = (attr, on, label, disabled = false) =>
    `<button type="button" class="sw" role="switch" aria-label="${esc(label)}" aria-checked="${on}" ${attr} ${disabled ? "disabled" : ""}></button>`;
  const row = (label, hint, control, inline = false) =>
    `<div class="set-row ${inline ? "inline" : ""}"><div><div class="lbl">${label}</div>${hint ? `<div class="hint">${hint}</div>` : ""}</div>${control}</div>`;
  const preview = (t) => `<span class="pv" data-theme="${t}" style="background:var(--bg)">
      <span class="sb" style="background:var(--surface)"><i style="background:var(--accent)"></i><i style="background:var(--ink-3)"></i><i style="background:var(--ink-3)"></i></span>
      <span class="mn"><b style="background:var(--surface);border:1px solid var(--line)"></b><span><i style="background:var(--c1)"></i><i style="background:var(--c2)"></i><i style="background:var(--c3)"></i></span>
      <span><i style="background:var(--ink-3);opacity:.4"></i><i style="background:var(--accent)"></i></span></span></span>`;
  const tabs = settings.tabs;
  const todayParts = [["ask", "Ask box"], ["stats", "Summary tiles"], ["upcoming", "Coming up"], ["plan", "Today's plan"], ["courses", "Courses and grades"], ["gaps", "Gaps in your notes"]];
  view.innerHTML = `
    <div class="page-head"><div><div class="eyebrow">Settings</div><h1>Make it yours</h1></div>
      <span class="saved" id="saved-at">${state.savedAt ? `${icon("check")}Saved to your Study Hub database` : "Changes save automatically"}</span></div>
    <div class="settings">
      <section class="card set-sec"><div class="card-head"><h2>Theme</h2></div>
        <div class="themes">${THEMES.map(([t, name]) => `<button type="button" class="theme" data-set="theme" data-val="${t}" aria-pressed="${settings.theme === t}">
          ${t === "system" ? `<span class="pv" style="background:linear-gradient(135deg,#f5f4f0 50%,#121317 50%)"></span>` : preview(t)}
          <span class="nm">${esc(name)}${settings.theme === t ? icon("check") : ""}</span></button>`).join("")}</div>
        ${row("Accent colour", "Buttons, links and highlights", `<div class="swatches">
          <button type="button" class="swatch auto" data-accent="" aria-pressed="${!settings.accent}" title="Theme default" aria-label="Theme default"></button>
          ${ACCENTS.map((c) => `<button type="button" class="swatch" data-accent="${c}" style="background:${c}" aria-pressed="${settings.accent === c}" aria-label="${c}"></button>`).join("")}
          <input type="color" id="accent-custom" value="${esc(settings.accent || "#315efb")}" aria-label="Custom accent"></div>`)}
      </section>

      <section class="card set-sec"><div class="card-head"><h2>Layout</h2></div>
        ${row("Density", "Compact fits more on screen", seg("density", [["comfortable", "Comfortable"], ["compact", "Compact"]]))}
        ${row("Text size", "", seg("text", [["s", "Small"], ["m", "Default"], ["l", "Large"], ["xl", "Extra large"]]))}
        ${row("Corners", "", seg("radius", [["round", "Round"], ["soft", "Soft"], ["square", "Square"]]))}
        ${row("Sidebar", "Desktop only. Phones use the bottom bar.", seg("nav", [["full", "Labels"], ["icons", "Icons only"]]))}
        ${row("Sidebar side", "", seg("side", [["left", "Left"], ["right", "Right"]]))}
        ${row("Page width", "", seg("width", [["normal", "Normal"], ["wide", "Wide"], ["full", "Full"]]))}
        ${row("Animations", "Card flips and loading shimmer", sw(`data-toggle="motion"`, settings.motion === "on", "Animations"), true)}
      </section>

      <section class="card set-sec"><div class="card-head"><h2>Tabs</h2></div>
        <div class="desc">Turn tabs off or move them. The order is used in the sidebar and the phone's bottom bar. Today always stays on.</div>
        <ul class="tablist">${tabs.map((t, i) => {
          const off = settings.hidden.includes(t);
          return `<li class="tabitem ${off ? "off" : ""}"><span class="lbl">${icon(t)}${LABELS[t]}</span>
            <button type="button" class="mv" data-move="${t}" data-dir="-1" ${i === 0 ? "disabled" : ""} aria-label="Move ${LABELS[t]} up">${icon("up")}</button>
            <button type="button" class="mv" data-move="${t}" data-dir="1" ${i === tabs.length - 1 ? "disabled" : ""} aria-label="Move ${LABELS[t]} down">${icon("down")}</button>
            ${sw(`data-tab="${t}"`, !off, `Show ${LABELS[t]}`, t === "today")}</li>`; }).join("")}</ul>
        ${row("Open on", "The page shown when the dashboard starts", `<select class="input" id="start-page" style="width:auto">${visibleTabs().map((t) => `<option value="${t}" ${settings.startPage === t ? "selected" : ""}>${LABELS[t]}</option>`).join("")}</select>`)}
      </section>

      <section class="card set-sec"><div class="card-head"><h2>Today page</h2></div>
        ${row("Your name", "Used in the greeting", `<input class="input" id="name" value="${esc(settings.name)}" maxlength="40" style="max-width:240px">`)}
        ${todayParts.map(([k, l]) => row(l, "", sw(`data-today="${k}"`, settings.today[k], l), true)).join("")}
      </section>

      <section class="card set-sec"><div class="card-head"><h2>Course colours</h2></div>
        ${state.courses.length ? state.courses.map((c, i) => row(`<span class="row">${courseChip(c.code, c.name)}<span class="muted small">${esc(c.name.replace(c.code, "").trim())}</span></span>`, "",
          `<span class="row"><input type="color" data-course-color="${esc(c.name)}" value="${esc(settings.courseColors[c.name] || defaultCourseHex(i))}" aria-label="Colour for ${esc(c.code)}">
           ${settings.courseColors[c.name] ? `<button type="button" class="btn" data-course-reset="${esc(c.name)}" style="height:30px">Reset</button>` : ""}</span>`, true)).join("")
          : `<div class="desc">Courses appear here once files are indexed.</div>`}
      </section>

      <section class="card set-sec" id="cloud-sec">${cloudSection(state.overview?.cloud, state.cloudStatus)}      </section>

      <section class="card set-sec"><div class="card-head"><h2>Your settings</h2></div>
        <div class="desc">Saved in your Study Hub database, so they survive restarts and match on your phone and PC.</div>
        <div class="set-row"><div class="row wrap">
          <button type="button" class="btn" id="export">Export</button>
          <label class="btn" style="margin:0">Import<input type="file" id="import" accept="application/json" hidden></label>
          <button type="button" class="btn" id="reset">Reset to defaults</button></div></div>
      </section>
    </div>`;

  view.querySelectorAll("[data-set]").forEach((b) => b.addEventListener("click", () => setSetting({ [b.dataset.set]: b.dataset.val }, { rerender: true })));
  view.querySelectorAll("[data-accent]").forEach((b) => b.addEventListener("click", () => setSetting({ accent: b.dataset.accent }, { rerender: true })));
  $("#accent-custom").addEventListener("change", (e) => setSetting({ accent: e.target.value }, { rerender: true }));
  view.querySelector('[data-toggle="motion"]').addEventListener("click", () => setSetting({ motion: settings.motion === "on" ? "off" : "on" }, { rerender: true }));
  view.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => {
    const t = b.dataset.tab;
    const hidden = settings.hidden.includes(t) ? settings.hidden.filter((x) => x !== t) : [...settings.hidden, t];
    setSetting({ hidden }, { rerender: true });
  }));
  view.querySelectorAll("[data-move]").forEach((b) => b.addEventListener("click", () => {
    const list = [...settings.tabs];
    const i = list.indexOf(b.dataset.move), j = i + Number(b.dataset.dir);
    [list[i], list[j]] = [list[j], list[i]];
    setSetting({ tabs: list }, { rerender: true });
  }));
  $("#start-page").addEventListener("change", (e) => setSetting({ startPage: e.target.value }));
  $("#name").addEventListener("input", (e) => setSetting({ name: e.target.value.trim() }));
  view.querySelectorAll("[data-today]").forEach((b) => b.addEventListener("click", () =>
    setSetting({ today: { ...settings.today, [b.dataset.today]: !settings.today[b.dataset.today] } }, { rerender: true })));
  view.querySelectorAll("[data-course-color]").forEach((inp) => inp.addEventListener("change", () =>
    setSetting({ courseColors: { ...settings.courseColors, [inp.dataset.courseColor]: inp.value } }, { rerender: true })));
  view.querySelectorAll("[data-course-reset]").forEach((b) => b.addEventListener("click", () => {
    const cc2 = { ...settings.courseColors }; delete cc2[b.dataset.courseReset];
    setSetting({ courseColors: cc2 }, { rerender: true });
  }));
  $("#export").addEventListener("click", () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(settings, null, 2)], { type: "application/json" }));
    a.download = "studyhub-settings.json"; a.click(); URL.revokeObjectURL(a.href);
  });
  $("#import").addEventListener("change", async (e) => {
    const f = e.target.files[0]; if (!f) return;
    try { setSetting(JSON.parse(await f.text()), { rerender: true }); toast("Settings imported"); }
    catch { toast("That file isn't a Study Hub settings file"); }
  });
  bindCloudControls($("#cloud-sec"));
  refreshCloudStatus();
  $("#reset").addEventListener("click", () => { settings = mergeSettings({}); setSetting({}, { rerender: true }); toast("Back to defaults"); });
}
function defaultCourseHex(i) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(`--c${(i % 4) + 1}`).trim();
  return /^#[0-9a-f]{6}$/i.test(v) ? v : "#6b7280";
}

/* ---------- Router */
const ROUTES = { today: renderToday, search: renderSearch, tracker: renderTracker, chat: renderChat, study: renderStudy, library: renderLibrary, settings: renderSettings };
async function route() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const page = ROUTES[path] ? path : settings.startPage;
  if (page !== "study") state.cardIndex = 0;
  try {
    await ROUTES[page](new URLSearchParams(query || ""));
  } catch (err) {
    view.innerHTML = `<div class="card empty">${icon("alert")}<div><b>Could not load this page</b></div><div class="small">${esc(err.message)}</div></div>`;
  }
  view.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);
applySettings();
loadServerSettings().then(route);
