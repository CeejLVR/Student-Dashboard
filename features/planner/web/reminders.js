// Reminders while Study Hub is open in a tab: a card on the page, plus a system notification if allowed.
import { P } from "./shared.js";
const { $, esc, api, post, toast, field } = Hub;

const LS = "studyhub.planner.reminded";
const seen = () => { try { return JSON.parse(localStorage.getItem(LS)) || {}; } catch { return {}; } };
const mark = (keys) => { // kept two weeks, so the list can't grow for ever
  const all = seen(), old = Date.now() - 14 * 864e5;
  for (const k of keys) all[k] = Date.now();
  localStorage.setItem(LS, JSON.stringify(Object.fromEntries(Object.entries(all).filter(([, t]) => t > old))));
};
const allowed = () => "Notification" in window && Notification.permission === "granted";

function system(title, body, url) {
  try {
    const n = new Notification(title, { body, tag: title });
    n.onclick = () => { focus(); Hub.go(url); n.close(); };
  } catch { /* some phones refuse notifications from a page; the card still shows */ }
}
function show(list) {
  let box = $(".pl-remind", document);
  if (!box) { box = document.createElement("div"); box.className = "pl-remind"; box.setAttribute("role", "status"); document.body.appendChild(box); }
  for (const r of list) {
    const el = document.createElement("div");
    el.className = "card";
    el.innerHTML = `<a href="${esc(r.url)}"><b>${esc(r.title)}</b><span>${esc(r.body)}</span></a><button type="button" class="icon-btn" aria-label="Dismiss">✕</button>`;
    el.addEventListener("click", (e) => { if (e.target.closest("a, button")) el.remove(); });
    box.prepend(el);
    while (box.children.length > 4) box.lastElementChild.remove();
  }
}
async function check() {
  try {
    const { reminders } = await api(`${P}/reminders`), old = seen(), fresh = reminders.filter((r) => !old[r.key]);
    if (!fresh.length) return;
    mark(fresh.map((r) => r.key));
    show(fresh);
    if (!allowed()) return;
    if (fresh.length <= 3) fresh.forEach((r) => system(r.title, r.body, r.url));
    else system(`${fresh.length} reminders`, fresh.map((r) => r.title).join(", "), "#/calendar?mode=day");
  } catch { /* server stopped: try again next minute */ }
}
// One tab at a time where the browser supports locks, so two open tabs don't both remind.
const tick = () => (navigator.locks ? navigator.locks.request("studyhub-reminders", { ifAvailable: true }, (l) => l && check()) : check());
setTimeout(tick, 2500);
setInterval(tick, 60000);

const LEADS = [[0, "Off"], [5, "5 minutes before"], [10, "10 minutes before"], [15, "15 minutes before"], [30, "30 minutes before"], [60, "1 hour before"], [120, "2 hours before"], [1440, "1 day before"], [2880, "2 days before"], [4320, "3 days before"]];
Hub.feature("planner", {
  settings: { title: "Reminders", async render(el) {
    const p = await api(`${P}/prefs`);
    const pick = (k) => `<select class="input" name="${k}">${(LEADS.some(([n]) => n === p[k]) ? LEADS : [...LEADS, [p[k], `${p[k]} minutes before`]]).map(([n, l]) => `<option value="${n}" ${n === p[k] ? "selected" : ""}>${l}</option>`).join("")}</select>`;
    const state = !("Notification" in window) ? "This browser can't show system notifications. Reminders appear inside Study Hub."
      : Notification.permission === "granted" ? "System notifications are on in this browser."
      : Notification.permission === "denied" ? "This browser is blocking notifications. Allow them in its site settings." : '<button type="button" class="btn small" data-allow>Turn on system notifications</button>';
    el.innerHTML = `<form class="card-pad" style="display:grid;gap:12px"><p class="muted small" style="margin:0">Reminders work while Study Hub is open in a tab.</p>
      <label class="row"><input type="checkbox" name="remind" ${p.remind ? "checked" : ""}> Remind me</label><div class="grid3">${field("Classes and events", pick("remind_start"))}${field("Tasks and assignments", pick("remind_task"))}${field("Early warning, exams and assignments", pick("remind_due"))}</div>
      <label class="row"><input type="checkbox" name="remind_morning" ${p.remind_morning ? "checked" : ""}> Morning list of today's tasks</label><div class="small">${state}</div></form>`;
    $("form", el).addEventListener("change", async (e) => { const t = e.target; try { await post(`${P}/prefs`, { [t.name]: t.type === "checkbox" ? t.checked : +t.value }); toast("Saved"); } catch (err) { toast(err.message); } });
    $("[data-allow]", el)?.addEventListener("click", async () => { await Notification.requestPermission(); Hub.refresh(); });
  } },
});
