/* Practice questions, quizzes and the mistake log. */
import { rich, maskedImage, plainText } from "./study-text.js";
import { lists, refFields, bindRefs, onSubmit, formData } from "./study.js";
import { noteDialog } from "./study-cards.js";

const { $, esc, api, post, del, toast, icon, dialog, dialogHead, field, parse, relDay, plural, courseChip } = Hub;
const KIND = { choice: "Multiple choice", truefalse: "True or false", numeric: "Number", short: "Short answer", worked: "Worked problem" };
const opts = (o, cur) => o.map(([v, t]) => `<option value="${esc(v)}" ${String(v) === String(cur ?? "") ? "selected" : ""}>${esc(t)}</option>`).join("");

export async function quizTab(el) {
  const [l, { quizzes }, { questions }] = await Promise.all([lists(), api("/api/study/quizzes"), api("/api/study/questions")]);
  el.innerHTML = `<div class="page-head"><h1>Practice quizzes</h1><div class="row wrap"><button class="btn" data-paste>Paste questions</button><button class="btn" data-new>New question</button></div></div>
    <div class="grid cols-main"><div class="stack">
      <section class="card card-pad"><h2>Start a quiz</h2><form class="st-form" data-build>${refFields(l)}
        <div class="grid3">${field("Ask from", `<select class="input" name="source">${opts([["both", "Questions and cards"], ["questions", "My questions"], ["cards", "My flashcards"], ["mistakes", "Open mistakes"]])}</select>`)}
          ${field("Questions", `<input class="input" type="number" name="count" min="1" max="100" value="10">`)}
          ${field("Mode", `<select class="input" name="mode">${opts([["practice", "Practice: check each one"], ["exam", "Exam: results at the end"]])}</select>`)}</div>
        <div data-mins hidden>${field("Time limit in minutes", `<input class="input" type="number" name="minutes" min="1" max="600" value="30">`)}</div>
        <button class="btn primary">Start quiz</button></form></section>
      <section class="card"><div class="card-head"><h2>My questions</h2><span class="faint small">${questions.length}</span></div>
        <ul class="st-list">${questions.map((q) => `<li><button type="button" class="st-cardrow" data-q="${q.id}"><span class="st-grow"><b>${esc(plainText(q.prompt))}</b><span class="faint small">${KIND[q.kind]}${q.topic ? ` · ${esc(q.topic)}` : ""}${q.tries ? ` · right ${q.hits} of ${q.tries}` : " · not tried yet"}</span></span>${q.open_mistake ? `<span class="chip bad">Missed</span>` : ""}${q.code ? courseChip(q.code, q.course) : ""}</button></li>`).join("") || `<li class="faint small">No questions yet. Quizzes can use your flashcards until you add some.</li>`}</ul></section>
    </div><section class="card"><div class="card-head"><h2>Past quizzes</h2></div><ul class="st-list">${quizzes.map((z) => `<li class="row"><a class="st-grow" href="#/study/run/${z.id}"><b>${esc(z.title)}</b><span class="faint small st-line">${esc(relDay(parse(z.started_at)))} · ${plural(z.total, "question")}</span></a>${z.finished_at ? `<span class="chip ${z.score >= 80 ? "good" : z.score < 60 ? "bad" : "warn"}">${z.score == null ? "Not marked" : `${Math.round(z.score)}%`}</span>` : `<a class="btn small" href="#/study/run/${z.id}">Resume</a>`}<button type="button" class="btn small" data-rm="${z.id}" aria-label="Delete ${esc(z.title)}">✕</button></li>`).join("") || `<li class="faint small">No quizzes taken yet.</li>`}</ul></section></div>`;
  const again = () => quizTab(el), f = $("[data-build]", el);
  bindRefs(f, l);
  f.elements.mode.addEventListener("change", (e) => { $("[data-mins]", f).hidden = e.target.value !== "exam"; });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const v = formData(f);
    try { const z = await post("/api/study/quizzes", { ...v, topic_ids: v.topic_id ? [v.topic_id] : [] }); Hub.go(`#/study/run/${z.id}`); } catch (err) { toast(err.message); }
  });
  $("[data-new]", el).addEventListener("click", () => questionDialog(null, l, again));
  $("[data-paste]", el).addEventListener("click", () => pasteDialog(l, again));
  el.querySelectorAll("[data-q]").forEach((b) => b.addEventListener("click", () => questionDialog(questions.find((q) => q.id === +b.dataset.q), l, again)));
  el.querySelectorAll("[data-rm]").forEach((b) => b.addEventListener("click", async () => { if (await Hub.confirm?.("Delete this quiz and its answers?") === false) return; await del(`/api/study/quizzes/${b.dataset.rm}`); again(); }));
}

