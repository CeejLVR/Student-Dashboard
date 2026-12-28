// Habits, Goals and the weekly Review.
import { DOW, P, act, addDays, mins, mondayOf, taskRow, bindRows, toDate } from "./shared.js";
const { $, esc, api, post, toast, icon, dialog, dialogHead, field, plural } = Hub;

const often = (h) => (h.cadence === "daily" ? "Every day" : h.cadence === "weekly" ? `${h.per_week} times a week` : h.days.map((d) => DOW[d]).join(", ")) + (h.target > 1 ? `, ${h.target} ${h.unit || "times"}` : "");
const dayClass = (h, d) => { const l = h.log[d]; return !l ? "" : l.count >= h.target ? "on" : l.skipped ? "skip" : l.count ? "part" : ""; };

function habitDialog(h) {
  dialog(`<form class="sheet-body">${dialogHead(h ? "Edit habit" : "New habit")}
    <div style="display:grid;grid-template-columns:90px 1fr;gap:12px">${field("Icon", `<input class="input" name="emoji" maxlength="8" value="${esc(h?.emoji || "")}" placeholder="📚">`)}${field("Habit", `<input class="input" name="name" required maxlength="80" value="${esc(h?.name || "")}">`)}</div>
    ${field("How often", `<select class="input" name="cadence">${[["daily", "Every day"], ["days", "On certain days"], ["weekly", "A number of times a week"]].map(([k, l]) => `<option value="${k}" ${h?.cadence === k ? "selected" : ""}>${l}</option>`).join("")}</select>`)}
    <div class="row wrap" data-for="days">${DOW.map((d, i) => `<label class="chip"><input type="checkbox" name="days" value="${i}" ${h?.days.includes(i) ? "checked" : ""}>${d}</label>`).join("")}</div>
    <div data-for="weekly">${field("Times a week", `<input class="input" type="number" min="1" max="7" name="per_week" value="${h?.per_week || 3}">`)}</div>
    <div class="grid2">${field("Count needed per day", `<input class="input" type="number" min="1" max="1000" name="target" value="${h?.target || 1}">`)}${field("Unit", `<input class="input" name="unit" maxlength="20" value="${esc(h?.unit || "")}" placeholder="glasses, pages">`)}</div>
    <div class="sheet-foot">${h ? `<button type="button" class="btn" data-archive>${h.archived_at ? "Bring back" : "Archive"}</button><button type="button" class="btn danger" data-delete>Delete</button>` : ""}<span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => {
    const f = $("form", dlg), sync = () => dlg.querySelectorAll("[data-for]").forEach((x) => { x.hidden = x.dataset.for !== f.cadence.value; });
    sync(); f.cadence.addEventListener("change", sync);
    const url = `${P}/habits${h ? `/${h.id}` : ""}`;
    f.addEventListener("submit", (e) => { e.preventDefault(); const d = new FormData(f); act(async () => { await post(url, { ...Object.fromEntries(d), days: d.getAll("days").map(Number) }); dlg.close(); }, "Saved"); });
    $("[data-archive]", dlg)?.addEventListener("click", () => act(async () => { await post(url, { archived: !h.archived_at }); dlg.close(); }));
    $("[data-delete]", dlg)?.addEventListener("click", (e) => { if (!e.target.dataset.sure) { e.target.dataset.sure = 1; e.target.textContent = "Delete with its history?"; return; } act(async () => { await post(`${url}/delete`, {}); dlg.close(); }, "Deleted"); });
  });
}

async function renderHabits(el) {
  const { today, habits, archived } = await api(`${P}/habits`);
  const mon = mondayOf(today), week = DOW.map((_, i) => addDays(mon, i)), from = addDays(mon, -7 * 15);
  el.innerHTML = `<div class="page-head"><div><div class="eyebrow">Plan</div><h1>Habits</h1></div><button class="btn primary" data-new>+ New habit</button></div>
    <div class="pl-cards" style="grid-template-columns:repeat(auto-fill,minmax(330px,1fr))">${habits.map((h) => `<section class="card pl-habit"><div class="row"><span style="font-size:20px">${esc(h.emoji || "")}</span><div style="min-width:0"><button type="button" class="linkish pl-title" data-edit="${h.id}">${esc(h.name)}</button><div class="faint small">${esc(often(h))}</div></div><span class="spacer"></span>${h.streak ? `<span class="chip good">${plural(h.streak, h.unit)} streak</span>` : ""}</div>
      <div class="pl-days">${week.map((d, i) => `<button type="button" class="${dayClass(h, d)}" data-h="${h.id}" data-d="${d}" ${d > today ? "disabled" : ""} aria-label="${DOW[i]}, ${h.log[d]?.count || 0} of ${h.target}">${DOW[i]}${h.target > 1 ? `<br>${h.log[d]?.count || 0}/${h.target}` : ""}</button>`).join("")}</div>
      <div class="row"><button class="btn small" data-skip="${h.id}" data-off="${h.today_skipped ? 1 : ""}">${h.today_skipped ? "Undo rest day" : "Rest day today"}</button></div>
      <div class="pl-heat" role="img" aria-label="Last 16 weeks">${Array.from({ length: 112 }, (_, i) => { const d = addDays(from, i); return `<i class="${dayClass(h, d)}" title="${d}"></i>`; }).join("")}</div>
      <div class="pl-stats"><span>Best <b>${plural(h.best, h.unit)}</b></span><span>Last 30 days <b>${h.rate == null ? "–" : `${h.rate}%`}</b></span></div></section>`).join("") || `<section class="card empty">${icon("check")}<div><b>No habits yet</b></div><div class="small">Start with one small thing.</div></section>`}</div>
    ${archived.length ? `<h2 class="pl-h">Archived</h2><div class="row wrap">${archived.map((h) => `<button class="chip" data-edit="${h.id}">${esc(h.name)}</button>`).join("")}</div>` : ""}`;
  const by = (id) => [...habits, ...archived].find((h) => h.id === +id);
  el.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const d = b.dataset;
    if ("new" in d) habitDialog(null);
    else if (d.edit) habitDialog(by(d.edit));
    else if (d.skip) act(() => post(`${P}/habits/${d.skip}/log`, { skip: !d.off }));
    else if (d.h) { const h = by(d.h), n = h.log[d.d]?.count || 0; act(() => post(`${P}/habits/${d.h}/log`, h.target > 1 ? { day: d.d, count: n >= h.target ? 0 : n + 1 } : { day: d.d, toggle: true })); }
  });
}

/* ---------- Goals */
function goalDialog(g) {
  dialog(`<form class="sheet-body">${dialogHead(g ? "Edit goal" : "New goal")}
    ${field("Goal", `<input class="input" name="title" required maxlength="200" value="${esc(g?.title || "")}">`)}${field("Why it matters", `<textarea class="input" name="why" rows="2">${esc(g?.why || "")}</textarea>`)}
    <div class="grid2">${field("By when", `<input class="input" type="date" name="target_on" value="${esc(g?.target_on || "")}">`)}${field("Measured by", `<select class="input" name="metric">${[["milestones", "Milestones"], ["number", "A number"], ["tasks", "Tasks in linked projects"]].map(([k, l]) => `<option value="${k}" ${g?.metric === k ? "selected" : ""}>${l}</option>`).join("")}</select>`)}</div>
    <div class="grid2" data-for="number">${field("Start", `<input class="input" type="number" step="any" name="start_val" value="${esc(g?.start_val ?? "")}">`)}${field("Now", `<input class="input" type="number" step="any" name="current_val" value="${esc(g?.current_val ?? "")}">`)}${field("Target", `<input class="input" type="number" step="any" name="target_val" value="${esc(g?.target_val ?? "")}">`)}${field("Unit", `<input class="input" name="unit" value="${esc(g?.unit || "")}">`)}</div>
    ${g ? field("Status", `<select class="input" name="status">${["active", "done", "dropped"].map((s) => `<option ${s === g.status ? "selected" : ""}>${s}</option>`).join("")}</select>`) : `<div data-for="milestones">${field("Milestones, one per line", '<textarea class="input" name="milestones" rows="4"></textarea>')}</div>`}
    <div class="sheet-foot">${g ? '<button type="button" class="btn danger" data-delete>Delete</button>' : ""}<span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => {
    const f = $("form", dlg), sync = () => dlg.querySelectorAll("[data-for]").forEach((x) => { x.hidden = x.dataset.for !== f.metric.value; });
    sync(); f.metric.addEventListener("change", sync);
    f.addEventListener("submit", (e) => { e.preventDefault(); const b = Object.fromEntries(new FormData(f)); if (b.milestones != null) b.milestones = b.milestones.split("\n"); act(async () => { await post(`${P}/goals${g ? `/${g.id}` : ""}`, b); dlg.close(); }, "Saved"); });
    $("[data-delete]", dlg)?.addEventListener("click", (e) => { if (!e.target.dataset.sure) { e.target.dataset.sure = 1; e.target.textContent = "Really delete?"; return; } act(async () => { await post(`${P}/goals/${g.id}/delete`, {}); dlg.close(); }, "Deleted"); });
  });
}
const pace = (g) => (g.pace ? `<span class="chip ${g.pace === "behind" ? "warn" : "good"}">${g.pace}</span>` : "");

