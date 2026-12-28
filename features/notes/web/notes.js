/* Notes page: list, editor with live preview, links and backlinks, daily notes, templates, history. */
import { render as toHtml, finishMath, headings, slug } from "./notes-md.js";
import { renderGraph } from "./notes-graph.js";
const { $, esc, api, post, toast, icon, dialog, dialogHead, field, go } = Hub;

const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(`notes.${k}`); localStorage.setItem(`notes.${k}`, v); } catch { /* private mode */ } return null; };
const st = { index: null, note: null, listTop: 0, q: "", save: null };
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const longDay = (s) => Hub.parse(s).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric", year: "numeric" });
const ago = (s) => { const d = Hub.parse(s), m = (Date.now() - d) / 60000; return m < 1 ? "just now" : m < 60 ? `${Math.floor(m)} min ago` : iso(d) === today() ? Hub.fmtTime(d) : Hub.fmtDay(d); };
const key = (t) => t.replace(/\s+/g, " ").trim().toLowerCase();
const who = (a) => (a === "me" ? "You" : a);
const courseOf = (id) => Hub.courses().find((c) => c.id === id);
const chip = (id) => { const c = courseOf(id); return c ? Hub.courseChip(c.code, c.name) : ""; };
const fail = (e) => toast(e.message);

