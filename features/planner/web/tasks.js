// Tasks and Projects pages, the task capture box, and the Today card.
import { P, act, addDays, bindRows, breakdownDialog, colorOf, dueLabel, options, quickBox, taskDialog, taskRow, todayStr, undoToast } from "./shared.js";
const { $, esc, api, post, toast, icon, dialog, dialogHead, field, plural } = Hub;

const VIEWS = [["today", "Today"], ["upcoming", "Upcoming"], ["all", "All"], ["someday", "No date"], ["waiting", "Waiting"], ["done", "Done"]];
const section = (title, rows, extra = "") => (rows.length ? `<section class="card pl-sec"><div class="card-head"><h2>${esc(title)} <span class="faint small">${rows.length}</span></h2>${extra}</div><ul class="pl-list">${rows.map(taskRow).join("")}</ul></section>` : "");
const byDue = (a, b) => (a.due_at || "9999").localeCompare(b.due_at || "9999") || (b.priority || 0) - (a.priority || 0);

async function renderTasks(el, { params, path }) {
  const view = params.get("view") || "today", tag = params.get("tag") || "";
  const data = await api(`${P}/tasks`), today = data.today;
  let rows = [...data.tasks, ...data.assignments];
  if (tag) rows = data.tasks.filter((t) => t.tags.includes(tag));
  const day = (t) => t.due_at?.slice(0, 10), planned = (t) => t.plan_on && t.plan_on <= today;
  let body = "";
  if (view === "today") {
    const late = rows.filter((t) => day(t) < today).sort(byDue);
    const now = rows.filter((t) => t.status !== "waiting" && (day(t) === today || (planned(t) && !(day(t) < today)))).sort(byDue);
    const ids = late.filter((t) => t.type === "task").map((t) => t.id);
    body = section("Overdue", late, ids.length ? `<button class="btn small" data-today="${ids}">Move tasks to today</button>` : "") + section("Today", now)
      + section("Tomorrow", rows.filter((t) => day(t) === addDays(today, 1) && !planned(t)).sort(byDue));
    if (!late.length && !now.length) body = `<section class="card empty">${icon("check")}<div><b>Nothing left for today</b></div><div class="small">${plural(data.done_today, "task")} finished today.</div></section>` + body;
  } else if (view === "upcoming") {
    const groups = {};
    rows.filter((t) => day(t) >= today).sort(byDue).forEach((t) => (groups[day(t)] ||= []).push(t));
    body = Object.entries(groups).map(([d, r]) => section(Hub.relDay(new Date(`${d}T00:00`)), r)).join("");
  } else if (view === "all") {
    const groups = {};
    rows.sort(byDue).forEach((t) => (groups[t.project || t.code || "No project"] ||= []).push(t));
    body = Object.entries(groups).map(([n, r]) => section(n, r)).join("");
  } else if (view === "someday") body = section("No date yet", rows.filter((t) => !t.due_at && !t.plan_on));
  else if (view === "waiting") body = section("Waiting on someone", rows.filter((t) => t.status === "waiting"));
  else body = section("Finished in the last 30 days", (await api(`${P}/tasks/done`)).tasks);
  el.innerHTML = `<div class="page-head"><div><div class="eyebrow">Plan</div><h1>Tasks</h1></div><div class="head-btns"><a class="btn" href="#/calendar?plan=1">${icon("clock")}Plan my day</a></div></div>
    <div data-quick></div>
    <div class="tabs">${VIEWS.map(([k, l]) => `<a class="chip ${k === view && !tag ? "accent" : ""}" href="#/tasks?view=${k}">${l}</a>`).join("")}${data.tags.map((x) => `<a class="chip ${x === tag ? "accent" : ""}" href="#/tasks?view=all&tag=${encodeURIComponent(x)}">@${esc(x)}</a>`).join("")}</div>
    <div class="stack">${body || `<section class="card empty">${icon("check")}<div><b>Nothing here</b></div></section>`}</div>`;
  quickBox($("[data-quick]", el), { placeholder: "Add a task: lab report fri 5pm !high ~2h", onAdd: (text) => act(() => post(`${P}/tasks/quick`, { text, defaults: view === "today" ? { plan_on: null } : {} }), "Task added") });
  bindRows(el);
  $("[data-today]", el)?.addEventListener("click", (e) => act(() => post(`${P}/tasks/bulk`, { ids: e.target.dataset.today.split(",").map(Number), changes: { due_at: today } }), "Moved to today"));
  if (path[0]) { history.replaceState(null, "", "#/tasks"); taskDialog(+path[0]).catch((e) => toast(e.message)); }
}

