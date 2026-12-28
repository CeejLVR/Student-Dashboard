/* Topics, exam prep and statistics. */
import { rich } from "./study-text.js";
import { lists, hours, onSubmit } from "./study.js";

const { $, esc, api, post, del, toast, icon, dialog, dialogHead, field, parse, fmtDay, plural, courseChip, courseColor } = Hub;
const readyBar = (v) => `<div class="st-ready" title="${v == null ? "Nothing to go on yet" : `${v}% ready`}"><div class="bar"><i style="width:${v || 0}%"></i></div><span class="small">${v == null ? "–" : `${v}%`}</span></div>`;
const rating = (t, levels) => `<div class="st-conf" role="group" aria-label="Confidence in ${esc(t.name)}">${[1, 2, 3, 4, 5].map((n) => `<button type="button" data-rate="${n}" data-topic="${t.id}" aria-pressed="${t.confidence === n}" class="${t.confidence >= n ? "on" : ""}" title="${esc(levels[n])}" aria-label="${esc(levels[n])}">${n}</button>`).join("")}</div>`;

export async function topicsTab(el, { params }) {
  const [{ topics }, l] = await Promise.all([api("/api/study/topics"), lists()]);
  const by = {}; topics.forEach((t) => (by[t.course] ||= []).push(t));
  const gaps = topics.filter((t) => t.flags.length);
  el.innerHTML = `<div class="page-head"><div><h1>Topics</h1><div class="muted small">Rate each topic from 1 (${esc(l.levels[1].toLowerCase())}) to 5 (${esc(l.levels[5].toLowerCase())}). Readiness mixes that with your card recall and quiz results.</div></div><button class="btn primary" data-add>Add topics</button></div>
    ${gaps.length ? `<section class="card card-pad st-gapbox"><h2>Needs attention</h2>${gaps.slice(0, 8).map((t) => `<div class="row small st-topicrow">${courseChip(t.code, t.course)}<button type="button" class="linkish st-grow" data-open="${t.id}">${esc(t.name)}</button><span class="muted">${esc(t.flags.join(", "))}</span></div>`).join("")}</section>` : ""}
    ${Object.entries(by).map(([course, ts]) => `<section class="card st-topics"><div class="card-head">${courseChip(ts[0].code, course)}<span class="faint small">${ts.filter((t) => t.confidence).length} of ${ts.length} rated</span></div>
      ${ts.map((t) => `<div class="st-topic"><button type="button" class="linkish" data-open="${t.id}"><b>${esc(t.name)}</b><span class="faint small st-line">${[t.week != null && `Week ${t.week}`, t.passages ? plural(t.passages, "note passage") : "no notes found", t.cards && plural(t.cards, "card"), t.answered && `${Math.round(t.quiz * 100)}% on quizzes`].filter(Boolean).join(" · ")}</span></button>${rating(t, l.levels)}${readyBar(t.ready)}</div>`).join("")}</section>`).join("") || `<section class="card empty"><b>No topics yet</b><div class="small">Paste the topic list from a syllabus to begin.</div></section>`}`;
  const again = () => { const y = scrollY; return topicsTab(el, { params: new URLSearchParams() }).then(() => scrollTo(0, y)); };
  el.onclick = async (e) => {
    const r = e.target.closest("[data-rate]"), o = e.target.closest("[data-open]");
    if (r) { await post(`/api/study/topics/${r.dataset.topic}/confidence`, { level: +r.dataset.rate }); again(); }
    else if (o) topicDialog(+o.dataset.open, l, again);
    else if (e.target.closest("[data-add]")) dialog(`<form class="sheet-body">${dialogHead("Add topics")}${field("Course", `<select class="input" name="course_id" required>${l.courses.map((c) => `<option value="${c.id}">${esc(c.code || c.name)}</option>`).join("")}</select>`)}
      ${field("Topics", `<textarea class="input" name="text" rows="8" required placeholder="Week 3: Pipelining&#10;Week 4: Data hazards"></textarea>`, "One per line")}<div class="sheet-foot"><span class="spacer"></span><button class="btn primary">Add</button></div></form>`, (dlg) => onSubmit(dlg, async (v) => { toast(`${plural((await post("/api/study/topics/bulk", v)).added, "topic")} added`); again(); }));
  };
  if (params.get("open")) topicDialog(+params.get("open"), l, again);
}