/* ---------- Links */
const ENTITY = /^(course|assignment|exam|source|topic):(\d+)(?:#page=(\d+))?$/;
const entityHref = (kind, id, page) => (kind === "source" ? `/files/${id}${page ? `#page=${page}` : ""}` : kind === "course" ? `#/notes?course=${id}` : kind === "topic" ? "#/study" : "#/tracker");
function resolve(target) {
  const m = ENTITY.exec(target);
  if (m) {
    const e = st.index.entities.find((x) => x.kind === m[1] && x.id === +m[2]);
    return e ? { href: entityHref(m[1], e.id, m[3]), label: e.label + (m[3] ? `, p.${m[3]}` : ""), cls: `ent ${m[1]}`, external: m[1] === "source" } : { href: "#/notes", label: `Deleted ${m[1]}`, cls: "gone" };
  }
  if (target.startsWith("#")) return { href: `#h-${slug(target.slice(1))}`, label: target.slice(1), cls: "here" };
  const find = (t) => st.index.notes.find((n) => key(n.title) === key(t));
  let n = find(target), h = "";
  if (!n && target.includes("#")) { const i = target.indexOf("#"); n = find(target.slice(0, i)); h = target.slice(i + 1); }
  return n ? { href: `#/notes?id=${n.id}${h ? `&h=${encodeURIComponent(slug(h))}` : ""}`, label: target.replace("#", " › "), cls: "" } : { href: "#/notes", label: target, cls: "missing", missing: true };
}
const loadIndex = async () => { st.index = await api("/api/notes/index"); };

/* ---------- Page */
async function page(el, { params }) {
  if (params.get("daily") !== null) { const n = await post("/api/notes/daily", { date: params.get("daily") || today() }); history.replaceState(null, "", `#/notes?id=${n.id}`); params = new URLSearchParams({ id: n.id }); }
  if (params.get("new") !== null) {
    const n = await post("/api/notes", { title: params.get("title") || "", body: params.get("body") || "", course_id: params.get("course") || null, template: params.get("template") || null });
    history.replaceState(null, "", `#/notes?id=${n.id}`); params = new URLSearchParams({ id: n.id, fresh: 1 });
  }
  await loadIndex();
  const viewName = params.get("view"), id = +params.get("id") || null;
  const title = viewName === "graph" ? "Graph" : "Notes";
  el.innerHTML = `<div class="nt ${id ? "has-note" : ""} ${viewName ? "has-view" : ""}">
    <div class="page-head nt-head"><div><div class="eyebrow">Second brain</div><h1>${title}</h1></div>
      <div class="head-btns"><a class="btn" href="#/notes?daily=">${icon("nt-day")}Today</a><a class="btn" href="${viewName === "graph" ? "#/notes" : "#/notes?view=graph"}">${icon("nt-graph")}${viewName === "graph" ? "Notes" : "Graph"}</a>
      <button class="btn primary" data-new>+ New note</button><button class="btn" data-more aria-label="More">⋯</button></div></div>
    <div class="nt-body"></div></div>`;
  $("[data-new]", el).onclick = () => newNote(params.get("course"));
  $("[data-more]", el).onclick = moreMenu;
  const body = $(".nt-body", el);
  if (viewName === "graph") return renderGraph(body, params.get("focus"), (t) => createMissing(t));
  if (viewName === "todos") return todosView(body);
  if (viewName === "health") return healthView(body);
  body.innerHTML = `<aside class="nt-list card"></aside><section class="nt-main"></section><aside class="nt-side"></aside>`;
  const refreshList = await list($(".nt-list", body), params, id);
  if (!id) { welcome($(".nt-main", body)); return undefined; }
  return editor(el, id, params, refreshList);
}

/* ---------- List */
async function list(el, params, current) {
  const tag = params.get("tag"), course = params.get("course"), trash = params.get("view") === "trash";
  if (tag || course || trash) store("filter", JSON.stringify({ tag, course, trash }));
  else if (!current) store("filter", "{}");
  let f = {}; try { f = JSON.parse(store("filter") || "{}"); } catch { /* start clean */ }
  el.innerHTML = `<div class="nt-find"><input class="input" type="search" placeholder="Search notes or #tag" aria-label="Search notes" value="${esc(st.q)}"></div><div class="nt-filter"></div><div class="nt-rows"></div>`;
  const input = $("input", el), rows = $(".nt-rows", el);
  let n = 0;
  const load = async () => {
    const mine = ++n;
    const q = new URLSearchParams({ q: st.q, ...(f.tag ? { tag: f.tag } : {}), ...(f.course ? { course: f.course } : {}), ...(f.trash ? { trash: 1 } : {}) });
    const data = await api(`/api/notes?${q}`);
    if (mine !== n || !rows.isConnected) return;
    const on = f.tag ? `#${f.tag}` : f.course ? courseOf(+f.course)?.code || "Course" : f.trash ? "Trash" : "";
    $(".nt-filter", el).innerHTML = on ? `<a class="chip accent" href="#/notes" title="Show all notes">${esc(on)} ✕</a>` : data.tags.slice(0, 8).map((t) => `<a class="chip" href="#/notes?tag=${encodeURIComponent(t.tag)}">#${esc(t.tag)}</a>`).join("");
    rows.innerHTML = data.notes.map((x) => `<a class="nt-row ${x.id === current ? "on" : ""}" href="#/notes?id=${x.id}"><b>${x.pinned ? "★ " : ""}${esc(x.daily_date ? longDay(x.daily_date).replace(/, \d{4}$/, "") : x.title)}</b><span>${esc(st.q ? x.snippet : x.excerpt) || "Empty"}</span><small>${chip(x.course_id)}${esc(ago(x.updated_at))}</small></a>`).join("")
      || `<div class="empty small">${st.q ? "No notes match." : f.trash ? "The trash is empty." : "No notes yet."}</div>`;
    rows.scrollTop = st.listTop;
  };
  let timer;
  input.oninput = () => { clearTimeout(timer); timer = setTimeout(() => { st.q = input.value; st.listTop = 0; load().catch(fail); }, 150); };
  input.onkeydown = (e) => { if (e.key === "Enter") $(".nt-row", rows)?.click(); };
  rows.onscroll = () => { st.listTop = rows.scrollTop; };
  await load();
  return load;
}
function welcome(el) {
  el.innerHTML = `<div class="card nt-welcome"><h2>Pick a note, or start one</h2><p class="muted">Type <code>[[</code> in a note to link it to another note, a course, a deadline or a page of your slides. Links work both ways.</p>
    <div class="row wrap"><a class="btn" href="#/notes?daily=">Today's note</a><button class="btn" data-n>New from a template</button><a class="btn" href="#/notes?view=todos">Open checkboxes</a></div></div>`;
  $("[data-n]", el).onclick = () => newNote();
}

/* ---------- Editor */
const TOOLS = [["B", "Bold (Ctrl+B)", "**"], ["I", "Italic (Ctrl+I)", "*"], ["H", "Heading", "#"], ["•", "List", "- "], ["☑", "Checkbox", "- [ ] "], ["[[ ]]", "Link to a note, course, deadline or page", "[["], ["∑", "Math (Ctrl+M)", "$"], ["</>", "Code (Ctrl+E)", "`"], ["Image", "Add an image or file", "file"], ["/", "Insert something else", "/"]];
const SLASH = [["Heading", "## "], ["Checkbox", "- [ ] "], ["Table", "| Column | Column |\n| --- | --- |\n|  |  |\n"], ["Code block", "```c\n\n```\n"], ["Verilog block", "```verilog\n\n```\n"], ["Math block", "$$\n\n$$\n"], ["Matrix", "$$\n\\begin{bmatrix} a & b \\\\ c & d \\end{bmatrix}\n$$\n"], ["Truth table", "| A | B | Out |\n| --- | --- | --- |\n| 0 | 0 |  |\n| 0 | 1 |  |\n| 1 | 0 |  |\n| 1 | 1 |  |\n"], ["Callout", "> [!tip] Title\n> "], ["Flashcard line", "question :: answer"], ["Quote", "> "], ["Divider", "---\n"], ["Date", () => today()], ["Time", () => Hub.fmtTime(new Date())]];

async function editor(root, id, params, refreshList) {
  const main = $(".nt-main", root), side = $(".nt-side", root);
  let note;
  try { note = await api(`/api/notes/${id}`); } catch (e) { main.innerHTML = `<div class="card empty">This note no longer exists.</div>`; return undefined; }
  if (note.trashed_at) return trashed(main, note);
  let mode = store("mode") || (innerWidth > 1200 ? "split" : "read");
  if (params.get("fresh") && mode === "read") mode = "write";
  if (innerWidth <= 760 && mode === "split") mode = "write";
  main.innerHTML = `<div class="card nt-card-main" data-mode="${mode}">
    <div class="nt-top"><a class="icon-btn nt-back" href="#/notes" aria-label="All notes">←</a><input class="nt-title" aria-label="Title" maxlength="200" value="${esc(note.daily_date ? longDay(note.daily_date) : note.title)}" ${note.daily_date ? "readonly" : ""}>
      <div class="seg" role="group" aria-label="View">${["write", "split", "read"].map((m) => `<button type="button" data-mode="${m}" aria-pressed="${m === mode}">${Hub.cap(m)}</button>`).join("")}</div></div>
    <div class="nt-meta"><select aria-label="Course"><option value="">No course</option>${Hub.courses().map((c) => `<option value="${c.id}" ${c.id === note.course_id ? "selected" : ""}>${esc(c.code)}</option>`).join("")}</select>
      <button class="chip" data-pin aria-pressed="${note.pinned}">★ Pin</button><button class="chip" data-history>History</button><a class="chip" href="#/notes?view=graph&focus=note:${id}">Graph</a><button class="chip" data-quiz hidden>Quiz me</button><button class="chip" data-cards hidden></button><span class="spacer"></span><span class="faint small nt-state" role="status"></span><button class="chip" data-trash>Delete</button></div>
    <div class="nt-tools">${TOOLS.map(([l, t, k]) => `<button type="button" data-tool="${esc(k)}" title="${esc(t)}" aria-label="${esc(t)}">${esc(l)}</button>`).join("")}</div>
    <div class="nt-panes"><div class="nt-write"><textarea aria-label="Note text" spellcheck="true" placeholder="Write in Markdown. Type [[ to link, / for more."></textarea><div class="nt-pop card" hidden></div></div><article class="nt-read"></article></div></div>`;
  const box = $(".nt-card-main", main), ta = $("textarea", box), read = $(".nt-read", box), status = $(".nt-state", box), titleIn = $(".nt-title", box);
  ta.value = note.body;
  let saved = note.body, rev = note.rev, busy = null, timer = null, drawTimer = null, stopped = false;

  const draw = () => {
    const ctx = { resolve };
    const top = read.scrollTop;
    read.innerHTML = toHtml(ta.value, ctx) || `<p class="faint">Nothing here yet.</p>`;
    read.scrollTop = top;
    finishMath(read);
    $("[data-quiz]", box).hidden = !read.querySelector(".nt-card");
  };
  const outline = () => { const o = $(".nt-outline", side); if (o) { const hs = headings(ta.value); o.parentElement.hidden = hs.length < 2; o.innerHTML = hs.map((h) => `<button type="button" style="padding-left:${(h.level - 1) * 12}px" data-h="${esc(h.id)}">${esc(h.text)}</button>`).join(""); } };
  const adopt = (n) => { note = n; rev = n.rev; panel(side, note, { openMention, jump }); outline(); cardsLabel(); };
  const cardsLabel = () => { const c = note.cards, b = $("[data-cards]", box), n = c.new + c.changed; b.hidden = !c.lines; b.classList.toggle("accent", n > 0); b.textContent = n ? (c.new ? `Add ${Hub.plural(c.new, "flashcard")}` : `Update ${Hub.plural(c.changed, "flashcard")}`) : `${Hub.plural(c.lines, "flashcard")} in Study`; };
  const dirty = () => ta.value !== saved;

  /* One save at a time; typing during a save triggers another one after it. */
  async function save(extra = {}) {
    clearTimeout(timer);
    while (busy) await busy;
    if (!dirty() && !Object.keys(extra).length) return true;
    const body = ta.value;
    status.textContent = "Saving…";
    busy = post(`/api/notes/${id}`, { ...(body !== saved ? { body } : {}), ...extra, base_rev: rev });
    try {
      const r = await busy;
      if (r.conflict) { busy = null; conflict(r.note); return false; }
      saved = body; status.textContent = "Saved";
      if (!stopped) { adopt(r); refreshList().catch(() => {}); if ("title" in extra || r.outgoing.length !== st.outs) { st.outs = r.outgoing.length; await loadIndex(); draw(); } }
      return true;
    } catch (e) { status.textContent = `Not saved: ${e.message}`; if (!stopped) timer = setTimeout(save, 4000); return false; } finally { busy = null; }
  }
  function conflict(theirs) {
    status.textContent = "Changed elsewhere";
    dialog(`<div class="sheet-body">${dialogHead("This note changed somewhere else", `Last edited by ${esc(who(theirs.author))}, ${esc(ago(theirs.updated_at))}`)}<p>Your unsaved text is safe. What should happen to it?</p>
      <div class="sheet-foot"><button class="btn" data-a="theirs">Use the other version</button><span class="spacer"></span><button class="btn" data-a="copy">Save mine as a new note</button><button class="btn primary" data-a="mine">Keep mine</button></div></div>`, (d) => {
      d.addEventListener("click", async (e) => {
        const a = e.target.closest("[data-a]")?.dataset.a; if (!a) return;
        d.close(); const mine = ta.value; rev = theirs.rev;
        if (a === "mine") { saved = theirs.body; return save(); }
        if (a === "copy") await post("/api/notes", { title: `${theirs.title} (my copy)`, body: mine, course_id: theirs.course_id }).catch(fail);
        ta.value = saved = theirs.body; adopt(theirs); draw(); refreshList();
      });
    });
  }
  const changed = () => { status.textContent = ""; clearTimeout(timer); timer = setTimeout(save, 800); clearTimeout(drawTimer); drawTimer = setTimeout(() => { if (box.dataset.mode !== "write") draw(); outline(); }, 120); };
  const setMode = (m) => { box.dataset.mode = m; store("mode", m); box.querySelectorAll(".seg button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.mode === m)); if (m !== "write") draw(); if (m !== "read") ta.focus(); };
  const jump = (hid) => { if (box.dataset.mode === "write") setMode("read"); const h = read.querySelector(`#${CSS.escape(hid)}`); if (h) { read.scrollTo({ top: h.offsetTop - read.offsetTop - 8 }); if (read.scrollHeight <= read.clientHeight + 2) h.scrollIntoView({ block: "start" }); } };
  const openMention = async (source) => { try { await save(); await post(`/api/notes/${id}/link-mention`, { source_id: source }); adopt(await api(`/api/notes/${id}`)); toast("Linked"); } catch (e) { fail(e); } };

  /* ---- typing helpers. insertText keeps the browser's own undo working. */
  const insert = (text, from = ta.selectionStart, to = ta.selectionEnd) => { ta.focus(); ta.setSelectionRange(from, to); if (!text && from === to) return; if (!document.execCommand(text ? "insertText" : "delete", false, text)) { ta.setRangeText(text, from, to, "end"); ta.dispatchEvent(new Event("input")); } };
  const wrap = (mark, end = mark) => { const a = ta.selectionStart, b = ta.selectionEnd, s = ta.value.slice(a, b); insert(mark + s + end); ta.setSelectionRange(a + mark.length, b + mark.length); };
  const lineStart = (i) => ta.value.lastIndexOf("\n", i - 1) + 1;
  const prefix = (p) => { const a = lineStart(ta.selectionStart), b = ta.selectionEnd; insert(ta.value.slice(a, b).split("\n").map((l) => p + l).join("\n"), a, b); };
  const upload = async (files) => {
    for (const f of files) {
      if (f.size > 25e6) { toast(`${f.name} is over 25 MB`); continue; }
      status.textContent = `Adding ${f.name}…`;
      try {
        const data = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result.split(",")[1]); r.onerror = () => no(new Error("could not read that file")); r.readAsDataURL(f); });
        const r = await post("/api/notes/files", { name: f.name || "pasted.png", mime: f.type, data });
        if (stopped) return; insert(`${r.markdown}\n`);
      } catch (e) { fail(e); }
    }
  };
  function tool(k) {
    if (box.dataset.mode === "read") setMode("write");
    if (k === "**" || k === "*" || k === "`" || k === "$") { if (k === "`" && ta.value.slice(ta.selectionStart, ta.selectionEnd).includes("\n")) wrap("```\n", "\n```"); else wrap(k); }
    else if (k === "#") prefix("## "); else if (k === "[[") { insert("[["); suggest(); }
    else if (k === "/") { if (ta.selectionStart !== lineStart(ta.selectionStart)) insert("\n"); insert("/"); suggest(); }
    else if (k === "file") { const i = document.createElement("input"); i.type = "file"; i.multiple = true; i.onchange = () => upload(i.files); i.click(); } else prefix(k);
  }

  /* ---- [[ link, #tag and / menus */
  const pop = $(".nt-pop", box); let opts = [], sel = 0, from = 0;
  const close = () => { pop.hidden = true; opts = []; };
  function suggest() {
    const at = ta.selectionStart, line = ta.value.slice(lineStart(at), at);
    let m; opts = [];
    if ((m = /\[\[([^[\]|]*)$/.exec(line))) {
      const q = key(m[1]), hit = (t) => key(t).includes(q); from = at - m[0].length;
      const rank = (t) => (key(t).startsWith(q) ? 0 : 1);
      opts = [...st.index.notes.filter((n) => n.id !== id && hit(n.title)).map((n) => [n.title, "note", `[[${n.title}]]`]),
        ...st.index.entities.filter((x) => hit(x.label)).map((x) => [x.label, x.kind === "source" ? `file, ${x.detail || "?"} pages` : x.kind, `[[${x.kind}:${x.id}|${x.label.replace(/[[\]|]/g, " ")}]]`]),
        ...st.index.missing.filter(hit).map((t) => [t, "not written yet", `[[${t}]]`])].sort((a, b) => rank(a[0]) - rank(b[0])).slice(0, 9);
      if (q && !opts.some((o) => key(o[0]) === q)) opts.push([m[1].trim(), "new note", `[[${m[1].trim()}]]`]);
    } else if ((m = /(?:^|\s)#([A-Za-z][\w/-]*)$/.exec(line))) { from = at - m[1].length - 1; opts = st.index.tags.filter((t) => t.tag.startsWith(m[1].toLowerCase()) && t.tag !== m[1]).slice(0, 7).map((t) => [`#${t.tag}`, `${t.notes}`, `#${t.tag} `]); }
    else if ((m = /^\/([\w ]*)$/.exec(line))) { from = at - m[0].length; opts = SLASH.filter(([l]) => l.toLowerCase().includes(m[1].toLowerCase())).map(([l, v]) => [l, "", typeof v === "function" ? v() : v]); }
    if (!opts.length) return close();
    sel = 0; paint(); place(at);
  }
  const paint = () => { pop.hidden = false; pop.innerHTML = opts.map(([l, d], i) => `<button type="button" class="${i === sel ? "on" : ""}" data-i="${i}"><span>${esc(l)}</span><small>${esc(d)}</small></button>`).join(""); $(".on", pop)?.scrollIntoView({ block: "nearest" }); };
  function place(at) {
    const cs = getComputedStyle(ta), mirror = document.createElement("div");
    mirror.style.cssText = `position:absolute;visibility:hidden;white-space:pre-wrap;overflow-wrap:break-word;top:0;left:0;width:${ta.clientWidth}px;padding:${cs.padding};font:${cs.font};line-height:${cs.lineHeight};tab-size:4`;
    mirror.textContent = ta.value.slice(0, at); const s = document.createElement("span"); s.textContent = "."; mirror.append(s); ta.parentElement.append(mirror);
    const y = s.offsetTop - ta.scrollTop + 26, x = s.offsetLeft; mirror.remove();
    pop.style.left = `${Math.max(0, Math.min(x, ta.clientWidth - 290))}px`;
    pop.style.top = `${y + 250 > ta.clientHeight && y > 280 ? y - 30 - pop.offsetHeight : y}px`;
  }
  function pick(i) {
    const t = opts[i][2]; let end = ta.selectionStart;
    if (t.startsWith("[[") && ta.value.startsWith("]]", end)) end += 2;
    close(); const start = from; insert(t, start, end);
    if (t.startsWith("```") || t.startsWith("$$\n\n")) { const c = start + t.indexOf("\n") + 1; ta.setSelectionRange(c, c); }
    if (t === "question :: answer") ta.setSelectionRange(start, start + 8);
  }
  pop.onmousedown = (e) => { const b = e.target.closest("[data-i]"); if (b) { e.preventDefault(); pick(+b.dataset.i); } };
  ta.addEventListener("blur", close);
  ta.addEventListener("input", () => { changed(); suggest(); });
  ta.addEventListener("click", close);
  ta.addEventListener("keydown", (e) => {
    if (!pop.hidden) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); sel = (sel + (e.key === "ArrowDown" ? 1 : opts.length - 1)) % opts.length; return paint(); }
      if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); return pick(sel); }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); return close(); }
    }
    const mod = e.ctrlKey || e.metaKey, a = ta.selectionStart, ls = lineStart(a);
    if (mod && !e.shiftKey && !e.altKey) {
      const t = { b: "**", i: "*", e: "`", m: "$" }[e.key.toLowerCase()];
      if (t) { e.preventDefault(); return tool(t); }
      if (e.key.toLowerCase() === "s") { e.preventDefault(); return save(); }
      if (e.key === "Enter") { e.preventDefault(); let le = ta.value.indexOf("\n", a); if (le < 0) le = ta.value.length; const l = ta.value.slice(ls, le); const n = /\[ \]/.test(l) ? l.replace("[ ]", "[x]") : /\[x\]/i.test(l) ? l.replace(/\[x\]/i, "[ ]") : `- [ ] ${l.replace(/^\s*[-*]\s/, "")}`; insert(n, ls, le); return undefined; }
      return undefined;
    }
    if (e.key === "Tab") {
      e.preventDefault(); const b = ta.selectionEnd, block = ta.value.slice(ls, b);
      if (a === b && !/^\s*([-*+]|\d+[.)])\s/.test(block) && !e.shiftKey) return insert("    ");
      const out = block.split("\n").map((l) => (e.shiftKey ? l.replace(/^ {1,4}|^\t/, "") : `    ${l}`)).join("\n"); insert(out, ls, b); if (a !== b) ta.setSelectionRange(ls, ls + out.length); return undefined;
    }
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      const m = /^(\s*)(?:([-*+])|(\d+)([.)])|(>))(\s+)(\[[ xX]\]\s+)?(.*)$/.exec(ta.value.slice(ls, a));
      if (m) { e.preventDefault(); if (!m[8] && a === ta.selectionEnd) return insert("", ls, a); insert(`\n${m[1]}${m[2] || m[5] || +m[3] + 1 + m[4]}${m[6]}${m[7] ? "[ ] " : ""}`); }
    }
    return undefined;
  });
  ta.addEventListener("paste", (e) => { const f = [...e.clipboardData.files]; if (f.length) { e.preventDefault(); upload(f); return; } const t = e.clipboardData.getData("text/plain"); if (/^https?:\/\/\S+$/.test(t) && ta.selectionStart !== ta.selectionEnd) { e.preventDefault(); insert(`[${ta.value.slice(ta.selectionStart, ta.selectionEnd)}](${t})`); } });
  ta.addEventListener("drop", (e) => { if (e.dataTransfer.files.length) { e.preventDefault(); upload([...e.dataTransfer.files]); } });
  ta.addEventListener("dragover", (e) => e.preventDefault());

  read.addEventListener("click", async (e) => {
    const t = e.target;
    if (t.matches("[data-line]")) {
      const n = +t.dataset.line, rows = ta.value.split("\n"); rows[n] = rows[n].replace(/\[[ xX]\]/, t.checked ? "[x]" : "[ ]"); ta.value = rows.join("\n"); t.closest(".nt-todo").classList.toggle("done", t.checked); return save();
    }
    if (t.closest("[data-copy]")) { navigator.clipboard?.writeText($("code", t.closest(".nt-code")).textContent).then(() => toast("Copied"), () => toast("Could not copy")); return undefined; }
    const a = t.closest("a"); if (!a) return undefined;
    if (a.dataset.missing) { e.preventDefault(); await save(); return createMissing(a.dataset.missing); }
    if (a.classList.contains("here")) { e.preventDefault(); jump(a.getAttribute("href").slice(1)); }
    return undefined;
  });
  $(".nt-tools", box).onmousedown = (e) => { const b = e.target.closest("[data-tool]"); if (b) { e.preventDefault(); tool(b.dataset.tool); } };
  $(".nt-tools", box).onclick = (e) => { const b = e.target.closest("[data-tool]"); if (b && e.detail === 0) tool(b.dataset.tool); };
  $(".nt-top .seg", box).onclick = (e) => { const b = e.target.closest("[data-mode]"); if (b) setMode(b.dataset.mode); };
  titleIn.onchange = async () => { if (await save({ title: titleIn.value })) { if (key(note.title) !== key(titleIn.value)) toast(`Saved as “${note.title}”`); titleIn.value = note.title; if (ta.value === saved && note.body !== saved) ta.value = saved = note.body; } };
  titleIn.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); titleIn.blur(); setMode(box.dataset.mode === "read" ? "write" : box.dataset.mode); } };
  $("select", box).onchange = (e) => save({ course_id: +e.target.value || null });
  $("[data-pin]", box).onclick = async (e) => { const b = e.currentTarget, on = b.getAttribute("aria-pressed") !== "true"; if (await save({ pinned: on })) b.setAttribute("aria-pressed", on); };
  $("[data-history]", box).onclick = async () => { if (await save()) history_(id, () => Hub.refresh()); };
  $("[data-quiz]", box).onclick = () => quiz([...read.querySelectorAll(".nt-card")].map((c) => [$("summary", c).innerHTML, $("div", c).innerHTML]));
  $("[data-cards]", box).onclick = async () => { if (!(note.cards.new + note.cards.changed) && !dirty()) return go("#/study/cards"); try { if (await save()) { toast(cardsMessage(await post(`/api/notes/${id}/cards`, {}))); adopt(await api(`/api/notes/${id}`)); } } catch (e) { fail(e); } return undefined; };
  $("[data-trash]", box).onclick = async () => { try { await save(); await post(`/api/notes/${id}/trash`, {}); saved = ta.value; toast("Moved to the trash"); go("#/notes"); } catch (e) { fail(e); } };
  const leave = (e) => { if (dirty()) { save(); e.preventDefault(); } };
  window.addEventListener("beforeunload", leave);
  st.outs = note.outgoing.length;
  adopt(note); draw(); status.textContent = `${note.words} words · ${who(note.author) === "You" ? "" : `${who(note.author)}, `}${ago(note.updated_at)}`;
  if (params.get("fresh")) { titleIn.focus(); titleIn.select(); }
  if (params.get("h")) requestAnimationFrame(() => jump(`h-${params.get("h")}`));
  return () => { stopped = true; clearTimeout(drawTimer); window.removeEventListener("beforeunload", leave); if (dirty()) { const text = ta.value; save().then((ok) => { if (!ok) post("/api/notes", { title: `${note.title} (unsaved text)`, body: text }).then(() => toast("Your last edits were saved as a separate note"), () => toast("Your last edits could not be saved")); }); } else clearTimeout(timer); };
}
function trashed(main, n) {
  main.innerHTML = `<div class="card nt-welcome"><h2>${esc(n.title)}</h2><p class="muted">In the trash since ${esc(ago(n.trashed_at))}.</p><div class="row"><button class="btn primary" data-r>Restore</button><button class="btn danger" data-d>Delete forever</button></div><article class="nt-read">${toHtml(n.body, { resolve })}</article></div>`;
  finishMath(main);
  $("[data-r]", main).onclick = () => post(`/api/notes/${n.id}/restore`, {}).then(() => Hub.refresh(), fail);
  $("[data-d]", main).onclick = (e) => { const b = e.currentTarget; if (!b.dataset.sure) { b.dataset.sure = 1; b.textContent = "Click again to delete for good"; return; } post(`/api/notes/${n.id}/delete`, {}).then(() => go("#/notes?view=trash"), fail); };
}

