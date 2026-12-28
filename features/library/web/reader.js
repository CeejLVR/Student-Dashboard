// Reader: page images with a selectable text layer, highlights, comments, transcripts, outline and find.
const { $, esc, api, post, del, toast, icon, courseChip } = Hub;
const COLORS = ["yellow", "green", "blue", "pink", "purple"];
let color = "yellow";

export async function renderReader(el, { params, path }) {
  const id = +path[0], d = await api(`/api/library/items/${id}`), base = `/api/library/items/${id}`;
  let zoom = +(localStorage.getItem("studyhub.zoom") || 1), current = Math.max(1, +(params.get("page") || d.page || 1)), area = false, tab = d.marks.length || !d.toc.length ? "marks" : "toc", timer, sent = 0;
  document.documentElement.classList.add("lib-reading");
  el.innerHTML = `<div class="rd">
    <div class="rd-bar"><a class="icon-btn" href="#/library" aria-label="Back to library">←</a><div class="rd-title"><b>${esc(d.title)}</b><span class="faint small">${esc(d.course)}</span></div><span class="spacer"></span>
      <span class="rd-page"><input class="input" data-page inputmode="numeric" aria-label="Page"> / ${d.sizes.length}</span>
      <button class="btn small" data-zoom="-1" aria-label="Zoom out">−</button><button class="btn small" data-zoom="1" aria-label="Zoom in">+</button>
      <button class="btn small" data-area aria-pressed="false" title="Drag a box around handwriting or a figure">Mark area</button>
      <button class="btn small" data-night title="Dark pages" aria-label="Dark pages" aria-pressed="false">☾</button>
      <button class="btn small" data-list>${d.status === "none" ? "Read later" : d.status === "done" ? "Finished ✓" : "Mark finished"}</button>
      <a class="btn small" href="${base}/original" download>File</a><button class="btn small" data-side>Notes</button></div>
    <div class="rd-main"><div class="rd-pages" tabindex="0">${d.problem ? `<div class="card empty"><b>${esc(d.problem)}</b></div>` : ""}${d.sizes.map(([w, h], i) => `<div class="rd-pg" data-n="${i + 1}" style="aspect-ratio:${w}/${h}"></div>`).join("")}</div>
      <aside class="rd-side card"><div class="tabs">${[["marks", "Highlights"], ["toc", "Outline"], ["text", "Page text"], ["related", "Related"], ["find", "Find"]].map(([k, l]) => `<button class="chip" data-t="${k}">${l}</button>`).join("")}</div><div data-panel></div></aside></div>
    <div class="rd-pop card" hidden></div></div>`;
  const pages = $(".rd-pages", el), panel = $("[data-panel]", el), pop = $(".rd-pop", el), pg = (n) => $(`.rd-pg[data-n="${n}"]`, pages);
  const setZoom = () => pages.style.setProperty("--w", `${Math.round(860 * zoom)}px`);
  setZoom();

  const paint = (n) => {
    const box = pg(n)?.querySelector(".rd-hl"); if (!box) return;
    box.innerHTML = d.marks.filter((h) => h.page === n && !h.detached).flatMap((h) => h.rects.map(([a, b, c, e]) => `<i class="hl-${h.color} ${h.kind}" data-h="${h.id}" style="left:${a * 100}%;top:${b * 100}%;width:${(c - a) * 100}%;height:${(e - b) * 100}%"></i>`)).join("");
  };
  const fill = async (p) => {
    if (p.dataset.on) return; p.dataset.on = 1;
    const n = +p.dataset.n, w = Math.min(2600, Math.round(p.clientWidth * Math.min(2, devicePixelRatio || 1)));
    p.innerHTML = `<img src="${base}/page/${n}?w=${w}&v=${d.version}" alt="Page ${n}" draggable="false"><div class="rd-hl"></div><div class="rd-tx"></div>`;
    paint(n);
    const { words } = await api(`${base}/words/${n}`).catch(() => ({ words: [] }));
    const tx = $(".rd-tx", p); if (!tx) return;
    const H = d.sizes[n - 1][1] / d.sizes[n - 1][0]; let line = null, html = "";
    for (const [a, b, c, e, t, l] of words) {
      if (line !== null && l !== line) html += "<br>"; line = l;
      html += `<span data-w="${c - a}" style="left:${a * 100}%;top:${b * 100}%;width:${(c - a) * 100}%;height:${(e - b) * 100}%;font-size:${(e - b) * H * 78}cqw">${esc(t)} </span>`;
    }
    tx.innerHTML = html;
  };
  const io = new IntersectionObserver((es) => es.forEach((e) => {
    if (e.isIntersecting) fill(e.target); else if (e.target.dataset.on && Math.abs(+e.target.dataset.n - current) > 12) { e.target.innerHTML = ""; delete e.target.dataset.on; }
  }), { root: pages, rootMargin: "900px" });
  pages.querySelectorAll(".rd-pg").forEach((p) => io.observe(p));
  const go = (n, smooth) => { const p = pg(Math.min(d.sizes.length, Math.max(1, n))); if (p) pages.scrollTo({ top: p.offsetTop - 12, behavior: smooth ? "smooth" : "auto" }); };
  const seen = () => { clearTimeout(timer); timer = setTimeout(() => { if (sent !== current) { sent = current; post(`${base}/read`, { page: current }).catch(() => {}); } }, 900); };
  const onScroll = () => {
    const mid = pages.scrollTop + pages.clientHeight / 3; let n = 1;
    for (const p of pages.querySelectorAll(".rd-pg")) { if (p.offsetTop <= mid) n = +p.dataset.n; else break; }
    const end = pages.scrollTop + pages.clientHeight >= pages.scrollHeight - 4; if (end) n = d.sizes.length;
    if (n !== current) { current = n; if (tab === "text" || tab === "related") side(); }
    if (document.activeElement !== $("[data-page]", el)) $("[data-page]", el).value = current;
    seen();
  };

  /* highlights */
  const add = async (body) => { try { const h = await post(`${base}/highlights`, { color, ...body }); d.marks.push(h); paint(h.page); if (tab === "marks") side(); return h; } catch (err) { toast(err.message); } };
  const openMark = (h, at) => {
    pop.innerHTML = `<div class="row">${COLORS.map((c) => `<button class="hl-dot hl-${c}" data-c="${c}" aria-label="${c}" aria-pressed="${h.color === c}"></button>`).join("")}<span class="spacer"></span><button class="btn small danger" data-x>Delete</button></div><textarea class="input" rows="3" placeholder="Add a comment">${esc(h.comment)}</textarea><div class="row"><button class="btn small" data-cp>Copy with source</button><span class="spacer"></span><button class="btn small primary" data-s>Save</button></div>
      <div class="row"><button class="btn small" data-card>Make flashcard</button><button class="btn small" data-note>Send to note</button></div>`;
    place(at);
    const save = async (b) => { Object.assign(h, await post(`/api/library/highlights/${h.id}`, b)); paint(h.page); if (tab === "marks") side(); };
    pop.querySelectorAll("[data-c]").forEach((b) => { b.onclick = async () => { color = b.dataset.c; await save({ color }); openMark(h, at); }; });
    $("[data-s]", pop).onclick = async () => { await save({ comment: $("textarea", pop).value }); pop.hidden = true; toast("Saved"); };
    $("[data-cp]", pop).onclick = () => navigator.clipboard.writeText(`“${h.quote.trim()}” (${d.title}, p. ${h.page})`).then(() => toast("Copied"));
    $("[data-note]", pop).onclick = () => sendNote([h]);
    $("[data-card]", pop).onclick = () => makeCard(h, at);
    $("[data-x]", pop).onclick = async () => { await del(`/api/library/highlights/${h.id}`); d.marks = d.marks.filter((x) => x !== h); paint(h.page); if (tab === "marks") side(); pop.hidden = true; };
  };
  /* A highlight becomes a card (study) or a note (notes). Both link back to this page. */
  const link = (h) => `#/library/${id}?page=${h.page}&hl=${h.id}`;
  const picture = async (h) => {  // notes keep their own copy of a marked area, so it outlives the file
    const blob = await (await fetch(`/api/library/highlights/${h.id}/image`)).blob();
    const data = await new Promise((ok) => { const r = new FileReader(); r.onload = () => ok(r.result.split(",")[1]); r.readAsDataURL(blob); });
    return (await post("/api/notes/files", { name: `page-${h.page}.png`, mime: "image/png", data })).url;
  };
  const asNote = async (h) => `${h.kind === "area" ? `![Marked area](${await picture(h)})\n\n` : h.quote ? `> ${h.quote.replace(/\s+/g, " ")}\n>\n> ` : ""}[Page ${h.page}](${link(h)})${h.comment ? `\n\n${h.comment}` : ""}`;
  const sendNote = async (list) => {
    try {
      const parts = [];
      for (const h of list) parts.push(await asNote(h));
      const n = await post("/api/notes", { title: list.length === 1 ? (list[0].comment || list[0].quote || d.title).replace(/\s+/g, " ").slice(0, 80) : `Highlights: ${d.title}`.slice(0, 120), body: parts.join("\n\n"), course_id: d.course === "General" ? null : d.course_id });
      pop.hidden = true; Hub.go(`#/notes?id=${n.id}`);
    } catch (err) { toast(err.message); }
  };
  const makeCard = (h, at) => {
    pop.innerHTML = `<b>New flashcard</b><textarea class="input" rows="2" data-front placeholder="Question">${esc(h.comment)}</textarea><textarea class="input" rows="4" data-back placeholder="Answer">${esc(h.quote)}</textarea><div class="row"><button class="btn small" data-no>Cancel</button><span class="spacer"></span><button class="btn small primary" data-yes>Add card</button></div>`;
    place(at); $("[data-front]", pop).focus();
    $("[data-no]", pop).onclick = () => openMark(h, at);
    $("[data-yes]", pop).onclick = async () => {
      const front = $("[data-front]", pop).value.trim(), back = $("[data-back]", pop).value.trim();
      if (!front || !back) return toast("Fill in the question and the answer");
      try { await post("/api/study/notes", { kind: "basic", front, back: `${back}\n(${d.title}, p. ${h.page})`, course_id: d.course === "General" ? null : d.course_id }); pop.hidden = true; toast("Card added"); } catch (err) { toast(err.message); }
    };
  };
  const place = (r) => { pop.hidden = false; const w = pop.offsetWidth, h = pop.offsetHeight; pop.style.left = `${Math.max(8, Math.min(innerWidth - w - 8, r.left))}px`; pop.style.top = `${r.bottom + h + 12 > innerHeight ? Math.max(8, r.top - h - 8) : r.bottom + 8}px`; };
  const readSel = () => {
    const s = getSelection(); if (!s.rangeCount || s.isCollapsed || !pages.contains(s.anchorNode)) return null;
    const range = s.getRangeAt(0), out = [];
    for (const p of pages.querySelectorAll(".rd-pg[data-on]")) {
      const spans = [...p.querySelectorAll(".rd-tx span")].filter((x) => range.intersectsNode(x) && !(range.endContainer === x.firstChild && range.endOffset === 0));
      if (!spans.length) continue;
      const box = p.getBoundingClientRect(), rects = [];
      for (const x of spans) {
        const r = x.getBoundingClientRect(), a = [(r.left - box.left) / box.width, (r.top - box.top) / box.height, (r.right - box.left) / box.width, (r.bottom - box.top) / box.height], l = rects.at(-1);
        if (l && Math.abs(l[1] - a[1]) < 0.006 && a[0] >= l[0] && a[0] - l[2] < 0.05) { l[2] = Math.max(l[2], a[2]); l[3] = Math.max(l[3], a[3]); l[1] = Math.min(l[1], a[1]); } else rects.push(a);
      }
      out.push({ page: +p.dataset.n, kind: "text", rects, quote: spans.map((x) => x.textContent).join("").trim(), at: spans.at(-1).getBoundingClientRect() });
    }
    return out.length ? out : null;
  };
  const selMenu = () => {
    const parts = readSel(); if (!parts) return;
    pop.innerHTML = `<div class="row">${COLORS.map((c) => `<button class="hl-dot hl-${c}" data-c="${c}" aria-label="Highlight ${c}"></button>`).join("")}<button class="btn small" data-cm>Comment</button><button class="btn small" data-cp>Copy with source</button></div>`;
    place(parts.at(-1).at);
    const mark = async (note) => { const at = parts.at(-1).at; let h; for (const { at: _, ...p } of parts) h = await add(p); getSelection().removeAllRanges(); pop.hidden = true; if (note && h) { openMark(h, at); $("textarea", pop).focus(); } };
    pop.querySelectorAll("[data-c]").forEach((b) => { b.onclick = () => { color = b.dataset.c; mark(false); }; });
    $("[data-cm]", pop).onclick = () => mark(true);
    $("[data-cp]", pop).onclick = () => { navigator.clipboard.writeText(`“${parts.map((p) => p.quote).join(" ")}” (${d.title}, p. ${parts[0].page})`).then(() => toast("Copied")); pop.hidden = true; };
  };
  let selTimer; const onSel = () => { clearTimeout(selTimer); selTimer = setTimeout(selMenu, 350); };
  document.addEventListener("selectionchange", onSel);
  pages.addEventListener("click", (e) => {
    if (area || !getSelection().isCollapsed) return;
    const hit = document.elementsFromPoint(e.clientX, e.clientY).find((x) => x.dataset?.h);
    const h = hit && d.marks.find((x) => x.id === +hit.dataset.h); if (h) openMark(h, hit.getBoundingClientRect()); else pop.hidden = true;
  });
  pages.addEventListener("pointerdown", (e) => {
    const p = e.target.closest(".rd-pg"); if (!area || !p) return; e.preventDefault();
    const b = p.getBoundingClientRect(), x0 = (e.clientX - b.left) / b.width, y0 = (e.clientY - b.top) / b.height, g = document.createElement("i"); g.className = "rd-draw"; p.appendChild(g);
    const at = (v) => { const x = Math.min(1, Math.max(0, (v.clientX - b.left) / b.width)), y = Math.min(1, Math.max(0, (v.clientY - b.top) / b.height)); return [Math.min(x, x0), Math.min(y, y0), Math.max(x, x0), Math.max(y, y0)]; };
    const mv = (v) => { const r = at(v); g.style.cssText = `left:${r[0] * 100}%;top:${r[1] * 100}%;width:${(r[2] - r[0]) * 100}%;height:${(r[3] - r[1]) * 100}%`; };
    const up = async (v) => {
      removeEventListener("pointermove", mv); removeEventListener("pointerup", up); const r = at(v), c = g.getBoundingClientRect(); g.remove();
      if (r[2] - r[0] < 0.01 || r[3] - r[1] < 0.005) return;
      const quote = [...p.querySelectorAll(".rd-tx span")].filter((s) => { const q = s.getBoundingClientRect(), cx = (q.left + q.right) / 2, cy = (q.top + q.bottom) / 2; return cx > c.left && cx < c.right && cy > c.top && cy < c.bottom; }).map((s) => s.textContent).join("").trim();
      const h = await add({ page: +p.dataset.n, kind: "area", rects: [r], quote }); if (h) openMark(h, c);
    };
    addEventListener("pointermove", mv); addEventListener("pointerup", up);
  });

  /* side panel */
  const side = () => {
    el.querySelectorAll("[data-t]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.t === tab));
    if (tab === "marks") panel.innerHTML = d.marks.sort((a, b) => a.page - b.page || (a.rects[0]?.[1] || 0) - (b.rects[0]?.[1] || 0)).map((h) => `<button class="rd-row hl-${h.color}" data-go="${h.page}" data-open="${h.id}"><span class="faint small">p. ${h.page}${h.detached ? " · text changed in the file" : ""}</span>${h.quote ? `<q>${esc(h.quote.slice(0, 220))}</q>` : `<span>Marked area</span>`}${h.comment ? `<b>${esc(h.comment)}</b>` : ""}</button>`).join("") + (d.marks.length ? `<a class="btn small" href="/api/library/highlights.md?item=${id}">Export</a> <button class="btn small" data-allnote>Put all in a note</button>` : `<p class="muted small">Select text to highlight it or add a comment. Use “Mark area” for handwriting and figures.</p>`);
    if (tab === "toc") panel.innerHTML = d.toc.map(([l, t, p]) => `<button class="rd-row" style="padding-left:${10 * l}px" data-go="${p}">${esc(t)}<span class="faint small">${p}</span></button>`).join("") || `<p class="muted small">This file has no outline.</p>`;
    if (tab === "find") { panel.innerHTML = `<form><input class="input" type="search" placeholder="Find in this file"></form><div></div>`; $("form", panel).onsubmit = async (e) => { e.preventDefault(); const q = $("input", panel).value, { hits } = await api(`${base}/find?q=${encodeURIComponent(q)}`); panel.lastElementChild.innerHTML = hits.map((h) => `<button class="rd-row" data-go="${h.page}"><span class="faint small">p. ${h.page}${h.count > 1 ? ` · ${h.count} times` : ""}</span>${esc(h.snippet)}</button>`).join("") || `<p class="muted small">Not found.</p>`; }; $("input", panel).focus(); }
    if (tab === "related") {
      const n = current;
      api(`${base}/related?page=${n}`).then(({ pages: list }) => {
        if (tab !== "related" || n !== current) return;
        panel.innerHTML = `<p class="muted small">In your other files, like page ${n}:</p>` + (list.map((r) => `<a class="rd-row" href="#/library/${r.item_id}?page=${r.page}"><b>${esc(r.title)}</b><span class="faint small">${esc(r.course)}, p. ${r.page}</span><span>${esc(r.snippet)}</span></a>`).join("") || `<p class="muted small">Nothing close enough.</p>`);
      }).catch((err) => toast(err.message));
    }
    if (tab === "text") {
      const n = current, t = d.transcripts[n];
      panel.innerHTML = `<p class="muted small">Page ${n}. ${t ? (t.edited ? "Edited by you, kept as is." : t.model === "supernote" ? "Read by your Supernote." : `${icon("cloud")} Read by Claude.`) : "Type what this page says to make it searchable."}</p><textarea class="input" rows="14">${esc(t?.text || "")}</textarea><div class="row wrap"><button class="btn small primary" data-sv>Save text</button>
        ${d.type === "note" || d.type === "image" || d.no_text ? `<button class="btn small" data-tr="1" ${d.cloud ? "" : "disabled"}>Read this page</button><button class="btn small" data-tr="0" ${d.cloud ? "" : "disabled"}>Read all ${d.sizes.length}</button>` : ""}</div>${d.cloud ? `<p class="faint small">Reading sends the page image to Claude.</p>` : `<p class="faint small">Turn on cloud models in Settings to have Claude read handwriting.</p>`}`;
      $("[data-sv]", panel).onclick = async () => { const text = $("textarea", panel).value; await post(`${base}/transcript/${n}`, { text }); d.transcripts[n] = { text, edited: true }; toast("Saved and searchable"); side(); };
      panel.querySelectorAll("[data-tr]").forEach((b) => { b.onclick = async () => { b.disabled = true; b.textContent = "Reading…"; try { const r = await post(`${base}/transcribe`, b.dataset.tr === "1" ? { pages: [n] } : {}); d.transcripts = (await api(base)).transcripts; toast(`${r.done + r.cached} read, ${r.skipped} skipped`); } catch (err) { toast(err.message); } if (tab === "text") side(); }; });
    }
  };
  el.querySelector(".rd-side").addEventListener("click", (e) => { const b = e.target.closest("[data-go]"), t = e.target.closest("[data-t]"); if (e.target.closest("[data-allnote]")) return sendNote(d.marks); if (t) { tab = t.dataset.t; side(); } if (b) { go(+b.dataset.go); if (innerWidth < 900) $(".rd", el).classList.remove("side"); } });
  const night = (on) => { pages.classList.toggle("night", on); $("[data-night]", el).setAttribute("aria-pressed", on); localStorage.setItem("studyhub.night", on ? 1 : ""); };
  night(!!localStorage.getItem("studyhub.night"));
  const bump = (v) => { const keep = current; zoom = Math.min(2.4, Math.max(0.5, zoom + v * 0.15)); localStorage.setItem("studyhub.zoom", zoom); setZoom(); pages.querySelectorAll("[data-on]").forEach((p) => { p.innerHTML = ""; delete p.dataset.on; io.unobserve(p); io.observe(p); }); go(keep); };
  $(".rd-bar", el).addEventListener("click", async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.zoom) bump(+b.dataset.zoom);
    if ("night" in b.dataset) night(!pages.classList.contains("night"));
    if ("area" in b.dataset) { area = !area; b.setAttribute("aria-pressed", area); pages.classList.toggle("area", area); }
    if ("side" in b.dataset) $(".rd", el).classList.toggle("side");
    if ("list" in b.dataset) { d.status = d.status === "none" ? "to_read" : d.status === "done" ? "reading" : "done"; await post("/api/library/items", { ids: [id], status: d.status }); b.textContent = d.status === "done" ? "Finished ✓" : "Mark finished"; toast(d.status === "done" ? "Finished" : "On your reading list"); }
  });
  $("[data-page]", el).addEventListener("change", (e) => { go(+e.target.value || 1); e.target.blur(); });
  const key = (e) => { if (/INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || e.ctrlKey || e.metaKey || e.altKey) return; if (e.key === "ArrowRight" || e.key === "j") go(current + 1); if (e.key === "ArrowLeft" || e.key === "k") go(current - 1); if (e.key === "Escape") pop.hidden = true; };
  document.addEventListener("keydown", key);
  if (innerWidth >= 1100) $(".rd", el).classList.add("side");
  side();
  requestAnimationFrame(() => { go(current); $("[data-page]", el).value = current; pages.addEventListener("scroll", onScroll, { passive: true }); seen(); const h = d.marks.find((x) => x.id === +params.get("hl")); if (h) setTimeout(() => pages.querySelectorAll(`[data-h="${h.id}"]`).forEach((x) => x.classList.add("flash-hl")), 500); });
  return () => { io.disconnect(); clearTimeout(timer); clearTimeout(selTimer); document.removeEventListener("keydown", key); document.removeEventListener("selectionchange", onSel); document.documentElement.classList.remove("lib-reading"); };
}
