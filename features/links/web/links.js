import { edit } from "/features/toolbox/forms.js";
const { esc, api, post, icon, toast, dialog, dialogHead, field, $ } = Hub;
const IDEAS = [["UB Learns", "https://ublearns.buffalo.edu/", "School"], ["GitHub", "https://github.com/", "Code"], ["Claude", "https://claude.ai/", "Code"], ["VS Code", "vscode://", "Code"], ["Google Drive", "https://drive.google.com/", "School"], ["Gmail", "https://mail.google.com/", "School"], ["Google Calendar", "https://calendar.google.com/", "School"], ["Notion", "https://www.notion.so/", "School"], ["YouTube", "https://www.youtube.com/", "Other"], ["Spotify", "spotify:", "Apps"], ["Discord", "discord://", "Apps"]];
const hue = (s) => [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 360, 7);
const web = (u) => /^https?:/i.test(u);
const tile = (l) => (l.url.startsWith("program:") ? `<button type="button" class="lk-tile" data-start="${l.id}" title="${esc(l.url.slice(8))}">${face(l)}</button>` : `<a class="lk-tile" href="${esc(l.url)}" ${web(l.url) ? 'target="_blank" rel="noopener noreferrer"' : ""} data-use="${l.id}" title="${esc(l.note || l.url)}">${face(l)}</a>`);
const face = (l) => `<span class="lk-mark" style="--h:${hue(l.title)}">${esc(l.title[0].toUpperCase())}</span><span class="lk-name">${esc(l.title)}</span>`;
const isProgram = (l) => l.url.startsWith("program:");
const start = async (l) => { try { await post(`/api/links/${l}/start`, {}); toast("Starting…"); } catch (x) { toast(x.message); } };
const track = (el) => el.addEventListener("click", (e) => {
  const a = e.target.closest("[data-use]"), p = e.target.closest("[data-start]");
  if (a) post(`/api/links/${a.dataset.use}/used`, {}).catch(() => {}); if (p) start(p.dataset.start);
});
async function programForm() {
  const { available, programs } = await api("/api/links/programs");
  if (!available) return toast("Open Study Hub on your PC at 127.0.0.1 to add programs");
  dialog(`<form method="dialog" class="sheet-body">${dialogHead("Add a program", "It opens on this computer, and only when you click it here")}
    ${programs.length ? `${field("Find an installed program", `<input class="input" id="lk-q" placeholder="Type a name" autocomplete="off">`)}<div class="lk-found" id="lk-list"></div>` : ""}
    ${field("Or the full path", `<input class="input mono" name="path" placeholder="C:\\Program Files\\App\\app.exe" autocomplete="off" required>`, "A program, shortcut, folder or file")}${field("Name, optional", `<input class="input" name="title">`)}
    <label class="row small"><input type="checkbox" name="pinned" checked> Pin to the top and to Today</label><div class="sheet-foot"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Add</button></div></form>`, (dlg) => {
    const f = $("form", dlg), list = $("#lk-list", dlg);
    const draw = () => { const q = $("#lk-q", dlg).value.trim().toLowerCase(); list.innerHTML = programs.map((p, i) => [p, i]).filter(([p]) => p.name.toLowerCase().includes(q)).slice(0, 30).map(([p, i]) => `<button type="button" class="chip" data-p="${i}">${esc(p.name)}</button>`).join("") || `<span class="small muted">No match</span>`; };
    if (list) { draw(); $("#lk-q", dlg).addEventListener("input", draw); list.addEventListener("click", (e) => { const p = programs[e.target.closest("[data-p]")?.dataset.p]; if (p) { f.elements.path.value = p.path; f.elements.title.value = p.name; } }); }
    f.addEventListener("submit", async (e) => { e.preventDefault(); try { await post("/api/links/programs", { path: f.elements.path.value, title: f.elements.title.value, pinned: f.elements.pinned.checked, grp: "Programs" }); dlg.close(); toast("Program added"); Hub.refresh(); } catch (x) { toast(x.message); } });
  });
}
const form = (value, items = []) => edit({ title: value.id ? "Edit link" : "Add a site or app", url: "/api/links", value, fields: [["title", "Name", "text", { required: true }], ["grp", "Group", "text", { options: [...new Set(items.map((i) => i.grp).filter(Boolean))] }],
  ...(value.url && isProgram(value) ? [] : [["url", "Address", "url", { required: true, wide: true, hint: "A website, or an app link such as vscode://, spotify: or steam://" }]]), ["note", "Note", "text", { wide: true }], ["pinned", "Pin to the top and to Today", "check"]] });