/* ---------- Side panel */
function panel(el, n, { openMention, jump }) {
  const sec = (t, html, attr = "") => `<section class="card nt-panel" ${attr}><h3>${t}</h3>${html}</section>`;
  const ctx = (s) => `<span>${esc(s.replace(/\[\[(?:[^\]|]*\|)?([^\]]*)\]\]/g, "$1").replace(/^[\s#>*-]+/, ""))}</span>`;
  el.innerHTML = (n.daily_date ? dayPanel(n) : "") + sec("In this note", `<nav class="nt-outline"></nav>`, "hidden")
    + sec(`Linked from ${n.backlinks.length || ""}`, n.backlinks.map((b) => `<a class="nt-back-row" href="#/notes?id=${b.id}"><b>${esc(b.title)}</b>${b.contexts.slice(0, 2).map(ctx).join("")}</a>`).join("") || `<p class="faint small">Nothing links here yet.</p>`)
    + (n.mentions.length ? sec("Mentioned, not linked", n.mentions.map((m) => `<div class="nt-back-row"><a href="#/notes?id=${m.id}"><b>${esc(m.title)}</b></a>${ctx(m.context)}<button class="btn small" data-m="${m.id}">Link it</button></div>`).join("")) : "")
    + (n.outgoing.length ? sec("Links to", `<div class="nt-outs">${n.outgoing.map((o) => (o.id ? `<a class="chip" href="${esc(o.kind === "note" ? `#/notes?id=${o.id}` : entityHref(o.kind, o.id, o.page))}" ${o.kind === "source" ? 'target="_blank" rel="noopener"' : ""}>${esc(o.label)}</a>` : `<span class="chip faint">${esc(o.label)}</span>`)).join("")}</div>`) : "");
  el.onclick = (e) => { const m = e.target.closest("[data-m]"), h = e.target.closest("[data-h]"); if (m) openMention(+m.dataset.m); if (h) jump(h.dataset.h); };
}
function dayPanel(n) {
  const d = Hub.parse(n.daily_date), shift = (k) => { const x = new Date(d); x.setDate(x.getDate() + k); return iso(x); };
  return `<section class="card nt-panel"><div class="row"><a class="btn small" href="#/notes?daily=${shift(-1)}" aria-label="Day before">←</a><b class="spacer" style="text-align:center">${esc(Hub.relDay(d))}</b><a class="btn small" href="#/notes?daily=${shift(1)}" aria-label="Day after">→</a></div>
    ${n.day.due.length ? `<h3>Due</h3>${n.day.due.map((x) => `<a class="nt-back-row" href="#/tracker"><b>${esc(x.title)}</b><span>${esc(x.code)}${x.at.length > 10 ? ` · ${esc(Hub.fmtTime(Hub.parse(x.at)))}` : ""}</span></a>`).join("")}` : ""}
    ${n.day.notes.length ? `<h3>Notes from this day</h3>${n.day.notes.map((x) => `<a class="nt-back-row" href="#/notes?id=${x.id}"><b>${esc(x.title)}</b></a>`).join("")}` : ""}</section>`;
}