/* ---------- Projects */
const COLS = [["todo", "To do"], ["doing", "Doing"], ["waiting", "Waiting"], ["done", "Done"]];

function projectDialog(p, meta) {
  dialog(`<form class="sheet-body">${dialogHead(p ? "Edit project" : "New project")}
    ${field("Name", `<input class="input" name="name" required maxlength="120" value="${esc(p?.name || "")}">`)}
    ${field("What does finished look like?", `<textarea class="input" name="description" rows="2">${esc(p?.description || "")}</textarea>`)}
    <div class="grid3">${field("Due", `<input class="input" type="date" name="due_on" value="${esc(p?.due_on || "")}">`)}${field("Course", `<select class="input" name="course_id">${options(meta.courses, p?.course_id, "code")}</select>`)}
      ${field("Goal", `<select class="input" name="goal_id">${options(meta.goals, p?.goal_id, "title")}</select>`)}</div>
    <div class="grid2">${field("Colour", `<input type="color" name="color" value="${esc(p?.color || "#315efb")}">`)}
      ${p ? field("Status", `<select class="input" name="status">${["active", "paused", "done", "archived"].map((s) => `<option ${s === p.status ? "selected" : ""}>${s}</option>`).join("")}</select>`)
        : field("Start with steps", `<select class="input" name="template"><option value="">No steps</option>${meta.templates.map((t) => `<option value="${t.key}">${esc(t.name)}</option>`).join("")}</select>`, "Needs a due date")}</div>
    <div class="sheet-foot">${p ? '<button type="button" class="btn danger" data-delete>Delete</button>' : ""}<span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => {
    const f = $("form", dlg);
    f.addEventListener("submit", (e) => { e.preventDefault(); act(async () => { const r = await post(p ? `${P}/projects/${p.id}` : `${P}/projects`, Object.fromEntries(new FormData(f))); dlg.close(); if (!p) Hub.go(`#/projects/${r.id}`); }, "Saved"); });
    $("[data-delete]", dlg)?.addEventListener("click", (e) => {
      if (!e.target.dataset.sure) { e.target.dataset.sure = 1; e.target.textContent = "Delete? Tasks are kept"; return; }
      act(async () => { await post(`${P}/projects/${p.id}/delete`, {}); dlg.close(); Hub.go("#/projects"); }, "Project deleted");
    });
  });
}

async function renderProjects(el, { path }) {
  const meta = await api(`${P}/projects`);
  if (path[0]) return renderBoard(el, +path[0], meta);
  const card = (p) => `<a class="card pl-pcard" href="#/projects/${p.id}" style="--cc:${colorOf(p)}"><div class="row"><b>${esc(p.name)}</b><span class="spacer"></span>${p.stuck ? '<span class="chip warn">No next step</span>' : p.days_left != null ? `<span class="chip ${p.days_left < 0 ? "bad" : p.days_left < 4 ? "warn" : ""}">${p.days_left < 0 ? "Past due" : p.days_left ? plural(p.days_left, "day") : "Due today"}</span>` : ""}</div>
    <div class="muted small">${p.next ? `Next: ${esc(p.next.title)}` : esc(p.description || "")}</div><div class="bar"><i style="width:${p.total ? (100 * p.done) / p.total : 0}%"></i></div><div class="faint small">${p.done} of ${p.total} done${p.code ? ` · ${esc(p.code)}` : ""}</div></a>`;
  const open = meta.projects.filter((p) => p.status === "active"), rest = meta.projects.filter((p) => p.status !== "active");
  el.innerHTML = `<div class="page-head"><div><div class="eyebrow">Plan</div><h1>Projects</h1></div><button class="btn primary" data-new>+ New project</button></div>
    ${open.length ? `<div class="pl-cards">${open.map(card).join("")}</div>` : `<section class="card empty">${icon("board")}<div><b>No projects yet</b></div><div class="small">Anything with more than a couple of steps.</div></section>`}
    ${rest.length ? `<h2 class="pl-h">Paused and finished</h2><div class="pl-cards dim">${rest.map(card).join("")}</div>` : ""}`;
  $("[data-new]", el).addEventListener("click", () => projectDialog(null, meta));
}