async function topicDialog(id, l, done) {
  const t = await api(`/api/study/topics/${id}`);
  dialog(`<div class="sheet-body">${dialogHead(esc(t.name), esc(t.course))}
    <div class="row wrap">${rating(t, l.levels)}${readyBar(t.ready)}</div>
    <div class="row wrap"><a class="btn small" href="#/study/review?mode=cram&topic_id=${id}" data-close>Cram ${plural(t.cards, "card")}</a><a class="btn small" href="#/study/cards?topic_id=${id}" data-close>See cards</a></div>
    <h3>Write what you remember</h3><div class="faint small">Explain it from memory first. Your notes stay hidden until you are done.</div>
    <form class="st-form"><textarea class="input" name="text" rows="5" required aria-label="What you remember"></textarea><button class="btn primary small">Compare with my notes</button></form>
    <div data-notes hidden><h3>From your notes</h3>${t.sources.map((s) => `<div class="notice st-src"><div><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.name)}, page ${esc(s.page)}</a><div class="small">${esc(s.text)}</div></div></div>`).join("") || `<div class="faint small">No indexed notes mention this topic. That is a gap to fill.</div>`}<div class="small st-gap">What did you miss? Rate your confidence again above.</div></div>
    ${t.recalls.length ? `<details><summary class="small">Earlier attempts</summary>${t.recalls.map((r) => `<div class="st-src small"><b>${esc(fmtDay(parse(r.at)))}</b><br>${esc(r.text)}</div>`).join("")}</details>` : ""}
    <details><summary class="small">Edit topic</summary><form class="st-form" data-edit><div class="grid2">${field("Name", `<input class="input" name="name" value="${esc(t.name)}" required>`)}${field("Week", `<input class="input" type="number" name="week" min="0" max="60" value="${esc(t.week ?? "")}">`)}</div><div class="row"><button class="btn small">Save</button><button type="button" class="btn small danger" data-del>Delete topic</button></div></form></details></div>`, (dlg) => {
    dlg.addEventListener("click", async (e) => {
      const r = e.target.closest("[data-rate]"), x = e.target.closest("[data-del]");
      if (r) { await post(`/api/study/topics/${id}/confidence`, { level: +r.dataset.rate }); dlg.querySelectorAll("[data-rate]").forEach((b) => { b.classList.toggle("on", +b.dataset.rate <= +r.dataset.rate); b.setAttribute("aria-pressed", b === r); }); }
      if (x) { if (!x.dataset.sure) { x.dataset.sure = 1; x.textContent = "Delete for good?"; return; } await del(`/api/study/topics/${id}`); dlg.close(); }
    });
    dlg.addEventListener("submit", async (e) => {
      e.preventDefault();
      const v = Object.fromEntries(new FormData(e.target));
      try {
        if ("edit" in e.target.dataset) { await post(`/api/study/topics/${id}`, v); dlg.close(); }
        else { await post(`/api/study/topics/${id}/recall`, v); $("[data-notes]", dlg).hidden = false; e.target.querySelector("button").hidden = true; }
      } catch (err) { toast(err.message); }
    });
    dlg.addEventListener("close", done);
  });
}