const cardsMessage = (r) => (r.added || r.updated ? [r.added && `${Hub.plural(r.added, "flashcard")} added`, r.updated && `${r.updated} updated`].filter(Boolean).join(", ") : "Your flashcards are already up to date");

/* ---------- Dialogs */
async function createMissing(title) { try { const n = await post("/api/notes", { title: title.split("#")[0] }); go(`#/notes?id=${n.id}&fresh=1`); } catch (e) { fail(e); } }
async function newNote(course) {
  let t; try { t = (await api("/api/notes/templates")).templates.filter((x) => x.key !== "daily"); } catch (e) { return fail(e); }
  return dialog(`<form class="sheet-body">${dialogHead("New note")}${field("Title", `<input class="input" name="title" maxlength="200" placeholder="Leave empty to use the template's title">`)}
    ${field("Course", `<select class="input" name="course"><option value="">None</option>${Hub.courses().map((c) => `<option value="${c.id}" ${String(c.id) === String(course) ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>`)}
    <div class="nt-tpls" role="radiogroup" aria-label="Template">${t.map((x, i) => `<label class="chip"><input type="radio" name="tpl" value="${x.id}" ${i ? "" : "checked"}>${esc(x.name)}</label>`).join("")}</div>
    <div class="sheet-foot"><button type="button" class="btn" data-edit>Edit templates</button><span class="spacer"></span><button class="btn primary">Create</button></div></form>`, (d) => {
    const f = $("form", d); f.title.focus();
    $("[data-edit]", d).onclick = () => { d.close(); editTemplates(); };
    f.onsubmit = async (e) => { e.preventDefault(); try { const n = await post("/api/notes", { title: f.elements.title.value, course_id: f.course.value || null, template: f.tpl.value }); d.close(); go(`#/notes?id=${n.id}&fresh=1`); } catch (err) { fail(err); } };
  });
}
async function editTemplates(pickId) {
  const { templates } = await api("/api/notes/templates");
  const cur = templates.find((x) => x.id === pickId) || (pickId === "new" ? { name: "", title: "", body: "", kind: "note" } : templates[1]);
  dialog(`<form class="sheet-body">${dialogHead("Templates", "Use {{date}}, {{time}}, {{weekday}}, {{title}}, {{course}} and {{course_link}} to fill things in.")}
    <select class="input" data-pick aria-label="Template">${templates.map((x) => `<option value="${x.id}" ${x.id === cur.id ? "selected" : ""}>${esc(x.name)}${x.edited ? " (edited)" : ""}</option>`).join("")}<option value="new" ${cur.id ? "" : "selected"}>+ New template</option></select>
    <div class="grid2">${field("Name", `<input class="input" name="name" required maxlength="80" value="${esc(cur.name)}">`)}${field("Title pattern", `<input class="input" name="pattern" value="${esc(cur.title)}">`)}</div>
    <textarea class="input nt-tplbody" name="body" rows="14" aria-label="Template text">${esc(cur.body)}</textarea>
    <div class="sheet-foot">${cur.edited ? `<button type="button" class="btn" data-x="reset">Reset</button>` : ""}${cur.id && !["daily", "blank"].includes(cur.key) ? `<button type="button" class="btn danger" data-x="delete">Delete</button>` : ""}<span class="spacer"></span><button class="btn primary">Save</button></div></form>`, (d) => {
    d.classList.add("wide"); const f = $("form", d), url = `/api/notes/templates${cur.id ? `/${cur.id}` : ""}`;
    const send = async (b) => { try { const r = await post(url, b); d.close(); toast("Saved"); editTemplates(r.deleted ? null : r.id); } catch (e) { fail(e); } };
    $("[data-pick]", d).onchange = (e) => { const v = e.target.value; d.close(); editTemplates(v === "new" ? v : +v); };
    d.querySelectorAll("[data-x]").forEach((b) => { b.onclick = () => send({ [b.dataset.x]: true }); });
    f.onsubmit = (e) => { e.preventDefault(); send({ name: f.elements.name.value, title: f.pattern.value, body: f.body.value, kind: cur.kind }); };
  });
}
async function history_(id, done) {
  const { versions } = await api(`/api/notes/${id}/versions`);
  dialog(`<div class="sheet-body">${dialogHead("Version history", "Red lines were in the older version, green lines were added since.")}
    <div class="nt-hist"><div class="nt-vers">${versions.map((v) => `<button type="button" data-v="${v.id}"><b>${esc(v.label || ago(v.saved_at))}</b><small>${esc(who(v.author))} · ${esc(v.label ? ago(v.saved_at) : `${v.chars} characters`)}</small></button>`).join("") || `<p class="faint small">No earlier versions yet. They are kept as you edit.</p>`}</div><div class="nt-diff"><p class="faint small">Pick a version to compare it with the note now.</p></div></div>
    <div class="sheet-foot"><button class="btn" data-check>Save a checkpoint</button><span class="spacer"></span><button class="btn primary" data-back disabled>Restore this version</button></div></div>`, (d) => {
    d.classList.add("wide"); let cur = null; const back = $("[data-back]", d);
    d.querySelectorAll("[data-v]").forEach((b) => { b.onclick = async () => {
      d.querySelectorAll("[data-v]").forEach((x) => x.classList.toggle("on", x === b)); cur = +b.dataset.v;
      try { const v = await api(`/api/notes/${id}/versions/${cur}`); back.disabled = false; $(".nt-diff", d).innerHTML = v.diff.length ? `<pre>${v.diff.map((l) => `<div class="${l[0] === "+" ? "add" : l[0] === "-" ? "cut" : l[0] === "@" ? "at" : ""}">${l[0] === "@" ? "⋯" : esc(l) || " "}</div>`).join("")}</pre>` : `<p class="faint small">Same text as now.</p>`; } catch (e) { fail(e); }
    }; });
    back.onclick = async () => { try { await post(`/api/notes/${id}/restore-version`, { version_id: cur }); d.close(); toast("Restored. The text you had is in the history too."); done(); } catch (e) { fail(e); } };
    $("[data-check]", d).onclick = async () => { try { await post(`/api/notes/${id}/checkpoint`, { label: `Checkpoint ${new Date().toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}` }); d.close(); toast("Checkpoint saved"); } catch (e) { fail(e); } };
  });
}
function quiz(cards) {
  const order = cards.map((c) => [Math.random(), c]).sort((a, b) => a[0] - b[0]).map((x) => x[1]); let i = 0, shown = false; const again = [];
  dialog(`<div class="sheet-body nt-quiz">${dialogHead("Quiz")}<div class="nt-q"></div><div class="sheet-foot"><span class="faint small"></span><span class="spacer"></span><button class="btn" data-no>Again later</button><button class="btn primary" data-yes>Show answer</button></div></div>`, (d) => {
    const paint = () => { const c = order[i], yes = $("[data-yes]", d); $(".nt-q", d).innerHTML = c ? `<div class="nt-qf">${c[0]}</div>${shown ? `<hr><div>${c[1]}</div>` : ""}` : "<b>That's all of them.</b>"; $(".sheet-foot .faint", d).textContent = c ? `${i + 1} of ${order.length}` : ""; yes.textContent = !c ? "Close" : shown ? "Got it" : "Show answer"; $("[data-no]", d).hidden = !shown; };
    $("[data-yes]", d).onclick = () => { if (i >= order.length) return d.close(); if (shown) { i++; shown = false; } else shown = true; return paint(); };
    $("[data-no]", d).onclick = () => { again.push(order[i]); order.push(order[i]); i++; shown = false; paint(); };
    paint();
  });
}
function moreMenu() {
  dialog(`<div class="sheet-body">${dialogHead("Notes")}<div class="nt-more"><a class="btn" href="#/notes?view=todos">Open checkboxes</a><a class="btn" href="#/notes?view=health">Loose ends</a><button class="btn" data-t>Edit templates</button><button class="btn" data-c>Flashcards from all notes</button><a class="btn" href="#/notes?view=trash">Trash</a>
    <a class="btn" href="/api/notes/export.zip" download>Export all as Markdown</a><label class="btn">Import Markdown files<input type="file" accept=".md,.markdown,.txt" multiple hidden></label></div></div>`, (d) => {
    d.querySelectorAll("a").forEach((a) => a.addEventListener("click", () => setTimeout(() => d.close())));
    $("[data-t]", d).onclick = () => { d.close(); editTemplates(); };
    $("[data-c]", d).onclick = () => { d.close(); post("/api/notes/cards", {}).then((r) => { toast(cardsMessage(r)); Hub.refresh(); }, fail); };
    $("input", d).onchange = async (e) => { let ok = 0, same = 0; const files = [...e.target.files]; d.close(); for (const f of files) { try { const r = await post("/api/notes/import", { name: f.name, text: await f.text() }); if (r.skipped) same++; else ok++; } catch (err) { toast(`${f.name}: ${err.message}`); } } toast(`${ok} imported${same ? `, ${same} already here` : ""}`); Hub.refresh(); };
  });
}

