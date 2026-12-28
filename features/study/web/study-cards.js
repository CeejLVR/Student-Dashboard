/* Flashcards: decks and browser, the editor (text, cloze, picture boxes), imports, and keyboard review. */
import { rich, maskedImage, plainText } from "./study-text.js";
import { lists, refFields, bindRefs, onSubmit } from "./study.js";

const { $, esc, api, post, del, toast, icon, dialog, dialogHead, field, plural, courseChip, courseColor } = Hub;
const dueText = (d) => [[d.learning + d.review, "due"], [d.new, "new"]].filter(([n]) => n).map(([n, t]) => `${n} ${t}`).join(", ") || "nothing due";
const typing = (e) => e.target.closest?.("input, textarea, select") || document.querySelector("dialog[open]") || e.ctrlKey || e.metaKey || e.altKey;

export async function cardsTab(el, { params }) {
  const d = await api("/api/study/decks");
  const f = { q: "", show: "all", course_id: params.get("course_id") || "", topic_id: params.get("topic_id") || "" };
  el.innerHTML = `<div class="page-head"><div><h1>Flashcards</h1><div class="muted small">${d.due.total ? dueText(d.due) : "All caught up"}</div></div>
      <div class="row wrap"><button class="btn" data-import>Import</button><a class="btn" href="/api/study/anki" download>Export to Anki</a><button class="btn" data-new>New card</button>${d.due.total ? `<a class="btn primary" href="#/study/review">Review ${d.due.total}</a>` : ""}</div></div>
    <div class="st-decks">${d.courses.map((c) => `<section class="card card-pad" style="--cc:${c.course ? courseColor(c.course) : "var(--accent)"}">
      <div class="row">${c.code ? courseChip(c.code, c.course) : `<span class="chip">No course</span>`}<span class="st-grow small muted">${plural(c.cards, "card")}, ${dueText(c.due)}</span></div>
      <div class="bar st-gap" title="${c.mature} of ${c.cards} well learned"><i style="width:${c.mature / c.cards * 100}%;background:var(--cc)"></i></div>
      ${c.topics.length ? `<details><summary class="small">Topics</summary>${c.topics.map((t) => `<div class="row small st-topicrow"><span class="st-grow">${esc(t.name)}</span><span class="faint">${t.cards}</span><a href="#/study/review?mode=cram&topic_id=${t.topic_id}">Cram</a></div>`).join("")}</details>` : ""}
      ${c.course_id ? `<div class="row wrap"><a class="btn small" href="#/study/review?course_id=${c.course_id}">Review</a><a class="btn small" href="#/study/review?mode=cram&course_id=${c.course_id}">Cram all</a></div>` : ""}</section>`).join("")
      || `<section class="card empty">${icon("cards")}<div><b>No cards yet</b></div><div class="small">Make one, paste a list, or import an Anki deck.</div></section>`}</div>
    <section class="card"><div class="card-pad st-filter"><input class="input" type="search" name="q" placeholder="Search cards" aria-label="Search cards">
      <select class="input" name="course_id" aria-label="Course"><option value="">All courses</option>${d.courses.filter((c) => c.course_id).map((c) => `<option value="${c.course_id}" ${String(c.course_id) === f.course_id ? "selected" : ""}>${esc(c.code)}</option>`).join("")}</select>
      <select class="input" name="show" aria-label="Show">${[["all", "All cards"], ["due", "Due"], ["new", "New"], ["flagged", "Flagged"], ["leech", "Trouble cards"], ["suspended", "Paused"]].map(([v, t]) => `<option value="${v}">${t}</option>`).join("")}</select></div>
      <div data-list></div></section>`;
  let cards = [];
  const load = async (more) => {
    const r = await api(`/api/study/cards?${new URLSearchParams({ ...f, offset: more ? cards.length : 0 })}`);
    cards = more ? [...cards, ...r.cards] : r.cards;
    $("[data-list]", el).innerHTML = cards.length ? `<ul class="st-list">${cards.map((c) => `<li><button type="button" class="st-cardrow" data-note="${c.note_id}"><span class="st-grow"><b>${esc(plainText(c.front))}</b><span class="faint small">${esc(plainText(c.back))}</span></span>
      ${c.suspended ? `<span class="chip">Paused</span>` : c.leech ? `<span class="chip warn">Trouble</span>` : ""}${c.flagged ? `<span class="chip bad">Flag</span>` : ""}${c.code ? courseChip(c.code, c.course) : ""}</button></li>`).join("")}</ul>${cards.length < r.total ? `<div class="card-pad"><button class="btn small" data-more>Show more (${r.total - cards.length} left)</button></div>` : ""}` : `<div class="empty small">No cards match.</div>`;
  };
  const again = () => cardsTab(el, { params: new URLSearchParams() });
  let wait;
  $(".st-filter", el).addEventListener("input", (e) => { f[e.target.name] = e.target.value; f.topic_id = ""; clearTimeout(wait); wait = setTimeout(load, 200); });
  $("[data-list]", el).addEventListener("click", (e) => {
    if (e.target.closest("[data-more]")) return load(true);
    const id = e.target.closest("[data-note]")?.dataset.note;
    if (id) noteDialog(cards.find((c) => c.note_id === +id), again);
  });
  $("[data-new]", el).addEventListener("click", () => noteDialog(null, again));
  $("[data-import]", el).addEventListener("click", () => importDialog(again));
  await load();
}