async function renderBoard(el, id, meta) {
  const p = await api(`${P}/projects/${id}`);
  const card = (t) => `<div class="pl-card p${t.priority}" draggable="true" data-id="${t.id}"><button type="button" class="linkish" data-task="${t.id}">${esc(t.title)}</button><div class="pl-meta">${t.status === "done" ? "" : dueLabel(t)}${t.sub_total ? `<span>${t.sub_done}/${t.sub_total}</span>` : ""}${t.recur_text ? "<span>↻</span>" : ""}
    <select class="pl-move" data-move="${t.id}" aria-label="Move ${esc(t.title)}">${COLS.map(([k, l]) => `<option value="${k}" ${k === t.status ? "selected" : ""}>${l}</option>`).join("")}</select></div></div>`;
  el.innerHTML = `<div class="page-head"><div><div class="eyebrow"><a href="#/projects">Projects</a></div><h1>${esc(p.name)}</h1>${p.description ? `<div class="muted">${esc(p.description)}</div>` : ""}</div>
    <div class="head-btns"><button class="btn" data-steps>Add steps</button><button class="btn" data-edit>Edit</button></div></div><div data-quick></div>
    <div class="pl-board">${COLS.map(([k, l]) => { const r = p.tasks.filter((t) => t.status === k); return `<section class="pl-col" data-col="${k}"><h2>${l} <span class="faint">${r.length}</span></h2>${r.map(card).join("")}</section>`; }).join("")}</div>`;
  quickBox($("[data-quick]", el), { placeholder: `Add to ${p.name}`, onAdd: (text) => act(() => post(`${P}/tasks/quick`, { text, defaults: { project_id: id } })) });
  bindRows(el);
  $("[data-edit]", el).addEventListener("click", () => projectDialog(p, meta));
  $("[data-steps]", el).addEventListener("click", () => breakdownDialog({ project_id: id }, p.name, "project"));
  el.addEventListener("change", (e) => { if (e.target.dataset.move) act(() => post(`${P}/tasks/${e.target.dataset.move}/status`, { status: e.target.value })); });
  let drag = null;
  el.addEventListener("dragstart", (e) => { drag = e.target.closest?.(".pl-card"); drag?.classList.add("drag"); e.dataTransfer.setData("text/plain", drag?.dataset.id || ""); });
  el.addEventListener("dragend", () => { drag?.classList.remove("drag"); drag = null; });
  el.querySelectorAll(".pl-col").forEach((c) => {
    c.addEventListener("dragover", (e) => { if (!drag) return; e.preventDefault(); const next = [...c.querySelectorAll(".pl-card:not(.drag)")].find((x) => e.clientY < x.getBoundingClientRect().top + x.offsetHeight / 2); c.insertBefore(drag, next || null); });
    c.addEventListener("drop", (e) => { e.preventDefault(); if (!drag) return; const tid = +drag.dataset.id, ids = [...c.querySelectorAll(".pl-card")].map((x) => +x.dataset.id); act(async () => { await post(`${P}/tasks/reorder`, { ids }); await post(`${P}/tasks/${tid}/status`, { status: c.dataset.col }); }); });
  });
}

Hub.feature("planner", {
  icons: { check: '<path d="M5 12.5l4.5 4.5L19 7"/>', board: '<rect x="4" y="4" width="4.5" height="16" rx="1"/><rect x="10" y="4" width="4.5" height="11" rx="1"/><rect x="16" y="4" width="4.5" height="7" rx="1"/>' },
  pages: [
    { id: "tasks", title: "Tasks", icon: "check", group: "plan", render: renderTasks,
      badge: async () => { const t = todayStr(); return (await api(`${P}/tasks`)).tasks.filter((x) => (x.due_at && x.due_at.slice(0, 10) <= t) || (x.plan_on && x.plan_on <= t)).length; } },
    { id: "projects", title: "Projects", icon: "board", group: "plan", render: renderProjects }],
  widgets: [{ id: "planner.today", title: "Today's tasks", icon: "check", size: "m", default: true, link: "#/tasks", async render(el) {
    const { tasks, focus } = await api(`${P}/today`);
    el.innerHTML = `${focus.length ? `<div class="pl-focus"><b>This week:</b> ${focus.map(esc).join(" · ")}</div>` : ""}${tasks.length ? `<ul class="pl-list">${tasks.slice(0, 8).map(taskRow).join("")}</ul>` : '<div class="empty">Nothing due today.</div>'}`;
    if (!el.dataset.bound) { el.dataset.bound = 1; bindRows(el); }
  } }],
  actions: [{ id: "planner.task", title: "New task", icon: "check", keywords: "todo add", run: () => Hub.capture({ type: "task" }) },
            { id: "planner.plan", title: "Plan my day", icon: "clock", keywords: "schedule time block", run: () => Hub.go("#/calendar?plan=1") }],
  captures: [{ id: "task", label: "Task", icon: "check", prefixes: ["task", "todo", "t"], placeholder: "lab report fri 5pm #cse341 !high ~2h", async submit(text) {
    const t = await post(`${P}/tasks/quick`, { text });
    return { message: `Task saved: ${t.title}`, url: "#/tasks" };
  } }],
});