export async function examsTab(el) {
  const [{ exams }, l] = await Promise.all([api("/api/study/exams"), lists()]);
  el.innerHTML = `<div class="page-head"><div><h1>Exam prep</h1><div class="muted small">Prep starts earlier for heavier exams: weak topics first, a second pass later, then a practice exam.</div></div><button class="btn primary" data-plan>Put prep in my plan</button></div>
    <div class="st-exams">${exams.map((e) => `<section class="card card-pad" style="--cc:${courseColor(e.course)}"><div class="row"><span class="st-days"><b>${e.days_left}</b>${e.days_left === 1 ? "day" : "days"}</span><div class="st-grow"><h2>${esc(e.title)}</h2><div class="faint small">${esc(fmtDay(parse(e.at)))}${e.location ? `, ${esc(e.location)}` : ""}${e.weight ? ` · ${e.weight}% of grade` : ""}</div></div>${courseChip(e.code, e.course)}</div>
      <div class="st-gap"><div class="small muted">Ready${e.unrated ? ` (${e.unrated} of ${e.topics.length} topics have nothing to go on, counted as 0)` : ""}</div>${readyBar(e.ready)}</div>
      <div class="small muted">${hours(e.done_min)} done and ${hours(e.booked_min)} planned of <input class="input st-min" type="number" min="15" step="15" value="${e.minutes}" data-min="${e.id}" aria-label="Prep minutes for ${esc(e.title)}"> min</div>
      <details><summary class="small">${plural(e.topics.length + e.other_topics.length, "topic")}</summary>${e.topics.map((t) => `<div class="row small st-topicrow"><a class="st-grow" href="#/study/topics?open=${t.id}">${esc(t.name)}</a>${readyBar(t.ready)}</div>`).join("")}${e.other_topics.map((t) => `<div class="row small st-topicrow"><span class="st-grow">${esc(t)}</span><span class="faint">not in your topic list</span></div>`).join("")}<button class="btn small st-gap" data-topics="${e.id}">Choose topics</button></details>
      <div class="row wrap st-gap"><a class="btn small" href="#/study/review?mode=cram&exam_id=${e.id}">Cram its cards</a><button class="btn small" data-quiz="${e.id}">Practice exam</button></div></section>`).join("") || `<section class="card empty">${icon("alert")}<div><b>No upcoming exams</b></div><div class="small">Add exams in the <a href="#/tracker">Tracker</a> and they appear here.</div></section>`}</div>`;
  const again = () => examsTab(el), by = (id) => exams.find((e) => e.id === +id);
  el.onchange = async (e) => { if (e.target.dataset.min) try { await post(`/api/study/exams/${e.target.dataset.min}`, { minutes: e.target.value }); toast("Saved. Re-plan to use it."); } catch (err) { toast(err.message); } };
  el.onclick = async (ev) => {
    const b = ev.target.closest("button"); if (!b) return;
    try {
      if ("plan" in b.dataset) { const r = await post("/api/study/plan", {}); toast(`${plural(r.made, "block")} planned`); Hub.go("#/study/plan"); }
      else if (b.dataset.quiz) { const e = by(b.dataset.quiz); const z = await post("/api/study/quizzes", { mode: "exam", minutes: 45, count: 20, course_id: e.course_id, topic_ids: e.topics.map((t) => t.id), title: `${e.code} ${e.title} practice` }); Hub.go(`#/study/run/${z.id}`); }
      else if (b.dataset.topics) {
        const e = by(b.dataset.topics), on = new Set(e.topics.map((t) => t.id));
        dialog(`<form class="sheet-body">${dialogHead("Topics on this exam", esc(e.title))}${l.topics.filter((t) => t.course_id === e.course_id).map((t) => `<label class="row"><input type="checkbox" value="${t.id}" ${on.has(t.id) ? "checked" : ""}> ${esc(t.name)}</label>`).join("") || `<div class="faint small">This course has no topics yet.</div>`}<div class="sheet-foot"><span class="spacer"></span><button class="btn primary">Save</button></div></form>`, (dlg) =>
          onSubmit(dlg, async () => { await post(`/api/study/exams/${e.id}`, { topic_ids: [...dlg.querySelectorAll("input:checked")].map((i) => +i.value) }); again(); }));
      }
    } catch (err) { toast(err.message); }
  };
}

