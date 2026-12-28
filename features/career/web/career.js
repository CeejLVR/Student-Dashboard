import { edit } from "/features/toolbox/forms.js";
const { esc, api, post, icon, toast, fmtDay, parse, $ } = Hub;
const NAME = { saved: "Saved", applied: "Applied", assessment: "Assessment", interview: "Interview", offer: "Offer", rejected: "Rejected", withdrawn: "Withdrawn" };
const form = (v = {}) => edit({ title: v.id ? "Edit application" : "Add application", url: "/api/career", value: v, fields: [["company", "Company", "text", { required: true }], ["role", "Role"], ["stage", "Stage", Object.entries(NAME)], ["location", "Location"], ["url", "Posting link", "url", { wide: true }],
  ["deadline", "Apply by", "date"], ["applied_on", "Applied on", "date", { hint: "Filled in for you when you move it to Applied" }], ["next_step", "Next step"], ["next_on", "Next step date", "date"], ["contact", "Contact"], ["pay", "Pay"], ["resume", "Resume version"], ["notes", "Notes", "textarea", { rows: 4 }]],
  extra: v.events?.length ? `<p class="small muted">${v.events.map((e) => `${NAME[e.stage]} ${fmtDay(new Date(e.at))}`).join(", ")}</p>` : "" });
const cardOf = (a) => `<article class="cr-card" draggable="true" data-id="${a.id}"><button class="cr-open" data-open="${a.id}"><b>${esc(a.company)}</b><span>${esc(a.role)}</span></button>${a.attention ? `<span class="chip warn">${esc(a.attention)}</span>` : a.next_on ? `<span class="small muted">${esc(a.next_step || "Next")}: ${fmtDay(parse(a.next_on))}</span>` : a.stage === "saved" && a.deadline ? `<span class="small muted">Apply by ${fmtDay(parse(a.deadline))}</span>` : ""}
  <div class="row"><select aria-label="Stage for ${esc(a.company)}" data-stage="${a.id}">${Object.entries(NAME).map(([k, t]) => `<option value="${k}" ${k === a.stage ? "selected" : ""}>${t}</option>`).join("")}</select>${a.url ? `<a class="small" href="${esc(a.url)}" target="_blank" rel="noopener noreferrer">Posting</a>` : ""}</div></article>`;
Hub.feature("career", {
  icons: { briefcase: '<rect x="3" y="7" width="18" height="12" rx="2"/><path d="M9 7V5h6v2M3 12h18"/>' },
  pages: [{ id: "career", title: "Internships", icon: "briefcase", group: "tools", badge: async () => (await api("/api/career")).stats.attention, async render(el, { path = [] }) {
    const d = await api("/api/career"), s = d.stats, closed = d.items.filter((a) => ["rejected", "withdrawn"].includes(a.stage));
    const move = async (id, stage) => { try { await post(`/api/career/${id}`, { stage }); Hub.refresh(); Hub.refreshBadges(); } catch (x) { toast(x.message); } };
    el.innerHTML = `<div class="page-head"><h1>Internships</h1><div class="row"><a class="btn" href="/api/career/export" download>Export CSV</a><button class="btn primary" id="add">Add</button></div></div>
      <div class="stats"><div class="card stat"><div class="label">Applied</div><div class="value">${s.applied}</div><div class="sub">${s.this_week} in the last week</div></div><div class="card stat"><div class="label">Heard back</div><div class="value">${s.response_rate == null ? "–" : `${s.response_rate}%`}</div><div class="sub">${s.heard} of ${s.applied}, not counting rejections</div></div><div class="card stat"><div class="label">Interviews</div><div class="value">${s.interviews}</div></div><div class="card stat"><div class="label">Offers</div><div class="value">${s.offers}</div></div></div>
      <div class="cr-board">${d.stages.slice(0, 5).map((st) => { const list = d.items.filter((a) => a.stage === st); return `<section class="cr-col" data-col="${st}"><h2>${NAME[st]} <span class="faint">${list.length}</span></h2>${list.map(cardOf).join("")}</section>`; }).join("")}</div>
      ${closed.length ? `<details class="card card-pad"><summary>Closed (${closed.length})</summary><div class="cr-closed">${closed.map(cardOf).join("")}</div></details>` : ""}`;
    $("#add", el).addEventListener("click", () => form());
    el.addEventListener("click", (e) => { const o = e.target.closest("[data-open]"); if (o) form(d.items.find((a) => a.id === +o.dataset.open)); });
    el.addEventListener("change", (e) => { if (e.target.dataset.stage) move(e.target.dataset.stage, e.target.value); });
    el.addEventListener("dragstart", (e) => { const c = e.target.closest?.("[data-id]"); if (c) e.dataTransfer.setData("text/plain", c.dataset.id); });
    el.querySelectorAll("[data-col]").forEach((c) => { c.addEventListener("dragover", (e) => e.preventDefault()); c.addEventListener("drop", (e) => { e.preventDefault(); const a = d.items.find((x) => x.id === +e.dataTransfer.getData("text/plain")); if (a && a.stage !== c.dataset.col) move(a.id, c.dataset.col); }); });
    const open = d.items.find((a) => a.id === +path[0]); if (open) { history.replaceState(null, "", "#/career"); form(open); }
  } }],
  widgets: [{ id: "career.next", title: "Internships", icon: "briefcase", size: "m", link: "#/career", async render(el) {
    const { items, stats } = await api("/api/career"), a = items.filter((x) => x.attention).slice(0, 4);
    el.innerHTML = `<div class="card-pad">${a.map((x) => `<a class="cr-line" href="#/career/${x.id}"><b>${esc(x.company)}</b><span class="small muted">${esc(x.attention)}</span></a>`).join("") || `<p class="muted">${stats.applied ? `${stats.applied} sent. Nothing needs you right now.` : "Track applications, deadlines and follow-ups."}</p>`}</div>`;
  } }],
  actions: [{ id: "career.new", title: "Add an internship application", icon: "briefcase", keywords: "job career apply", run: () => form() }],
  captures: [{ id: "application", label: "Internship", icon: "briefcase", prefixes: ["intern"], placeholder: "Company, role", async submit(text) { const [company, ...role] = text.split(","); await post("/api/career", { company, role: role.join(",").trim() }); return { message: "Application saved", url: "#/career" }; } }],
});