/* ---------- Editor. Existing cards arrive as a card row, so the note text is fetched from it. */
export async function noteDialog(card, done, start = {}) {
  const l = await lists();
  const note = card ? await api(`/api/study/notes/${card.note_id}`) : { kind: "basic", front: "", back: "", tags: "", ...start };
  let kind = note.kind, image = note.image, masks = note.masks || [];
  dialog(`<form class="sheet-body">${dialogHead(card ? "Edit card" : "New card")}
    <div class="seg" role="group" aria-label="Card type">${[["basic", "Basic"], ["reversed", "Both ways"], ["cloze", "Fill in"], ["image", "Picture"]].map(([k, t]) => `<button type="button" data-kind="${k}">${t}</button>`).join("")}</div>
    <div data-pic></div>
    <div data-front></div><div data-back></div>
    <div class="row wrap"><button type="button" class="btn small" data-hide>Hide selected text</button><label class="btn small">Add picture<input type="file" accept="image/*" data-file hidden></label><span class="faint small">Use **bold**, \`code\`, $x^2$. You can paste pictures.</span></div>
    ${refFields(l, note)}${field("Tags", `<input class="input" name="tags" value="${esc(note.tags)}" maxlength="500">`)}
    <div class="st-preview card-pad" data-preview></div>
    <div class="sheet-foot">${card ? `<button type="button" class="btn danger small" data-del>Delete</button><button type="button" class="btn small" data-pause>${card.suspended ? "Resume" : "Pause"}</button><button type="button" class="btn small" data-reset>Relearn</button>` : ""}<span class="spacer"></span>${card ? "" : `<button class="btn" value="more">Save and add another</button>`}<button class="btn primary">Save</button></div></form>`, (dlg) => {
    const form = $("form", dlg); bindRefs(form, l);
    const texts = { front: note.front, back: note.back };
    const area = (n) => form.elements[n];
    const preview = () => {
      const cz = texts.front.replace(/\{\{c\d+::(.*?)(?:::.*?)?\}\}/gs, "**[$1]**");
      $("[data-preview]", dlg).innerHTML = kind === "image" ? "" : `${rich(kind === "cloze" ? cz : texts.front)}<hr>${rich(texts.back)}`;
    };
    const draw = () => {
      dlg.querySelectorAll("[data-kind]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.kind === kind));
      const label = { basic: ["Question", "Answer"], reversed: ["Side one", "Side two"], cloze: ["Text with hidden words", "Extra note (optional)"], image: ["Question (optional)", "Extra note (optional)"] }[kind];
      ["front", "back"].forEach((n, i) => { $(`[data-${n}]`, dlg).innerHTML = field(label[i], `<textarea class="input" name="${n}" rows="${i ? 2 : 3}">${esc(texts[n])}</textarea>`); });
      $("[data-hide]", dlg).hidden = kind !== "cloze";
      $("[data-pic]", dlg).innerHTML = kind !== "image" ? "" : image ? `<div class="faint small">Drag on the picture to cover each part, then name it.</div>${maskedImage(image, masks, -1)}<div class="st-labels">${masks.map((m, i) => `<div class="row"><span class="faint small">${i + 1}</span><input class="input" data-label="${i}" value="${esc(m.label || "")}" placeholder="What is under box ${i + 1}?" aria-label="Name of box ${i + 1}"><button type="button" class="btn small danger" data-unmask="${i}">Remove</button></div>`).join("")}</div>` : `<div class="empty small">Add a picture, such as a datapath or circuit, then cover the parts to learn.</div>`;
      if (kind === "image" && image) bindMasks();
      preview();
    };
    const bindMasks = () => {
      const box = $(".st-occ", dlg); let from = null, ghost = null;
      const at = (e) => { const r = box.getBoundingClientRect(); return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))]; };
      const rect = (e) => { const [x, y] = at(e); return { x: Math.min(x, from[0]), y: Math.min(y, from[1]), w: Math.abs(x - from[0]), h: Math.abs(y - from[1]) }; };
      box.addEventListener("pointerdown", (e) => { e.preventDefault(); box.setPointerCapture(e.pointerId); from = at(e); ghost = document.createElement("div"); ghost.className = "st-mask ask"; box.append(ghost); });
      box.addEventListener("pointermove", (e) => { if (!from) return; const r = rect(e); Object.assign(ghost.style, { left: `${r.x * 100}%`, top: `${r.y * 100}%`, width: `${r.w * 100}%`, height: `${r.h * 100}%` }); });
      box.addEventListener("pointerup", (e) => { if (!from) return; const r = rect(e); from = null; if (r.w > 0.01 && r.h > 0.01) { masks.push({ ...r, label: "" }); draw(); dlg.querySelector(`[data-label="${masks.length - 1}"]`)?.focus(); } else ghost.remove(); });
    };
    const addPicture = async (file) => {
      try {
        const { name } = await api("/api/study/media", { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
        if (kind === "image") { image = name; masks = []; draw(); }
        else { const t = area(last); t.setRangeText(`![](media:${name})`, t.selectionStart, t.selectionEnd, "end"); texts[last] = t.value; preview(); }
      } catch (err) { toast(err.message); }
    };
    let last = "front";
    form.addEventListener("focusin", (e) => { if (["front", "back"].includes(e.target.name)) last = e.target.name; });
    form.addEventListener("input", (e) => { if (e.target.name in texts) { texts[e.target.name] = e.target.value; preview(); } else if (e.target.dataset.label) masks[e.target.dataset.label].label = e.target.value; });
    form.addEventListener("paste", (e) => { const f = [...e.clipboardData.files].find((x) => x.type.startsWith("image/")); if (f) { e.preventDefault(); addPicture(f); } });
    $("[data-file]", dlg).addEventListener("change", (e) => { if (e.target.files[0]) addPicture(e.target.files[0]); e.target.value = ""; });
    form.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.kind) { kind = b.dataset.kind; draw(); }
      else if (b.dataset.unmask) { masks.splice(+b.dataset.unmask, 1); draw(); }
      else if ("hide" in b.dataset) {
        const t = area("front"), sel = t.value.slice(t.selectionStart, t.selectionEnd);
        if (!sel) return toast("Select the words to hide first");
        const n = Math.max(0, ...[...t.value.matchAll(/\{\{c(\d+)::/g)].map((m) => +m[1])) + 1;
        t.setRangeText(`{{c${n}::${sel}}}`); texts.front = t.value; preview();
      } else if ("del" in b.dataset) { if (b.dataset.sure) { await del(`/api/study/notes/${card.note_id}`); dlg.close(); toast("Card deleted"); done(); } else { b.dataset.sure = 1; b.textContent = "Delete for good?"; } }
      else if ("pause" in b.dataset) { await post(`/api/study/cards/${card.id}`, { suspended: !card.suspended }); dlg.close(); done(); }
      else if ("reset" in b.dataset) { await post(`/api/study/cards/${card.id}`, { reset: true }); dlg.close(); toast("This card starts over as new"); done(); }
    });
    draw();
    let added = false;
    dlg.addEventListener("close", () => { if (added) done(); });
    onSubmit(dlg, async (v, _, button) => {
      await post(`/api/study/notes${card ? `/${card.note_id}` : ""}`, { ...v, kind, image, masks: kind === "image" ? masks : null });
      Hub.refreshBadges();
      if (button?.value === "more") { added = true; toast("Card saved"); texts.front = texts.back = ""; masks = []; draw(); area("front").focus(); return false; }
      done();
    });
  });
}

