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
};
const icon = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true">${ICON[name] || ""}</svg>`;
const NAV = [["today", "Today"], ["search", "Search"], ["tracker", "Tracker"], ["chat", "Chat"], ["study", "Study"], ["library", "Library"]];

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
  list.forEach((c, i) => { state.colors[c.name] = `var(--c${(i % 4) + 1})`; state.colors[c.code] = state.colors[c.name]; });
}
const cc = (course) => state.colors[course] || "var(--c5)";
const courseChip = (code, name) => `<span class="chip cc" style="--cc:${cc(name || code)}">${esc(code)}</span>`;

/* ---------- Shell */
function renderNav(active) {
  const counts = { tracker: state.overview?.due_this_week, study: state.overview?.cards_due };
  $("#nav").innerHTML = NAV.map(([k, label]) =>
    `<a href="#/${k}" class="${k === active ? "active" : ""}">${icon(k)}<span>${label}</span>${counts[k] ? `<span class="count">${counts[k]}</span>` : ""}</a>`).join("");
  $("#tabbar").innerHTML = NAV.slice(0, 5).map(([k, label]) =>
    `<a href="#/${k}" class="${k === active ? "active" : ""}">${icon(k)}<span>${label}</span>${counts[k] ? `<span class="badge">${counts[k]}</span>` : ""}</a>`).join("");
  const cloud = state.overview?.cloud;
  if (cloud) {
    const share = cloud.cap_usd ? Math.min(100, (cloud.spent_usd / cloud.cap_usd) * 100) : 0;
    $("#side-foot").innerHTML = `
      <div class="meter">
        <div class="row"><span class="row" style="gap:6px">${icon("cloud")}Cloud this month</span><b>$${cloud.spent_usd.toFixed(2)}</b></div>
        <div class="bar"><i style="width:${share}%;--cc:${share > 80 ? "var(--bad)" : "var(--accent)"}"></i></div>
        <div class="faint">Cap $${Number(cloud.cap_usd).toFixed(2)} · handwriting, syllabus, summaries only</div>
      </div>
      <div class="toggle"><span class="switch ${cloud.enabled ? "off" : ""}"></span>${cloud.enabled ? "Cloud jobs allowed" : "Fully local mode"}</div>`;
  }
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
  const cloudShare = o.cloud.cap_usd ? Math.min(100, (o.cloud.spent_usd / o.cloud.cap_usd) * 100) : 0;
  const nextExam = o.upcoming.find((d) => d.type === "exam");
  view.innerHTML = `
    <div class="page-head"><div><div class="eyebrow">${esc(now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" }))}</div>
      <h1>${greet}, Christian</h1></div>
      ${nextExam ? `<span class="chip accent">${icon("alert")}${esc(nextExam.code)} ${esc(nextExam.title)} in ${nextExam.days_left} days</span>` : ""}</div>
    <form class="askbox" id="ask">${icon("search")}<input class="input" name="q" placeholder="Ask your notes, e.g. why does a load-use hazard stall?" autocomplete="off"><button class="btn primary">Search</button></form>
    <div class="stats">
      <div class="card stat"><div class="label">${icon("tracker")}Due this week</div><div class="value">${o.due_this_week}</div><div class="sub">${o.upcoming.filter((d) => d.overdue).length} overdue</div></div>
      <div class="card stat"><div class="label">${icon("cards")}Cards to review</div><div class="value">${o.cards_due}</div><div class="sub">about ${Math.max(1, Math.round(o.cards_due * 0.6))} min</div></div>
      <div class="card stat"><div class="label">${icon("file")}Indexed</div><div class="value">${o.counts.files}<small>files</small></div><div class="sub">${o.counts.pages} pages · ${o.counts.chunks} passages</div></div>
      <div class="card stat"><div class="label">${icon("cloud")}Cloud spend</div><div class="value">$${o.cloud.spent_usd.toFixed(2)}<small>/ $${Number(o.cloud.cap_usd).toFixed(0)}</small></div>
        <div class="bar"><i style="width:${cloudShare}%"></i></div></div>
    </div>
    <div class="grid cols-main">
      <div class="stack">
        <section class="card o1"><div class="card-head"><h2>Coming up</h2><a href="#/tracker">All deadlines</a></div>
          ${upcoming.length ? `<ul class="list">${upcoming.map(deadlineRow).join("")}</ul>` : `<div class="empty">Nothing due in the next two weeks.</div>`}</section>
        <section class="card o3"><div class="card-head"><h2>Courses</h2><span class="faint small">Spring 2027</span></div>
          <div class="courses">${o.courses.map(courseCard).join("") || `<div class="empty">No courses yet. Ingest a folder to start.</div>`}</div></section>
      </div>
      <div class="stack">
        <section class="card o2"><div class="card-head"><h2>Today's plan</h2><a href="#/study">Study</a></div>${planSlots(o.plan)}</section>
        <section class="card o4"><div class="card-head"><h2>Gaps in your notes</h2><span class="faint small">syllabus topics with no notes</span></div>
          <div class="gaps">${o.gaps.length ? o.gaps.map((g) => `<div class="gap">${courseChip(g.code, g.course)}<span>${esc(g.name)}</span><span class="spacer"></span><span class="faint small">wk ${esc(g.week)}</span></div>`).join("") : `<div class="faint small">Every syllabus topic has notes.</div>`}</div></section>
      </div>
    </div>`;
  $("#ask").addEventListener("submit", (e) => { e.preventDefault(); const q = e.target.q.value.trim(); if (q) location.hash = `#/search?q=${encodeURIComponent(q)}`; });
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

/* ---------- Router */
const ROUTES = { today: renderToday, search: renderSearch, tracker: renderTracker, chat: renderChat, study: renderStudy, library: renderLibrary };
async function route() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const page = ROUTES[path] ? path : "today";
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
route();
