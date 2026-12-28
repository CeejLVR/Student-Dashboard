import "/features/toolbox/calc.js";
import { edit } from "/features/toolbox/forms.js";
const T = globalThis.ToolCalc, { esc, api, post, toast, courseChip, dialog, dialogHead, field, $ } = Hub;
const g2 = (x) => (x == null ? "–" : x.toFixed(3)), p1 = (x) => (x == null ? "–" : `${x.toFixed(1)}%`);
let guesses = {}, saving = null;                              // "course:type:id" -> what-if score, saved as you type
const saveGuesses = () => { clearTimeout(saving); saving = setTimeout(() => { saving = null; post("/api/grades/guesses", { guesses }).catch((x) => toast(x.message)); }, 500); };
const loadGuesses = (d) => { if (!saving) guesses = { ...d.guesses }; };
const key = (c, it) => `${c.id}:${it.type}:${it.id}`;
const project = (c, useGuess = true) => T.projectCourse(c.items.map((it) => ({ ...it, guess: useGuess && guesses[key(c, it)] !== undefined ? guesses[key(c, it)] : null })), c.categories, c.cutoffs || T.CUTOFFS);
const termRows = (d, only = () => true) => d.courses.filter((c) => !c.finished && c.credits && only(c)).map((c) => ({ credits: c.credits, grade: project(c).letter })).filter((r) => r.grade);
const pastForm = (v, d) => edit({ title: v.id ? "Edit course" : "Add a finished course", url: "/api/grades/past", value: { counts: 1, ...v }, fields: [["code", "Course", "text", { required: true, placeholder: "CSE 115" }], ["title", "Title"], ["term", "Term", "text", { placeholder: "Fall 2025", options: [...new Set(d.past.map((p) => p.term))] }], ["credits", "Credits", "number", { required: true, step: "0.5", default: 4 }], ["grade", "Grade", d.letters.map((l) => [l, l])], ["major", "Counts toward major GPA", "check"], ["counts", "Counts toward GPA (untick a repeated attempt)", "check"]] });
function courseForm(c) {
  const cut = c.cutoffs || T.CUTOFFS;
  dialog(`<form method="dialog" class="sheet-body">${dialogHead(esc(c.code || c.name), "Weights and scores are edited in the Tracker")}${field("Credits", `<input class="input" name="credits" type="number" step="0.5" min="0" max="30" value="${c.credits ?? ""}">`)}<label class="row small"><input type="checkbox" name="major" ${c.major ? "checked" : ""}> Counts toward major GPA</label><label class="row small"><input type="checkbox" name="finished" ${c.finished ? "checked" : ""}> Finished (leave it out of this term's projection)</label>
    <h3>Lowest percent for each letter</h3><p class="small muted">Copy these from the syllabus. The starting numbers are only a common scale.</p><div class="gr-cuts">${Object.keys(T.CUTOFFS).map((l) => field(l, `<input class="input" data-cut="${l}" type="number" step="0.01" value="${cut[l]}">`)).join("")}</div><div class="sheet-foot"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => $("form", dlg).addEventListener("submit", async (e) => {
    e.preventDefault(); const f = e.target;
    try { await post(`/api/grades/courses/${c.id}`, { credits: f.credits.value, major: f.major.checked, finished: f.finished.checked, cutoffs: Object.fromEntries([...f.querySelectorAll("[data-cut]")].map((i) => [i.dataset.cut, i.value])) }); dlg.close(); toast("Saved"); Hub.refresh(); } catch (x) { toast(x.message); }
  }));
}
const result = (c) => { const r = project(c); return `<div class="gr-res"><div><span>So far</span><b>${p1(r.current)}</b></div><div><span>Heading for</span><b>${p1(r.projected)} ${r.letter && r.projected != null ? `<em class="chip accent">${r.letter}</em>` : ""}</b></div><div><span>Possible range</span><b>${p1(r.low)} to ${p1(r.high)}</b></div></div>
  ${r.openWeight ? `<p class="small muted">Average needed on everything still empty:</p><div class="row wrap">${Object.entries(r.needed).slice(0, 7).map(([l, n]) => `<span class="chip ${n === null ? "" : n === 0 ? "good" : n > 95 ? "warn" : ""}">${l}: ${n === null ? "out of reach" : n === 0 ? "locked in" : `${n.toFixed(1)}%`}</span>`).join("")}</div>` : ""}${Math.abs(r.totalWeight - 100) > 0.5 ? `<p class="small muted">The weights in the Tracker add up to ${T.fmtNum(r.totalWeight, 5)}%, so results are scaled to that.</p>` : ""}`; };

Hub.feature("grades", {
  icons: { cap: '<path d="M2 9l10-5 10 5-10 5z"/><path d="M6 11.5V16c0 1.5 2.7 3 6 3s6-1.5 6-3v-4.5M22 9v6"/>' },
  pages: [{ id: "grades", title: "Grades and GPA", icon: "cap", group: "study", async render(el) {
    const d = await api("/api/grades"); loadGuesses(d);
    const terms = [...new Set(d.past.map((p) => p.term))], live = d.courses.filter((c) => !c.finished);
    el.innerHTML = `<div class="page-head"><h1>Grades and GPA</h1><button class="btn primary" id="add">Add finished course</button></div><div class="stats" id="sum"></div>
      <div class="grid cols-main"><div class="stack">${live.map((c) => `<section class="card card-pad gr-course" data-c="${c.id}"><div class="row wrap">${courseChip(c.code || c.name, c.name)}<b>${esc(c.name)}</b><span class="spacer"></span><button class="btn small" data-set="${c.id}">${c.credits ? `${c.credits} credits` : "Set credits"}</button></div><div class="gr-out"></div>
        ${c.items.length ? `<details><summary>What if? Try scores</summary><button class="btn small" data-clear="${c.id}">Clear my guesses</button><div class="gr-items">${c.items.map((it) => `<label><span>${esc(it.title)} <small class="faint">${it.weight}%</small></span>${it.score != null ? `<b>${it.score}%</b>` : `<input class="input" type="number" inputmode="decimal" min="0" max="150" step="0.1" data-k="${key(c, it)}" value="${guesses[key(c, it)] ?? ""}" placeholder="score" aria-label="Guess for ${esc(it.title)}">`}</label>`).join("")}</div></details>` : `<p class="small muted">Add weighted assignments in the <a href="#/tracker">Tracker</a> to project this course.</p>`}</section>`).join("") || `<div class="card empty">Add this term's courses in the Tracker.</div>`}</div>
      <div class="stack"><section class="card card-pad"><h2>Reach a target GPA</h2><div class="grid2 gr-target">${field("Target GPA", `<input class="input" id="target" type="number" step="0.01" min="0" max="4" value="${d.target}">`)}${field("Credits still to take", `<input class="input" id="remain" type="number" min="1" step="1" value="${localStorage.getItem("grades.remain") || 60}">`)}</div><div id="need"></div></section>
      <section class="card card-pad"><h2>Finished courses</h2>${terms.map((t) => { const rows = d.past.filter((p) => p.term === t); return `<h3 class="gr-term">${esc(t || "No term")} <span class="faint">${g2(T.gpa(rows).gpa)}</span></h3>${rows.map((p) => `<button class="gr-past ${p.counts ? "" : "faint"}" data-past="${p.id}"><span><b>${esc(p.code)}</b> ${esc(p.title)}</span><span>${p.credits} cr</span><b>${p.grade}</b></button>`).join("")}`; }).join("") || `<p class="muted small">Add past courses for your overall GPA.</p>`}</section></div></div>
      <p class="small muted">Uses UB's quality points (A 4, A- 3.667, B+ 3.333 and so on). This is an estimate, so check HUB for your official GPA.</p>`;
    const update = () => {
      const term = T.gpa(termRows(d)), past = T.gpa(d.past), all = T.gpa([...d.past, ...termRows(d)]), major = T.gpa([...d.past.filter((p) => p.major), ...termRows(d, (c) => c.major)]), miss = live.filter((c) => !c.credits).length;
      $("#sum", el).innerHTML = [["GPA so far", past.gpa, `${past.credits} graded credits`], ["This term, projected", term.gpa, miss ? `${Hub.plural(miss, "course")} without credits` : `${term.credits} credits`], ["Overall after this term", all.gpa, `${all.credits} graded credits`], ["Major, projected", major.gpa, `${major.credits} credits`]].map(([l, v, s]) => `<div class="card stat"><div class="label">${l}</div><div class="value">${g2(v)}</div><div class="sub">${s}</div></div>`).join("");
      for (const c of live) $(`[data-c="${c.id}"] .gr-out`, el).innerHTML = c.items.length ? result(c) : "";
      try { const n = T.gpaNeeded(d.past, +$("#remain", el).value, +$("#target", el).value); $("#need", el).innerHTML = `<p>${n.needed <= 0 ? "You would reach it with any passing grades." : n.reachable ? `You need to average <b>${g2(n.needed)}</b> over those credits, this term included.` : `Not reachable in that many credits. The best possible is <b>${g2(n.best)}</b>.`}</p>`; } catch (x) { $("#need", el).textContent = x.message; }
    };
    update();
    $("#add", el).addEventListener("click", () => pastForm({}, d));
    el.addEventListener("input", (e) => {
      if (e.target.dataset.k) { if (e.target.value === "") delete guesses[e.target.dataset.k]; else guesses[e.target.dataset.k] = Math.min(150, Math.max(0, +e.target.value)); saveGuesses(); }
      if (e.target.id === "remain") localStorage.setItem("grades.remain", e.target.value);
      update();
    });
    $("#target", el).addEventListener("change", (e) => post("/api/grades/target", { target: e.target.value }).catch((x) => toast(x.message)));
    el.addEventListener("click", (e) => { const s = e.target.closest("[data-set]"), p = e.target.closest("[data-past]"); const w = e.target.closest("[data-clear]"); if (w) { for (const k of Object.keys(guesses)) if (k.startsWith(`${w.dataset.clear}:`)) delete guesses[k]; w.closest("details").querySelectorAll("[data-k]").forEach((i) => { i.value = ""; }); saveGuesses(); update(); }
      if (s) courseForm(d.courses.find((c) => c.id === +s.dataset.set)); if (p) pastForm(d.past.find((x) => x.id === +p.dataset.past), d); });
  } }],
  widgets: [{ id: "grades.gpa", title: "GPA", icon: "cap", size: "s", link: "#/grades", async render(el) { const d = await api("/api/grades"); loadGuesses(d); const a = T.gpa([...d.past, ...termRows(d)]), t = T.gpa(termRows(d)); el.innerHTML = `<div class="card-pad stat"><div class="value">${g2(a.gpa)}</div><div class="sub">projected overall, ${g2(t.gpa)} this term</div></div>`; } }],
  actions: [{ id: "grades.open", title: "What do I need on the final?", icon: "cap", keywords: "gpa grade what if calculator", run: () => Hub.go("#/grades") }],
});
