/* Graph view: a small force layout on a canvas. Drag to pan or move a dot, scroll or pinch to zoom. */
const { esc, api, go } = Hub;
const KINDS = [["note", "Notes"], ["course", "Courses"], ["tag", "Tags"], ["source", "Sources"], ["assignment", "Deadlines"], ["missing", "Not written yet"]];
const shown = { note: true, course: true, tag: false, source: true, assignment: true, missing: true };
const layer = (k) => (k === "exam" || k === "topic" ? "assignment" : k);

export async function renderGraph(el, focus, onMissing) {
  const data = await api("/api/notes/graph");
  el.innerHTML = `<div class="nt-graph card"><canvas aria-label="Graph of linked notes"></canvas>
    <div class="nt-gbar">${KINDS.map(([k, l]) => `<button type="button" class="chip" data-k="${k}" aria-pressed="${shown[k]}"><i class="nt-dot" data-k="${k}"></i>${l}</button>`).join("")}
      ${focus ? `<a class="chip accent" href="#/notes?view=graph">Show everything</a>` : ""}</div>
    ${data.nodes.length ? "" : `<div class="empty nt-gempty">Link notes with [[Title]] and they show up here.</div>`}</div>`;
  const cv = el.querySelector("canvas"), g = cv.getContext("2d");
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const probe = document.createElement("i"); el.append(probe);
  const real = (c) => { probe.style.color = c; return getComputedStyle(probe).color; };
  const courseName = new Map(Hub.courses().map((c) => [c.id, c.name]));
  const colors = { tag: css("--ink-3"), source: css("--warn"), assignment: css("--bad"), missing: css("--ink-3"), note: css("--accent") };
  const colorOf = (n) => ((n.kind === "note" || n.kind === "course") && courseName.has(n.course_id) ? real(Hub.courseColor(courseName.get(n.course_id))) : colors[layer(n.kind)] || colors.note);
  data.nodes.forEach((n) => { n.color = colorOf(n); });
  const ink = css("--ink"), line = css("--ink-3"), surface = css("--surface"), font = getComputedStyle(document.body).fontFamily;
  let nodes = [], edges = [], cam = { x: 0, y: 0, k: 1 }, heat = 1, hover = null, frame = 0, W = 0, H = 0;

  function build() {
    let keep = new Set(data.nodes.filter((n) => shown[layer(n.kind)] || n.id === focus).map((n) => n.id));
    if (focus) {
      let ring = new Set([focus]);
      for (let d = 0; d < 2; d++) data.edges.forEach(([a, b]) => { if (keep.has(a) && keep.has(b)) { if (ring.has(a) && !ring.has(b)) ring = new Set([...ring, b]); else if (ring.has(b) && !ring.has(a)) ring = new Set([...ring, a]); } });
      keep = ring;
    }
    nodes = data.nodes.filter((n) => keep.has(n.id));
    const by = new Map(nodes.map((n) => [n.id, n]));
    nodes.forEach((n, i) => { n.near = new Set(); if (n.x == null) { const a = i * 2.4, r = 14 * Math.sqrt(i + 1); n.x = r * Math.cos(a); n.y = r * Math.sin(a); n.vx = n.vy = 0; } });
    edges = data.edges.filter(([a, b]) => by.has(a) && by.has(b)).map(([a, b]) => [by.get(a), by.get(b)]);
    edges.forEach(([a, b]) => { a.near.add(b); b.near.add(a); });
    nodes.forEach((n) => { n.r = (n.kind === "course" ? 8 : 4.5) + Math.min(8, Math.sqrt(n.near.size) * 1.6); });
    heat = 1;
    for (let i = 0; i < 160; i++) step();  // settle before the first paint
    fit(); draw(); wake();
  }
  function step() {
    const N = nodes.length;
    for (let i = 0; i < N; i++) {
      const a = nodes[i];
      for (let j = i + 1; j < N; j++) {
        const b = nodes[j]; let dx = a.x - b.x, dy = a.y - b.y; const d2 = dx * dx + dy * dy + 0.01;
        if (d2 > 160000) continue;
        const f = (900 * heat) / d2; dx *= f; dy *= f;
        a.vx += dx; a.vy += dy; b.vx -= dx; b.vy -= dy;
      }
      a.vx -= a.x * 0.012 * heat; a.vy -= a.y * 0.012 * heat;
    }
    edges.forEach(([a, b]) => { const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, f = ((d - 70) / d) * 0.06 * heat; a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f; });
    nodes.forEach((n) => { if (n.held) { n.vx = n.vy = 0; return; } const v = Math.hypot(n.vx, n.vy), c = v > 20 ? 20 / v : 1; n.x += n.vx * c; n.y += n.vy * c; n.vx *= 0.82; n.vy *= 0.82; });
    heat *= 0.985;
  }
  function wake() { if (!frame && heat > 0.03) frame = requestAnimationFrame(tick); }
  function tick() { frame = 0; step(); draw(); wake(); }
  function fit() {
    if (!nodes.length) return;
    const xs = nodes.map((n) => n.x), ys = nodes.map((n) => n.y), x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    cam.k = Math.min(1.6, (W - 140) / (x1 - x0 + 1), (H - 130) / (y1 - y0 + 1)); cam.k = Math.max(0.15, cam.k);
    cam.x = W / 2 - ((x0 + x1) / 2) * cam.k; cam.y = H / 2 + 12 - ((y0 + y1) / 2) * cam.k;
  }
  function draw() {
    const dpr = devicePixelRatio || 1;
    g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H); g.translate(cam.x, cam.y); g.scale(cam.k, cam.k);
    const lit = hover && new Set([hover, ...hover.near]);
    edges.forEach(([a, b]) => { g.globalAlpha = lit ? (a === hover || b === hover ? 0.9 : 0.08) : 0.35; g.strokeStyle = line; g.lineWidth = 1 / cam.k; g.beginPath(); g.moveTo(a.x, a.y); g.lineTo(b.x, b.y); g.stroke(); });
    nodes.forEach((n) => {
      g.globalAlpha = lit && !lit.has(n) ? 0.15 : 1; g.beginPath(); g.arc(n.x, n.y, n.r, 0, 7);
      if (n.kind === "missing") { g.fillStyle = surface; g.fill(); g.setLineDash([3, 3]); g.strokeStyle = n.color; g.lineWidth = 1.5; g.stroke(); g.setLineDash([]); } else { g.fillStyle = n.color; g.fill(); }
      if (n.id === focus) { g.strokeStyle = ink; g.lineWidth = 2; g.stroke(); }
    });
    g.font = `${12 / cam.k}px ${font}`; g.textAlign = "center"; g.lineJoin = "round";
    nodes.forEach((n) => {
      if (!(lit ? lit.has(n) : cam.k > 0.7 || n.near.size > 3 || n.kind === "course")) return;
      const t = n.label.length > 34 ? n.label.slice(0, 32) + "…" : n.label;
      g.globalAlpha = 1; g.strokeStyle = surface; g.lineWidth = 4 / cam.k; g.strokeText(t, n.x, n.y + n.r + 13 / cam.k); g.fillStyle = ink; g.fillText(t, n.x, n.y + n.r + 13 / cam.k);
    });
    g.globalAlpha = 1;
  }
  const at = (e) => { const r = cv.getBoundingClientRect(), s = r.width / W || 1; return { x: (e.clientX - r.left) / s, y: (e.clientY - r.top) / s }; };
  const hit = (p) => { const x = (p.x - cam.x) / cam.k, y = (p.y - cam.y) / cam.k; return nodes.findLast((n) => Math.hypot(n.x - x, n.y - y) < n.r + 6 / cam.k); };
  const zoom = (p, f) => { const k = Math.min(5, Math.max(0.1, cam.k * f)); cam.x = p.x - ((p.x - cam.x) * k) / cam.k; cam.y = p.y - ((p.y - cam.y) * k) / cam.k; cam.k = k; draw(); };
  const fingers = new Map(); let drag = null;
  cv.addEventListener("wheel", (e) => { e.preventDefault(); zoom(at(e), Math.exp(-e.deltaY * 0.0015)); }, { passive: false });
  cv.addEventListener("pointerdown", (e) => { cv.setPointerCapture(e.pointerId); const p = at(e); fingers.set(e.pointerId, p); drag = { p, start: p, n: hit(p), moved: false }; });
  cv.addEventListener("pointermove", (e) => {
    const p = at(e);
    if (fingers.size === 2 && fingers.has(e.pointerId)) {
      const other = [...fingers].find(([id]) => id !== e.pointerId)[1], was = fingers.get(e.pointerId);
      const d0 = Math.hypot(was.x - other.x, was.y - other.y), d1 = Math.hypot(p.x - other.x, p.y - other.y);
      fingers.set(e.pointerId, p); drag = null; if (d0) zoom({ x: (p.x + other.x) / 2, y: (p.y + other.y) / 2 }, d1 / d0); return;
    }
    if (!drag) { const n = hit(p) || null; if (n !== hover) { hover = n; cv.style.cursor = n ? "pointer" : "grab"; draw(); } return; }
    if (Math.hypot(p.x - drag.start.x, p.y - drag.start.y) > 5) drag.moved = true;
    if (!drag.moved) return;
    if (drag.n) { drag.n.held = true; drag.n.x += (p.x - drag.p.x) / cam.k; drag.n.y += (p.y - drag.p.y) / cam.k; heat = Math.max(heat, 0.3); wake(); } else { cam.x += p.x - drag.p.x; cam.y += p.y - drag.p.y; draw(); }
    drag.p = p; fingers.set(e.pointerId, p);
  });
  const up = (e) => { fingers.delete(e.pointerId); if (drag?.n) { drag.n.held = false; if (!drag.moved && e.type === "pointerup") open(drag.n); } drag = null; };
  cv.addEventListener("pointerup", up); cv.addEventListener("pointercancel", up);
  function open(n) {
    const id = n.id.slice(n.id.indexOf(":") + 1);
    if (n.kind === "note") go(`#/notes?id=${id}`);
    else if (n.kind === "tag") go(`#/notes?tag=${encodeURIComponent(id)}`);
    else if (n.kind === "course") go(`#/notes?course=${id}`);
    else if (n.kind === "source") window.open(`/files/${id}`, "_blank", "noopener");
    else if (n.kind === "missing") onMissing(n.label);
    else go("#/tracker");
  }
  el.querySelectorAll("button[data-k]").forEach((b) => b.addEventListener("click", () => { shown[b.dataset.k] = !shown[b.dataset.k]; b.setAttribute("aria-pressed", shown[b.dataset.k]); build(); }));
  const size = new ResizeObserver(() => { const first = !W; W = cv.clientWidth; H = cv.clientHeight; const d = devicePixelRatio || 1; cv.width = W * d; cv.height = H * d; if (first) build(); else { fit(); draw(); } });
  size.observe(cv);
  return () => { cancelAnimationFrame(frame); size.disconnect(); };
}