/* ---------- Other views */
async function todosView(el) {
  const { todos } = await api("/api/notes/todos"); const by = Map.groupBy ? Map.groupBy(todos, (t) => t.note_id) : todos.reduce((m, t) => m.set(t.note_id, [...(m.get(t.note_id) || []), t]), new Map());
  el.innerHTML = `<div class="nt-single"><h2>Open checkboxes</h2>${[...by].map(([id, ts]) => `<section class="card nt-panel"><a href="#/notes?id=${id}"><b>${esc(ts[0].note)}</b></a>${ts.map((t) => `<label class="nt-tick"><input type="checkbox" data-id="${id}" data-line="${t.line}"><span>${toHtml(t.text, { resolve }).replace(/^<p>|<\/p>$/g, "")}</span></label>`).join("")}</section>`).join("") || `<div class="card empty">No open checkboxes in your notes.</div>`}</div>`;
  finishMath(el);
  el.onchange = (e) => { const t = todos.find((x) => x.note_id === +e.target.dataset.id && x.line === +e.target.dataset.line); if (t) post(`/api/notes/${t.note_id}/todo`, { line: t.line, text: t.text, done: e.target.checked }).catch((err) => { fail(err); Hub.refresh(); }); };
}
async function healthView(el) {
  const h = await api("/api/notes/health"); const sec = (t, d, rows) => `<section class="card nt-panel"><h3>${t} ${rows.length}</h3><p class="faint small">${d}</p>${rows.join("")}</section>`;
  el.innerHTML = `<div class="nt-single"><h2>Loose ends</h2>${sec("Not connected", "No links in or out.", h.orphans.map((n) => `<a class="nt-back-row" href="#/notes?id=${n.id}"><b>${esc(n.title)}</b></a>`))}${sec("Links to nothing", "Linked, but not written yet or deleted.", h.broken_links.map((b) => `<a class="nt-back-row" href="#/notes?id=${b.note_id}"><b>${esc(b.target)}</b><span>in ${esc(b.note)}</span></a>`))}${sec("Empty", "", h.empty.map((n) => `<a class="nt-back-row" href="#/notes?id=${n.id}"><b>${esc(n.title)}</b></a>`))}</div>`;
}