async function renderGoals(el) {
  const { goals } = await api(`${P}/goals`);
  el.innerHTML = `<div class="page-head"><div><div class="eyebrow">Plan</div><h1>Goals</h1></div><button class="btn primary" data-new>+ New goal</button></div>
    <div class="pl-cards" style="grid-template-columns:repeat(auto-fill,minmax(330px,1fr))">${goals.map((g) => `<section class="card pl-habit" ${g.status === "active" ? "" : 'style="opacity:.6"'}><div class="row"><button type="button" class="linkish pl-title" data-edit="${g.id}">${esc(g.title)}</button><span class="spacer"></span>${g.status === "active" ? pace(g) : `<span class="chip">${g.status}</span>`}</div>
      ${g.why ? `<div class="muted small">${esc(g.why)}</div>` : ""}<div class="bar"><i style="width:${g.progress || 0}%"></i></div>
      <div class="pl-stats"><span><b>${g.progress ?? 0}%</b></span>${g.metric === "number" ? `<span>${esc(g.current_val ?? "–")} of ${esc(g.target_val)} ${esc(g.unit || "")}</span>` : g.metric === "tasks" ? `<span>${g.tasks_done} of ${plural(g.tasks_total, "task")}</span>` : ""}${g.days_left != null ? `<span>${g.days_left < 0 ? "Past its date" : `${plural(g.days_left, "day")} left`}</span>` : ""}</div>
      ${g.metric === "number" && g.status === "active" ? `<form class="row" data-num="${g.id}"><input class="input" type="number" step="any" name="v" aria-label="New value" placeholder="Update number"><button class="btn">Save</button></form>` : ""}
      ${g.metric === "milestones" ? `<ul class="pl-subs">${g.milestones.map((m) => `<li><label><input type="checkbox" data-ms="${m.id}" data-g="${g.id}" ${m.done_at ? "checked" : ""}><span>${esc(m.title)}</span></label><button class="icon-btn sm" data-msdel="${m.id}" data-g="${g.id}" aria-label="Delete milestone">✕</button></li>`).join("")}</ul><form class="row" data-add="${g.id}"><input class="input" name="v" placeholder="Add a milestone" aria-label="Add a milestone"><button class="btn">Add</button></form>` : ""}
      ${g.projects.length ? `<div class="small">${g.projects.map((p) => `<a href="#/projects/${p.id}">${esc(p.name)}</a>`).join(" · ")}</div>` : ""}</section>`).join("") || `<section class="card empty">${icon("check")}<div><b>No goals yet</b></div></section>`}</div>`;
  el.addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; if ("new" in b.dataset) goalDialog(null); if (b.dataset.edit) goalDialog(goals.find((g) => g.id === +b.dataset.edit)); if (b.dataset.msdel) act(() => post(`${P}/goals/${b.dataset.g}/milestone`, { id: +b.dataset.msdel, delete: true })); });
  el.addEventListener("change", (e) => { if (e.target.dataset.ms) act(() => post(`${P}/goals/${e.target.dataset.g}/milestone`, { id: +e.target.dataset.ms, done: e.target.checked })); });
  el.addEventListener("submit", (e) => { e.preventDefault(); const f = e.target, v = f.v.value.trim(); if (!v) return; act(() => (f.dataset.num ? post(`${P}/goals/${f.dataset.num}`, { current_val: v }) : post(`${P}/goals/${f.dataset.add}/milestone`, { title: v }))); });
}