function questionDialog(q, l, done) {
  let kind = q?.kind || "choice", choices = q?.choices ? [...q.choices] : ["", "", "", ""], right = new Set(Array.isArray(q?.answer) ? q.answer : []);
  dialog(`<form class="sheet-body">${dialogHead(q ? "Edit question" : "New question")}
    ${field("Type", `<select class="input" name="kind">${opts(Object.entries(KIND), kind)}</select>`)}
    ${field("Question", `<textarea class="input" name="prompt" rows="3" required>${esc(q?.prompt || "")}</textarea>`)}<div data-answer></div>
    ${field("Explanation", `<textarea class="input" name="explanation" rows="2">${esc(q?.explanation || "")}</textarea>`, "Shown after you answer")}${refFields(l, q || {})}
    <div class="sheet-foot">${q ? `<button type="button" class="btn danger" data-del>Delete</button>` : ""}<span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => {
    const f = $("form", dlg), box = $("[data-answer]", dlg); bindRefs(f, l);
    const text = q && !Array.isArray(q.answer) ? q.answer : "";
    const draw = () => {
      box.innerHTML = kind === "choice" ? `<div class="fld"><span>Choices, with the right ones ticked</span>${choices.map((c, i) => `<div class="row"><input type="checkbox" data-right="${i}" ${right.has(i) ? "checked" : ""} aria-label="Choice ${i + 1} is right"><input class="input" data-choice="${i}" value="${esc(c)}" aria-label="Choice ${i + 1}"></div>`).join("")}<button type="button" class="btn small" data-more>Add choice</button></div>`
        : kind === "truefalse" ? field("Answer", `<select class="input" name="answer">${opts([["true", "True"], ["false", "False"]], text)}</select>`)
        : kind === "numeric" ? `<div class="grid2">${field("Answer", `<input class="input" name="answer" value="${esc(text)}" placeholder="4.7k or 10 mA" required>`)}${field("Allowed error", `<input class="input" type="number" name="tolerance" min="0" max="100" step="any" value="${q?.tolerance ?? 1}">`, "percent")}</div>`
        : field(kind === "short" ? "Answer" : "Solution", `<textarea class="input" name="answer" rows="${kind === "short" ? 1 : 4}" required>${esc(text)}</textarea>`, kind === "short" ? "Separate accepted answers with |" : "You mark yourself against this");
    };
    f.elements.kind.addEventListener("change", (e) => { kind = e.target.value; draw(); });
    box.addEventListener("input", (e) => { if (e.target.dataset.choice) choices[e.target.dataset.choice] = e.target.value; if (e.target.dataset.right) right[e.target.checked ? "add" : "delete"](+e.target.dataset.right); });
    box.addEventListener("click", (e) => { if (e.target.closest("[data-more]")) { choices.push(""); draw(); } });
    $("[data-del]", dlg)?.addEventListener("click", async () => { await del(`/api/study/questions/${q.id}`); dlg.close(); done(); });
    draw();
    onSubmit(dlg, async (v) => { await post(`/api/study/questions${q ? `/${q.id}` : ""}`, kind === "choice" ? { ...v, choices, answer: [...right] } : v); done(); });
  });
}

function pasteDialog(l, done) {
  dialog(`<form class="sheet-body">${dialogHead("Paste questions")}${refFields(l)}
    ${field("Questions", `<textarea class="input mono" name="text" rows="12" required placeholder="What does a load-use hazard need?&#10;A) Nothing&#10;*B) One stall cycle&#10;E: The value arrives after MEM&#10;&#10;Resistance of 10k in parallel with 10k?&#10;= 5k ± 1%&#10;&#10;Dijkstra allows negative weights.&#10;= false"></textarea>`, "Leave a blank line between questions. Star the right choice, or start the answer with =. E: adds an explanation.")}
    <div class="notice small" data-out hidden></div>
    <div class="sheet-foot"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Add questions</button></div></form>`, (dlg) => {
    bindRefs($("form", dlg), l);
    onSubmit(dlg, async (v) => {
      const r = await post("/api/study/questions/import", v);
      toast(`${plural(r.added, "question")} added`); done();
      if (r.problems.length) { const o = $("[data-out]", dlg); o.hidden = false; o.textContent = r.problems.join(". "); $("textarea", dlg).value = ""; return false; }
    });
  });
}

/* ---------- Taking a quiz */
const answerText = (it, a) => (a == null || a === "" ? "No answer" : it.kind === "choice" ? (Array.isArray(a) ? a : [a]).map((i) => it.choices[i]).join("; ") || "No answer" : String(a));
export async function quizRun(el, { path }) {
  let z = await api(`/api/study/quizzes/${+path[0]}`), pos = Math.max(0, z.items.findIndex((i) => !i.answered)), timer = null;
  const exam = z.mode === "exam", end = exam && z.minutes ? parse(z.started_at).getTime() + z.minutes * 60000 : 0;
  const finish = async () => { clearInterval(timer); z = await post(`/api/study/quizzes/${z.id}/finish`, {}); draw(); };
  const verdict = (it, i) => (it.kind === "worked" || it.kind === "short") && it.answered ? `<div class="row wrap small st-gap"><span>${it.correct == null ? "How did you do?" : "Mark it yourself:"}</span><button type="button" class="btn small" data-mark="1" data-i="${i}" aria-pressed="${it.correct === true}">I got it</button><button type="button" class="btn small" data-mark="0" data-i="${i}" aria-pressed="${it.correct === false}">I missed it</button></div>` : "";
  const solution = (it) => `<div class="st-sol ${it.correct === true ? "good" : it.correct === false ? "bad" : ""}"><b>${it.correct === true ? "Right" : it.correct === false ? "Not quite" : "Compare with the answer"}</b><div>${rich(answerText(it, it.answer))}</div>${it.explanation ? `<div class="muted small">${rich(it.explanation)}</div>` : ""}</div>`;
  const input = (it) => {
    const dis = it.answered && !exam ? "disabled" : "", g = it.given;
    if (it.kind === "choice" || it.kind === "truefalse") {
      const list = it.kind === "choice" ? it.choices.map((c, i) => [i, c]) : [["true", "True"], ["false", "False"]];
      const on = (v) => (Array.isArray(g) ? g.map(String) : [String(g)]).includes(String(v));
      return `<div class="st-choices">${it.multi ? `<div class="faint small">Pick every right answer</div>` : ""}${list.map(([v, t]) => `<label class="st-choice"><input type="${it.multi ? "checkbox" : "radio"}" name="a" value="${esc(v)}" ${on(v) ? "checked" : ""} ${dis}><span>${rich(t)}</span></label>`).join("")}</div>`;
    }
    return it.kind === "worked" ? `<textarea class="input" name="a" rows="4" placeholder="Work it out here or on paper" aria-label="Your work" ${dis}>${esc(g || "")}</textarea>`
      : `<input class="input" name="a" value="${esc(g ?? "")}" autocomplete="off" aria-label="Your answer" placeholder="${it.kind === "numeric" ? "Number, units optional" : "Your answer"}" ${dis}>`;
  };
  const draw = () => {
    if (z.finished_at) return results();
    const it = z.items[pos], n = z.items.length;
    el.innerHTML = `<div class="st-review"><div class="row small"><a href="#/study/quiz">Leave</a><span class="st-grow st-center muted">Question ${pos + 1} of ${n}</span><span data-left class="mono"></span></div>
      <div class="bar"><i style="width:${z.items.filter((i) => i.answered).length / n * 100}%"></i></div>
      <form class="card card-pad st-q"><div class="row wrap">${it.code ? courseChip(it.code, it.course) : ""}${it.topic ? `<span class="faint small">${esc(it.topic)}</span>` : ""}</div>
        <div class="st-prompt">${it.image ? maskedImage(it.image, it.masks, it.ord, it.answered && !exam) : ""}${rich(it.prompt)}</div>${input(it)}
        ${it.answered && !exam ? solution(it) + verdict(it, pos) : ""}
        <div class="row wrap st-gap"><button type="button" class="btn" data-go="-1" ${pos ? "" : "disabled"}>Back</button><span class="st-grow"></span>
          ${it.answered && !exam ? "" : `<button class="btn primary">${exam ? "Save and continue" : it.kind === "worked" ? "Show solution" : "Check"}</button>`}
          ${pos < n - 1 ? `<button type="button" class="btn ${it.answered && !exam ? "primary" : ""}" data-go="1">${it.answered || exam ? "Next" : "Skip"}</button>` : ""}<button type="button" class="btn ${it.answered && pos === n - 1 ? "primary" : ""}" data-finish>${exam ? "Hand in" : "Finish"}</button></div></form></div>`;
    const f = $("form", el);
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      const picked = [...f.querySelectorAll("[name=a]:checked")].map((x) => x.value);
      const given = it.kind === "choice" ? picked.map(Number) : it.kind === "truefalse" ? picked[0] : f.elements.a.value;
      if (it.kind !== "worked" && !String(given ?? "").length) return toast("Give an answer first");
      try { z = await post(`/api/study/quizzes/${z.id}/answer`, { pos, given }); if (exam && pos < n - 1) pos++; draw(); } catch (err) { toast(err.message); }
    });
    if (!it.answered) f.querySelector("input[type=text], input:not([type]), textarea")?.focus();
  };
  const results = () => {
    const wrong = z.items.filter((i) => i.correct === false || (exam && !i.answered)).length;
    el.innerHTML = `<div class="st-review"><section class="card card-pad st-center"><div class="muted">${esc(z.title)}</div><div class="st-clock">${z.score == null ? "Not marked" : `${Math.round(z.score)}%`}</div><div class="small muted">${wrong ? `${plural(wrong, "miss").replace("misss", "misses")} added to your mistake log` : "Nothing missed"}</div>
      <div class="row wrap st-center st-gap"><a class="btn" href="#/study/quiz">All quizzes</a>${wrong ? `<a class="btn primary" href="#/study/mistakes">Work on mistakes</a>` : ""}</div></section>
      ${z.items.map((it, i) => `<section class="card card-pad"><div class="st-prompt">${it.image ? maskedImage(it.image, it.masks, it.ord, true) : ""}${rich(it.prompt)}</div><div class="small muted">Your answer: ${rich(answerText(it, it.given))}</div>${it.answered || exam ? solution({ ...it, correct: it.answered ? it.correct : false }) + verdict(it, i) : ""}</section>`).join("")}</div>`;
  };
  el.addEventListener("click", async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    try {
      if (b.dataset.go) { pos += +b.dataset.go; draw(); }
      else if (b.dataset.mark) { z = await post(`/api/study/quizzes/${z.id}/answer`, { pos: +b.dataset.i, correct: b.dataset.mark === "1" }); draw(); }
      else if ("finish" in b.dataset) {
        const blank = z.items.filter((i) => !i.answered).length;
        if (exam && blank && !b.dataset.sure) { b.dataset.sure = 1; b.textContent = `${blank} blank. Hand in anyway?`; return; }
        await finish();
      }
    } catch (err) { toast(err.message); }
  });
  draw();
  if (end && !z.finished_at) {
    const tick = () => {
      const s = Math.max(0, Math.round((end - Date.now()) / 1000)), out = $("[data-left]", el);
      if (out) out.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
      if (!s && !z.finished_at) { toast("Time is up"); finish().catch((err) => toast(err.message)); }
    };
    timer = setInterval(tick, 1000); tick();
  }
  return () => clearInterval(timer);
}

/* ---------- Mistake log */
export async function mistakesTab(el, { params }) {
  const f = { status: params.get("status") || "open", course_id: "", cause: "" };
  const l = await lists();
  const load = async () => {
    const d = await api(`/api/study/mistakes?${new URLSearchParams(f)}`), most = Math.max(1, ...d.causes.map((c) => c.n));
    el.innerHTML = `<div class="page-head"><div><h1>Mistake log</h1><div class="muted small">${d.counts.open} open, ${d.counts.fixed} fixed. Two right answers in a row close a quiz mistake.</div></div><div class="row wrap"><button class="btn" data-retry>Retry in a quiz</button><button class="btn primary" data-new>Log a mistake</button></div></div>
      <div class="grid cols-main"><section class="card"><div class="card-pad st-filter"><select class="input" name="status" aria-label="Status">${opts([["open", "Open"], ["fixed", "Fixed"], ["all", "All"]], f.status)}</select><select class="input" name="course_id" aria-label="Course">${opts([["", "All courses"], ...l.courses.map((c) => [c.id, c.code || c.name])], f.course_id)}</select><select class="input" name="cause" aria-label="Cause">${opts([["", "Any cause"], ...Object.entries(d.cause_labels)], f.cause)}</select></div>
        <ul class="st-list">${d.mistakes.map((m) => `<li class="st-mistake"><div class="row"><b class="st-grow">${rich(m.prompt)}</b>${m.code ? courseChip(m.code, m.course) : ""}</div>
          ${m.mine ? `<div class="small"><span class="faint">You said:</span> ${rich(m.mine)}</div>` : ""}${m.correct ? `<div class="small"><span class="faint">Right:</span> ${rich(m.correct)}</div>` : ""}${m.fix ? `<div class="small"><span class="faint">Next time:</span> ${rich(m.fix)}</div>` : ""}
          <div class="row wrap"><select class="input st-cause" data-cause="${m.id}" aria-label="Why it happened">${opts(Object.entries(d.cause_labels), m.cause)}</select>${m.times > 1 ? `<span class="chip warn">Missed ${m.times} times</span>` : ""}<span class="st-grow"></span><button class="btn small" data-card="${m.id}">Make a card</button><button class="btn small" data-edit="${m.id}">Edit</button><button class="btn small" data-fixed="${m.id}">${m.status === "open" ? "Mark fixed" : "Reopen"}</button></div></li>`).join("") || `<li class="empty small">${f.status === "open" ? "No open mistakes. Missed quiz questions land here by themselves; add ones from homework and exams too." : "Nothing here."}</li>`}</ul></section>
        <div class="stack"><section class="card card-pad"><h2>Why they happen</h2>${d.causes.map((c) => `<div class="st-hbar"><span class="small">${esc(d.cause_labels[c.cause] || c.cause)}</span><div><i style="width:${c.n / most * 100}%"></i><b class="small">${c.n}</b></div></div>`).join("") || `<div class="faint small">Pick a cause on each mistake to see your pattern.</div>`}</section>
        <section class="card card-pad"><h2>Topics to revisit</h2>${d.spots.map((s) => `<div class="row small st-topicrow"><a class="st-grow" href="#/study/topics?open=${s.topic_id}">${esc(s.topic)}</a><span class="faint">${s.n} missed</span></div>`).join("") || `<div class="faint small">None yet.</div>`}</section></div></div>`;
    const by = (id) => d.mistakes.find((m) => m.id === +id);
    el.onchange = async (e) => { const t = e.target; try { if (t.dataset.cause) await post(`/api/study/mistakes/${t.dataset.cause}`, { cause: t.value }); else if (t.name in f) f[t.name] = t.value; else return; await load(); } catch (err) { toast(err.message); } };
    el.onclick = async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      try {
        if ("new" in b.dataset) mistakeDialog(null, load);
        else if (b.dataset.edit) mistakeDialog(by(b.dataset.edit), load);
        else if (b.dataset.fixed) { await post(`/api/study/mistakes/${b.dataset.fixed}`, { status: by(b.dataset.fixed).status === "open" ? "fixed" : "open" }); await load(); }
        else if (b.dataset.card) { const m = by(b.dataset.card); noteDialog(null, () => toast("Card saved"), { front: m.prompt, back: m.correct, course_id: m.course_id, topic_id: m.topic_id }); }
        else if ("retry" in b.dataset) { const z = await post("/api/study/quizzes", { source: "mistakes", course_id: f.course_id, count: 20 }); Hub.go(`#/study/run/${z.id}`); }
      } catch (err) { toast(err.message); }
    };
  };
  await load();
}

