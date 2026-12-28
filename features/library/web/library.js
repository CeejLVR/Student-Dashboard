// Library: file grid, reading list, highlights, sources. The reader itself is in reader.js.
import { renderReader } from "./reader.js";

const { $, esc, api, post, del, toast, icon, dialog, dialogHead, field, courseChip, plural } = Hub;
const KIND = { pdf: "PDF", slides: "Slides", doc: "Word", note: "Supernote", web: "Web page", text: "Text", code: "Code", image: "Image", book: "Book" };
const STATUS = { none: "Not on list", to_read: "To read", reading: "Reading", done: "Finished" };
const img = (i, w) => `/api/library/items/${i.id}/page/1?w=${w}&v=${i.version}`;
const ui = { tab: "files", q: "", course: "", kind: "", tag: "", coll: "", sort: "added", picked: new Set() };

/* ---------- Adding files */
async function walk(entry, folder, out) {
  if (entry.isFile) { const f = await new Promise((ok, no) => entry.file(ok, no)); out.push([f, folder]); return; }
  const r = entry.createReader();
  for (;;) {
    const part = await new Promise((ok, no) => r.readEntries(ok, no));
    if (!part.length) break;
    for (const e of part) await walk(e, `${folder}/${entry.name}`, out);
  }
}
async function upload(list, after) {
  list = list.filter(([f]) => !f.name.startsWith(".") && !f.name.startsWith("~$"));
  if (!list.length) return;
  const box = document.createElement("div");
  box.className = "lib-up card"; document.body.appendChild(box);
  const results = [];
  for (const [n, [f, folder]] of list.entries()) {
    box.innerHTML = `<b>Adding ${n + 1} of ${list.length}</b><div class="faint small">${esc(f.name)}</div><div class="bar"><i style="width:${(100 * n) / list.length}%"></i></div>`;
    try {
      const q = new URLSearchParams({ name: f.name, folder });
      results.push(...(await api(`/api/library/upload?${q}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f })).results);
    } catch (err) { results.push({ name: f.name, error: err.message }); }
  }
  box.remove();
  const bad = results.filter((r) => r.error), dup = results.filter((r) => r.duplicate), ok = results.length - bad.length - dup.length;
  if (list.length === 1 && !bad.length) toast(dup.length ? "Already in your library" : `Added to ${results[0].course}${results[0].reason && results[0].state !== "unsorted" ? `: ${results[0].reason}` : ""}`);
  else toast(`${ok} added${dup.length ? `, ${dup.length} already here` : ""}${bad.length ? `, ${bad.length} failed` : ""}`);
  if (bad.length) dialog(`<div class="sheet-body">${dialogHead("Some files weren't added")}<ul>${bad.map((b) => `<li><b>${esc(b.name)}</b>: ${esc(b.error)}</li>`).join("")}</ul><div class="sheet-foot"><span class="spacer"></span><button class="btn" data-close>Close</button></div></div>`);
  Hub.refreshBadges?.();
  after?.();
}
function pickFiles(folder, after) {
  const i = document.createElement("input");
  i.type = "file"; i.multiple = true; if (folder) i.webkitdirectory = true;
  i.onchange = () => upload([...i.files].map((f) => [f, (f.webkitRelativePath || "").split("/").slice(0, -1).join("/")]), after);
  i.click();
}
function dropZone(el, after) {
  const has = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  const over = (e) => { if (has(e)) { e.preventDefault(); el.classList.add("lib-drop"); } };
  const leave = (e) => { if (!e.relatedTarget) el.classList.remove("lib-drop"); };
  const drop = async (e) => {
    if (!has(e)) return;
    e.preventDefault(); el.classList.remove("lib-drop");
    const entries = [...e.dataTransfer.items].map((x) => x.webkitGetAsEntry?.()).filter(Boolean), files = [...e.dataTransfer.files], out = [];
    if (entries.length) for (const x of entries) await walk(x, "", out); else files.forEach((f) => out.push([f, ""]));
    upload(out, after);
  };
  document.addEventListener("dragover", over); document.addEventListener("dragleave", leave); document.addEventListener("drop", drop);
  return () => { document.removeEventListener("dragover", over); document.removeEventListener("dragleave", leave); document.removeEventListener("drop", drop); };
}
const saveUrl = async (url, extra = {}) => {
  const m = /https?:\/\/\S+/.exec(url);
  if (!m) throw new Error("Paste a full web address");
  const r = await post("/api/library/clip", { url: m[0], ...extra });
  if (r.error) throw new Error(r.error);
  return { message: r.duplicate ? "Already in your library" : `Page saved to ${r.course}`, url: `#/library/${r.item_id}` };
};
function urlDialog(after) {
  dialog(`<form class="sheet-body" id="lib-url">${dialogHead("Save a web page", "The article text is kept, so it's searchable and still there if the page disappears.")}
    ${field("Address", `<input class="input" name="url" type="url" required placeholder="https://…">`)}
    <label class="row small"><input type="checkbox" name="later" checked> Add to reading list</label>
    <div class="sheet-foot"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save page</button></div></form>`, (dlg) => {
    const f = $("#lib-url", dlg);
    f.addEventListener("submit", async (e) => {
      e.preventDefault(); const b = $(".primary", f); b.disabled = true; b.textContent = "Saving…";
      try { toast((await saveUrl(f.url.value, { read_later: f.later.checked })).message); dlg.close(); after?.(); }
      catch (err) { toast(err.message); b.disabled = false; b.textContent = "Save page"; }
    });
  });
}

/* ---------- Library page */
const change = (ids, body) => post("/api/library/items", { ids, ...body });
function card(i) {
  const need = i.sort_state === "guess" || i.sort_state === "unsorted";
  return `<article class="card lib-card ${ui.picked.has(i.id) ? "on" : ""}" data-id="${i.id}">
    <a class="lib-thumb" href="#/library/${i.id}${i.page > 1 ? `?page=${i.page}` : ""}"><img loading="lazy" src="${img(i, 360)}" alt="" onerror="this.remove()"><span class="lib-kind">${esc(KIND[i.type] || i.type)}</span></a>
    <label class="lib-pick"><input type="checkbox" data-pick="${i.id}" ${ui.picked.has(i.id) ? "checked" : ""} aria-label="Select ${esc(i.title)}"></label>
    <div class="lib-info"><a class="lib-title" href="#/library/${i.id}" title="${esc(i.name)}">${esc(i.title)}</a>
      <div class="row wrap lib-meta">${courseChip(i.code || i.course, i.course)}<span class="faint small">${plural(i.page_count || 0, "page")}${i.highlights ? ` · ${plural(i.highlights, "highlight")}` : ""}</span></div>
      ${i.tags.length ? `<div class="faint small">${i.tags.map((t) => `#${esc(t)}`).join(" ")}</div>` : ""}
      ${i.missing ? `<div class="chip bad">Original moved or deleted</div>` : ""}
      ${i.no_text && i.no_text === i.page_count ? `<div class="faint small">No searchable text yet</div>` : ""}
      ${need ? `<div class="lib-sort"><span class="small">${i.sort_state === "guess" ? `Sorted by guess: ${esc(i.sort_reason)}` : "Which course?"}</span>
        <div class="row wrap">${i.sort_state === "guess" ? `<button class="btn small" data-ok="${i.id}">Correct</button>` : ""}
        ${i.suggestions.filter((s) => s.course_id !== i.course_id).slice(0, 2).map((s) => `<button class="btn small" data-to="${s.course_id}" data-for="${i.id}">${esc(s.course.split(" ").slice(0, 2).join(" "))}</button>`).join("")}
        <button class="btn small" data-edit="${i.id}">Other…</button></div></div>` : ""}
      ${i.status !== "none" || i.furthest ? `<div class="bar" title="${i.progress}% read"><i style="width:${i.progress}%"></i></div>` : ""}
    </div><button class="icon-btn lib-more" data-edit="${i.id}" aria-label="Details for ${esc(i.title)}">${icon("settings")}</button></article>`;
}
function editDialog(items, d, after) {
  const one = items.length === 1 ? items[0] : null;
  dialog(`<form class="sheet-body" id="lib-edit">${dialogHead(one ? "File details" : plural(items.length, "file"), one ? esc(one.name) : "Only what you fill in is changed.")}
    ${one ? field("Title", `<input class="input" name="title" value="${esc(one.title)}" maxlength="300">`) : ""}
    ${field("Course", `<select class="input" name="course">${one ? "" : `<option value="">Keep as is</option>`}${d.courses.map((c) => `<option value="${c.id}" ${one?.course_id === c.id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}<option value="new">New course or folder…</option></select>`)}
    <div data-new hidden>${field("New name", `<input class="input" name="newcourse" maxlength="200">`)}</div>
    ${field(one ? "Tags" : "Add tags", `<input class="input" name="tags" list="lib-tags" value="${esc(one ? one.tags.join(", ") : "")}" placeholder="exam, formulas"><datalist id="lib-tags">${d.tags.map((t) => `<option value="${esc(t)}">`).join("")}</datalist>`)}
    ${field("Reading list", `<select class="input" name="status">${one ? "" : `<option value="">Keep as is</option>`}${Object.entries(STATUS).map(([k, v]) => `<option value="${k}" ${one?.status === k ? "selected" : ""}>${v}</option>`).join("")}</select>`)}
    ${one ? field("Finish by", `<input class="input" type="date" name="due" value="${esc(one.due || "")}">`) + field("Your note", `<textarea class="input" name="note" rows="2">${esc(one.note || "")}</textarea>`) : ""}
    ${field("Collections", `<div class="row wrap">${d.collections.map((c) => `<label class="chip"><input type="checkbox" data-coll="${c.id}" ${one?.collections.includes(c.id) ? "checked" : ""}> ${esc(c.name)}</label>`).join("")}<input class="input" name="newcoll" placeholder="New collection" style="max-width:180px"></div>`)}
    <div class="sheet-foot"><button type="button" class="btn danger" data-remove>Remove</button><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => {
    const f = $("#lib-edit", dlg), ids = items.map((i) => i.id);
    f.course.addEventListener("change", () => { $("[data-new]", f).hidden = f.course.value !== "new"; });
    $("[data-remove]", f).addEventListener("click", async (e) => {
      if (!e.target.dataset.sure) { e.target.dataset.sure = 1; e.target.textContent = "Remove, with its highlights?"; return; }
      for (const id of ids) await del(`/api/library/items/${id}`);
      ui.picked.clear(); dlg.close(); toast("Removed from the library. Your original file wasn't touched."); after();
    });
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = {}, tags = f.tags.value.split(",").map((t) => t.trim()).filter(Boolean);
      if (f.course.value === "new") { if (f.newcourse.value.trim()) body.course_name = f.newcourse.value; }
      else if (f.course.value && +f.course.value !== one?.course_id) body.course_id = +f.course.value;
      if (one) Object.assign(body, { title: f.title.value, note: f.note.value, tags, due: f.due.value || null }); else body.add_tags = tags;
      if (f.status.value && f.status.value !== one?.status) body.status = f.status.value;
      if (one && !f.due.value && !one.due) delete body.due;
      try {
        await change(ids, body);
        if (f.newcoll.value.trim()) await change(ids, { collection_id: (await post("/api/library/collections", { name: f.newcoll.value })).id });
        for (const c of f.querySelectorAll("[data-coll]")) {
          const was = !!one?.collections.includes(+c.dataset.coll);
          if (c.checked !== was) await change(ids, { collection_id: +c.dataset.coll, in_collection: c.checked });
        }
        ui.picked.clear(); dlg.close(); toast("Saved"); after();
      } catch (err) { toast(err.message); }
    });
  });
}

async function renderLibrary(el, { params }) {
  let d;
  for (const k of ["tab", "coll", "tag"]) if (params.get(k)) ui[k] = params.get(k);
  const load = async () => { d = await api("/api/library/items"); draw(); };
  const need = () => d.items.filter((i) => i.sort_state === "guess" || i.sort_state === "unsorted");
  const shown = () => {
    const q = ui.q.toLowerCase().split(/\s+/).filter(Boolean);
    let list = ui.tab === "sort" ? need() : ui.tab === "reading" ? d.items.filter((i) => i.status !== "none") : d.items;
    list = list.filter((i) => (!ui.course || i.course === ui.course) && (!ui.kind || i.type === ui.kind) && (!ui.tag || i.tags.includes(ui.tag)) && (!ui.coll || i.collections.includes(+ui.coll))
      && q.every((w) => `${i.title} ${i.name} ${i.author || ""} ${i.site || ""} ${i.tags.join(" ")} ${i.note || ""}`.toLowerCase().includes(w)));
    if (ui.sort === "title") list.sort((a, b) => a.title.localeCompare(b.title, undefined, { numeric: true }));
    if (ui.sort === "read") list.sort((a, b) => (b.last_read_at || "").localeCompare(a.last_read_at || ""));
    return list;
  };
  const draw = () => {
    const tabs = [["files", "All files", d.items.length], ["reading", "Reading list", d.items.filter((i) => ["to_read", "reading"].includes(i.status)).length], ["sort", "Needs sorting", need().length], ["marks", "Highlights"], ["sources", "Sources"]];
    el.innerHTML = `<div class="page-head"><div><div class="eyebrow">Library</div><h1>Everything you read</h1></div>
      <div class="row wrap"><button class="btn" data-url>${icon("open")}Save web page</button><button class="btn" data-folder>Add folder</button><button class="btn primary" data-add>+ Add files</button></div></div>
      <div class="tabs">${tabs.map(([k, l, n]) => `<button class="chip" data-tab="${k}" aria-pressed="${ui.tab === k}">${l}${n ? ` <b>${n}</b>` : ""}</button>`).join("")}</div>
      <div data-body></div>`;
    el.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => { ui.tab = b.dataset.tab; ui.picked.clear(); draw(); }));
    $("[data-add]", el).addEventListener("click", () => pickFiles(false, load));
    $("[data-folder]", el).addEventListener("click", () => pickFiles(true, load));
    $("[data-url]", el).addEventListener("click", () => urlDialog(load));
    const body = $("[data-body]", el);
    if (ui.tab === "marks") return drawMarks(body);
    if (ui.tab === "sources") return drawSources(body, load);
    const opt = (v, l, cur) => `<option value="${esc(v)}" ${String(cur) === String(v) ? "selected" : ""}>${esc(l)}</option>`;
    body.innerHTML = `<div class="lib-filters"><input class="input" type="search" data-f="q" placeholder="Filter by title, author or tag" value="${esc(ui.q)}">
        <select class="input" data-f="course" aria-label="Course">${opt("", "All courses", ui.course)}${d.courses.map((c) => opt(c.name, c.code || c.name, ui.course)).join("")}</select>
        <select class="input" data-f="kind" aria-label="Type">${opt("", "All types", ui.kind)}${[...new Set(d.items.map((i) => i.type))].map((k) => opt(k, KIND[k] || k, ui.kind)).join("")}</select>
        ${d.tags.length ? `<select class="input" data-f="tag" aria-label="Tag">${opt("", "All tags", ui.tag)}${d.tags.map((t) => opt(t, `#${t}`, ui.tag)).join("")}</select>` : ""}
        ${d.collections.length ? `<select class="input" data-f="coll" aria-label="Collection">${opt("", "All collections", ui.coll)}${d.collections.map((c) => opt(c.id, c.name, ui.coll)).join("")}</select>` : ""}
        <select class="input" data-f="sort" aria-label="Sort">${opt("added", "Newest first", ui.sort)}${opt("title", "By title", ui.sort)}${opt("read", "Last read", ui.sort)}</select></div>
      <div data-bulk></div><div data-list></div>`;
    const bulk = () => { $("[data-bulk]", body).innerHTML = ui.picked.size ? `<div class="card lib-bulk row wrap"><b>${ui.picked.size} selected</b><span class="spacer"></span><button class="btn small" data-none>Clear</button><button class="btn small primary" data-many>Edit together</button></div>` : ""; };
    const list = () => {
      const s = shown();
      $("[data-list]", body).innerHTML = s.length ? `<div class="lib-grid">${s.map(card).join("")}</div>`
        : `<div class="card empty">${icon("library")}<div><b>${d.items.length ? (ui.tab === "sort" ? "Everything is sorted" : "Nothing matches") : "Drop files anywhere on this page"}</b></div><div class="small">${d.items.length ? "" : "PDF, PowerPoint, Word, Supernote, Markdown, images, web pages, and .zip downloads from UBlearns."}</div></div>`;
    };
    bulk(); list();
    body.querySelectorAll("[data-f]").forEach((x) => x.addEventListener("input", () => { ui[x.dataset.f] = x.value; list(); }));
    body.addEventListener("change", (e) => { const p = e.target.dataset.pick; if (p) { e.target.checked ? ui.picked.add(+p) : ui.picked.delete(+p); e.target.closest(".lib-card").classList.toggle("on", e.target.checked); bulk(); } });
    body.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      const x = b.dataset;
      if (x.edit) editDialog([d.items.find((i) => i.id === +x.edit)], d, load);
      else if ("many" in x) editDialog(d.items.filter((i) => ui.picked.has(i.id)), d, load);
      else if ("none" in x) { ui.picked.clear(); bulk(); list(); }
      else if (x.ok || x.to) { await change([+(x.ok || x.for)], x.ok ? { confirm: true } : { course_id: +x.to }); toast(x.ok ? "Thanks" : "Moved. Similar files will go there too."); Hub.refreshBadges?.(); load(); }
    });
  };
  await load();
  return dropZone(el, load);
}