/* ---------- Review */
async function renderReview(el, { params }) {
  const r = await api(`${P}/review${params.get("week") ? `?week=${encodeURIComponent(params.get("week"))}` : ""}`), s = r.saved || { focus: [] };
  const nice = (d) => toDate(d).toLocaleDateString([], { month: "short", day: "numeric" });
  const max = Math.max(1, ...r.workload.map((w) => w.assignments + w.exams + w.tasks));
  const ask = (k, label, ph) => field(label, `<textarea class="input" name="${k}" rows="2" placeholder="${ph}">${esc(s[k] || "")}</textarea>`);
  el.innerHTML = `<div class="page-head"><div><div class="eyebrow">Weekly review</div><h1>${nice(r.week)} to ${nice(addDays(r.week, 6))}</h1></div><div class="head-btns"><a class="btn" href="#/review?week=${addDays(r.week, -7)}">‹ Earlier</a>${r.next_week <= r.today ? `<a class="btn" href="#/review?week=${r.next_week}">Later ›</a>` : ""}</div></div>
    <div class="grid cols-main"><div class="stack">
      <section class="card"><div class="card-head"><h2>What got done</h2>${s.finished_at ? '<span class="chip good">Reviewed</span>' : ""}</div><div class="card-pad"><div class="pl-stats"><span><b>${r.done.length}</b> tasks finished</span><span><b>${r.turned_in.length}</b> assignments turned in</span><span><b>${mins(r.blocked_done_min)}</b> of ${mins(r.blocked_min)} planned time done</span></div>
        ${r.done.length ? `<p class="small muted">${r.done.slice(0, 12).map((t) => esc(t.title)).join(" · ")}${r.done.length > 12 ? ` and ${r.done.length - 12} more` : ""}</p>` : ""}
        ${r.last_focus.length ? `<p class="small">Last week's focus: <b>${r.last_focus.map(esc).join(" · ")}</b></p>` : ""}
        ${r.habits.length ? `<div class="row wrap">${r.habits.map((h) => `<span class="chip ${h.done >= h.want ? "good" : ""}">${esc(h.emoji || "")} ${esc(h.name)} ${h.done}/${h.want}</span>`).join("")}</div>` : ""}</div></section>
      ${r.overdue.length ? `<section class="card"><div class="card-head"><h2>Still overdue</h2><button class="btn small" data-push>Move all to next Monday</button></div><ul class="pl-list">${r.overdue.map(taskRow).join("")}</ul></section>` : ""}
      ${r.stuck_projects.length || r.waiting.length || r.no_date ? `<section class="card card-pad"><h2>Loose ends</h2><ul>${r.stuck_projects.map((p) => `<li><a href="#/projects/${p.id}">${esc(p.name)}</a> has no next step</li>`).join("")}${r.waiting.map((t) => `<li>Waiting: <button class="linkish" data-task="${t.id}">${esc(t.title)}</button></li>`).join("")}${r.no_date ? `<li><a href="#/tasks?view=someday">${plural(r.no_date, "task")} with no date</a></li>` : ""}</ul></section>` : ""}
      <section class="card card-pad"><form style="display:grid;gap:14px"><h2>Look back, then pick a focus</h2>${ask("wins", "What went well?", "")}${ask("stuck", "What got in the way?", "")}${ask("change_next", "One thing to change next week", "")}
        ${[0, 1, 2].map((i) => field(`Focus ${i + 1} for next week`, `<input class="input" name="focus" maxlength="200" value="${esc(s.focus[i] || "")}">`)).join("")}
        ${field("Energy this week", `<select class="input" name="energy"><option value="">Not rated</option>${["Drained", "Low", "OK", "Good", "Great"].map((l, i) => `<option value="${i + 1}" ${s.energy === i + 1 ? "selected" : ""}>${l}</option>`).join("")}</select>`)}<button class="btn primary">Finish review</button></form></section></div>
    <div class="stack"><section class="card"><div class="card-head"><h2>Next six weeks</h2></div><div class="pl-weeks">${r.workload.map((w) => `<div title="${esc(w.titles.join("\n"))}"><div class="row"><b>${nice(w.week)}</b><span class="muted">${plural(w.assignments, "assignment")}, ${plural(w.exams, "exam")}, ${plural(w.tasks, "task")}</span><span class="spacer"></span>${w.crunch ? '<span class="chip warn">Crunch</span>' : ""}</div><div class="bar"><i style="width:${(100 * (w.assignments + w.exams + w.tasks)) / max}%;${w.crunch ? "background:var(--warn)" : ""}"></i></div></div>`).join("")}</div></section>
      <section class="card"><div class="card-head"><h2>Due next week</h2></div><div class="pl-weeks">${r.ahead.map((x) => `<div class="row">${Hub.courseChip(x.code, x.course)}<span>${esc(x.title)}</span><span class="spacer"></span><span class="muted">${esc(toDate(x.start).toLocaleDateString([], { weekday: "short" }))}</span></div>`).join("") || '<div class="muted">Nothing due.</div>'}</div></section>
      ${r.goals.length ? `<section class="card"><div class="card-head"><h2>Goals</h2><a href="#/goals">Update</a></div><div class="pl-weeks">${r.goals.map((g) => `<div><div class="row"><span>${esc(g.title)}</span><span class="spacer"></span>${pace(g)}</div><div class="bar"><i style="width:${g.progress || 0}%"></i></div></div>`).join("")}</div></section>` : ""}</div></div>`;
  bindRows(el);
  $("[data-push]", el)?.addEventListener("click", () => act(() => post(`${P}/tasks/bulk`, { ids: r.overdue.map((t) => t.id), changes: { due_at: addDays(mondayOf(r.today), 7) } }), "Moved to Monday"));
  $("form", el).addEventListener("submit", (e) => { e.preventDefault(); const f = new FormData(e.target); act(() => post(`${P}/review`, { ...Object.fromEntries(f), focus: f.getAll("focus"), week: r.week, finish: true }), "Review saved"); });
}

Hub.feature("planner", {
  icons: { habit: '<path d="M4 12a8 8 0 0113.7-5.7L20 8.5M20 4v4.5h-4.5M20 12a8 8 0 01-13.7 5.7L4 15.5M4 20v-4.5h4.5"/>', goal: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r=".6"/>', review: '<path d="M6 3h12v18H6z"/><path d="M9 8h6M9 12h6M9 16h3"/>' },
  pages: [{ id: "habits", title: "Habits", icon: "habit", group: "plan", render: renderHabits }, { id: "goals", title: "Goals", icon: "goal", group: "plan", render: renderGoals }, { id: "review", title: "Weekly review", icon: "review", group: "plan", render: renderReview }],
  widgets: [{ id: "planner.habits", title: "Habits", icon: "habit", size: "s", default: true, link: "#/habits", async render(el) {
    const { habits } = await api(`${P}/today`);
    el.innerHTML = habits.length ? `<ul class="pl-list">${habits.map((h) => `<li class="pl-row"><input type="checkbox" data-hab="${h.id}" data-t="${h.target}" data-c="${h.today_count}" ${h.done_today ? "checked" : ""} aria-label="${esc(h.name)}"><div class="pl-main"><span class="pl-title">${esc(h.emoji || "")} ${esc(h.name)}</span><div class="pl-meta">${h.target > 1 ? `${h.today_count}/${h.target} ${esc(h.unit || "")}` : ""} ${h.streak ? `${plural(h.streak, h.unit)} streak` : ""}</div></div></li>`).join("")}</ul>` : '<div class="empty">No habits yet.</div>';
    el.querySelectorAll("[data-hab]").forEach((x) => x.addEventListener("change", async () => { const d = x.dataset; try { await post(`${P}/habits/${d.hab}/log`, +d.t > 1 ? { count: +d.c >= +d.t ? 0 : +d.c + 1 } : { toggle: true }); } catch (e) { toast(e.message); } Hub.refreshWidget("planner.habits"); }));
  } }],
  actions: [{ id: "planner.review", title: "Weekly review", icon: "review", keywords: "reflect week", run: () => Hub.go("#/review") }],
});
