/* "Notes about this" on pages other features own: the Tracker's edit dialog and the library reader.
   Those pages are left alone; this adds a panel when it sees one open. */
const { $, esc, api, post, toast, go } = Hub;

async function related(kind, id, { page, title, course } = {}) {
  const box = document.createElement("section");
  box.className = "nt-related";
  const draw = async () => {
    const { notes } = await api(`/api/notes/for/${kind}/${id}`);
    box.innerHTML = `<div class="row"><b>Notes about this</b><span class="spacer"></span><button type="button" class="btn small">+ Note</button></div>
      ${notes.map((n) => `<a class="nt-back-row" href="#/notes?id=${n.id}"><b>${esc(n.title)}</b>${n.pages.length ? `<span>p. ${n.pages.join(", ")}</span>` : ""}</a>`).join("") || `<p class="faint small">None yet.</p>`}`;
    $("button", box).onclick = async () => {
      const p = page?.(), name = title().replace(/[[\]|]/g, " ").trim();
      try {
        const n = await post("/api/notes", { title: `${name} notes`, body: `About [[${kind}:${id}${p ? `#page=${p}` : ""}|${name}${p ? `, p.${p}` : ""}]]\n\n`, course_id: course?.() || null });
        box.closest("dialog")?.close();
        go(`#/notes?id=${n.id}`);
      } catch (e) { toast(e.message); }
    };
    box.querySelectorAll("a").forEach((a) => a.addEventListener("click", () => box.closest("dialog")?.close()));
  };
  await draw();
  return box;
}

/* Tracker: remember which item was clicked, then add the panel to the dialog that opens. */
let opened = null;
document.addEventListener("click", (e) => {
  const b = e.target.closest?.("[data-item]"), m = b && /^(assignment|exam)-(\d+)$/.exec(b.dataset.item);
  if (m) opened = { kind: m[1], id: +m[2], at: Date.now() };
}, true);
new MutationObserver(async (changes) => {
  for (const c of changes) for (const d of c.addedNodes) {
    const f = d.nodeName === "DIALOG" && opened && Date.now() - opened.at < 1500 && $("#item-form", d);
    if (!f || !$("#del", f)) continue;
    const { kind, id } = opened; opened = null;
    try { $(".sheet-foot", f).before(await related(kind, id, { title: () => f.elements.title.value, course: () => +f.elements.course_id.value })); } catch { /* the dialog works without it */ }
  }
}).observe(document.body, { childList: true });

/* Library reader: under its side panel. */
const reader = async () => {
  const side = $(".rd-side"), m = /^#\/library\/(\d+)/.exec(location.hash);
  if (!side || !m || side.dataset.notes) return;
  side.dataset.notes = "1";
  try { side.append(await related("source", +m[1], { title: () => $(".rd-title b").textContent, page: () => parseInt($(".rd-page [data-page]").value, 10) || null })); } catch { /* the reader works without it */ }
};
const view = document.getElementById("view");
if (view) new MutationObserver(reader).observe(view, { childList: true, subtree: true });
reader();
