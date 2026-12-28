/* The hub: feature registry, navigation, command palette, quick capture, search, Today widgets, backups.
   Loaded after app.js and before the feature modules. Contract: docs/feature-modules.md. */
"use strict";

const Hub = (() => {
  const GROUPS = [{ id: "home", title: "" }, { id: "plan", title: "Plan" }, { id: "study", title: "Study" },
                  { id: "knowledge", title: "Knowledge" }, { id: "tools", title: "Tools" }];
  const WIDGETS = new Map(), ACTIONS = new Map(), CAPTURES = new Map(), PALETTES = [], SETTINGS = [];
  const badges = {}, bus = new EventTarget();
  const failed = [];

  /* ---------- Registry */
  function feature(id, def) {
    Object.assign(ICON, def.icons || {});
    for (const p of def.pages || []) PAGES[p.id] = { icon: "file", ...p, title: p.title || cap(p.id), group: GROUPS.some((g) => g.id === p.group) ? p.group : "tools", feature: id };
    for (const w of def.widgets || []) WIDGETS.set(w.id, { icon: "file", size: "m", default: false, ...WIDGETS.get(w.id), ...w, feature: id });
    for (const a of def.actions || []) ACTIONS.set(a.id, { icon: "spark", keywords: "", ...a, feature: id });
    for (const c of def.captures || []) CAPTURES.set(c.id, { icon: "plus", prefixes: [], placeholder: "", ...c, feature: id });
    if (def.palette) PALETTES.push(def.palette);
    if (def.settings) SETTINGS.push(def.settings);
  }
  const on = (event, fn) => { const h = (e) => fn(e.detail); bus.addEventListener(event, h); return () => bus.removeEventListener(event, h); };
  const emit = (event, detail) => bus.dispatchEvent(new CustomEvent(event, { detail }));
  const go = (url) => {
    if (!url) return;
    if (!url.startsWith("#")) window.open(url, "_blank", "noopener");
    else if (location.hash === url) refresh(); else location.hash = url;
  };
  const del = (path) => api(path, { method: "DELETE" });

  /* ---------- Navigation: grouped sidebar on desktop, four pages plus More on phones */
  const groupOf = (id) => PAGES[id]?.group || "home";
  function navLink(id, active) {
    const p = PAGES[id], n = badges[id];
    return `<a href="#/${esc(id)}" class="${id === active ? "active" : ""}" ${id === active ? 'aria-current="page"' : ""} title="${esc(p.title)}">${icon(p.icon)}<span>${esc(p.title)}</span>${n ? `<span class="count">${esc(n)}</span>` : ""}</a>`;
  }
  function renderNavLinks(active) {
    for (const id of ["tracker", "study"]) if (!PAGES[id]?.feature) badges[id] = PAGES[id]?.badge?.();
    const tabs = visibleTabs();
    $("#nav").innerHTML = GROUPS.map((g) => {
      const list = tabs.filter((t) => groupOf(t) === g.id);
      if (!list.length) return "";
      const shut = g.title && settings.closed.includes(g.id);
      const links = (shut ? list.filter((t) => t === active) : list).map((t) => navLink(t, active)).join("");
      return `<div class="nav-group">${g.title ? `<button type="button" class="nav-head" data-group="${g.id}" aria-expanded="${!shut}">${esc(g.title)}${icon(shut ? "down" : "up")}</button>` : ""}${links}</div>`;
    }).join("") + `<div class="nav-sep"></div>${navLink("settings", active)}`;
    const bar = settings.bar.filter((t) => tabs.includes(t)).slice(0, 4);
    $("#tabbar").style.setProperty("--tabs", String(bar.length + 1));
    $("#tabbar").innerHTML = bar.map((t) => `<a href="#/${esc(t)}" class="${t === active ? "active" : ""}">${icon(PAGES[t].icon)}<span>${esc(PAGES[t].title)}</span>${badges[t] ? `<span class="badge">${esc(badges[t])}</span>` : ""}</a>`).join("")
      + `<button type="button" id="more" class="${bar.includes(active) ? "" : "active"}">${icon("more")}<span>More</span></button>`;
  }
  async function refreshBadges() {
    await Promise.all(Object.entries(PAGES).map(async ([id, p]) => {
      if (!p.badge) return;
      try { badges[id] = await p.badge(); } catch { badges[id] = null; }
    }));
    renderNavLinks(currentPage());
  }
  function moreSheet() {
    const tabs = visibleTabs(), active = currentPage();
    openDialog(`<div class="sheet-body more-sheet">${dialogHead("All pages")}
      ${GROUPS.map((g) => { const l = tabs.filter((t) => groupOf(t) === g.id); return l.length ? `${g.title ? `<div class="tab-group">${esc(g.title)}</div>` : ""}<div class="more-grid">${l.map((t) => navLink(t, active)).join("")}</div>` : ""; }).join("")}
      <div class="more-grid">${navLink("settings", active)}</div></div>`,
    (dlg) => dlg.addEventListener("click", (e) => { if (e.target.closest("a")) dlg.close(); }));
  }

  /* ---------- Command palette */
  const score = (text, words) => {
    // Every word must appear; matches at the start of the text or of a word rank higher.
    const t = text.toLowerCase();
    let s = 0;
    for (const w of words) {
      const i = t.indexOf(w);
      if (i < 0) return -1;
      s += i === 0 ? 3 : /[\s·:/-]/.test(t[i - 1]) ? 2 : 1;
    }
    return s;
  };
  function commands(q) {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const all = [
      ...[...ACTIONS.values()].map((a) => ({ title: a.title, sub: "Action", icon: a.icon, run: a.run, text: `${a.title} ${a.keywords}` })),
      ...Object.entries(PAGES).filter(([, p]) => p.nav !== false).map(([id, p]) => ({ title: p.title, sub: "Page", icon: p.icon, run: () => go(`#/${id}`), text: `${p.title} go to ${id}` })),
    ];
    if (!words.length) return all;
    return all.map((c) => ({ ...c, s: score(c.text, words) })).filter((c) => c.s >= 0).sort((a, b) => b.s - a.s);
  }
  let paletteOpen = false;
  function palette(initial = "") {
    if (paletteOpen) return;
    paletteOpen = true;
    const dlg = openDialog(`<div class="pal"><div class="pal-in">${icon("search")}<input type="text" id="pal-q" role="combobox" aria-expanded="true" aria-controls="pal-list" aria-label="Search or run a command" placeholder="Search everything or run a command" autocomplete="off" spellcheck="false" value="${esc(initial)}"><kbd>Esc</kbd></div>
      <div class="pal-list" id="pal-list" role="listbox"></div></div>`);
    dlg.classList.add("pal-dlg");
    const input = $("#pal-q", dlg), list = $("#pal-list", dlg);
    let items = [], sel = 0, timer, seq = 0;
    const paint = (sections) => {
      items = sections.flatMap((s) => s.items);
      sel = Math.min(sel, Math.max(0, items.length - 1));
      let i = 0;
      list.innerHTML = sections.filter((s) => s.items.length).map((s) => `<div class="pal-head">${esc(s.title)}</div>${s.items.map((x) =>
        `<div class="pal-item" role="option" id="pal-${i}" data-i="${i++}">${icon(x.icon)}<div><b>${esc(x.title)}</b>${x.snippet ? `<small>${esc(x.snippet)}</small>` : ""}</div><span class="faint small">${esc(x.sub || "")}</span></div>`).join("")}`).join("")
        || `<div class="empty">Nothing found.</div>`;
      mark();
    };
    const mark = () => {
      list.querySelectorAll(".pal-item").forEach((el, i) => el.setAttribute("aria-selected", i === sel));
      input.setAttribute("aria-activedescendant", items.length ? `pal-${sel}` : "");
      list.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
    };
    const run = (i) => { const x = items[i]; if (!x) return; dlg.close(); Promise.resolve(x.run()).catch((e) => toast(e.message)); };
    const update = () => {
      const q = input.value.trim(), mine = ++seq;
      const cmds = commands(q).slice(0, q ? 6 : 40);
      const instant = q ? PALETTES.flatMap((fn) => { try { return fn(q) || []; } catch (e) { console.error(e); return []; } }) : [];
      const base = [{ title: "Answer", items: instant }, { title: q ? "Commands" : "Actions and pages", items: cmds }];
      const tail = q.length > 1 ? [{ title: "More", items: [
        { title: `See all results for “${q}”`, icon: "search", run: () => go(`#/search?q=${encodeURIComponent(q)}`) },
        ...(CAPTURES.size ? [{ title: `Capture “${q}”`, icon: "plus", run: () => capture({ text: q }) }] : [])] }] : [];
      paint([...base, ...tail]);
      clearTimeout(timer);
      if (q.length < 2) return;
      timer = setTimeout(async () => {
        try {
          const r = await api(`/api/hub/search?limit=4&q=${encodeURIComponent(q)}`);
          if (mine !== seq) return;
          paint([...base, ...r.groups.map((g) => ({ title: g.title, items: g.results.map((x) => ({ title: x.title, snippet: x.snippet, sub: x.meta, icon: x.icon || g.icon, run: () => go(x.url) })) })), ...tail]);
        } catch (e) { console.error(e); }
      }, 140);
    };
    input.addEventListener("input", () => { sel = 0; update(); });
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + items.length) % (items.length || 1); mark(); }
      else if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); run(sel); }
    });
    list.addEventListener("click", (e) => { const el = e.target.closest("[data-i]"); if (el) run(+el.dataset.i); });
    dlg.addEventListener("close", () => { paletteOpen = false; seq++; clearTimeout(timer); });
    input.focus(); input.select();
    update();
  }

  /* ---------- Quick capture */
  function captureTo(type, text, extra = {}) {
    const c = CAPTURES.get(type);
    if (!c) return Promise.reject(new Error(`Nothing here can save a ${type} yet`));
    return Promise.resolve(c.submit(text, { url: "", ...extra }));
  }
  function capture({ type, text = "", url = "" } = {}) {
    const types = [...CAPTURES.values()];
    if (!types.length) return toast("No feature can store captures yet");
    let current = CAPTURES.get(type) || CAPTURES.get(localStorage.getItem("studyhub.capture")) || CAPTURES.get("inbox") || types[0];
    const dlg = openDialog(`<form method="dialog" class="sheet-body cap">${dialogHead("Quick capture")}
      <textarea class="input" id="cap-text" rows="4" aria-label="What to save">${esc(text)}</textarea>
      <div class="cap-types" role="group" aria-label="Save as">${types.map((c) => `<button type="button" class="chip" data-cap="${esc(c.id)}">${icon(c.icon)}${esc(c.label)}</button>`).join("")}</div>
      <div class="sheet-foot"><span class="faint small" id="cap-hint"></span><span class="spacer"></span><button class="btn primary">Save</button></div></form>`);
    const box = $("#cap-text", dlg), form = $("form", dlg);
    const show = () => {
      dlg.querySelectorAll("[data-cap]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.cap === current.id));
      box.placeholder = current.placeholder || "Write anything";
      $("#cap-hint", dlg).textContent = current.prefixes.length ? `Tip: start with “${current.prefixes[0]}:”. Ctrl+Enter saves.` : "Ctrl+Enter saves.";
    };
    // "task: buy batteries" picks the Task type while typing.
    const split = (v) => {
      const m = /^\s*([a-z]+):\s*/i.exec(v);
      const hit = m && types.find((c) => c.prefixes.some((p) => p.toLowerCase() === m[1].toLowerCase()));
      return hit ? { hit, rest: v.slice(m[0].length) } : { hit: null, rest: v };
    };
    box.addEventListener("input", () => { const { hit } = split(box.value); if (hit && hit !== current) { current = hit; show(); } });
    dlg.querySelectorAll("[data-cap]").forEach((b) => b.addEventListener("click", () => { box.value = split(box.value).rest; current = CAPTURES.get(b.dataset.cap); show(); box.focus(); }));
    box.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); form.requestSubmit(); } });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const value = split(box.value).rest.trim();
      if (!value) return box.focus();
      const btn = $(".btn.primary", dlg);
      btn.disabled = true;
      try {
        const r = await current.submit(value, { url });
        localStorage.setItem("studyhub.capture", current.id);
        dlg.close();
        if (r?.message !== "") toast(r?.message || `${current.label} saved`, r?.url);
        emit("captured", { type: current.id });
        refreshBadges();
        // Show the new item, but never redraw a page someone may be typing in.
        if (currentPage() === "today" || PAGES[currentPage()]?.feature === current.feature) if (!$("#view :is(input, textarea, [contenteditable]):focus")) refresh();
      } catch (err) { toast(err.message); btn.disabled = false; }
    });
    show();
    box.focus(); box.setSelectionRange(box.value.length, box.value.length);
  }

  /* ---------- Search page: every feature at once, or course files with page previews */
  async function renderSearch(el, { params }) {
    const q = (params.get("q") || "").trim(), course = params.get("course") || "", where = course ? "files" : params.get("in") || "";
    const link = (over) => { const p = new URLSearchParams(); for (const [k, v] of Object.entries({ q, in: where, course, ...over })) if (v) p.set(k, v); return `#/search?${p}`; };
    el.innerHTML = `<div class="page-head"><div><div class="eyebrow">Search</div><h1>Search everything</h1></div></div>
      <div class="search-head"><form class="askbox">${icon("search")}<input class="input" name="q" value="${esc(q)}" aria-label="Search" placeholder="Notes, tasks, deadlines, course files" autocomplete="off"><button class="btn primary">Search</button></form>
      <div class="filters" data-where></div>${where === "files" ? `<div class="filters"><a class="chip" href="${esc(link({ course: "", in: "files" }))}" ${course ? "" : 'aria-current="true"'}>All courses</a>${state.courses.map((c) => `<a class="chip" href="${esc(link({ course: c.name, in: "files" }))}" ${course === c.name ? 'aria-current="true"' : ""}><span class="dot" style="--cc:${cc(c.name)}"></span>${esc(c.code)}</a>`).join("")}</div>` : ""}</div>
      <div data-out>${q ? '<div class="skeleton"></div>' : searchHints()}</div>`;
    const out = $("[data-out]", el), chips = $("[data-where]", el);
    $("form", el).addEventListener("submit", (e) => { e.preventDefault(); go(link({ q: e.target.q.value.trim() })); });
    el.querySelectorAll("[data-q]").forEach((b) => b.addEventListener("click", () => go(link({ q: b.dataset.q }))));
    if (!q) { $("input", el).focus(); return; }
    const all = await api(`/api/hub/search?limit=${where && where !== "files" ? 50 : 5}&q=${encodeURIComponent(q)}`);
    const tabs = [["", "Everything"], ...all.groups.map((g) => [g.id, g.title])];
    if (!all.groups.some((g) => g.id === "files")) tabs.push(["files", "Course files"]);
    chips.innerHTML = tabs.map(([id, t]) => `<a class="chip" href="${esc(link({ in: id, course: "" }))}" ${where === id ? 'aria-current="true"' : ""}>${esc(t)}</a>`).join("");
    if (where === "files") {
      out.innerHTML = resultsHtml(await api(`/api/search?q=${encodeURIComponent(q)}&course=${encodeURIComponent(course)}`));
      return;
    }
    const words = q.split(/\s+/);
    const groups = all.groups.filter((g) => !where || g.id === where);
    out.innerHTML = groups.map((g) => `<section class="card hits"><div class="card-head"><h2 class="row">${icon(g.icon)}${esc(g.title)}</h2>${!where && g.results.length >= 5 ? `<a href="${esc(link({ in: g.id }))}">More</a>` : ""}</div>
      ${g.results.map((r) => `<a class="hit" href="${esc(safeUrl(r.url))}" ${r.url.startsWith("#") ? "" : 'target="_blank" rel="noopener"'}><b>${highlight(r.title, words)}</b>${r.snippet ? `<p>${highlight(r.snippet, words)}</p>` : ""}<small>${esc([r.meta, r.at && whenShort(r.at)].filter(Boolean).join(" · "))}</small></a>`).join("")}</section>`).join("")
      || `<div class="card empty">${icon("search")}<div><b>Nothing found for “${esc(q)}”</b></div><div class="small">Try fewer or different words.</div></div>`;
    const broken = Object.keys(all.errors);
    if (broken.length) out.insertAdjacentHTML("beforeend", `<div class="notice policy">${icon("alert")}<div>Couldn't search: ${esc(broken.join(", "))}.</div></div>`);
  }
  const safeUrl = (u) => (/^(#|\/(?!\/)|https?:\/\/|mailto:)/i.test(u || "") ? u : "#/search");
  const whenShort = (s) => { const d = parse(s); return d && !isNaN(d) ? relDay(d) : ""; };

  /* ---------- Today: widgets */
  let fresh = null; // widgets drawn together share one overview request
  const overview = () => (fresh ||= loadOverview().finally(() => setTimeout(() => { fresh = null; }, 500)));
  const stat = (ic, label, value, sub) => `<div class="card stat"><div class="label">${icon(ic)}${label}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;
  feature("core", {
    pages: [{ id: "today", title: "Today", icon: "today", group: "home", render: renderToday },
            { id: "search", title: "Search", icon: "search", group: "home", render: renderSearch }],
    widgets: [
      { id: "ask", title: "Search box", icon: "search", size: "xl", default: true, bare: true, render(el) {
        el.innerHTML = `<form class="askbox">${icon("search")}<input class="input" name="q" aria-label="Search everything" placeholder="Search your notes, tasks and course files" autocomplete="off"><button class="btn primary">Search</button></form>`;
        $("form", el).addEventListener("submit", (e) => { e.preventDefault(); const q = e.target.q.value.trim(); if (q) go(`#/search?q=${encodeURIComponent(q)}`); });
      } },
      { id: "start", title: "Getting started", icon: "check", size: "xl", default: true, async render(el) {
        // Shown until the basics are done, then it takes itself off the page.
        const o = await overview(), done = await Promise.all([
          o.courses.some((c) => c.name !== "General"), o.counts.files > 0,
          api("/api/notes?limit=1").then((r) => r.notes.length > 0, () => false), o.upcoming.length > 0]);
        const card = el.closest(".widget");
        if (done.every(Boolean)) { if (!card.closest(".editing")) card.remove(); else el.innerHTML = `<div class="empty">All done. This card hides itself.</div>`; return; }
        const steps = [["Add your courses", "Or import a syllabus and get its deadlines too", "#/tracker"], ["Add your course files", "PDFs, slides and documents become searchable", "#/library"],
                       ["Write a first note", "Alt+C works from any page", "#/notes"], ["Add a deadline", "It shows up here and on the calendar", "#/tracker"]];
        el.innerHTML = `<div class="steps">${steps.map(([t, sub, url], i) => `<a href="${url}" class="step ${done[i] ? "done" : ""}"><span>${done[i] ? icon("check") : i + 1}</span><div><b>${t}</b><small>${sub}</small></div></a>`).join("")}</div>`;
      } },
      { id: "stats", title: "Summary tiles", icon: "spark", size: "xl", default: true, bare: true, async render(el) {
        const o = await overview();
        // The study module knows the daily new-card limit; the core count doesn't.
        const cards = PAGES.study.feature ? await api("/api/study/decks").then((d) => d.due.total, () => o.cards_due) : o.cards_due;
        el.innerHTML = `<div class="stats">${stat("tracker", "Due this week", o.due_this_week, `${o.upcoming.filter((d) => d.overdue).length} overdue`)}
          ${stat("cards", "Cards to review", cards, cards ? `about ${Math.max(1, Math.round(cards * 0.6))} min` : "all caught up")}
          ${stat("file", "Indexed", `${o.counts.files}<small>files</small>`, `${o.counts.pages} pages · ${o.counts.chunks} passages`)}
          ${stat("cloud", "Cloud models", o.cloud.enabled ? "On" : "Off", `${o.cloud.provider === "api" ? "via API key" : "via Claude Code"} · ${plural(o.cloud.calls, "call")} this month`)}</div>`;
      } },
      { id: "upcoming", title: "Coming up", icon: "tracker", size: "l", default: true, link: "#/tracker", async render(el) {
        const list = (await overview()).upcoming.filter((d) => d.status !== "graded").slice(0, 7);
        el.innerHTML = list.length ? `<ul class="list">${list.map(deadlineRow).join("")}</ul>` : `<div class="empty">Nothing due in the next two weeks.</div>`;
      } },
      { id: "plan", title: "Today's plan", icon: "clock", size: "s", default: true, link: "#/study", async render(el) { el.innerHTML = planSlots((await overview()).plan); } },
      { id: "courses", title: "Courses", icon: "study", size: "l", default: true, link: "#/tracker", async render(el) {
        el.innerHTML = `<div class="courses">${(await overview()).courses.filter((c) => c.name !== "General").map(courseCard).join("") || `<div class="empty">No courses yet. Add one on the Tracker page.</div>`}</div>`;
      } },
      { id: "gaps", title: "Gaps in your notes", icon: "alert", size: "s", default: true, async render(el) {
        const gaps = (await overview()).gaps;
        el.innerHTML = `<div class="gaps">${gaps.length ? gaps.map((g) => `<div class="gap">${courseChip(g.code, g.course)}<span>${esc(g.name)}</span><span class="spacer"></span><span class="faint small">wk ${esc(g.week)}</span></div>`).join("") : `<div class="faint small">Every syllabus topic has notes.</div>`}</div>`;
      } },
    ],
    actions: [
      { id: "hub.capture", title: "Quick capture", icon: "plus", keywords: "new add note task idea inbox", run: () => capture() },
      { id: "hub.customise", title: "Customise Today", icon: "edit", keywords: "widgets layout dashboard", run: () => go("#/today?edit=1") },
      { id: "hub.backup", title: "Back up everything now", icon: "shield", keywords: "export save zip", run: backupNow },
      { id: "hub.dark", title: "Switch light or dark", icon: "spark", keywords: "theme night mode", run: () => setSetting({ theme: getComputedStyle(document.documentElement).colorScheme === "dark" ? "paper" : "midnight" }, { rerender: true }) },
      { id: "hub.deadline", title: "New deadline or exam", icon: "tracker", keywords: "assignment homework add due", run: () => newDeadline("") },
    ],
    captures: [{ id: "deadline", label: "Deadline", icon: "tracker", prefixes: ["due", "deadline"], placeholder: "CSE 341 homework 4", submit: newDeadline }],
  });
  async function newDeadline(title) {
    const data = await api("/api/tracker");
    if (!data.courses.length) { toast("Add a course on the Tracker page first"); go("#/tracker"); return { message: "" }; }
    itemDialog(data, null, {});
    const f = $("#item-form");
    if (f) f.title.value = title;
    return { message: "" };
  }
  // The first-run layout: what's next at the top, wide cards beside narrow ones so there are no holes.
  const FIRST = [["ask", "xl"], ["start", "xl"], ["stats", "xl"], ["upcoming", "l"], ["planner.today", "s"], ["planner.agenda", "s"], ["courses", "l"],
                 ["planner.habits", "s"], ["links.pinned", "s"], ["library.reading", "s"], ["notes.recent", "s"]];
  function defaultLayout() {
    const on = [...WIDGETS.values()].filter((w) => w.default && !(w.id === "plan" && WIDGETS.has("planner.agenda"))); // the schedule includes the study plan
    const first = FIRST.filter(([id]) => on.some((w) => w.id === id)).map(([id, size]) => ({ id, size }));
    return [...first, ...on.filter((w) => !first.some((f) => f.id === w.id)).map((w) => ({ id: w.id, size: w.size }))];
  }
  const layout = () => settings.widgets || defaultLayout();

  async function drawWidget(card) {
    const w = WIDGETS.get(card.dataset.widget), body = $(".w-body", card);
    try { await w.render(body); }
    catch (err) { console.error(err); body.innerHTML = `<div class="empty small">Couldn't load this: ${esc(err.message)}</div>`; }
  }
  const refreshWidget = (id) => { const c = document.querySelector(`[data-widget="${CSS.escape(id)}"]`); if (c) return drawWidget(c); };

  async function renderToday(el, { params }) {
    let editing = params.get("edit") === "1";
    const now = new Date(), hour = now.getHours();
    const greet = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
    el.innerHTML = `<div class="page-head"><div><div class="eyebrow">${esc(now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" }))}</div>
      <h1>${greet}${settings.name ? ", " + esc(settings.name) : ""}</h1></div><div class="row wrap"><span data-exam></span><button class="btn small" data-edit></button></div></div>
      <div data-tray></div><div class="widgets"></div>`;
    const grid = $(".widgets", el), tray = $("[data-tray]", el), btn = $("[data-edit]", el);
    // Each card spans as many 4px rows as it is tall, so cards of different heights pack without gaps.
    const sizer = new ResizeObserver((entries) => entries.forEach(({ target }) => fit(target.closest(".widget"))));
    const fit = (card) => { if (card) card.style.gridRowEnd = `span ${Math.ceil((card.firstElementChild.offsetHeight + 18) / 4)}`; };
    const save = (list) => { setSetting({ widgets: list }); drawTray(); };
    const read = () => [...grid.children].map((c) => ({ id: c.dataset.widget, size: c.dataset.size }))
      .concat(layout().filter((w) => !WIDGETS.has(w.id))); // keep the place of a widget whose module is missing today
    const make = ({ id, size }) => {
      const w = WIDGETS.get(id);
      const card = document.createElement("div");
      card.className = "widget"; card.dataset.widget = id; card.dataset.size = size;
      card.innerHTML = `<section class="${w.bare ? "bare" : "card"}"><div class="w-tools"><span class="w-grip" title="Drag to move">${icon("grip")}</span><b>${esc(w.title)}</b><span class="spacer"></span>
          <button type="button" data-w="up" aria-label="Move ${esc(w.title)} earlier">${icon("up")}</button><button type="button" data-w="down" aria-label="Move ${esc(w.title)} later">${icon("down")}</button>
          <button type="button" data-w="size" aria-label="Change width of ${esc(w.title)}"></button><button type="button" data-w="remove" aria-label="Remove ${esc(w.title)}">${icon("close")}</button></div>
        ${w.bare ? "" : `<div class="card-head w-title"><h2>${esc(w.title)}</h2>${w.link ? `<a href="${esc(w.link)}">Open</a>` : ""}</div>`}<div class="w-body"><div class="skeleton"></div></div></section>`;
      label(card);
      sizer.observe(card.firstElementChild);
      return card;
    };
    const SIZES = { s: "Third", m: "Half", l: "Two thirds", xl: "Full width" };
    const label = (card) => { $('[data-w="size"]', card).textContent = SIZES[card.dataset.size]; };
    const drawTray = () => {
      const have = new Set([...grid.children].map((c) => c.dataset.widget));
      const spare = [...WIDGETS.values()].filter((w) => !have.has(w.id));
      tray.innerHTML = !editing ? "" : `<section class="card card-pad tray"><div class="row wrap"><b>Add a widget</b><span class="faint small">Drag cards to move them, or use the arrows.</span><span class="spacer"></span><button type="button" class="btn small" data-reset>Default layout</button></div>
        <div class="row wrap">${spare.map((w) => `<button type="button" class="chip" data-add="${esc(w.id)}">${icon(w.icon)}${esc(w.title)}</button>`).join("") || '<span class="faint small">Everything is already on the page.</span>'}</div></section>`;
    };
    const setEditing = (v) => {
      editing = v;
      grid.classList.toggle("editing", v);
      grid.querySelectorAll(".widget").forEach((c) => { c.draggable = v; });
      btn.innerHTML = v ? `${icon("check")}Done` : `${icon("edit")}Customise`;
      drawTray();
    };
    btn.addEventListener("click", () => setEditing(!editing));
    tray.addEventListener("click", (e) => {
      const id = e.target.closest("[data-add]")?.dataset.add;
      if (id) { const card = make({ id, size: WIDGETS.get(id).size }); grid.append(card); card.draggable = true; drawWidget(card); save(read()); card.scrollIntoView({ block: "center" }); }
      if (e.target.closest("[data-reset]")) { grid.replaceChildren(); save(null); fill(); setEditing(true); }
    });
    grid.addEventListener("click", (e) => {
      const what = e.target.closest("[data-w]")?.dataset.w, card = e.target.closest(".widget");
      if (!what || !card) return;
      if (what === "remove") card.remove();
      if (what === "up") card.previousElementSibling?.before(card);
      if (what === "down") card.nextElementSibling?.after(card);
      if (what === "size") { const k = Object.keys(SIZES); card.dataset.size = k[(k.indexOf(card.dataset.size) + 1) % 4]; label(card); }
      save(read());
    });
    let drag = null;
    grid.addEventListener("dragstart", (e) => { drag = editing ? e.target.closest?.(".widget") : null; if (drag) { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", drag.dataset.widget); drag.classList.add("dragging"); } });
    grid.addEventListener("dragover", (e) => {
      if (!drag) return;
      e.preventDefault();
      const over = e.target.closest(".widget");
      if (!over || over === drag) return;
      const r = over.getBoundingClientRect(), wide = over.dataset.size === "xl";
      const before = wide ? e.clientY < r.top + r.height / 2 : e.clientX < r.left + r.width / 2;
      const spot = before ? over : over.nextElementSibling;
      if (spot !== drag && spot !== drag.nextElementSibling) grid.insertBefore(drag, spot);
    });
    grid.addEventListener("drop", (e) => { if (drag) e.preventDefault(); });
    grid.addEventListener("dragend", () => { if (drag) { drag.classList.remove("dragging"); drag = null; save(read()); } });
    const fill = () => {
      const cards = layout().filter((w) => WIDGETS.has(w.id)).map(make);
      grid.replaceChildren(...cards);
      if (!cards.length) toast("Today is empty. Press Customise to add widgets.");
      return Promise.all(cards.map(drawWidget));
    };
    const drawn = fill();
    setEditing(editing);
    overview().then((o) => {
      const x = o.upcoming.find((d) => d.type === "exam");
      if (x) $("[data-exam]", el).innerHTML = `<span class="chip accent">${icon("alert")}${esc(x.code)} ${esc(x.title)} ${x.days_left === 0 ? "today" : `in ${plural(x.days_left, "day")}`}</span>`;
      renderNav(currentPage());
    }).catch(() => {});
    await Promise.race([drawn, new Promise((r) => setTimeout(r, 1500))]); // one slow widget doesn't hold up the page
    return () => sizer.disconnect();
  }

  /* ---------- Backups (Settings page) */
  const mb = (n) => (n < 1e6 ? `${Math.max(1, Math.round(n / 1e3))} KB` : `${(n / 1e6).toFixed(1)} MB`);
  async function backupNow() {
    toast("Backing up…");
    const r = await post("/api/hub/backups", {});
    toast("Backup saved");
    if ($("#backup-sec")) renderBackup($("#backup-sec"));
    return r;
  }
  function confirmDialog(title, text, yes, danger = true) {
    return new Promise((resolve) => {
      let ok = false;
      const dlg = openDialog(`<div class="sheet-body">${dialogHead(esc(title))}<p>${esc(text)}</p><div class="sheet-foot"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button type="button" class="btn ${danger ? "danger" : "primary"}" data-yes>${esc(yes)}</button></div></div>`);
      $("[data-yes]", dlg).addEventListener("click", () => { ok = true; dlg.close(); });
      dlg.addEventListener("close", () => resolve(ok));
    });
  }
  async function renderBackup(sec) {
    if (!sec) return;
    const [data, info] = await Promise.all([api("/api/hub/backups"), api("/api/hub/info")]);
    const KIND = { auto: "Automatic", manual: "Made by you", "before-restore": "Before a restore" };
    const errors = Object.entries(info.errors);
    sec.innerHTML = `<div class="card-head"><h2>Backup and restore</h2></div>
      <div class="desc">Everything you've written plus files you've added, in one zip. One is made each day the app starts and the last 7 are kept. Your original course files aren't in it. Folder: <span class="mono">${esc(data.folder)}</span></div>
      <div class="set-row"><div class="row wrap"><button type="button" class="btn primary" data-now>Back up now</button>
        <label class="btn" style="margin:0">Restore from a file<input type="file" data-file accept=".zip,application/zip" hidden></label>
        <a class="btn" href="/api/hub/export" download>Export as JSON and CSV</a></div></div>
      ${data.backups.map((b) => `<div class="set-row inline"><div><div class="lbl">${esc(relDay(parse(b.at)))}, ${esc(fmtTime(parse(b.at)))}</div><div class="hint">${KIND[b.kind]} · ${mb(b.size)}</div></div>
        <div class="row"><a class="btn small" href="/api/hub/backups/${encodeURIComponent(b.name)}" download>Download</a><button type="button" class="btn small" data-restore="${esc(b.name)}">Restore</button><button type="button" class="icon-btn sm" data-del="${esc(b.name)}" aria-label="Delete this backup">${icon("close")}</button></div></div>`).join("") || '<div class="desc">No backups yet.</div>'}
      ${errors.length ? `<div class="set-row"><div class="notice policy">${icon("alert")}<div><b>Some features didn't load:</b><br>${errors.map(([k, v]) => `${esc(k)}: ${esc(v)}`).join("<br>")}</div></div></div>` : ""}`;
    const guard = (fn) => async (e) => { try { await fn(e); } catch (err) { toast(err.message); } };
    const ask = () => confirmDialog("Restore this backup?", "Everything in Study Hub goes back to how it was in this backup. What you have now is backed up first, so you can undo it.", "Restore");
    const restored = (r) => { const n = r.skipped.length; localStorage.removeItem(LS_KEY); toast(n ? `Restored, but ${plural(n, "file")} couldn't be replaced because another program has it open. Close it and restore again.` : "Restored. Reloading…"); setTimeout(() => location.reload(), n ? 8000 : 900); };
    $("[data-now]", sec).addEventListener("click", guard(backupNow));
    sec.querySelectorAll("[data-restore]").forEach((b) => b.addEventListener("click", guard(async () => { if (await ask()) { restored(await post(`/api/hub/backups/${encodeURIComponent(b.dataset.restore)}/restore`, {})); } })));
    sec.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", guard(async () => { if (await confirmDialog("Delete this backup?", "The zip file is removed from your PC.", "Delete")) { await del(`/api/hub/backups/${encodeURIComponent(b.dataset.del)}`); renderBackup(sec); } })));
    $("[data-file]", sec).addEventListener("change", guard(async (e) => {
      const file = e.target.files[0]; e.target.value = "";
      if (!file || !(await ask())) return;
      restored(await api("/api/hub/restore", { method: "POST", headers: { "Content-Type": "application/zip" }, body: file }));
    }));
  }
  function renderFeatureSettings(el) {
    for (const s of SETTINGS) {
      const sec = document.createElement("section");
      sec.className = "card set-sec";
      sec.innerHTML = `<div class="card-head"><h2>${esc(s.title)}</h2></div><div></div>`;
      el.append(sec);
      Promise.resolve().then(() => s.render(sec.lastElementChild)).catch((e) => { console.error(e); sec.lastElementChild.innerHTML = `<div class="desc">Couldn't load: ${esc(e.message)}</div>`; });
    }
  }

  /* ---------- Start */
  async function boot() {
    settings = mergeSettings(readLocal());
    applySettings();
    await loadServerSettings();
    await loadOverview().catch(() => {});
    window.addEventListener("hashchange", () => { if (!openCapturePage()) route(); });
    if (!openCapturePage()) await route();
    refreshBadges();
  }
  // "#/capture?text=...&url=..." opens the capture box, so a bookmark or another program can use it.
  function openCapturePage() {
    if (hashPath()[0] !== "capture") return false;
    const p = new URLSearchParams(location.hash.split("?").slice(1).join("?"));
    history.replaceState(null, "", "#/today");
    route().then(() => capture({ type: p.get("type"), text: p.get("text") || "", url: p.get("url") || "" }));
    return true;
  }
  document.addEventListener("keydown", (e) => {
    const typing = e.target.closest?.("input, textarea, select, [contenteditable]");
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "k") { e.preventDefault(); if (!document.querySelector("dialog[open]")) palette(); }
    else if (e.altKey && !e.ctrlKey && !e.metaKey && e.code === "KeyC") { e.preventDefault(); if (!document.querySelector("dialog[open]")) capture(); }
    else if (e.key === "/" && !typing && !e.ctrlKey && !e.metaKey && !e.altKey && !document.querySelector("dialog[open]")) { e.preventDefault(); palette(); }
  });
  document.addEventListener("click", (e) => {
    const t = e.target.closest?.("[data-hub], .nav-head, #more");
    if (!t) return;
    if (t.id === "more") moreSheet();
    else if (t.dataset.group) setSetting({ closed: settings.closed.includes(t.dataset.group) ? settings.closed.filter((g) => g !== t.dataset.group) : [...settings.closed, t.dataset.group] });
    else if (t.dataset.hub === "palette") palette();
    else if (t.dataset.hub === "capture") capture();
  });
  window.addEventListener("error", (e) => { if (e.target?.tagName === "SCRIPT") failed.push(e.target.src); }, true);
  // Module scripts have all run (or failed) by DOMContentLoaded.
  document.addEventListener("DOMContentLoaded", boot);

  return { feature, on, emit, go, refresh: () => refresh(), refreshWidget, refreshBadges, capture, captureTo, palette, confirm: confirmDialog,
           groups: () => GROUPS, groupOf, defaultWidgets: defaultLayout, renderNavLinks, renderBackup, renderFeatureSettings, failed,
           $, esc, api, post, del, toast, icon, dialog: openDialog, dialogHead, field: fld, dateTimeInputs, readWhen,
           parse, fmtTime, fmtDay, relDay, whenText, cap, plural, num, courseChip, courseColor: cc, courses: () => state.courses,
           captureTypes: () => [...CAPTURES.values()] };
})();
window.Hub = Hub;