export async function mistakeDialog(m, done) {
  const l = await lists(), ta = (n, rows = 2, req = "") => `<textarea class="input" name="${n}" rows="${rows}" ${req}>${esc(m?.[n] || "")}</textarea>`;
  dialog(`<form class="sheet-body">${dialogHead(m ? "Edit mistake" : "Log a mistake")}
    ${field("What went wrong", ta("prompt", 2, "required"))}<div class="grid2">${field("What I did", ta("mine"))}${field("What is right", ta("correct"))}</div>
    <div class="grid2">${field("Why", `<select class="input" name="cause">${opts(Object.entries(l.causes), m?.cause)}</select>`)}${field("From", `<select class="input" name="source">${opts([["homework", "Homework"], ["exam", "Exam"], ["lab", "Lab"], ["quiz", "Quiz"], ["card", "Flashcard"], ["other", "Other"]], m?.source)}</select>`)}</div>
    ${field("Next time I will", ta("fix", 1))}${refFields(l, m || {})}
    <div class="sheet-foot">${m ? `<button type="button" class="btn danger" data-del>Delete</button>` : ""}<span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => {
    bindRefs($("form", dlg), l);
    $("[data-del]", dlg)?.addEventListener("click", async () => { await del(`/api/study/mistakes/${m.id}`); dlg.close(); done(); });
    onSubmit(dlg, async (v) => { await post(`/api/study/mistakes${m ? `/${m.id}` : ""}`, v); done(); });
  });
}