/* ---------- Statistics. One colour per chart; every mark has a hover label and the numbers are in text too. */
function columns(rows, label, unit) {
  if (!rows.some((r) => r.v)) return `<div class="faint small st-gap">Nothing to show for these two weeks yet.</div>`;
  const max = Math.max(1, ...rows.map((r) => r.v));
  return `<div class="st-cols" role="img" aria-label="${esc(label)}">${rows.map((r, i) => `<div class="st-col" data-tip="${esc(`${fmtDay(parse(r.day))}: ${unit(r.v)}`)}"><span class="faint">${r.v === max && r.v > 0 ? esc(unit(r.v)) : ""}</span><i style="height:${r.v ? Math.max(3, r.v / max * 100) : 0}%"></i><small>${i % 2 ? "" : parse(r.day).getDate()}</small></div>`).join("")}</div>`;
}
export async function statsTab(el) {
  const s = await api("/api/study/stats");
  const top = Math.max(30, ...s.days.map((d) => d.minutes + d.reviews * 0.2)), level = (d) => { const v = d.minutes + d.reviews * 0.2; return v ? Math.ceil(v / top * 4) : 0; };
  const tile = (label, value, sub) => `<div class="card stat"><div class="label">${label}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;
  const total = Object.values(s.states).reduce((a, b) => a + b, 0);
  el.innerHTML = `<div class="page-head"><h1>Study statistics</h1></div>
    <div class="stats">${tile("Streak", plural(s.streak.days, "day"), `Best: ${plural(s.streak.best, "day")}`)}${tile("This week", hours(s.week.minutes), `Goal: ${s.week.goal_hours} h`)}
      ${tile("Cards remembered", s.retention.rate == null ? "–" : `${s.retention.rate}%`, s.retention.reviews ? `${plural(s.retention.reviews, "review")} in 30 days, aim ${s.retention.target}%` : "Needs a few reviews first")}${tile("Cards", total, `${s.states.new || 0} not started`)}</div>
    <section class="card card-pad"><h2>Last 26 weeks</h2><div class="st-heat" role="img" aria-label="Study minutes per day">${s.days.map((d) => `<i class="l${level(d)}" data-tip="${esc(`${fmtDay(parse(d.day))}: ${hours(d.minutes)}, ${plural(d.reviews, "review")}`)}"></i>`).join("")}</div></section>
    <div class="st-two"><section class="card card-pad"><h2>Minutes a day, last two weeks</h2>${columns(s.recent.map((d) => ({ day: d.day, v: d.minutes })), "Minutes studied each day for two weeks", hours)}</section>
      <section class="card card-pad"><h2>Cards coming due</h2>${columns(s.forecast.map((d) => ({ day: d.day, v: d.cards })), "Cards due each day for two weeks", (v) => plural(v, "card"))}</section></div>
    <div class="st-two"><section class="card card-pad"><h2>Lowest quiz results</h2>${s.weak_topics.map((t) => `<div class="row small st-topicrow">${courseChip(t.code, t.course)}<a class="st-grow" href="#/study/topics?open=${t.id}">${esc(t.name)}</a><span>${Math.round(t.quiz * 100)}% of ${t.answered}</span></div>`).join("") || `<div class="faint small">Answer three questions on a topic to see it here.</div>`}
        ${s.overconfident.length ? `<h2 class="st-gap">Rated higher than your results</h2>${s.overconfident.map((t) => `<div class="row small st-topicrow"><a class="st-grow" href="#/study/topics?open=${t.id}">${esc(t.name)}</a><span>rated ${t.confidence} of 5, ${Math.round(t.quiz * 100)}% right</span></div>`).join("")}` : ""}</section>
      <section class="card card-pad"><h2>Trouble cards</h2>${s.leeches.map((c) => `<div class="small st-topicrow">${rich(c.front)} <span class="faint">forgotten ${c.lapses} times</span></div>`).join("") || `<div class="faint small">Cards you forget six times or more show up here to be rewritten.</div>`}
        ${s.quizzes.length ? `<h2 class="st-gap">Recent quizzes</h2>${s.quizzes.slice(-6).reverse().map((q) => `<div class="row small st-topicrow"><span class="st-grow">${esc(q.title)}</span><span class="faint">${esc(fmtDay(parse(q.finished_at)))}</span><b>${Math.round(q.score)}%</b></div>`).join("")}` : ""}</section></div>`;
  const tip = document.createElement("div"); tip.className = "st-tip"; tip.hidden = true; el.append(tip);
  const show = (e) => { const t = e.target.closest?.("[data-tip]"); tip.hidden = !t; if (t) { tip.textContent = t.dataset.tip; const r = t.getBoundingClientRect(); tip.style.left = `${Math.min(innerWidth - 190, Math.max(8, r.left - 40))}px`; tip.style.top = `${r.top - 34}px`; } };
  el.addEventListener("pointerover", show); el.addEventListener("pointerdown", show);
  const heat = $(".st-heat", el); heat.scrollLeft = heat.scrollWidth;
}
