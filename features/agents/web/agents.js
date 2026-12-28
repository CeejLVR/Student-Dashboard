// Agents page: who can connect, what they may do, shared memory, skills, project folders and an undoable log.
const { $, esc, api, post, del, toast, icon, dialog, dialogHead, field, plural, refresh, go } = Hub;

const TABS = [["", "Agents"], ["memory", "Memory"], ["skills", "Skills"], ["folders", "Project folders"], ["activity", "Activity"]];
const LEVEL = { off: "Off", read: "Read", suggest: "Ask me first", write: "Read and write" };
const LEVELS = ["off", "read", "suggest", "write"];
const KIND = { fact: "Fact", preference: "Preference", decision: "Decision", lesson: "Lesson" };
const when = (s) => (s ? new Date(s).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "never");
const attempt = async (fn, done) => { try { await fn(); if (done) toast(done); refresh(); } catch (e) { toast(e.message); } };
const empty = (name, title, text) => `<div class="empty">${icon(name)}<div><b>${title}</b></div><div class="small">${text}</div></div>`;
const foot = (label, extra = "") => `<div class="sheet-foot">${extra}<span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">${label}</button></div>`;
const opts = (list, cur) => list.map(([v, l]) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(l)}</option>`).join("");
const on = (el, sel, fn, ev = "click") => el.querySelectorAll(sel).forEach((b) => b.addEventListener(ev, () => fn(b)));
function form(dlg, save, done) {
  $("form", dlg).addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await save(e.target); dlg.close(); if (done) toast(done); refresh(); } catch (err) { toast(err.message); }
  });
}

/* ---------- Agents */
function connectDialog(a) {
  const q = (s) => (/^[\w@%+=:,./\\-]+$/.test(s) ? s : `"${s}"`);
  const cmd = `claude mcp add --scope user study-hub -- ${a.connect.map(q).join(" ")}`;
  const json = JSON.stringify({ mcpServers: { "study-hub": { command: a.connect[0], args: a.connect.slice(1) } } }, null, 2);
  dialog(`<div class="sheet-body">${dialogHead(`Connect ${esc(a.name)}`, "You do this once on this PC.")}
    <div class="fld"><span>Claude Code: paste this in a terminal</span><pre class="ag-code">${esc(cmd)}</pre>
      <button type="button" class="btn small" data-copy="cmd">Copy command</button></div>
    <div class="fld"><span>Other apps that support MCP: add this to their settings</span><pre class="ag-code">${esc(json)}</pre>
      <button type="button" class="btn small" data-copy="json">Copy settings</button></div>
    <p class="small muted">Then start a new Claude Code session and say “start with Study Hub”. Skills also show up there as slash commands.</p></div>`, (dlg) =>
    on(dlg, "[data-copy]", async (b) => { await navigator.clipboard.writeText(b.dataset.copy === "cmd" ? cmd : json); toast("Copied"); }));
}

function agentDialog(d, a) {
  const v = a || { name: "", purpose: "", instructions: "", access: {}, runs_on: "cloud", skills: [] };
  dialog(`<form class="sheet-body">${dialogHead(a ? `Edit ${esc(a.name)}` : "New agent")}
    ${field("Name", `<input class="input" name="name" required maxlength="60" value="${esc(v.name)}">`)}
    ${field("What it's for", `<input class="input" name="purpose" maxlength="300" value="${esc(v.purpose)}">`)}
    ${field("Instructions", `<textarea class="input" name="instructions" rows="4" maxlength="8000">${esc(v.instructions)}</textarea>`, "How it should work. Your rules for every agent are added too.")}
    ${field("Skills to use first", `<input class="input" name="skills" value="${esc(v.skills.join(", "))}" placeholder="plan-my-week, study-from-my-files">`)}
    <div class="fld"><span>What it may do</span>${Object.entries(d.areas).map(([k, x]) => `<label class="ag-area"><span>${esc(x.label)}</span>
      <select class="input" data-area="${esc(k)}">${opts(LEVELS.slice(0, LEVELS.indexOf(x.max) + 1).map((l) => [l, LEVEL[l]]), v.access[k] || (k === "grades" ? "off" : "read"))}</select></label>`).join("")}
      <small>“Ask me first” puts each change in a list for your OK. You can undo changes either way.</small></div>
    ${field("Runs on", `<select class="input" name="runs_on">${opts([["cloud", "Cloud (Claude)"], ["local", "This PC (local model, coming later)"]], v.runs_on)}</select>`, "Cloud agents are blocked while the cloud switch is off.")}
    ${foot("Save", a ? `<button type="button" class="btn danger" id="ag-del">Delete</button>` : "")}</form>`, (dlg) => {
    form(dlg, (f) => {
      const access = {};
      dlg.querySelectorAll("[data-area]").forEach((s) => { access[s.dataset.area] = s.value; });
      return post(`/api/agents/agents${a ? `/${a.id}` : ""}`, { name: f.name.value, purpose: f.purpose.value, instructions: f.instructions.value,
        runs_on: f.runs_on.value, access, skills: f.skills.value.split(",").map((s) => s.trim()).filter(Boolean) });
    }, "Saved");
    $("#ag-del", dlg)?.addEventListener("click", () => {
      if (!confirmTwice($("#ag-del", dlg))) return;
      dlg.close(); attempt(() => del(`/api/agents/agents/${a.id}`), "Deleted");
    });
  });
}
// First click asks, second click within the button does it. Avoids a blocking browser pop-up.
function confirmTwice(b) { if (b.dataset.sure) return true; b.dataset.sure = 1; b.textContent = "Click again to delete"; return false; }

function runDialog(a) {
  dialog(`<form class="sheet-body">${dialogHead(`Give ${esc(a.name)} a job`, "Runs in the background with Claude Code on your plan. It can only use Study Hub.")}
    ${field("Job", `<textarea class="input" name="task" rows="5" required maxlength="8000" placeholder="${a.key === "librarian" ? "Check the brain and suggest what to tidy up." : "Explain load-use hazards from my lecture slides and quiz me."}"></textarea>`)}${foot("Start")}</form>`,
  (dlg) => form(dlg, (f) => post(`/api/agents/agents/${a.id}/run`, { task: f.task.value }), "Started"));
}

function profileDialog(p) {
  dialog(`<form class="sheet-body">${dialogHead("What every agent should know", "Sent at the start of each session. Keep it short.")}
    ${field("About you", `<textarea class="input" name="about" rows="4" maxlength="4000">${esc(p.about)}</textarea>`)}
    ${field("Your rules", `<textarea class="input" name="rules" rows="5" maxlength="4000">${esc(p.rules)}</textarea>`)}${foot("Save")}</form>`,
  (dlg) => form(dlg, (f) => post("/api/agents/profile", { about: f.about.value, rules: f.rules.value }), "Saved"));
}

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const dayText = (d) => (d.length === 7 ? "Every day" : d.join() === "0,1,2,3,4" ? "Weekdays" : d.map((x) => DAYS[x]).join(", "));
const clock = (t) => new Date(`2000-01-01T${t}`).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
function scheduleDialog(d, s) {
  const v = s || { agent_id: 0, task: "", days: [6], time: "18:00" };
  dialog(`<form class="sheet-body">${dialogHead(s ? "Edit scheduled job" : "Schedule a job", "Runs while Study Hub is open, and uses your Claude plan like any other job.")}
    ${field("Agent", `<select class="input" name="agent_id">${opts(d.agents.filter((a) => a.kind === "resident").map((a) => [a.id, a.name]), v.agent_id)}</select>`)}
    ${field("Job", `<textarea class="input" name="task" rows="4" required maxlength="8000">${esc(v.task)}</textarea>`)}
    <div class="fld"><span>Days</span><div class="row wrap">${DAYS.map((l, i) => `<label class="chip"><input type="checkbox" name="day" value="${i}" ${v.days.includes(i) ? "checked" : ""}>${l}</label>`).join("")}</div></div>
    ${field("Time", `<input class="input" type="time" name="time" required value="${esc(v.time)}">`, "If Study Hub was closed then, it runs once when you open it later that day.")}
    ${foot("Save", s ? `<button type="button" class="btn danger" id="sc-del">Delete</button>` : "")}</form>`, (dlg) => {
    form(dlg, (f) => post(`/api/agents/schedules${s ? `/${s.id}` : ""}`, { agent_id: +f.agent_id.value, task: f.task.value, time: f.time.value,
      days: [...f.querySelectorAll('[name="day"]:checked')].map((x) => +x.value) }), s ? "Saved" : "Saved. Switch it on when you're ready.");
    $("#sc-del", dlg)?.addEventListener("click", (e) => { if (confirmTwice(e.target)) { dlg.close(); attempt(() => del(`/api/agents/schedules/${s.id}`), "Deleted"); } });
  });
}
const scheduleCard = (d) => `<section class="card"><div class="card-head"><h2>Scheduled jobs</h2><button class="btn small" id="sc-new">Schedule a job</button></div>
  ${d.schedules.map((s) => `<div class="ag-row"><div class="ag-main"><button class="linkish" data-sched="${s.id}">${esc(s.task.slice(0, 160))}</button>
    <div class="small faint">${esc(s.agent)} · ${dayText(s.days)} at ${esc(clock(s.time))}${s.last_status ? ` · last run: ${esc(s.last_status)}` : ""}${s.enabled ? "" : " · off"}</div>
    ${s.enabled && s.problem ? `<div class="small ag-bad">Couldn't start: ${esc(s.problem)}</div>` : ""}</div>
    <button type="button" class="sw" role="switch" aria-checked="${s.enabled}" aria-label="Scheduled job on or off" data-sched-on="${s.id}"></button></div>`).join("")
    || `<div class="empty small">Nothing scheduled.</div>`}</section>`;

const pendingCard = (list) => !list.length ? "" : `<section class="card ag-review"><div class="card-head"><h2>Waiting for your OK</h2><span class="chip accent">${list.length}</span></div>
  ${list.map((c) => { const text = c.payload.text ?? c.payload.summary ?? c.payload.body; const key = "text" in c.payload ? "text" : "summary" in c.payload ? "summary" : "body" in c.payload ? "body" : "";
    return `<div class="ag-row"><div class="ag-main"><div class="small faint">${esc(c.agent || "An agent")} · ${esc(when(c.created_at))}${c.payload.source ? ` · from ${esc(c.payload.source)}` : ""}</div>
      ${key && typeof text === "string" ? `<div class="small">${esc(c.action === "memory.add" ? (c.payload.replaces ? "Correct a memory" : "Remember") : c.summary)}</div><textarea class="input" rows="${key === "body" ? 6 : 2}" data-edit="${c.id}" data-key="${key}">${esc(text)}</textarea>` : `<div>${esc(c.summary)}</div>`}</div>
      <div class="row"><button class="btn small primary" data-ok="${c.id}">Approve</button><button class="btn small" data-no="${c.id}">Reject</button></div></div>`; }).join("")}</section>`;

async function agentsTab(el) {
  const d = await api("/api/agents");
  const running = d.runs.some((r) => r.status === "running");
  const byId = new Map(d.agents.map((a) => [a.id, a]));
  const can = (a) => Object.entries(a.access).filter(([k]) => d.areas[k]);
  const label = (a, l) => can(a).filter(([, v]) => v === l).map(([k]) => d.areas[k].label).join(", ");
  el.innerHTML = `${d.cloud ? "" : `<div class="notice policy">${icon("cloud")}<div>The cloud switch is off, so Claude can't read anything here yet. Turn it on in the sidebar or <a href="#/settings">Settings</a> when you want agents to work.</div></div>`}
    ${pendingCard(d.pending)}
    <div class="ag-grid">${d.agents.map((a) => `<section class="card card-pad ag-card ${a.enabled ? "" : "off"}">
      <div class="row"><h2>${esc(a.name)}</h2><span class="spacer"></span><button type="button" class="sw" role="switch" aria-checked="${a.enabled}" aria-label="${esc(a.name)} on or off" data-on="${a.id}"></button></div>
      <p class="small muted">${esc(a.purpose)}</p>
      <dl class="ag-dl">${[["Can change", label(a, "write")], ["Asks first", label(a, "suggest")], ["Can read", label(a, "read")]].filter((x) => x[1]).map(([k, x]) => `<dt>${k}</dt><dd>${esc(x)}</dd>`).join("")}</dl>
      <div class="small faint">${a.last_seen ? `Last active ${esc(when(a.last_seen))}` : "Not used yet"}</div>
      <div class="row wrap">${a.kind === "resident" ? `<button class="btn small primary" data-run="${a.id}" ${running || !a.enabled ? "disabled" : ""}>Give it a job</button>` : `<button class="btn small primary" data-connect="${a.id}">Connect</button>`}
        <button class="btn small" data-agent="${a.id}">Edit</button></div></section>`).join("")}</div>
    <div class="row wrap"><button class="btn" id="ag-new">New agent</button><button class="btn" id="ag-profile">About you and rules</button></div>
    ${scheduleCard(d)}
    ${d.runs.length ? `<section class="card"><div class="card-head"><h2>Jobs</h2></div>${d.runs.map((r) => `<div class="ag-row"><div class="ag-main">
      <div class="small faint">${esc(byId.get(r.agent_id)?.name || "")} · ${esc(when(r.started_at))} <span class="chip ${r.status === "done" ? "good" : r.status === "failed" ? "bad" : ""}">${{ running: "Working", done: "Done", failed: "Failed", stopped: "Stopped" }[r.status]}</span></div>
      <details ${r === d.runs[0] ? "open" : ""}><summary>${esc(r.task.slice(0, 160))}</summary><div class="ag-text">${esc(r.result || r.error || "Working on it. You can leave this page.")}</div></details></div>
      ${r.status === "running" ? `<button class="btn small" data-stop="${r.id}">Stop</button>` : r.changes ? `<button class="btn small" data-undo-run="${r.id}">Undo its ${plural(r.changes, "change")}</button>` : ""}</div>`).join("")}</section>` : ""}`;
  on(el, "[data-ok]", (b) => { const t = $(`[data-edit="${b.dataset.ok}"]`, el);
    attempt(() => post(`/api/agents/changes/${b.dataset.ok}/approve`, t ? { edited: { [t.dataset.key]: t.value } } : {}), "Approved"); });
  on(el, "[data-no]", (b) => attempt(() => post(`/api/agents/changes/${b.dataset.no}/reject`, {}), "Rejected"));
  on(el, "[data-on]", (b) => attempt(() => post(`/api/agents/agents/${b.dataset.on}`, { enabled: b.getAttribute("aria-checked") !== "true" })));
  on(el, "[data-connect]", (b) => connectDialog(byId.get(+b.dataset.connect)));
  on(el, "[data-run]", (b) => runDialog(byId.get(+b.dataset.run)));
  on(el, "[data-agent]", (b) => agentDialog(d, byId.get(+b.dataset.agent)));
  $("#sc-new", el).addEventListener("click", () => scheduleDialog(d, null));
  on(el, "[data-sched]", (b) => scheduleDialog(d, d.schedules.find((s) => s.id === +b.dataset.sched)));
  on(el, "[data-sched-on]", (b) => attempt(() => post(`/api/agents/schedules/${b.dataset.schedOn}`, { enabled: b.getAttribute("aria-checked") !== "true" })));
  on(el, "[data-stop]", (b) => attempt(() => post(`/api/agents/runs/${b.dataset.stop}/stop`, {}), "Stopped"));
  on(el, "[data-undo-run]", (b) => attempt(async () => { const r = await post(`/api/agents/runs/${b.dataset.undoRun}/undo`, {}); if (r.errors.length) throw new Error(r.errors[0]); }, "Undone"));
  $("#ag-new", el).addEventListener("click", () => agentDialog(d, null));
  $("#ag-profile", el).addEventListener("click", () => profileDialog(d.profile));
  if (!running) return undefined;
  const timer = setInterval(async () => {  // redraw only when the job ends, so open text boxes aren't lost
    try { if (!(await api("/api/agents")).runs.some((r) => r.status === "running")) { clearInterval(timer); if (!document.querySelector("dialog[open]")) refresh(); } } catch { /* try again */ }
  }, 4000);
  return () => clearInterval(timer);
}

/* ---------- Memory */
function memoryDialog(d, m) {
  const v = m || { text: "", kind: "fact", about: "", source: "" };
  dialog(`<form class="sheet-body">${dialogHead(m ? "Edit memory" : "Remember something", m ? "The old wording stays in the history." : "Every agent that can read memory will know this.")}
    ${field("What to remember", `<textarea class="input" name="text" rows="3" required maxlength="1000">${esc(v.text)}</textarea>`)}
    <div class="grid2">${field("Type", `<select class="input" name="kind">${opts(Object.entries(KIND), v.kind)}</select>`)}
    ${field("Belongs to", `<select class="input" name="about">${opts([["", "Everything"], ...Object.entries(d.names)], v.about || "")}</select>`)}</div>
    ${field("Where it came from", `<input class="input" name="source" maxlength="300" value="${esc(v.source || "")}">`)}${foot("Save")}</form>`,
  (dlg) => form(dlg, (f) => post(`/api/agents/memory${m ? `/${m.id}` : ""}`, { text: f.text.value, kind: f.kind.value, about: f.about.value || null, source: f.source.value }), "Saved"));
}

async function memoryTab(el, { params }) {
  const d = await api("/api/agents/memory");
  const show = params.get("show") || "";
  const live = d.items.filter((m) => !m.replaced_at);
  const old = d.items.filter((m) => m.replaced_at);
  const list = show === "old" ? old : show === "check" ? live.filter((m) => m.status !== "confirmed") : live;
  const chip = (k, l, n) => `<a class="chip ${show === k ? "accent" : ""}" href="#/agents/memory${k ? `?show=${k}` : ""}">${l} ${n}</a>`;
  el.innerHTML = `<div class="row wrap">${chip("", "All", live.length)}${chip("check", "Not checked by you", live.filter((m) => m.status !== "confirmed").length)}${chip("old", "Replaced", old.length)}
      <span class="spacer"></span><button class="btn primary" id="m-new">Remember something</button></div>
    <section class="card">${list.map((m) => `<div class="ag-row"><div class="ag-main"><div>${esc(m.text)}</div>
      <div class="small faint">${KIND[m.kind]} · ${m.agent ? `written by ${esc(m.agent)}` : "written by you"} · ${esc(when(m.created_at))}${m.about ? ` · ${esc(d.names[m.about] || m.about)}` : ""}${m.source ? ` · from ${esc(m.source)}` : ""}${m.replaced_at ? ` · replaced ${esc(when(m.replaced_at))}` : ""}</div></div>
      ${m.replaced_at ? "" : `<div class="row">${m.status !== "confirmed" ? `<button class="btn small" data-yes="${m.id}">It's right</button>` : ""}<button class="btn small" data-m="${m.id}">Edit</button><button class="btn small danger" data-del="${m.id}">Forget</button></div>`}</div>`).join("")
      || empty("spark", "Nothing here", "Facts, preferences and decisions you want every agent to know go here.")}</section>
    ${d.health.length ? `<section class="card"><div class="card-head"><h2>Worth a look</h2></div>${d.health.map((h) => `<div class="ag-row small"><div class="ag-main">${esc(h.text)}</div></div>`).join("")}</section>` : ""}`;
  $("#m-new", el).addEventListener("click", () => memoryDialog(d));
  on(el, "[data-m]", (b) => memoryDialog(d, live.find((m) => m.id === +b.dataset.m)));
  on(el, "[data-yes]", (b) => attempt(() => post(`/api/agents/memory/${b.dataset.yes}/confirm`, {}), "Confirmed"));
  on(el, "[data-del]", (b) => confirmTwice(b) && attempt(() => del(`/api/agents/memory/${b.dataset.del}`), "Forgotten"));
}

/* ---------- Skills */
function skillDialog(s) {
  const v = s || { name: "", description: "", body: "" };
  dialog(`<form class="sheet-body">${dialogHead(s ? "Edit skill" : "New skill", "Instructions agents load when a task matches.")}
    ${field("Name", `<input class="input" name="name" required maxlength="64" pattern="[a-z0-9]+(-[a-z0-9]+)*" value="${esc(v.name)}" placeholder="lab-report-format">`, "Lowercase words joined with hyphens")}
    ${field("What it does and when to use it", `<textarea class="input" name="description" rows="2" required maxlength="1024">${esc(v.description)}</textarea>`)}
    ${field("Instructions", `<textarea class="input" name="body" rows="12" required>${esc(v.body)}</textarea>`)}
    ${foot("Save", s ? `<button type="button" class="btn danger" id="s-del">Delete</button><a class="btn" href="/api/agents/skills/${esc(s.name)}/file">Download</a>` : "")}</form>`, (dlg) => {
    form(dlg, (f) => post(`/api/agents/skills${s ? `/${s.name}` : ""}`, { name: f.name.value, description: f.description.value, body: f.body.value }), "Saved");
    $("#s-del", dlg)?.addEventListener("click", (e) => { if (confirmTwice(e.target)) { dlg.close(); attempt(() => del(`/api/agents/skills/${s.name}`), "Deleted"); } });
  });
}
async function importDialog() {
  const d = await api("/api/agents/skills/import");
  dialog(`<form class="sheet-body">${dialogHead("Import skills from this PC", "Read them first: agents follow what a skill says.")}
    ${d.items.map((s) => `<div class="ag-imp"><label class="row"><input type="checkbox" name="p" value="${esc(s.path)}" ${s.status === "error" || s.status === "same" ? "disabled" : ""}><b>${esc(s.name)}</b>
      <span class="chip">${{ new: "New", same: "Already here", differs: "Replaces yours", error: "Can't read" }[s.status]}</span></label>
      <div class="small muted">${esc(s.description || s.error)}</div>${s.body ? `<details class="small"><summary>Read it</summary><div class="ag-text">${esc(s.body)}</div></details>` : ""}</div>`).join("")
      || empty("file", "No skills found", `Looked in ${d.folders.map(esc).join(", ")}`)}${d.items.length ? foot("Import chosen") : ""}</form>`,
  (dlg) => form(dlg, async (f) => { const r = await post("/api/agents/skills/import", { paths: [...f.querySelectorAll('[name="p"]:checked')].map((x) => x.value) }); if (r.errors.length) throw new Error(r.errors[0]); toast(`Imported ${plural(r.imported.length, "skill")}`); }));
}
async function skillsTab(el) {
  const { items } = await api("/api/agents/skills");
  el.innerHTML = `<div class="row wrap"><button class="btn primary" id="s-new">New skill</button><button class="btn" id="s-imp">Import from Claude Code</button></div>
    <section class="card">${items.map((s) => `<div class="ag-row"><div class="ag-main"><button class="linkish" data-s="${esc(s.name)}"><b>${esc(s.name)}</b></button><div class="small muted">${esc(s.description)}</div>
      <div class="small faint">${s.origin === "starter" ? "Came with Study Hub" : s.origin === "agent" ? "Suggested by an agent" : s.origin === "you" ? "Yours" : "Imported"} · used ${plural(s.uses, "time")}</div></div>
      <button type="button" class="sw" role="switch" aria-checked="${s.enabled}" aria-label="${esc(s.name)} on or off" data-sw="${esc(s.name)}"></button></div>`).join("") || empty("study", "No skills yet", "Write one or import the ones you use in Claude Code.")}</section>`;
  $("#s-new", el).addEventListener("click", () => skillDialog());
  $("#s-imp", el).addEventListener("click", () => importDialog().catch((e) => toast(e.message)));
  on(el, "[data-s]", (b) => skillDialog(items.find((s) => s.name === b.dataset.s)));
  on(el, "[data-sw]", (b) => attempt(() => post(`/api/agents/skills/${b.dataset.sw}`, { enabled: b.getAttribute("aria-checked") !== "true" })));
}

/* ---------- Project folders */
function folderDialog() {
  dialog(`<form class="sheet-body">${dialogHead("Connect project folders", "Agents can read README, NOTES, STATUS and docs files. Never code or keys, and nothing is changed.")}
    ${field("Folder on this PC", `<input class="input" name="path" required placeholder="C:\\Users\\you\\Projects">`, "One project, or the folder that holds all of them")}<div id="f-found"></div>${foot("Find projects")}</form>`, (dlg) => {
    $("form", dlg).addEventListener("submit", async (e) => {
      e.preventDefault();
      const out = $("#f-found", dlg), picked = [...out.querySelectorAll("input:checked")].map((x) => x.value);
      try {
        if (picked.length) {
          for (const path of picked) await post("/api/agents/folders", { path });
          dlg.close(); toast(`Connected ${plural(picked.length, "folder")}`); return refresh();
        }
        const typed = e.target.path.value.trim();
        const { items } = await post("/api/agents/folders/find", { path: typed });
        const list = items.length ? items : [{ path: typed, name: "This folder", connected: false }];
        out.innerHTML = list.map((i) => `<label class="row ag-imp"><input type="checkbox" value="${esc(i.path)}" ${i.connected ? "disabled" : "checked"}><span><b>${esc(i.name)}</b> <span class="small faint">${i.connected ? "connected" : esc(i.path)}</span></span></label>`).join("");
        $(".btn.primary", dlg).textContent = "Connect chosen";
      } catch (err) { toast(err.message); }
    });
  });
}
async function foldersTab(el) {
  const { items, projects } = await api("/api/agents/folders");
  el.innerHTML = `<div class="row wrap"><button class="btn primary" id="f-new">Connect project folders</button></div>
    ${items.map((f) => `<section class="card card-pad ag-card"><div class="row"><h2>${esc(f.name)}</h2>${f.exists ? "" : `<span class="chip bad">Folder missing</span>`}<span class="spacer"></span><button class="btn small danger" data-rm="${f.id}">Disconnect</button></div>
      <div class="small faint">${esc(f.path)}</div>${f.git.last_message ? `<div class="small">Last commit: ${esc(f.git.last_message)} <span class="faint">${esc(when(f.git.last_change))}</span></div>` : ""}
      <div class="small muted">${plural(f.docs.length, "notes file")} · ${plural(f.memories, "memory").replace("memorys", "memories")}${f.git.url ? ` · <a href="${esc(f.git.url)}" target="_blank" rel="noopener">Repo</a>` : ""}</div>
      ${field("One line on what this is", `<input class="input" data-sum="${f.id}" maxlength="500" value="${esc(f.summary)}">`)}
      ${projects.length ? field("Goes with the project", `<select class="input" data-proj="${f.id}">${opts([["", "None"], ...projects.map((p) => [p.ref, p.name])], f.project_ref || "")}</select>`) : ""}
      ${f.handoffs.map((h) => `<details class="small"><summary>Left off ${esc(when(h.created_at))} by ${esc(h.agent || "an agent")}</summary><div class="ag-text">${esc(h.summary)}${h.next_steps ? `\n\nNext: ${esc(h.next_steps)}` : ""}</div></details>`).join("")}</section>`).join("")
      || `<section class="card">${empty("library", "No projects connected", "Connect a folder and agents can pick up its notes, decisions and where you left off.")}</section>`}`;
  $("#f-new", el).addEventListener("click", folderDialog);
  on(el, "[data-rm]", (b) => { if (b.dataset.sure) return attempt(() => del(`/api/agents/folders/${b.dataset.rm}`), "Disconnected. The folder itself is untouched."); b.dataset.sure = 1; b.textContent = "Click again to disconnect"; return null; });
  on(el, "[data-proj]", async (i) => { try { await post(`/api/agents/folders/${i.dataset.proj}`, { project_ref: i.value || null }); toast("Saved"); } catch (e) { toast(e.message); } }, "change");
  on(el, "[data-sum]", async (i) => { try { await post(`/api/agents/folders/${i.dataset.sum}`, { summary: i.value }); toast("Saved"); } catch (e) { toast(e.message); } }, "change");
}

/* ---------- Activity */
async function activityTab(el) {
  const { items } = await api("/api/agents/activity");
  el.innerHTML = `<section class="card">${items.map((v) => `<div class="ag-row"><div class="ag-main"><div>${v.change_summary ? esc(v.change_summary) : `${esc(v.tool.replaceAll("_", " "))}${v.detail ? ` <span class="muted">${esc(v.detail)}</span>` : ""}`}</div>
      <div class="small faint">${esc(v.agent || "Deleted agent")} · ${esc(when(v.at))}${v.refs.length ? ` · saw ${esc(v.refs.slice(0, 4).join(", "))}${v.refs.length > 4 ? ` and ${v.refs.length - 4} more` : ""}` : ""}</div>${v.ok ? "" : `<div class="small ag-bad">${esc(v.error)}</div>`}</div>
      ${v.change_status === "applied" && v.can_undo ? `<button class="btn small" data-undo="${v.change_id}">Undo</button>` : v.change_status ? `<span class="chip">${{ pending: "Waiting for you", rejected: "Rejected", undone: "Undone", applied: "Saved" }[v.change_status]}</span>` : ""}</div>`).join("")
      || empty("clock", "No activity yet", "Everything an agent reads or changes is listed here.")}</section>`;
  on(el, "[data-undo]", (b) => attempt(() => post(`/api/agents/changes/${b.dataset.undo}/undo`, {}), "Undone"));
}

const VIEWS = { "": agentsTab, memory: memoryTab, skills: skillsTab, folders: foldersTab, activity: activityTab };
Hub.feature("agents", {
  icons: { agent: '<rect x="5" y="8" width="14" height="11" rx="3"/><path d="M12 4v4M9 13v1.5M15 13v1.5M2.5 12v3M21.5 12v3"/>' },
  pages: [{
    id: "agents", title: "Agents", icon: "agent", group: "knowledge",
    badge: async () => (await api("/api/agents/pending-count")).count,
    async render(el, ctx) {
      const tab = VIEWS[ctx.path?.[0]] ? ctx.path[0] : "";
      el.innerHTML = `<div class="page-head"><div><div class="eyebrow">Shared brain</div><h1>Agents</h1></div></div>
        <nav class="tabs" aria-label="Agents sections">${TABS.map(([k, l]) => `<a class="chip ${k === tab ? "accent" : ""}" ${k === tab ? 'aria-current="page"' : ""} href="#/agents${k ? `/${k}` : ""}">${l}</a>`).join("")}</nav><div class="ag-body"></div>`;
      return VIEWS[tab]($(".ag-body", el), ctx);
    },
  }],
  actions: [{ id: "agents.remember", title: "Remember something for my agents", icon: "agent", keywords: "memory fact brain", run: () => go("#/agents/memory") }],
  captures: [{ id: "memory", label: "Memory", icon: "agent", prefixes: ["remember"], placeholder: "A fact every agent should know",
    async submit(text) { await post("/api/agents/memory", { text }); return { message: "Remembered", url: "#/agents/memory" }; } }],
});
