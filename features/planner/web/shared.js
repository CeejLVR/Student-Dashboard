// Pieces used by more than one planning page.
const { $, esc, post, api, toast, icon, dialog, dialogHead, field, courseColor } = Hub;

export const P = "/api/planner";
export const pad = (n) => String(n).padStart(2, "0");
export const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
export const toDate = (s) => new Date(s.length === 10 ? `${s}T00:00` : s);
export const addDays = (s, n) => { const d = toDate(s.slice(0, 10)); d.setDate(d.getDate() + n); return ymd(d); };
export const mondayOf = (s) => addDays(s, -((toDate(s.slice(0, 10)).getDay() + 6) % 7));
export const todayStr = () => ymd(new Date());
export const hm = (s) => { const d = toDate(s), m = d.getMinutes(); return `${d.getHours() % 12 || 12}${m ? ":" + pad(m) : ""}${d.getHours() < 12 ? "am" : "pm"}`; };
export const mins = (n) => (n >= 60 ? `${Math.floor(n / 60)}h${n % 60 ? ` ${Math.round(n % 60)}m` : ""}` : `${Math.round(n)}m`);
export const DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const colorOf = (x) => x.color || x.project_color || (x.course && courseColor(x.course)) || "var(--c5)";
export const options = (rows, cur, label = "name", none = "None") => `<option value="">${esc(none)}</option>` + rows.map((r) =>
  `<option value="${r.id}" ${String(r.id) === String(cur ?? "") ? "selected" : ""}>${esc(r[label] || r.name)}</option>`).join("");

/* Run an action, show any error, then redraw. */
export async function act(fn, msg) {
  try { const r = await fn(); if (msg) toast(msg); Hub.refresh(); Hub.refreshBadges(); return r; } catch (e) { toast(e.message); return null; }
}
export function undoToast(msg, undo) {
  document.querySelector(".pl-undo")?.remove();
  const t = document.createElement("div");
  t.className = "toast pl-undo"; t.setAttribute("role", "status");
  t.innerHTML = `${esc(msg)} <button type="button">Undo</button>`;
  $("button", t).onclick = () => { t.remove(); act(undo); };
  document.body.appendChild(t); setTimeout(() => t.remove(), 6000);
}
export function dueLabel(t) {
  if (!t.due_at) return "";
  const d = t.days_left, time = t.due_at.length > 10 ? ` ${hm(t.due_at)}` : "";
  const day = d === 0 ? "Today" : d === 1 ? "Tomorrow" : d === -1 ? "Yesterday" : d > 1 && d < 7 ? toDate(t.due_at).toLocaleDateString([], { weekday: "short" })
    : toDate(t.due_at).toLocaleDateString([], { month: "short", day: "numeric" });
  return `<span class="pl-due ${t.overdue ? "late" : d <= 1 ? "soon" : ""}">${esc(day + time)}</span>`;
}

/* A text box that shows what it understood while he types. onAdd gets the text. */
export function quickBox(el, { placeholder, onAdd }) {
  el.innerHTML = `<form class="pl-quick"><input class="input" name="q" autocomplete="off" aria-label="${esc(placeholder)}" placeholder="${esc(placeholder)}"><button class="btn primary">Add</button></form><div class="pl-hint" aria-live="polite"></div>`;
  const form = $("form", el), hint = $(".pl-hint", el);
  let timer, seq = 0;
  form.q.addEventListener("input", () => {
    clearTimeout(timer);
    const text = form.q.value.trim(), n = ++seq;
    if (!text) { hint.innerHTML = ""; return; }
    timer = setTimeout(async () => {
      try {
        const r = await post(`${P}/tasks/parse`, { text });
        if (n === seq) hint.innerHTML = r.spans.length ? `<b>${esc(r.title || "…")}</b>` + r.spans.map((s) => `<span class="chip accent">${esc(s.label)}</span>`).join("") : "";
      } catch { /* the preview is only a help */ }
    }, 150);
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = form.q.value.trim();
    if (!text) return;
    try { await onAdd(text); form.q.value = ""; hint.innerHTML = ""; seq++; } catch (err) { toast(err.message); }
  });
  return form.q;
}

const PRESETS = [["", "Does not repeat"], ["daily", "Every day"], ["weekdays", "Every weekday"], ["weekly", "Every week"], ["biweekly", "Every 2 weeks"], ["monthly", "Every month"], ["yearly", "Every year"]];
const ruleOf = (k) => ({ daily: { freq: "daily" }, weekdays: { freq: "weekly", days: [0, 1, 2, 3, 4] }, weekly: { freq: "weekly" }, biweekly: { freq: "weekly", interval: 2 }, monthly: { freq: "monthly" }, yearly: { freq: "yearly" } }[k] || null);
export function repeatSelect(rule, text) {
  const known = PRESETS.find(([k]) => JSON.stringify(ruleOf(k)) === JSON.stringify(rule && rule.interval === 1 ? (({ interval, ...r }) => r)(rule) : rule));
  return `<select class="input" name="repeat">${rule && !known ? `<option value="keep" selected>${esc(text)}</option>` : ""}${PRESETS.map(([k, l]) => `<option value="${k}" ${known && known[0] === k ? "selected" : ""}>${l}</option>`).join("")}</select>`;
}
export const readRepeat = (f, out) => { if (f.repeat.value !== "keep") out.recur = ruleOf(f.repeat.value); };