function importDialog(done) {
  lists().then((l) => dialog(`<form class="sheet-body">${dialogHead("Import cards")}${refFields(l)}
    ${field("Anki deck (.apkg or .colpkg)", `<input class="input" type="file" name="file" accept=".apkg,.colpkg">`)}
    <label class="row small"><input type="checkbox" name="progress" checked> Keep my Anki progress</label>
    ${field("Or paste a list", `<textarea class="input" name="text" rows="6" placeholder="Question :: answer&#10;The {{c1::program counter}} holds the next address"></textarea>`, "One card per line. Lines copied from Quizlet, or saved from Anki as text, also work.")}
    <div class="sheet-foot"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Import</button></div></form>`, (dlg) => {
    const f = $("form", dlg); bindRefs(f, l);
    onSubmit(dlg, async (v) => {
      const file = f.elements.file.files[0];
      if (file) {
        const q = new URLSearchParams({ course_id: v.course_id, topic_id: v.topic_id, progress: v.progress ? 1 : 0 });
        const r = await api(`/api/study/anki?${q}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
        toast(`${plural(r.cards, "card")} imported${r.already_here ? `, ${r.already_here} already here` : ""}${r.skipped ? `, ${r.skipped} skipped` : ""}`);
      } else {
        const r = await post("/api/study/notes/bulk", v);
        toast(`${plural(r.added, "card")} added${r.skipped_lines.length ? `, lines ${r.skipped_lines.slice(0, 5).join(", ")} skipped` : ""}`);
      }
      done();
    });
  }));
}

/* ---------- Review: Space shows the answer, 1 to 4 rate, U undoes, E edits, F flags, B buries, S pauses */
export async function reviewTab(el, { params }) {
  const q = new URLSearchParams(params), cram = q.get("mode") === "cram";
  let queue = [], shown = false, since = 0, done = 0, total = 0, history = [], busy = false;
  const load = async () => { const r = await api(`/api/study/queue?${q}`); queue = r.cards; total = r.counts.total; };
  const draw = () => {
    const c = queue[0];
    if (!c) {
      el.innerHTML = `<section class="card empty">${icon("check")}<div><b>${done ? `Done: ${plural(done, "card")} reviewed` : cram ? "No cards here yet" : "Nothing due right now"}</b></div><div class="row wrap st-center st-gap">${history.length ? `<button class="btn" data-k="u">Undo last</button>` : ""}<a class="btn primary" href="#/study/cards">Back to cards</a></div></section>`;
      return;
    }
    const pic = c.kind === "image";
    el.innerHTML = `<div class="st-review"><div class="row small"><a href="#/study/cards">End</a><span class="st-grow st-center muted">${cram ? "Cram, schedule unchanged · " : ""}${total} left</span>${c.code ? courseChip(c.code, c.course) : ""}</div>
      <section class="card st-face" aria-live="polite"><div class="st-side">${pic ? maskedImage(c.image, c.masks, c.ord, shown) : ""}${rich(c.front)}</div>${shown ? `<hr><div class="st-side st-answer">${rich(c.back)}</div>` : ""}${c.topic ? `<div class="faint small st-foot">${esc(c.topic)}${c.leech ? " · trouble card, try rewriting it" : ""}</div>` : ""}</section>
      ${shown ? `<div class="st-rate">${["Again", "Hard", "Good", "Easy"].map((t, i) => `<button class="btn st-r${i + 1}" data-k="${i + 1}"><b>${t}</b><span class="small">${c.next && !cram ? c.next[i] : ""}</span></button>`).join("")}</div>` : `<button class="btn primary st-wide st-show" data-k=" ">Show answer</button>`}
      <div class="row wrap st-center st-tools"><button class="btn small" data-k="u" ${history.length ? "" : "disabled"}>Undo</button><button class="btn small" data-k="e">Edit</button><button class="btn small" data-k="f">${c.flagged ? "Unflag" : "Flag"}</button>${cram ? "" : `<button class="btn small" data-k="b">Tomorrow</button>`}<button class="btn small" data-k="s">Pause card</button></div>
      <div class="faint small st-center st-keys">Space shows the answer. 1 to 4 rate it. U undoes.</div></div>`;
  };
  const next = async () => {
    queue.shift(); total = Math.max(0, total - 1); shown = false; since = Date.now();
    if (!queue.length && !cram) await load();
    draw();
  };
  const key = async (k) => {
    if (busy || !el.isConnected) return;
    const c = queue[0]; busy = true;
    try {
      if (k === "u" && history.length) {
        const h = history.pop();
        await post(`/api/study/reviews/${h.id}/undo`, {});
        // Put the card back on top; anything it was re-queued as is dropped.
        queue = [h.card, ...queue.filter((x) => x.id !== h.card.id)]; total++; done--; shown = true; since = Date.now(); draw();
      } else if (!c) { /* nothing to act on */ }
      else if ((k === " " || k === "Enter") && !shown) { shown = true; draw(); }
      else if (shown && ["1", "2", "3", "4", " ", "Enter"].includes(k)) {
        const r = await post(`/api/study/cards/${c.id}/review`, { rating: +k || 3, seconds: (Date.now() - since) / 1000, mode: cram ? "cram" : "review" });
        history.push({ id: r.review_id, card: c }); done++;
        if (r.leech) toast("You keep missing this one. Try splitting or rewriting it.");
        if (cram && k === "1") { queue.splice(Math.min(6, queue.length), 0, c); total++; }
        await next();
      } else if (k === "e") noteDialog(c, async () => { await load(); shown = false; draw(); });
      else if (k === "f") { c.flagged = c.flagged ? 0 : 1; await post(`/api/study/cards/${c.id}`, { flagged: !!c.flagged }); draw(); }
      else if (k === "b" && !cram) { await post(`/api/study/cards/${c.id}`, { bury: true }); await next(); }
      else if (k === "s") { await post(`/api/study/cards/${c.id}`, { suspended: true }); toast("Paused. Find it under Paused in your cards."); await next(); }
    } catch (err) { toast(err.message); }
    busy = false;
  };
  const onKey = (e) => {
    if (typing(e) || (e.target.closest?.("button, a") && (e.key === "Enter" || e.key === " "))) return;
    if ([" ", "Enter", "1", "2", "3", "4", "u", "e", "f", "b", "s"].includes(e.key)) { e.preventDefault(); key(e.key); }
  };
  el.addEventListener("click", (e) => { const b = e.target.closest("[data-k]"); if (b) { b.blur(); key(b.dataset.k); } });
  document.addEventListener("keydown", onKey);
  await load(); since = Date.now(); draw();
  return () => { document.removeEventListener("keydown", onKey); Hub.refreshBadges(); };
}