async function drawMarks(body) {
  const { highlights } = await api("/api/library/highlights");
  const show = (q) => {
    const w = q.toLowerCase().split(/\s+/).filter(Boolean);
    const list = highlights.filter((h) => w.every((x) => `${h.quote} ${h.comment} ${h.title} ${h.course}`.toLowerCase().includes(x)));
    $("[data-list]", body).innerHTML = list.map((h) => `<a class="card lib-mark hl-${h.color}" href="#/library/${h.item_id}?page=${h.page}&hl=${h.id}">
      ${h.quote ? `<q>${esc(h.quote)}</q>` : `<span class="faint">${h.kind === "area" ? "Marked area" : "Page note"}</span>`}${h.comment ? `<p>${esc(h.comment)}</p>` : ""}
      <div class="row wrap small">${courseChip(h.code || h.course, h.course)}<span class="faint">${esc(h.title)}, p. ${h.page}</span></div></a>`).join("") || `<div class="card empty"><b>${highlights.length ? "Nothing matches" : "No highlights yet"}</b><div class="small">Open a file and select some text.</div></div>`;
  };
  body.innerHTML = `<div class="lib-filters"><input class="input" type="search" placeholder="Search highlights and comments"><a class="btn" href="/api/library/highlights.md">Export as Markdown</a></div><div data-list class="lib-marks"></div>`;
  $("input", body).addEventListener("input", (e) => show(e.target.value));
  show("");
}

