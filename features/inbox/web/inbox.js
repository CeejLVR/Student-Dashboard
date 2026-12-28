/* Inbox: quick captures waiting to be sorted into notes, deadlines, tasks or the library. */
const { $, esc, api, post, toast, icon, go } = Hub;
const HINT = { note: "N", daily: "D", assignment: "L", task: "T", library: "B", append: "A" };
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

async function render(el) {
  const [data, index] = await Promise.all([api("/api/inbox"), api("/api/notes/index")]);
  let at = 0;
  const dests = data.destinations;
  // Features that did not register a place on the server can still take captures through the capture box.
  const taker = (id) => (Hub.captureTypes?.() || []).some((c) => c.id === id);
  if (!dests.some((d) => d.key === "task") && taker("task")) dests.push({ key: "task", label: "Task", client: true });
  if (dests.some((d) => d.key === "task" && d.client)) data.items.forEach((x) => { if (x.suggest.tasky && x.suggest.to === "daily") x.suggest.to = "task"; });
  const card = (x) => {
    const s = x.suggest, when = s.due || "";
    return `<article class="card nt-in" data-id="${x.id}" tabindex="0"><textarea aria-label="Capture" rows="1">${esc(x.text)}</textarea>
      <div class="faint small">${esc(Hub.relDay(Hub.parse(x.created_at)))} ${esc(Hub.fmtTime(Hub.parse(x.created_at)))}${x.author !== "me" ? ` · from ${esc(x.author)}` : ""}</div>
      <div class="row nt-opts"><select class="input" data-o="course_id" aria-label="Course"><option value="">No course</option>${Hub.courses().map((c) => `<option value="${c.id}" ${c.id === s.course_id ? "selected" : ""}>${esc(c.code)}</option>`).join("")}</select>
        <input class="input" type="date" data-o="date" aria-label="Due date" value="${esc(when.slice(0, 10))}"><input class="input" type="time" data-o="time" aria-label="Due time" value="${esc(when.slice(11, 16))}">
        <input class="input" data-o="note" list="nt-notes" placeholder="Note to add to…" aria-label="Note to add to"></div>
      <div class="row">${dests.map((d) => `<button class="btn small ${d.key === s.to ? "primary" : ""}" data-to="${esc(d.key)}" ${HINT[d.key] ? `title="Shortcut: ${HINT[d.key]}"` : ""}>${esc(d.label)}</button>`).join("")}<span class="spacer"></span><button class="btn small" data-snooze>Tomorrow</button><button class="btn small" data-to="dismiss" title="Shortcut: X">Done</button></div></article>`;
  };
  el.innerHTML = `<div class="page-head"><div><div class="eyebrow">Second brain</div><h1>Inbox</h1></div></div><div class="nt-inbox">
    <form class="row"><input class="input" name="t" placeholder="Drop a thought, link or to-do here" aria-label="New capture" autocomplete="off"><button class="btn primary">Add</button></form>
    <datalist id="nt-notes">${index.notes.map((n) => `<option value="${esc(n.title)}">`).join("")}</datalist>
    ${data.items.map(card).join("") || `<div class="card empty">${icon("check")}<div><b>Inbox is clear</b></div></div>`}
    ${data.items.length ? `<p class="faint small nt-keys">Keys: J and K move, Enter takes the highlighted suggestion, N note, D daily note, L deadline, X done.</p>` : ""}
    ${data.snoozed.length ? `<details class="card nt-panel"><summary>${data.snoozed.length} waiting for later</summary>${data.snoozed.map((x) => `<div class="nt-back-row">${esc(x.text.slice(0, 140))}<span>${esc(x.snooze_until)}</span><button class="btn small" data-wake="${x.id}">Bring back</button></div>`).join("")}</details>` : ""}
    ${data.recent.length ? `<details class="card nt-panel"><summary>Recently sorted</summary>${data.recent.map((x) => `<div class="nt-back-row">${esc(x.text.slice(0, 140))}<span>${x.result?.url ? `<a href="${esc(x.result.url)}">${esc(x.result.label)}</a>` : "Done"}</span><button class="btn small" data-undo="${x.id}">Undo</button></div>`).join("")}</details>` : ""}</div>`;
  const cards = [...el.querySelectorAll(".nt-in")];
  const mark = (i) => { at = Math.max(0, Math.min(i, cards.length - 1)); cards.forEach((c, k) => c.classList.toggle("on", k === at)); cards[at]?.scrollIntoView({ block: "nearest" }); };
  const again = () => { Hub.refreshBadges?.(); Hub.refresh(); };
  const noteId = (c) => index.notes.find((n) => n.title.toLowerCase() === $('[data-o="note"]', c).value.trim().toLowerCase())?.id;
  const sort = async (c, to) => {
    const o = (k) => $(`[data-o="${k}"]`, c).value, id = c.dataset.id, text = $("textarea", c).value.trim();
    try {
      if (!text) throw new Error("This capture is empty");
      if (to === "append" && !noteId(c)) { $('[data-o="note"]', c).focus(); throw new Error("Pick the note to add this to"); }
      if (text !== data.items.find((x) => x.id === +id).text) await post(`/api/inbox/${id}`, { text });
      if (dests.find((d) => d.key === to)?.client) { const r = await Hub.captureTo(to, text); await post(`/api/inbox/${id}/sort`, { to: "dismiss" }); toast(r?.message || "Moved"); return again(); }
      const r = await post(`/api/inbox/${id}/sort`, { to, course_id: +o("course_id") || null, due: o("date") ? o("date") + (o("time") ? `T${o("time")}` : "") : null, note_id: noteId(c) });
      toast(r.result.label ? `Saved to ${r.result.label}` : "Done"); again();
    } catch (e) { toast(e.message); }
    return undefined;
  };
  $("form", el).onsubmit = async (e) => { e.preventDefault(); const t = e.target.t.value; if (t.trim()) { try { await post("/api/inbox", { text: t }); again(); } catch (err) { toast(err.message); } } };
  el.onclick = async (e) => {
    const c = e.target.closest(".nt-in"), b = e.target.closest("button"); if (c) mark(cards.indexOf(c)); if (!b) return;
    try {
      if (b.dataset.to) await sort(c, b.dataset.to);
      else if ("snooze" in b.dataset) { const d = new Date(); d.setDate(d.getDate() + 1); await post(`/api/inbox/${c.dataset.id}`, { snooze_until: iso(d) }); again(); }
      else if (b.dataset.wake) { await post(`/api/inbox/${b.dataset.wake}`, { snooze_until: "" }); again(); }
      else if (b.dataset.undo) { await post(`/api/inbox/${b.dataset.undo}/undo`, {}); again(); }
    } catch (err) { toast(err.message); }
  };
  const keys = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest("input, textarea, select, button, dialog, a, summary") || document.querySelector("dialog[open]") || !cards.length) return;
    const k = e.key.toLowerCase(), to = { x: "dismiss", ...Object.fromEntries(Object.entries(HINT).map(([a, b]) => [b.toLowerCase(), a])) }[k];
    if (k === "j" || k === "k") { e.preventDefault(); mark(at + (k === "j" ? 1 : -1)); }
    else if (k === "enter") { e.preventDefault(); sort(cards[at], data.items[at].suggest.to); }
    else if (to === "dismiss" || dests.some((d) => d.key === to)) { e.preventDefault(); sort(cards[at], to); }
  };
  document.addEventListener("keydown", keys); mark(0); window.scrollTo(0, 0);
  return () => document.removeEventListener("keydown", keys);
}

Hub.feature("inbox", {
  icons: { "nt-inbox": '<path d="M4 13l3-8h10l3 8v6H4z"/><path d="M4 13h5l1.5 2.5h3L15 13h5"/>' },
  pages: [{ id: "inbox", title: "Inbox", icon: "nt-inbox", group: "knowledge", badge: async () => (await api("/api/inbox/count")).count, render }],
  actions: [{ id: "inbox.open", title: "Sort the inbox", icon: "nt-inbox", keywords: "capture triage", run: () => go("#/inbox") }],
  captures: [{ id: "inbox", label: "Inbox", icon: "nt-inbox", placeholder: "Anything. Sort it later.", async submit(text, extra) {
    await post("/api/inbox", { text: extra?.url ? `${text}\n${extra.url}` : text }); Hub.refreshBadges?.(); return { message: "In your inbox", url: "#/inbox" };
  } }],
});