export async function taskDialog(id, defaults = {}) {
  const [data, t] = await Promise.all([api(`${P}/tasks`), id ? api(`${P}/tasks/${id}`) : { tags: [], subtasks: [], priority: 0, status: "todo", ...defaults }]);
  const due = t.due_at || "";
  dialog(`<form class="sheet-body">${dialogHead(id ? "Edit task" : "New task", t.assignment ? `For ${esc(t.assignment)}` : "")}
    ${field("Task", `<input class="input" name="title" required maxlength="300" value="${esc(t.title || "")}">`)}
    <div class="grid2">${field("Due", `<span class="dt"><input class="input" type="date" name="d" value="${esc(due.slice(0, 10))}"><input class="input" type="time" name="t" aria-label="Time" value="${esc(due.slice(11, 16))}"></span>`)}
      ${field("Work on it", `<input class="input" type="date" name="plan" value="${esc(t.plan_on || "")}">`)}</div>
    <div class="grid3">${field("Priority", `<select class="input" name="priority">${["None", "Low", "Medium", "High"].map((l, i) => `<option value="${i}" ${i === t.priority ? "selected" : ""}>${l}</option>`).join("")}</select>`)}
      ${field("Time needed (min)", `<input class="input" type="number" min="1" max="6000" name="est" value="${esc(t.est_min || "")}">`)}
      ${field("Repeats", repeatSelect(t.recur, t.recur_text))}</div>
    <div class="grid2">${field("Project", `<select class="input" name="project">${options(data.projects, t.project_id)}</select>`)}
      ${field("Course", `<select class="input" name="course">${options(data.courses, t.course_id, "code")}</select>`)}</div>
    <div class="grid2">${field("Status", `<select class="input" name="status">${[["todo", "To do"], ["doing", "Doing"], ["waiting", "Waiting on someone"], ["done", "Done"]].map(([k, l]) => `<option value="${k}" ${k === t.status ? "selected" : ""}>${l}</option>`).join("")}</select>`)}
      ${field("Tags", `<input class="input" name="tags" value="${esc(t.tags.join(", "))}" placeholder="errands, home">`)}</div>
    ${field("Notes", `<textarea class="input" name="notes" rows="3">${esc(t.notes || "")}</textarea>`)}
    ${id && !t.parent_id ? `<div><h3>Steps</h3><ul class="pl-subs">${t.subtasks.map((s) => `<li><label><input type="checkbox" data-sub="${s.id}" ${s.status === "done" ? "checked" : ""}><span>${esc(s.title)}</span></label><button type="button" class="icon-btn sm" data-subdel="${s.id}" aria-label="Delete step">✕</button></li>`).join("")}</ul>
      <div class="row"><input class="input" name="newsub" placeholder="Add a step" aria-label="Add a step"><button type="button" class="btn" data-addsub>Add</button></div></div>` : ""}
    <div class="sheet-foot">${id ? `<button type="button" class="btn danger" data-delete>Delete</button>${t.recur ? `<button type="button" class="btn" data-skip>Skip this one</button>` : ""}` : ""}<span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => {
    const f = $("form", dlg);
    f.addEventListener("submit", (e) => {
      e.preventDefault();
      const body = { title: f.title.value, due_at: f.d.value ? f.d.value + (f.t.value ? `T${f.t.value}` : "") : null, plan_on: f.plan.value, priority: +f.priority.value,
        est_min: f.est.value, project_id: f.project.value, course_id: f.course.value, tags: f.tags.value, notes: f.notes.value, status: f.status.value };
      readRepeat(f, body);
      for (const k of ["assignment_id", "parent_id", "goal_id"]) if (!id && defaults[k]) body[k] = defaults[k];
      act(async () => { await post(id ? `${P}/tasks/${id}` : `${P}/tasks`, body); dlg.close(); }, "Saved");
    });
    const addSub = async () => { if (f.newsub.value.trim()) { try { await post(`${P}/tasks`, { title: f.newsub.value, parent_id: id }); dlg.close(); Hub.refresh(); taskDialog(id); } catch (e) { toast(e.message); } } };
    $("[data-addsub]", dlg)?.addEventListener("click", addSub);
    f.newsub?.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addSub(); } });
    dlg.addEventListener("change", (e) => { if (e.target.dataset.sub) act(() => post(`${P}/tasks/${e.target.dataset.sub}/status`, { status: e.target.checked ? "done" : "todo" })); });
    dlg.addEventListener("click", (e) => {
      const b = e.target.closest("[data-subdel]");
      if (b) act(async () => { await post(`${P}/tasks/${b.dataset.subdel}/delete`); b.closest("li").remove(); });
    });
    $("[data-delete]", dlg)?.addEventListener("click", () => { dlg.close(); act(async () => { await post(`${P}/tasks/${id}/delete`); undoToast("Task deleted.", () => post(`${P}/tasks/${id}/restore`)); }); });
    $("[data-skip]", dlg)?.addEventListener("click", () => { dlg.close(); act(() => post(`${P}/tasks/${id}/skip`), "Moved to the next date"); });
  });
}

export function finish(id, done) {
  return act(async () => {
    const t = await post(`${P}/tasks/${id}/status`, { status: done ? "done" : "todo" });
    if (done) undoToast(t.next ? `Done. Next one ${toDate(t.next.due_at).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}.` : "Done.", () => post(`${P}/tasks/${id}/status`, { status: "todo" }));
  });
}

export function taskRow(t) {
  if (t.type === "assignment") return `<li class="pl-row" style="--cc:${colorOf(t)}"><input type="checkbox" data-turnin="${t.id}" aria-label="Mark ${esc(t.title)} submitted">
    <div class="pl-main"><a class="pl-title" href="#/tracker?course=${encodeURIComponent(t.course)}">${esc(t.title)}</a><div class="pl-meta">${dueLabel(t)}${Hub.courseChip(t.code, t.course)}<span>${t.weight ? `${t.weight}% of grade` : "Assignment"}</span>${t.steps ? `<span>${t.steps_done}/${t.steps} steps</span>` : `<button type="button" class="linkish pl-link" data-break="${t.id}" data-title="${esc(t.title)}" data-kind="${esc(t.kind || "")}">Break into steps</button>`}</div></div></li>`;
  return `<li class="pl-row p${t.priority} ${t.status === "done" ? "done" : ""}" style="--cc:${colorOf(t)}"><input type="checkbox" data-done="${t.id}" ${t.status === "done" ? "checked" : ""} aria-label="Finish ${esc(t.title)}">
    <div class="pl-main"><button type="button" class="pl-title linkish" data-task="${t.id}">${esc(t.title)}</button><div class="pl-meta">${dueLabel(t)}${t.project ? `<a class="pl-proj" href="#/projects/${t.project_id}"><i class="dot"></i>${esc(t.project)}</a>` : t.code ? Hub.courseChip(t.code, t.course) : ""}
      ${t.assignment ? `<span>for ${esc(t.assignment)}</span>` : ""}${t.sub_total ? `<span>${t.sub_done}/${t.sub_total} steps</span>` : ""}${t.est_min ? `<span>${mins(t.est_min)}</span>` : ""}${t.recur_text ? `<span>↻ ${esc(t.recur_text)}</span>` : ""}
      ${t.status === "waiting" ? '<span class="chip warn">Waiting</span>' : t.status === "doing" ? '<span class="chip accent">Doing</span>' : ""}${t.tags.map((x) => `<span class="faint">@${esc(x)}</span>`).join("")}</div></div></li>`;
}

/* One listener for every list of rows inside el. */
export function bindRows(el) {
  el.addEventListener("change", (e) => {
    const d = e.target.dataset;
    if (d.done) finish(d.done, e.target.checked);
    if (d.turnin) act(async () => { await post(`/api/assignments/${d.turnin}`, { status: "submitted" }); undoToast("Marked submitted in the Tracker.", () => post(`/api/assignments/${d.turnin}`, { status: "todo" })); });
  });
  el.addEventListener("click", (e) => {
    const t = e.target.closest("[data-task]"), b = e.target.closest("[data-break]");
    if (t) taskDialog(+t.dataset.task).catch((err) => toast(err.message));
    if (b) breakdownDialog({ assignment_id: +b.dataset.break }, b.dataset.title, b.dataset.kind);
  });
}

export async function breakdownDialog(target, title, kind = "") {
  const { templates } = await api(`${P}/projects`);
  const guess = { lab: "lab_report", paper: "paper", project: "code_project", presentation: "presentation" }[kind] || "problem_set";
  dialog(`<form class="sheet-body">${dialogHead("Break into steps", esc(title))}
    ${field("Kind of work", `<select class="input" name="tpl">${templates.map((t) => `<option value="${t.key}" ${t.key === guess ? "selected" : ""}>${esc(t.name)}</option>`).join("")}</select>`)}
    <div data-steps></div>${target.project_id ? field("Due", '<input class="input" type="date" name="due" required>') : ""}
    <p class="faint small">Steps become tasks, spread between today and the due date.</p>
    <div class="sheet-foot"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Add steps</button></div></form>`, (dlg) => {
    const f = $("form", dlg), draw = () => { $("[data-steps]", dlg).innerHTML = `<ul class="pl-subs">${templates.find((t) => t.key === f.tpl.value).steps.map((s) => `<li><label><input type="checkbox" name="step" value="${esc(s)}" checked><span>${esc(s)}</span></label></li>`).join("")}</ul>`; };
    draw(); f.tpl.addEventListener("change", draw);
    f.addEventListener("submit", (e) => { e.preventDefault(); act(async () => { await post(`${P}/breakdown`, { ...target, template: f.tpl.value, due: f.due?.value, steps: [...dlg.querySelectorAll("[name=step]:checked")].map((x) => x.value) }); dlg.close(); }, "Steps added"); });
  });
}
