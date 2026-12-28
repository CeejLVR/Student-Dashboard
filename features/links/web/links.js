import { edit } from "/features/toolbox/forms.js";
const { esc, api, post, icon, toast, $ } = Hub;
const IDEAS = [["UB Learns", "https://ublearns.buffalo.edu/", "School"], ["GitHub", "https://github.com/", "Code"], ["Claude", "https://claude.ai/", "Code"], ["VS Code", "vscode://", "Code"], ["Google Drive", "https://drive.google.com/", "School"], ["Gmail", "https://mail.google.com/", "School"], ["Google Calendar", "https://calendar.google.com/", "School"], ["Notion", "https://www.notion.so/", "School"], ["YouTube", "https://www.youtube.com/", "Other"], ["Spotify", "spotify:", "Apps"], ["Discord", "discord://", "Apps"]];
const hue = (s) => [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 360, 7);
const web = (u) => /^https?:/i.test(u);
const tile = (l) => `<a class="lk-tile" href="${esc(l.url)}" ${web(l.url) ? 'target="_blank" rel="noopener noreferrer"' : ""} data-use="${l.id}" title="${esc(l.note || l.url)}"><span class="lk-mark" style="--h:${hue(l.title)}">${esc(l.title[0].toUpperCase())}</span><span class="lk-name">${esc(l.title)}</span></a>`;
const track = (el) => el.addEventListener("click", (e) => { const a = e.target.closest("[data-use]"); if (a) post(`/api/links/${a.dataset.use}/used`, {}).catch(() => {}); });
const form = (value, items = []) => edit({ title: value.id ? "Edit link" : "Add a site or app", url: "/api/links", value, fields: [["title", "Name", "text", { required: true }], ["grp", "Group", "text", { options: [...new Set(items.map((i) => i.grp).filter(Boolean))] }],
  ["url", "Address", "url", { required: true, wide: true, hint: "A website, or an app link such as vscode://, spotify: or steam://" }], ["note", "Note", "text", { wide: true }], ["pinned", "Pin to the top and to Today", "check"]] });

Hub.feature("links", {
  icons: { rocket: '<path d="M12 3c4 2 6 5.5 6 10l-3 3H9l-3-3c0-4.5 2-8 6-10z"/><circle cx="12" cy="10" r="1.8"/><path d="M9.5 19L12 21l2.5-2"/>' },
  pages: [{ id: "links", title: "Launcher", icon: "rocket", group: "tools", async render(el) {
    const { items } = await api("/api/links"), groups = new Map();
    for (const l of items) { const g = l.pinned ? "Pinned" : l.grp || "Other"; groups.set(g, [...(groups.get(g) || []), l]); }
    const ideas = IDEAS.filter((i) => !items.some((l) => l.title.toLowerCase() === i[0].toLowerCase()));
    el.innerHTML = `<div class="page-head"><h1>Launcher</h1><button class="btn primary" id="add">Add link</button></div>
      ${items.length > 8 ? `<input class="input lk-find" placeholder="Filter, Enter opens the first" aria-label="Filter links">` : ""}
      <div class="stack">${[...groups].sort((a, b) => (b[0] === "Pinned") - (a[0] === "Pinned")).map(([g, ls]) => `<section class="card card-pad"><h2>${esc(g)}</h2><div class="lk-grid">${ls.map((l) => `<div class="lk-cell" data-name="${esc(`${l.title} ${l.url} ${l.note}`.toLowerCase())}">${tile(l)}<button class="lk-edit" data-edit="${l.id}" aria-label="Edit ${esc(l.title)}">…</button></div>`).join("")}</div></section>`).join("")}
      ${ideas.length ? `<section class="card card-pad"><h2>Quick add</h2><p class="small muted">App links open only if that app is installed on the device you are using.</p><div class="row wrap">${ideas.map((i) => `<button class="chip" data-idea="${IDEAS.indexOf(i)}">+ ${esc(i[0])}</button>`).join("")}</div></section>` : ""}</div>`;
    track(el);
    $("#add", el).addEventListener("click", () => form({}, items));
    el.addEventListener("click", async (e) => {
      const ed = e.target.closest("[data-edit]"), idea = e.target.closest("[data-idea]");
      if (ed) form(items.find((l) => l.id === +ed.dataset.edit), items);
      if (idea) { const [title, url, grp] = IDEAS[idea.dataset.idea]; try { await post("/api/links", { title, url, grp }); Hub.refresh(); } catch (x) { toast(x.message); } }
    });
    const find = $(".lk-find", el), cells = () => [...el.querySelectorAll(".lk-cell")].filter((c) => !c.hidden);
    find?.addEventListener("input", () => { const q = find.value.trim().toLowerCase(); el.querySelectorAll(".lk-cell").forEach((c) => { c.hidden = !c.dataset.name.includes(q); }); });
    find?.addEventListener("keydown", (e) => { if (e.key === "Enter") cells()[0]?.querySelector("a").click(); });
  } }],
  widgets: [{ id: "links.pinned", title: "Launcher", icon: "rocket", size: "m", default: true, link: "#/links", async render(el) {
    const { items } = await api("/api/links");
    el.innerHTML = items.length ? `<div class="lk-grid card-pad">${items.slice(0, 8).map(tile).join("")}</div>` : `<div class="empty">Add the sites and apps you use every day.</div>`; track(el);
  } }],
  actions: [{ id: "links.new", title: "Add a site or app link", icon: "rocket", keywords: "bookmark launcher url", run: () => form({}) }],
  captures: [{ id: "link", label: "Link", icon: "rocket", prefixes: ["link"], placeholder: "https://… and a name", async submit(text) {
    const parts = text.trim().split(/\s+/), k = parts.findIndex((p) => /^[a-z][\w+.-]*:|^[\w-]+(\.[\w-]+)+/i.test(p)); if (k < 0) throw new Error("Include a web address");
    const [url] = parts.splice(k, 1); let host = url; try { host = new URL(/:/.test(url) ? url : `https://${url}`).hostname.replace(/^www\./, "") || url; } catch { /* keep the text */ }
    await post("/api/links", { url, title: parts.join(" ") || host }); return { message: "Link saved", url: "#/links" };
  } }],
});