Hub.feature("links", {
  icons: { rocket: '<path d="M12 3c4 2 6 5.5 6 10l-3 3H9l-3-3c0-4.5 2-8 6-10z"/><circle cx="12" cy="10" r="1.8"/><path d="M9.5 19L12 21l2.5-2"/>' },
  pages: [{ id: "links", title: "Launcher", icon: "rocket", group: "tools", async render(el) {
    const d = await api("/api/links"), items = d.items.filter((l) => d.on_this_pc || !isProgram(l)), groups = new Map();
    for (const l of items) { const g = l.pinned ? "Pinned" : l.grp || "Other"; groups.set(g, [...(groups.get(g) || []), l]); }
    const ideas = IDEAS.filter((i) => !items.some((l) => l.title.toLowerCase() === i[0].toLowerCase()));
    el.innerHTML = `<div class="page-head"><h1>Launcher</h1><div class="row"><button class="btn" id="add-p">Add program</button><button class="btn primary" id="add">Add link</button></div></div>
      ${items.length > 8 ? `<input class="input lk-find" placeholder="Filter, Enter opens the first" aria-label="Filter links">` : ""}
      <div class="stack">${[...groups].sort((a, b) => (b[0] === "Pinned") - (a[0] === "Pinned")).map(([g, ls]) => `<section class="card card-pad"><h2>${esc(g)}</h2><div class="lk-grid">${ls.map((l) => `<div class="lk-cell" data-name="${esc(`${l.title} ${l.url} ${l.note}`.toLowerCase())}">${tile(l)}<button class="lk-edit" data-edit="${l.id}" aria-label="Edit ${esc(l.title)}">…</button></div>`).join("")}</div></section>`).join("")}
      ${ideas.length ? `<section class="card card-pad"><h2>Quick add</h2><p class="small muted">App links open only if that app is installed on the device you are using.</p><div class="row wrap">${ideas.map((i) => `<button class="chip" data-idea="${IDEAS.indexOf(i)}">+ ${esc(i[0])}</button>`).join("")}</div></section>` : ""}</div>`;
    track(el);
    $("#add", el).addEventListener("click", () => form({}, items)); $("#add-p", el).addEventListener("click", () => programForm().catch((x) => toast(x.message)));
    el.addEventListener("click", async (e) => {
      const ed = e.target.closest("[data-edit]"), idea = e.target.closest("[data-idea]");
      if (ed) form(items.find((l) => l.id === +ed.dataset.edit), items);
      if (idea) { const [title, url, grp] = IDEAS[idea.dataset.idea]; try { await post("/api/links", { title, url, grp }); Hub.refresh(); } catch (x) { toast(x.message); } }
    });
    const find = $(".lk-find", el), cells = () => [...el.querySelectorAll(".lk-cell")].filter((c) => !c.hidden);
    find?.addEventListener("input", () => { const q = find.value.trim().toLowerCase(); el.querySelectorAll(".lk-cell").forEach((c) => { c.hidden = !c.dataset.name.includes(q); }); });
    find?.addEventListener("keydown", (e) => { if (e.key === "Enter") cells()[0]?.querySelector(".lk-tile").click(); });
  } }],
  widgets: [{ id: "links.pinned", title: "Launcher", icon: "rocket", size: "m", default: true, link: "#/links", async render(el) {
    const d = await api("/api/links"), items = d.items.filter((l) => d.on_this_pc || !isProgram(l));
    el.innerHTML = items.length ? `<div class="lk-grid card-pad">${items.slice(0, 8).map(tile).join("")}</div>` : `<div class="empty">Add the sites and apps you use every day.</div>`; track(el);
  } }],
  actions: [{ id: "links.program", title: "Add a program to the launcher", icon: "rocket", keywords: "app exe start", run: () => programForm().catch((x) => toast(x.message)) }, { id: "links.new", title: "Add a site or app link", icon: "rocket", keywords: "bookmark launcher url", run: () => form({}) }],
  captures: [{ id: "link", label: "Link", icon: "rocket", prefixes: ["link"], placeholder: "https://… and a name", async submit(text) {
    const parts = text.trim().split(/\s+/), k = parts.findIndex((p) => /^[a-z][\w+.-]*:|^[\w-]+(\.[\w-]+)+/i.test(p)); if (k < 0) throw new Error("Include a web address");
    const [url] = parts.splice(k, 1); let host = url; try { host = new URL(/:/.test(url) ? url : `https://${url}`).hostname.replace(/^www\./, "") || url; } catch { /* keep the text */ }
    await post("/api/links", { url, title: parts.join(" ") || host }); return { message: "Link saved", url: "#/links" };
  } }],
});