const bookmarklet = () => `javascript:(()=>{const u=${JSON.stringify(location.origin)},w=open(u+"/#/library/clip?url="+encodeURIComponent(location.href),"studyhub","width=520,height=640");if(!w){alert("Allow pop-ups for this site to save pages");return}const h=e=>{if(e.origin===u&&e.data==="studyhub-ready"){removeEventListener("message",h);w.postMessage({studyhub:1,url:location.href,title:document.title,html:document.documentElement.outerHTML},u)}};addEventListener("message",h)})()`;
async function drawSources(body, reload) {
  const { folders, errors, busy } = await api("/api/library/folders");
  body.innerHTML = `<section class="card card-pad"><h2>Watched folders</h2><p class="muted small">New and changed files are added by themselves. Sub-folders named after a course sort their files into it. Nothing in the folder is ever changed. For your Supernote, choose the folder it syncs to.</p>
      ${folders.map((f) => `<div class="set-row"><div><div class="mono">${esc(f.path)}</div><div class="hint">${f.last_error ? `<span class="chip bad">${esc(f.last_error)}</span>` : f.last_scan ? `Checked ${esc(f.last_scan)}` : busy ? "Reading now…" : "Waiting for the first check"}</div></div><button class="btn small" data-stop="${f.id}">Stop watching</button></div>`).join("")}
      <form class="row lib-addfolder"><input class="input" name="path" placeholder="C:\\Users\\you\\Dropbox\\Supernote\\Note" required aria-label="Folder path"><button class="btn primary">Watch folder</button></form>
      ${folders.length ? `<button class="btn small" data-scan>Check now</button>` : ""}
      ${errors.length ? `<h3>Couldn't read</h3><ul class="small">${errors.map((e) => `<li>${esc(e.path)}: ${esc(e.error)}</li>`).join("")}</ul>` : ""}</section>
    <section class="card card-pad" style="margin-top:14px"><h2>Save pages from your browser</h2><p class="muted small">Drag this button to your bookmarks bar. Press it on any article to save what you see, including pages you're signed in to. Study Hub has to be running.</p>
      <a class="btn primary" data-bm draggable="true">Save to Study Hub</a></section>`;
  const bm = $("[data-bm]", body); bm.setAttribute("href", bookmarklet());
  bm.addEventListener("click", (e) => { e.preventDefault(); toast("Drag me to your bookmarks bar"); });
  $("form", body).addEventListener("submit", async (e) => { e.preventDefault(); try { await post("/api/library/folders", { path: e.target.path.value }); toast("Watching. Files appear in a few seconds."); drawSources(body, reload); setTimeout(() => body.isConnected && ui.tab === "sources" && reload(), 9000); } catch (err) { toast(err.message); } });
  $("[data-scan]", body)?.addEventListener("click", async () => { await post("/api/library/folders/scan", {}); toast("Checking now"); });
  body.querySelectorAll("[data-stop]").forEach((b) => b.addEventListener("click", async () => { await del(`/api/library/folders/${b.dataset.stop}`); toast("Stopped. Files already added stay."); drawSources(body, reload); }));
}

/* ---------- Bookmarklet window: shows what will be saved, and saves only when you press the button */
async function renderClip(el, { params }) {
  const url = params.get("url") || "";
  let page = null;
  const { courses } = await api("/api/library/items");
  el.innerHTML = `<form class="card card-pad lib-clip"><h1>Save this page</h1><p class="small mono">${esc(url)}</p>
    ${field("Title", `<input class="input" name="title" placeholder="From the page">`)}
    ${field("Course", `<select class="input" name="course"><option value="">Sort it for me</option>${courses.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select>`)}
    ${field("Tags", `<input class="input" name="tags" placeholder="exam, project">`)}
    <label class="row small"><input type="checkbox" name="later" checked> Add to reading list</label>
    <button class="btn primary" style="margin-top:14px">Save page</button></form>`;
  const f = $("form", el);
  const got = (e) => { if (window.opener && e.source === window.opener && e.data?.studyhub && e.data.url === url) { page = e.data.html; f.title.value ||= e.data.title || ""; } };
  addEventListener("message", got);
  try { window.opener?.postMessage("studyhub-ready", new URL(url).origin); } catch { /* page opened by hand */ }
  f.addEventListener("submit", async (e) => {
    e.preventDefault(); const b = $(".primary", f); b.disabled = true; b.textContent = "Saving…";
    try {
      const r = await saveUrl(url, { html: page, title: f.title.value || null, course_id: +f.course.value || null, read_later: f.later.checked, tags: f.tags.value.split(",").map((t) => t.trim()).filter(Boolean) });
      el.innerHTML = `<div class="card empty">${icon("check")}<div><b>${esc(r.message)}</b></div><a href="${r.url}">Open it</a></div>`;
      if (window.opener) setTimeout(() => window.close(), 1500);
    } catch (err) { toast(err.message); b.disabled = false; b.textContent = "Save page"; }
  });
  return () => removeEventListener("message", got);
}

Hub.feature("library", {
  icons: { pen: '<path d="M4 20l4-1L19 8l-3-3L5 16z"/><path d="M14 7l3 3"/>', book: '<path d="M5 4h11a3 3 0 013 3v13H8a3 3 0 01-3-3z"/><path d="M5 17a3 3 0 013-3h11"/>' },
  pages: [
    { id: "library", title: "Library", icon: "library", group: "knowledge", badge: async () => (await api("/api/library/badge")).unsorted, render: (el, r) => (r.path[0] === "clip" ? renderClip : /^\d+$/.test(r.path[0] || "") ? renderReader : renderLibrary)(el, r) },
  ],
  widgets: [{ id: "library.reading", title: "Continue reading", icon: "book", size: "m", default: true, link: "#/library?tab=reading", async render(el) {
    const { items } = await api("/api/library/items");
    const list = items.filter((i) => i.status === "reading" || i.status === "to_read").sort((a, b) => (b.last_read_at || "").localeCompare(a.last_read_at || "") || b.priority - a.priority).slice(0, 4);
    el.innerHTML = list.length ? `<div class="lib-cont">${list.map((i) => `<a href="#/library/${i.id}${i.page > 1 ? `?page=${i.page}` : ""}"><img src="${img(i, 160)}" alt="" onerror="this.remove()"><span><b>${esc(i.title)}</b><span class="faint small">${i.page ? `Page ${i.page} of ${i.page_count}` : "Not started"}${i.due ? ` · by ${esc(i.due)}` : ""}</span><span class="bar"><i style="width:${i.progress}%"></i></span></span></a>`).join("")}</div>`
      : `<div class="empty small">Add something to your reading list from the library.</div>`;
  } }],
  actions: [
    { id: "library.add", title: "Add files to library", icon: "library", keywords: "upload import pdf slides", run: () => pickFiles(false, () => Hub.refresh()) },
    { id: "library.url", title: "Save a web page", icon: "open", keywords: "clip bookmark article link", run: () => urlDialog(() => Hub.refresh()) },
  ],
  captures: [{ id: "page", label: "Web page", icon: "open", prefixes: ["read", "clip"], placeholder: "https://…", submit: (text) => saveUrl(text, { read_later: true }) }],
});

// Search results and chat sources link to the raw file; open them in the reader at the cited page instead.
// Ctrl/middle-click still opens the raw file.
document.addEventListener("click", (e) => {
  const m = !e.ctrlKey && !e.metaKey && !e.shiftKey && /^\/files\/(\d+)(?:#page=(\d+))?$/.exec(e.target.closest?.("a")?.getAttribute("href") || "");
  if (m) { e.preventDefault(); location.hash = `#/library/${m[1]}${m[2] ? `?page=${m[2]}` : ""}`; }
});