Hub.feature("notes", {
  icons: { "nt-note": '<path d="M5 3h10l4 4v14H5z"/><path d="M9 9h6M9 13h6M9 17h3"/>', "nt-graph": '<circle cx="6" cy="7" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="12" cy="18" r="2.5"/><path d="M8.5 7l7-.7M7.2 9.2l3.7 6.6M16.9 8.2l-3.8 7.5"/>', "nt-day": '<path d="M4 6h16v14H4z"/><path d="M4 10h16M9 3v4M15 3v4M8 14h5"/>' },
  pages: [{ id: "notes", title: "Notes", icon: "nt-note", group: "knowledge", render: page }],
  widgets: [{ id: "notes.recent", title: "Recent notes", icon: "nt-note", size: "s", default: true, link: "#/notes", async render(el) {
    const { notes } = await api("/api/notes?limit=5");
    el.innerHTML = `<div class="card-pad" style="padding-top:4px">${notes.map((n) => `<a class="nt-back-row" href="#/notes?id=${n.id}"><b>${esc(n.title)}</b><span>${esc(n.excerpt)}</span></a>`).join("") || `<p class="faint small">Your latest notes show up here.</p>`}</div>`;
  } }],
  actions: [
    { id: "notes.new", title: "New note", icon: "nt-note", keywords: "write lecture lab template", run: () => newNote() },
    { id: "notes.today", title: "Open today's note", icon: "nt-day", keywords: "daily journal", run: () => go("#/notes?daily=") },
    { id: "notes.graph", title: "Open the notes graph", icon: "nt-graph", keywords: "links map", run: () => go("#/notes?view=graph") }],
  captures: [{ id: "note", label: "Note", icon: "nt-note", prefixes: ["note"], placeholder: "First line becomes the title", async submit(text) {
    const [first, ...rest] = text.trim().split("\n"); const n = await post("/api/notes", { title: first.slice(0, 120), body: first.length > 120 ? text.trim() : rest.join("\n").trim() });
    return { message: "Note saved", url: `#/notes?id=${n.id}` };
  } }],
});
