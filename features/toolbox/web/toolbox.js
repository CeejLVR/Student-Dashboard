// Toolbox page: nine calculators that update as you type. All maths is in calc.js.
import "./calc.js";
import "./mips.js";
const T = globalThis.ToolCalc;
const { esc, api, post, toast, $ } = Hub;

const kv = (rows) => `<div class="tb-kv">${rows.filter(Boolean).map(([k, v, note]) => `<div><span>${esc(k)}</span>
  <b class="mono" data-copy="${esc(v)}" title="Copy">${esc(v)}</b>${note ? `<small>${esc(note)}</small>` : ""}</div>`).join("")}</div>`;
const inp = (name, label, value, ph = "") => `<label class="fld"><span>${esc(label)}</span><input class="input mono" name="${name}" value="${esc(value)}"
  placeholder="${esc(ph)}" autocomplete="off" autocapitalize="off" spellcheck="false"></label>`;
const sel = (name, label, options, value) => `<label class="fld"><span>${esc(label)}</span><select class="input" name="${name}">${options.map((o) => {
  const [v, t] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(v)}" ${String(v) === String(value) ? "selected" : ""}>${esc(t)}</option>`; }).join("")}</select></label>`;
const card = (id, title, form, sub = "") => `<section class="card card-pad tb-card" data-tool="${id}"><h2>${title}</h2>${sub ? `<p class="small muted">${sub}</p>` : ""}
  <form class="tb-form" autocomplete="off">${form}</form><div class="tb-out" aria-live="polite"></div></section>`;
const bad = (e) => `<div class="notice">${esc(e.message)}</div>`;
const eng = (v, u, d = 4) => T.fmtEng(v, d, u);
const memory = {};                                            // what was typed survives switching tabs

/* Wire a card: recompute on every keystroke, show errors in place. */
function live(el, id, compute, after) {
  const root = $(`[data-tool="${id}"]`, el), form = $("form", root), out = $(".tb-out", root);
  const saved = memory[id] || {};
  for (const f of form.elements) if (f.name && f.name in saved) f.type === "checkbox" ? (f.checked = saved[f.name]) : (f.value = saved[f.name]);
  const run = () => {
    const v = {};
    for (const f of form.elements) if (f.name) v[f.name] = f.type === "checkbox" ? f.checked : f.value.trim();
    memory[id] = v;
    try { out.innerHTML = compute(v, form); after?.(out, v, form, run); } catch (e) { out.innerHTML = bad(e); }
  };
  form.addEventListener("input", run);
  form.addEventListener("submit", (e) => e.preventDefault());
  run();
  return { form, run, out };
}
const val = (s, name) => { if (!s) throw new Error(`Enter ${name}`); return T.parseEng(s); };
const opt = (s) => (s ? T.parseEng(s) : null);

/* ---------- Calculator */
const vars = {};
let deg = localStorage.getItem("toolbox.deg") !== "0", mode = localStorage.getItem("toolbox.mode") || "rect";
const showValue = (z) => T.fmtComplex(z, mode === "polar" ? "polar" : "rect", mode === "eng" ? (x) => T.fmtEng(x, 6) : T.fmtNum);
async function calculator(el) {
  el.innerHTML = `<section class="card card-pad"><form id="calc" class="tb-calc"><input class="input mono" name="x" aria-label="Expression" placeholder="10k || 4.7k, sqrt(3+4j), 120∠30 / (50+20j)" autocomplete="off" autocapitalize="off" spellcheck="false">
      <button class="btn primary">=</button></form>
    <div class="row wrap tb-opts"><div class="seg" id="deg"><button type="button" data-v="1" aria-pressed="${deg}">Deg</button><button type="button" data-v="0" aria-pressed="${!deg}">Rad</button></div>
      <div class="seg" id="mode">${[["rect", "a + bj"], ["polar", "Polar"], ["eng", "k, M, µ"]].map(([v, t]) => `<button type="button" data-v="${v}" aria-pressed="${mode === v}">${t}</button>`).join("")}</div></div>
    <div class="tb-preview mono" aria-live="polite"></div>
    <div class="tb-keys">${["7", "8", "9", "/", "sin(", "(", ")", "4", "5", "6", "*", "cos(", "^", "sqrt(", "1", "2", "3", "-", "tan(", "||", "∠", "0", ".", "ans", "+", "pi", "ln(", "j"].map((k) => `<button type="button" class="btn" data-k="${k}">${esc(k.replace("(", k.length > 1 ? "" : "(")).replace("*", "×").replace("/", "÷")}</button>`).join("")}</div>
    <details class="small muted"><summary>What it understands</summary><p>Prefixes attached to a number (4.7k, 100n, 4k7), <b>||</b> for parallel, <b>∠</b> or <b>@</b> for a phasor in degrees, <b>j</b> for complex, x = 5 to store a variable, <b>ans</b> for the last answer, 0x and 0b numbers, 5!, 20%, 10 % 3 (remainder).
      Functions: sin cos tan asin acos atan atan2 sinh cosh tanh exp ln log(x) log(x, base) log2 sqrt cbrt abs arg re im conj floor ceil round min max mean std nCr nPr gcd lcm mod hypot db fromdb. Constants: pi e c0 qe kB hP eps0 mu0 g0 NA. Note that 5m means 0.005, so write 5*m for a variable called m.</p></details></section>
    <section class="card card-pad"><div class="row"><h2>History</h2><span class="spacer"></span><button class="btn small" id="clear">Clear</button></div><div id="hist" class="tb-hist"></div></section>`;
  const input = $("#calc input", el), prev = $(".tb-preview", el);
  let items = [];
  const drawHist = () => { $("#hist", el).innerHTML = items.length ? items.map((h) => `<button type="button" data-e="${esc(h.expression)}"><span class="mono muted">${esc(h.expression)}</span><b class="mono">${esc(h.result)}</b></button>`).join("") : `<p class="muted small">Answers you work out show up here, on every device.</p>`; };
  const preview = () => { if (!input.value.trim()) { prev.textContent = ""; return; } try { prev.textContent = `= ${showValue(T.evaluate(input.value, { deg, vars }).value)}`; prev.classList.remove("err"); } catch (e) { prev.textContent = e.message; prev.classList.add("err"); } };
  const pick = (id, fn) => $(id, el).addEventListener("click", (e) => { const b = e.target.closest("[data-v]"); if (!b) return; fn(b.dataset.v); $(id, el).querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b)); preview(); });
  pick("#deg", (v) => { deg = v === "1"; localStorage.setItem("toolbox.deg", v); });
  pick("#mode", (v) => { mode = v; localStorage.setItem("toolbox.mode", v); });
  input.addEventListener("input", preview);
  $("#calc", el).addEventListener("submit", async (e) => {
    e.preventDefault();
    const expression = input.value.trim();
    let r;
    try { r = T.evaluate(expression, { deg, vars }); } catch (x) { prev.textContent = x.message; prev.classList.add("err"); return; }
    vars.ans = r.value; if (r.name) vars[r.name] = r.value;
    const h = { expression, result: showValue(r.value) };
    items.unshift(h); drawHist(); input.value = ""; prev.textContent = `${r.name ? `${r.name} ` : ""}= ${h.result}`; prev.classList.remove("err");
    try { await post("/api/toolbox/history", h); } catch (x) { toast(x.message); }
  });
  $(".tb-keys", el).addEventListener("click", (e) => {
    const k = e.target.closest("[data-k]")?.dataset.k; if (!k) return;
    const at = input.selectionStart ?? input.value.length; input.setRangeText(k, at, input.selectionEnd ?? at, "end"); preview();
    if (matchMedia("(pointer: fine)").matches) input.focus();
  });
  $("#hist", el).addEventListener("click", (e) => { const b = e.target.closest("[data-e]"); if (b) { input.value = b.dataset.e; input.focus(); preview(); } });
  $("#clear", el).addEventListener("click", async () => { if (!items.length || !confirm("Clear the calculator history?")) return; await Hub.del("/api/toolbox/history"); items = []; drawHist(); });
  if (matchMedia("(pointer: fine)").matches) input.focus();
  items = (await api("/api/toolbox/history")).items; drawHist();
}

/* ---------- Numbers */
const bitGrid = (bin) => `<div class="tb-bits" role="group" aria-label="Bits, tap to flip">${[...bin].map((b, i) => `<button type="button" data-bit="${bin.length - 1 - i}" class="${b === "1" ? "on" : ""}" title="Bit ${bin.length - 1 - i}">${b}</button>`).join("")}</div>`;
const viewRows = (v) => [["Unsigned", v.unsigned], ["Signed (two's complement)", v.signed], ["Hex", `0x${v.hex}`], ["Binary", v.binGrouped], ["Octal", v.oct], ["Inverted (one's complement)", v.onesComplement], ["Negated", v.negated], v.width % 8 === 0 && ["ASCII", v.ascii]];
const auto = (s) => (/^-?0x/i.test(s) ? 16 : /^-?0b/i.test(s) ? 2 : /^-?0o/i.test(s) ? 8 : 10);
function numbers(el) {
  const widths = [4, 8, 12, 16, 24, 32, 64];
  el.innerHTML = card("base", "Number bases and two's complement", inp("x", "Number", "-42") + sel("base", "Typed in", [[10, "Decimal"], [2, "Binary"], [16, "Hex"], [8, "Octal"]], 10) + sel("w", "Width", widths, 8), "Tap a bit to flip it.")
    + card("alu", "ALU: arithmetic, shifts and flags", inp("a", "A", "127") + sel("op", "Operation", [["add", "A + B"], ["sub", "A - B"], ["and", "A AND B"], ["or", "A OR B"], ["xor", "A XOR B"], ["nor", "A NOR B"], ["not", "NOT A"], ["shl", "A << B"], ["shr", "A >> B (logical)"], ["sar", "A >> B (arithmetic)"]], "add") + inp("b", "B", "1") + sel("w", "Width", widths, 8), "Accepts decimal, 0x and 0b.");
  live(el, "base", (v) => {
    const w = +v.w, r = T.wordViews(T.parseBase(v.x, auto(v.x) === 10 ? +v.base : auto(v.x)), w);
    return (r.fits ? "" : `<div class="notice">That doesn't fit in ${w} bits, so the top bits were dropped.</div>`) + bitGrid(r.bin) + kv(viewRows(r));
  }, (out, v, form, run) => out.querySelector(".tb-bits")?.addEventListener("click", (e) => {
    const bit = e.target.closest("[data-bit]")?.dataset.bit; if (bit == null) return;
    const raw = T.wordViews(T.parseBase(v.x, auto(v.x) === 10 ? +v.base : auto(v.x)), +v.w).raw ^ 1n << BigInt(bit);
    form.x.value = +v.base === 10 ? T.wordViews(raw, +v.w).signed : raw.toString(+v.base); run();
  }));
  live(el, "alu", (v) => {
    const w = +v.w, a = T.parseBase(v.a, auto(v.a)), b = v.op === "not" ? 0n : T.parseBase(v.b, auto(v.b)), r = T.alu(v.op, a, b, w), x = T.wordViews(r.raw, w);
    const cut = !T.wordViews(a, w).fits || !T.wordViews(b, w).fits;
    return (cut ? `<div class="notice">An input doesn't fit in ${w} bits, so its top bits were dropped.</div>` : "") + kv([["Result", x.signed, x.signed === x.unsigned ? "" : `${x.unsigned} unsigned`], ["Hex", `0x${x.hex}`], ["Binary", x.binGrouped]])
      + `<div class="row wrap">${[["Zero", r.zero], ["Negative", r.negative], ["Carry", r.carry], ["Overflow", r.overflow]].filter((f) => f[1] !== null).map(([n, f]) => `<span class="chip ${f ? "accent" : ""}">${n} ${f}</span>`).join("")}</div>`
      + (v.op === "sub" ? `<p class="small muted">Carry 1 on a subtract means no borrow.</p>` : "");
  });
}

/* ---------- Floating point */
function floats(el) {
  el.innerHTML = card("float", "IEEE 754 floating point", inp("x", "Decimal, fraction, or bits as 0x / 0b", "-6.625") + sel("f", "Format", [["single", "Single, 32-bit"], ["double", "Double, 64-bit"], ["half", "Half, 16-bit"], ["bfloat", "bfloat16"], ["custom", "Custom"]], "single") + `<div class="tb-custom">${inp("e", "Exponent bits", "4")}${inp("m", "Fraction bits", "3")}</div>`, "Rounds the exact decimal you type, half to even. Custom sizes handle the small formats exams use.");
  live(el, "float", (v, form) => {
    $(".tb-custom", form).hidden = v.f !== "custom";
    const fmt = v.f === "custom" ? { e: +v.e, m: +v.m } : T.FLOATS[v.f], bitsIn = /^0[xb]/i.test(v.x);
    const r = bitsIn ? T.decodeFloat(T.parseBase(v.x, auto(v.x)), fmt) : T.floatFromText(v.x, fmt);
    const exact = r.exact.length > 160 ? `${r.exact.slice(0, 160)}… (${r.exact.length} characters)` : r.exact;
    return `<div class="tb-float mono"><span class="s" title="Sign">${r.sign}</span><span class="e" title="Exponent">${r.expBits}</span><span class="f" title="Fraction">${r.fracBits}</span></div>
      <div class="row wrap small tb-legend"><span class="s">Sign</span><span class="e">Exponent</span><span class="f">Fraction</span></div>` + kv([["Hex", `0x${r.hex}`], ["Kind", r.kind],
      ["Exponent", r.exponent === null ? `${r.biased} stored` : `${r.exponent}`, r.exponent === null ? "" : r.kind === "subnormal" ? `stored 0, subnormals use 1 - ${r.bias}` : `stored ${r.biased}, minus bias ${r.bias}`],
      r.significand && ["Significand", r.significand.length > 60 ? `${r.significand.slice(0, 60)}…` : r.significand], ["Shortest decimal", r.shortest], ["Exact stored value", exact],
      r.isExact !== undefined && ["Rounding", r.isExact ? "Exact" : r.relError === Infinity ? "Overflowed" : `${(r.relError * 100).toPrecision(3)}% off`]]);
  });
}

/* ---------- Logic */
function logic(el) {
  el.innerHTML = card("logic", "Truth table, K-map and simplifier", `<div class="tb-wide">${inp("x", "Expression", "A'B + AB' + AB", "AB + C'D or (A xor B) & !C")}</div>` + `<div class="tb-or">or list the minterms</div>` + inp("m", "Minterms", "", "0, 1, 5, 7") + inp("d", "Don't cares", "", "2, 6") + sel("n", "Variables", [2, 3, 4, 5, 6], 4), "NOT is ' or !, AND is AB or &, OR is +, XOR is ^. Tap a K-map cell to cycle 0, 1, X.")
    + card("same", "Are two expressions the same?", inp("a", "First", "(A+B)'") + inp("b", "Second", "A'B'"));
  live(el, "logic", (v, form) => {
    const list = (s) => s.split(/[\s,]+/).filter(Boolean).map((x) => { if (!/^\d+$/.test(x)) throw new Error(`"${x}" is not a minterm number`); return +x; });
    let names, on, dc = [];
    if (v.m || v.d) { names = [..."ABCDEF"].slice(0, +v.n); on = list(v.m); dc = list(v.d).filter((x) => !on.includes(x)); }
    else { const p = T.parseBool(v.x); names = p.vars; if (!names.length) return kv([["Result", String(p.fn({}))]]); if (names.length > 6) throw new Error("Up to 6 variables"); on = T.truthTable(p).flatMap((b, i) => (b ? [i] : [])); }
    const r = T.analyzeLogic(names, on, dc), n = names.length, km = T.kmap(n), hue = (i) => `hsl(${(i * 67 + 210) % 360} 75% 55%)`;
    const state = (m) => (r.on.includes(m) ? "1" : r.dc.includes(m) ? "X" : "0"), bits = (x, w) => (w ? x.toString(2).padStart(w, "0") : "");
    form.dataset.vars = names.join(","); form.dataset.on = r.on.join(","); form.dataset.dc = r.dc.join(",");
    const map = km ? `<div class="tb-kmaps">${km.maps.map((g, k) => `<div><div class="small muted">${km.extra ? `${names.slice(0, km.extra).join("")} = ${bits(k, km.extra)}` : ""}</div><table class="tb-kmap mono"><tr><th>${esc(names.slice(km.extra, km.extra + km.rowBits).join(""))} \\ ${esc(names.slice(km.extra + km.rowBits).join(""))}</th>${km.cols.map((c) => `<th>${bits(c, km.colBits)}</th>`).join("")}</tr>
      ${g.map((row, i) => `<tr><th>${bits(km.rows[i], km.rowBits)}</th>${row.map((m) => `<td><button type="button" data-m="${m}" class="v${state(m)}" title="Minterm ${m}">${state(m)}<i>${m}</i><span>${r.sopTerms.map((t, q) => (T.covers(t, m) ? `<em style="background:${hue(q)}"></em>` : "")).join("")}</span></button></td>`).join("")}</tr>`).join("")}</table></div>`).join("")}</div>` : "";
    return kv([["Simplest sum of products", r.sop], ["Simplest product of sums", r.pos], ["Minterms", `Σm(${r.on.join(", ")})${r.dc.length ? ` + d(${r.dc.join(", ")})` : ""}`], ["Maxterms", `ΠM(${r.off.join(", ")})`]])
      + (r.minimal ? "" : `<div class="notice">Correct, but may not be the very shortest form.</div>`)
      + `<div class="row wrap">${r.sopTerms.map((t, i) => `<span class="chip"><i class="dot" style="background:${hue(i)}"></i>${esc(T.termText(t, names))}${r.essential.includes(t) ? " essential" : ""}</span>`).join("")}</div>${map}
      <details ${n <= 3 ? "open" : ""}><summary>Truth table (${1 << n} rows)</summary><div class="tb-scroll"><table class="tb-table mono"><tr><th>#</th>${names.map((x) => `<th>${esc(x)}</th>`).join("")}<th>F</th></tr>${Array.from({ length: 1 << n }, (_, m) => `<tr class="${state(m) === "1" ? "on" : ""}"><td class="faint">${m}</td>${names.map((_, k) => `<td>${m >> (n - 1 - k) & 1}</td>`).join("")}<td><b>${state(m)}</b></td></tr>`).join("")}</table></div></details>`;
  }, (out, v, form, run) => out.querySelector(".tb-kmaps")?.addEventListener("click", (e) => {
    const m = e.target.closest("[data-m]")?.dataset.m; if (m == null) return;
    const on = new Set(form.dataset.on.split(",").filter(Boolean)), dc = new Set(form.dataset.dc.split(",").filter(Boolean));
    if (on.has(m)) { on.delete(m); dc.add(m); } else if (dc.has(m)) dc.delete(m); else on.add(m);
    const s = (x) => [...x].sort((a, b) => a - b).join(", ");
    // Editing the map switches to minterm input, where variables are named A to F.
    form.n.value = form.dataset.vars.split(",").length; form.m.value = s(on); form.d.value = s(dc);
    if (!on.size && !dc.size) { form.x.value = "0 & (" + form.dataset.vars.split(",").join("+") + ")"; }
    run();
  }));
  live(el, "same", (v) => { const r = T.compareLogic(v.a, v.b); return r.equal ? `<div class="notice info">Yes, they match for every input.</div>` : `<div class="notice">No. At ${esc(r.input)} the first gives ${r.a} and the second gives ${r.b}.</div>`; });
}

/* ---------- Circuits */
function circuits(el) {
  el.innerHTML = `<div class="grid2 tb-two">${[
    card("ohm", "Ohm's law and power", inp("v", "Voltage (V)", "12") + inp("i", "Current (A)", "") + inp("r", "Resistance (Ω)", "4.7k") + inp("p", "Power (W)", ""), "Fill in any two."),
    card("div", "Voltage divider", inp("vin", "Vin", "5") + inp("r1", "R1 (top)", "10k") + inp("r2", "R2 (bottom)", "20k") + inp("load", "Load, optional", "")),
    card("pair", "Pick divider resistors", inp("vin", "Vin", "5") + inp("vout", "Wanted Vout", "3.3") + sel("s", "Series", ["E12", "E24", "E96"], "E24")),
    card("led", "LED resistor", inp("vs", "Supply (V)", "5") + inp("vf", "LED voltage", "2") + inp("i", "Current", "15m") + inp("n", "LEDs in series", "1")),
    card("rc", "RC and RL", sel("k", "Circuit", [["rc", "RC"], ["rl", "RL"]], "rc") + inp("r", "R", "10k") + inp("x", "C or L", "100n") + inp("vf", "Step to (V), RC", "5") + inp("t", "Time after step", "1m")),
    card("rlc", "RLC resonance", sel("k", "Circuit", [["series", "Series"], ["parallel", "Parallel"]], "series") + inp("r", "R", "10") + inp("l", "L", "1m") + inp("c", "C", "100n")),
    card("z", "Reactance", inp("f", "Frequency", "60") + inp("l", "L, optional", "10m") + inp("c", "C, optional", "10u")),
    card("555", "555 timer (astable)", inp("r1", "R1", "1k") + inp("r2", "R2", "10k") + inp("c", "C", "10u")),
    card("op", "Op-amp gain", sel("k", "Type", [["inverting", "Inverting"], ["non", "Non-inverting"]], "inverting") + inp("rf", "Rf", "100k") + inp("rin", "Rin", "10k")),
  ].join("")}</div><p class="small muted">Values take prefixes: 4.7k, 4k7, 100n, 2M (mega), 5m (milli). For larger networks use the calculator, for example 1k + 2.2k || 4.7k.</p>`;
  live(el, "ohm", (v) => { const r = T.ohmsLaw({ v: opt(v.v), i: opt(v.i), r: opt(v.r), p: opt(v.p) }); return kv([["V", eng(r.v, "V")], ["I", eng(r.i, "A")], ["R", eng(r.r, "Ω")], ["P", eng(r.p, "W")]]); });
  live(el, "div", (v) => { const r = T.divider({ vin: val(v.vin, "Vin"), r1: val(v.r1, "R1"), r2: val(v.r2, "R2"), load: opt(v.load) }); return kv([["Vout", eng(r.vout, "V")], ["Current from Vin", eng(r.current, "A")], ["Total power", eng(r.power, "W")], ["Output resistance", eng(r.rth, "Ω")]]); });
  live(el, "pair", (v) => `<table class="tb-table mono"><tr><th>R1</th><th>R2</th><th>Vout</th><th>Error</th></tr>${T.dividerPairs(val(v.vin, "Vin"), val(v.vout, "Vout"), v.s).map((p) => `<tr><td>${eng(p.r1, "")}</td><td>${eng(p.r2, "")}</td><td>${T.fmtNum(p.vout, 4)}</td><td>${p.errorPct.toFixed(2)}%</td></tr>`).join("")}</table>`);
  live(el, "led", (v) => { const r = T.ledResistor({ vs: val(v.vs, "supply"), vf: val(v.vf, "LED voltage"), i: val(v.i, "current"), count: +v.n || 1 }); return kv([["Exact", eng(r.r, "Ω")], ["Use (E12)", eng(r.standard, "Ω")], ["Actual current", eng(r.current, "A")], ["Resistor power", eng(r.power, "W")]]); });
  live(el, "rc", (v) => { const r = val(v.r, "R"), x = val(v.x, "C or L"), t = opt(v.t), vf = opt(v.vf), q = v.k === "rc" ? T.rc({ r, c: x, vf, t }) : T.rl({ r, l: x }); return kv([["Time constant", eng(q.tau, "s")], ["Settled (5 tau)", eng(q.settle, "s")], ["Cutoff frequency", eng(q.fc, "Hz")], q.vt != null && [`Vc at ${eng(t, "s")}`, eng(q.vt, "V"), "starting from 0 V"]]); });
  live(el, "rlc", (v) => { const r = T.rlc({ r: val(v.r, "R"), l: val(v.l, "L"), c: val(v.c, "C"), kind: v.k }); return kv([["Resonance", eng(r.f0, "Hz"), `${eng(r.w0, "rad/s")}`], ["Response", r.damping], ["Q", T.fmtNum(r.q, 4)], ["Damping ratio", T.fmtNum(r.zeta, 4)], ["Bandwidth", eng(r.bandwidth, "Hz")], r.fd && ["Ringing at", eng(r.fd, "Hz")]]); });
  live(el, "z", (v) => { const r = T.reactance({ f: val(v.f, "frequency"), l: opt(v.l), c: opt(v.c) }); return kv([r.xl != null && ["Inductor, +j", eng(r.xl, "Ω")], r.xc != null && ["Capacitor, -j", eng(r.xc, "Ω")]]); });
  live(el, "555", (v) => { const r = T.timer555({ r1: val(v.r1, "R1"), r2: val(v.r2, "R2"), c: val(v.c, "C") }); return kv([["Frequency", eng(r.freq, "Hz")], ["Duty cycle", `${r.duty.toFixed(1)}%`], ["High", eng(r.high, "s")], ["Low", eng(r.low, "s")]]); });
  live(el, "op", (v) => { const r = T.opamp({ kind: v.k, rf: val(v.rf, "Rf"), rin: val(v.rin, "Rin") }); return kv([["Gain", T.fmtNum(r.gain, 5)], ["In dB", `${r.db.toFixed(2)} dB`]]); });
}

/* ---------- Resistors */
const HEX = { black: "#1a1a1a", brown: "#7b4a21", red: "#d3302f", orange: "#f0812a", yellow: "#f3cf2e", green: "#2f9e4f", blue: "#2f6fd6", violet: "#8447c2", grey: "#8a8f98", white: "#f5f5f5", gold: "#c9a227", silver: "#c0c4ca" };
function resistors(el) {
  const names = (list) => list.map((c) => [c, c[0].toUpperCase() + c.slice(1)]), digits = names(T.COLORS), mult = names([...T.COLORS, "gold", "silver"]), tol = Object.entries(T.TOL).map(([c, t]) => [c, `${c[0].toUpperCase() + c.slice(1)} ±${t}%`]);
  el.innerHTML = card("bands", "Colour bands to value", sel("n", "Bands", [4, 5, 6], 4) + sel("b1", "1st", digits, "yellow") + sel("b2", "2nd", digits, "violet") + `<div class="tb-b3">${sel("b3", "3rd", digits, "black")}</div>` + sel("mu", "Multiplier", mult, "red") + sel("to", "Tolerance", tol, "gold") + `<div class="tb-b6">${sel("pp", "Temp. coefficient", Object.entries(T.TEMPCO).map(([c, p]) => [c, `${c[0].toUpperCase() + c.slice(1)} ${p} ppm`]), "brown")}</div>`)
    + card("value", "Value to colour bands", inp("r", "Resistance", "4.7k") + sel("n", "Bands", [4, 5], 4))
    + card("code", "Printed codes", inp("s", "SMD resistor", "103", "103, 4R7, 01C") + inp("c", "Capacitor", "104", "104, 472K"));
  const draw = (b) => `<div class="tb-res" role="img" aria-label="${b.join(", ")}">${b.map((c) => `<i style="background:${HEX[c]}"></i>`).join("")}</div>`;
  live(el, "bands", (v, form) => {
    $(".tb-b3", form).hidden = v.n === "4"; $(".tb-b6", form).hidden = v.n !== "6";
    const b = [v.b1, v.b2, ...(v.n === "4" ? [] : [v.b3]), v.mu, v.to, ...(v.n === "6" ? [v.pp] : [])], r = T.bandsToValue(b);
    return draw(b) + kv([["Resistance", `${eng(r.ohms, "Ω")} ±${r.tol}%`], ["Range", `${eng(r.min, "Ω", 5)} to ${eng(r.max, "Ω", 5)}`], r.ppm != null && ["Temperature coefficient", `${r.ppm} ppm/K`]]);
  });
  live(el, "value", (v) => { const x = val(v.r, "a resistance"), r = T.valueToBands(x, +v.n); return draw(r.bands) + kv([["Bands", r.bands.join(", ")], !r.exact && ["Shown value", eng(r.ohms, "Ω"), `${v.n} bands can't show ${eng(x, "Ω", 6)} exactly`], ...["E12", "E24", "E96"].map((s) => { const q = T.nearestStandard(x, s); return [`Nearest ${s}`, eng(q.value, "Ω"), `${q.errorPct >= 0 ? "+" : ""}${q.errorPct.toFixed(2)}%`]; })]); });
  live(el, "code", (v) => { const out = []; if (v.s) { const r = T.smdCode(v.s); out.push(["Resistor", eng(r.ohms, "Ω"), r.kind]); } if (v.c) { const c = T.capCode(v.c); out.push(["Capacitor", eng(c.farads, "F"), c.tol || ""]); } return kv(out); });
}

/* ---------- Cache and performance */
function cache(el) {
  el.innerHTML = card("cache", "Cache addresses and hit or miss trace", inp("a", "Address bits", "32") + inp("s", "Cache size (bytes, 32K works)", "32") + inp("b", "Block size (bytes)", "4") + inp("w", "Ways, 0 = fully associative", "1") + sel("p", "Replacement", ["LRU", "FIFO"], "LRU") + sel("u", "Addresses are", [["1", "Byte addresses"], ["4", "Word addresses (×4)"]], "4") + `<label class="fld tb-wide"><span>Address sequence</span><textarea class="input mono" name="seq" rows="2">22, 26, 22, 26, 16, 3, 16, 18, 16</textarea></label>`)
    + `<div class="grid2 tb-two">${card("amat", "Average memory access time", inp("h1", "L1 hit time", "1") + inp("m1", "L1 miss rate %", "5") + inp("h2", "L2 hit time, optional", "10") + inp("m2", "L2 miss rate % (local)", "20") + inp("mem", "Memory time", "100"))}${card("amdahl", "Amdahl's law", inp("f", "Part that gets faster %", "80") + inp("s", "Speedup of that part", "4"))}${card("cpu", "CPU time", inp("i", "Instructions", "1G") + inp("c", "CPI", "2") + inp("f", "Clock (Hz)", "4G"))}</div>`;
  const size = (s) => { const m = /^(\d+)\s*([kmg]?)i?b?$/i.exec(s); if (!m) throw new Error("Sizes look like 64, 32K or 1M"); return +m[1] * 1024 ** " kmg".indexOf((m[2] || " ").toLowerCase()); };
  live(el, "cache", (v) => {
    const cfg = { addrBits: +v.a, size: size(v.s), block: size(v.b), ways: +v.w }, L = T.cacheLayout(cfg), hex = (x) => `0x${x.toString(16).toUpperCase()}`;
    const seq = v.seq.split(/[\s,]+/).filter(Boolean).map((x) => T.parseBase(x, auto(x)) * BigInt(v.u));
    if (seq.length > 500) throw new Error("Up to 500 addresses");
    const s = T.cacheSim(cfg, seq, v.p);
    return `<div class="tb-float mono"><span class="s">Tag ${L.tag}</span><span class="e">Index ${L.index}</span><span class="f">Offset ${L.offset}</span></div>` + kv([["Sets", String(L.sets)], ["Total storage", `${L.totalBits} bits`, `data plus ${L.overheadBits} tag and valid bits`], seq.length && ["Hit rate", `${s.hits} of ${seq.length} (${(s.hitRate * 100).toFixed(1)}%)`]])
      + (seq.length ? `<div class="tb-scroll"><table class="tb-table mono"><tr><th>Address</th><th>Tag</th><th>Index</th><th>Offset</th><th>Result</th></tr>${s.steps.map((x) => `<tr><td>${hex(x.addr)}</td><td>${hex(x.tag)}</td><td>${x.index}</td><td>${x.offset}</td><td>${x.hit ? `<span class="chip good">Hit</span>` : `<span class="chip bad">Miss</span> <span class="small muted">${x.why}${x.evicted != null ? `, evicts tag ${hex(x.evicted)}` : ""}</span>`}</td></tr>`).join("")}</table></div>` : "");
  });
  live(el, "amat", (v) => { const lv = [{ hit: val(v.h1, "L1 hit time"), missRate: val(v.m1, "L1 miss rate") / 100 }]; if (v.h2) lv.push({ hit: T.parseEng(v.h2), missRate: val(v.m2, "L2 miss rate") / 100 }); return kv([["AMAT", T.fmtNum(T.amat(lv, val(v.mem, "memory time")), 6), "same unit as the times you typed"]]); });
  live(el, "amdahl", (v) => { const r = T.amdahl(val(v.f, "the fraction") / 100, val(v.s, "the speedup")); return kv([["Overall speedup", `${T.fmtNum(r.overall, 5)}×`], ["Best possible", r.limit === Infinity ? "No limit" : `${T.fmtNum(r.limit, 5)}×`]]); });
  live(el, "cpu", (v) => { const r = T.cpuTime({ instructions: val(v.i, "instructions"), cpi: val(v.c, "CPI"), hz: val(v.f, "clock") }); return kv([["Time", eng(r.seconds, "s")], ["Cycles", eng(r.cycles, "")], ["MIPS", T.fmtNum(r.mips, 6)]]); });
}

/* ---------- MIPS */
function mips(el) {
  const M = globalThis.Mips;
  el.innerHTML = card("mips", "MIPS instruction and machine code", `<div class="tb-wide">${inp("x", "Instruction, or 32 bits as 0x or 0b", "add $t0, $t1, $t2", "lw $t0, 8($sp) or 0x8FA80008")}</div>`, "Works both ways. Branches take an offset in instructions from the next one; jumps take a byte address.") + `<p class="small muted">Supports ${M.names.join(", ")}.</p>`;
  live(el, "mips", (v) => {
    const s = v.x.replace(/[\s_]/g, ""), code = /^(0x[0-9a-f]{1,8}|0b[01]{1,32})$/i.test(s), w = code ? Number(s) : M.assemble(v.x), r = M.disassemble(w);
    return `<div class="tb-scroll"><table class="tb-table mono"><tr>${r.fields.map((f) => `<th>${f.name} (${f.bits.length})</th>`).join("")}</tr><tr>${r.fields.map((f) => `<td>${f.bits}</td>`).join("")}</tr><tr>${r.fields.map((f) => `<td class="muted">${esc(f.note)}</td>`).join("")}</tr></table></div>`
      + kv([["Instruction", r.text, `${r.type}-type`], ["Hex", `0x${w.toString(16).toUpperCase().padStart(8, "0")}`], ["Binary", w.toString(2).padStart(32, "0").match(/.{4}/g).join(" ")]]);
  });
}

/* ---------- Equations */
function equations(el) {
  const names = ["x", "y", "z", "u", "v", "w"];
  el.innerHTML = `<section class="card card-pad tb-card"><h2>Linear equations</h2><p class="small muted">For nodal and mesh analysis. Each box takes an expression such as 1/4.7k, -1/2k or 5+2j, so AC circuits work too.</p>
    <label class="fld tb-n"><span>Unknowns</span><select class="input" id="n">${[2, 3, 4, 5, 6].map((n) => `<option>${n}</option>`).join("")}</select></label><div id="grid" class="tb-scroll"></div><div id="sol" class="tb-out" aria-live="polite"></div></section>`;
  const m = memory.eq ||= { n: 3, a: { "0,0": "2", "0,1": "1", "0,2": "-1", "0,3": "8", "1,0": "-3", "1,1": "-1", "1,2": "2", "1,3": "-11", "2,0": "-2", "2,1": "1", "2,2": "2", "2,3": "-3" } };
  const solve = () => {
    try {
      const get = (r, c) => { const s = m.a[`${r},${c}`]?.trim(); return s ? T.evaluate(s, { deg, vars }).value : T.C(0); }, R = [...Array(m.n).keys()];
      const x = T.solveLinear(R.map((r) => R.map((c) => get(r, c))), R.map((r) => get(r, m.n)));
      $("#sol", el).innerHTML = kv(x.map((z, i) => [names[i], T.fmtComplex(z, "rect", (q) => T.fmtNum(q, 8)), z.im ? T.fmtComplex(z, "polar", (q) => T.fmtNum(q, 6)) : Math.abs(z.re) < 0.1 && z.re ? T.fmtEng(z.re) : ""]));
    } catch (e) { $("#sol", el).innerHTML = bad(e); }
  };
  const draw = () => {
    $("#grid", el).innerHTML = `<table class="tb-eq">${[...Array(m.n).keys()].map((r) => `<tr>${[...Array(m.n + 1).keys()].map((c) => `<td>${c === m.n ? "<span>=</span>" : ""}<input class="input mono" data-c="${r},${c}" value="${esc(m.a[`${r},${c}`] || "")}" placeholder="0" aria-label="Equation ${r + 1}, ${c === m.n ? "right side" : names[c]}" autocomplete="off" autocapitalize="off">${c < m.n ? `<span>${names[c]}</span>` : ""}</td>`).join("")}</tr>`).join("")}</table>`;
    solve();
  };
  $("#n", el).value = m.n;
  $("#n", el).addEventListener("change", (e) => { m.n = +e.target.value; draw(); });
  $("#grid", el).addEventListener("input", (e) => { m.a[e.target.dataset.c] = e.target.value; solve(); });
  draw();
}

/* ---------- Units */
function units(el) {
  let kind = memory.unitKind || "Length";
  const page = () => {
    const names = Object.keys(T.UNITS[kind]);
    el.innerHTML = `<div class="row wrap tb-kinds">${Object.keys(T.UNITS).map((k) => `<button type="button" class="chip" data-kind="${esc(k)}" aria-pressed="${k === kind}">${esc(k)}</button>`).join("")}</div>` + card(`u-${kind}`, esc(kind), inp("x", "Value", "1") + sel("from", "From", names, names[0]));
    live(el, `u-${kind}`, (v) => { const x = T.evaluate(v.x || "0").value; if (x.im) throw new Error("Enter a real number"); return kv(names.filter((n) => n !== v.from).map((n) => [n, T.fmtNum(T.convert(kind, x.re, v.from, n), 8)])); });
  };
  page();
  const pick = (e) => { const k = e.target.closest("[data-kind]")?.dataset.kind; if (k) { kind = memory.unitKind = k; page(); } };
  el.onclick = pick;
}

/* ---------- Plot */
function plot(el) {
  el.innerHTML = card("plot", "Plot functions of x", `<div class="tb-wide">${inp("f", "Functions, separated by ;", "sin(x); x/4", "x^2 - 2; exp(-x)")}</div>` + inp("a", "x from", "-10") + inp("b", "x to", "10") + inp("lo", "y from, optional", "") + inp("hi", "y to, optional", "") + sel("s", "x axis", [["lin", "Linear"], ["log", "Log"]], "lin") + sel("d", "Angles", [["rad", "Radians"], ["deg", "Degrees"]], "rad"), "Point at the graph to read values. For a Bode plot use db(...) with a log axis, for example db(1/(1+j*x/1k)) from 10 to 100k.");
  live(el, "plot", (v) => {
    const W = 760, H = 400, L = 62, B = 30, num = (s) => T.evaluate(s, { vars }).value.re, x0 = num(v.a), x1 = num(v.b), log = v.s === "log";
    const fs = v.f.split(";").map((s) => s.trim()).filter(Boolean).slice(0, 4), ps = fs.map((f) => T.samplePlot(f.replace(/^y\s*=/, ""), { x0, x1, log, deg: v.d === "deg", vars }));
    if (!ps.length) throw new Error("Enter a function of x");
    let lo = Math.min(...ps.map((p) => p.lo)), hi = Math.max(...ps.map((p) => p.hi)); const pad = (hi - lo) * 0.06 || Math.abs(hi) * 0.1 || 1; lo = v.lo ? num(v.lo) : lo - pad; hi = v.hi ? num(v.hi) : hi + pad;
    if (!(hi > lo)) throw new Error("The y range is empty");
    const lg = Math.log10, X = (x) => L + (W - L - 10) * (log ? lg(x / x0) / lg(x1 / x0) : (x - x0) / (x1 - x0)), Y = (y) => 8 + (H - B - 8) * (1 - (Math.max(lo - (hi - lo), Math.min(hi + (hi - lo), y)) - lo) / (hi - lo)), f = (n) => n.toFixed(1), lab = (n) => (n && (Math.abs(n) >= 1e4 || Math.abs(n) < 1e-3) ? T.fmtEng(n, 3) : T.fmtNum(n, 4));
    const xt = log ? Array.from({ length: Math.floor(lg(x1) + 1e-9) - Math.ceil(lg(x0) - 1e-9) + 1 }, (_, k) => 10 ** (Math.ceil(lg(x0) - 1e-9) + k)) : T.ticks(x0, x1, 8);
    plot.now = { ps, X, x0, x1, log, L, W, fs };
    return `<svg class="tb-plot" viewBox="0 0 ${W} ${H}" role="img" aria-label="Graph of ${esc(fs.join(" and "))}"><defs><clipPath id="tb-clip"><rect x="${L}" y="8" width="${W - L - 10}" height="${H - B - 8}"/></clipPath></defs>
      ${xt.map((t) => `<path class="g ${t === 0 ? "z" : ""}" d="M${f(X(t))} 8V${H - B}"/><text x="${f(X(t))}" y="${H - 10}" text-anchor="middle">${lab(t)}</text>`).join("")}${T.ticks(lo, hi, 6).map((t) => `<path class="g ${t === 0 ? "z" : ""}" d="M${L} ${f(Y(t))}H${W - 10}"/><text x="${L - 8}" y="${f(Y(t) + 4)}" text-anchor="end">${lab(t)}</text>`).join("")}
      <g clip-path="url(#tb-clip)">${ps.map((p, i) => p.segments.map((s) => `<path class="l" style="stroke:var(--c${i + 1})" d="M${s.map((q) => `${f(X(q[0]))} ${f(Y(q[1]))}`).join("L")}"/>`).join("")).join("")}</g><path class="cur" d=""/></svg><div class="row wrap tb-read"></div>`
      + kv(ps.map((p, i) => [`Zeros of ${fs[i]}`, p.roots.length ? p.roots.slice(0, 12).map((r) => T.fmtNum(r, 7)).join(", ") + (p.roots.length > 12 ? "…" : "") : "none in this range"]));
  }, (out) => {
    const svg = out.querySelector(".tb-plot"), read = out.querySelector(".tb-read"); if (!svg) return;
    const show = (x) => { const { ps, fs } = plot.now; read.innerHTML = `${x == null ? "" : `<span class="chip">x = ${T.fmtNum(x, 5)}</span>`}${ps.map((p, i) => { const q = x == null ? null : p.segments.flat().reduce((a, b) => (Math.abs(b[0] - x) < Math.abs(a[0] - x) ? b : a)); return `<span class="chip"><i class="dot" style="background:var(--c${i + 1})"></i>${esc(fs[i])}${q ? ` = ${T.fmtNum(q[1], 5)}` : ""}</span>`; }).join("")}`; };
    show(null);
    svg.addEventListener("pointermove", (e) => {
      const { x0, x1, log, L, W } = plot.now, r = svg.getBoundingClientRect(), t = Math.min(1, Math.max(0, ((e.clientX - r.left) / r.width * W - L) / (W - L - 10))), k = Math.round(t * 600) / 600, x = log ? x0 * (x1 / x0) ** k : x0 + (x1 - x0) * k;
      svg.querySelector(".cur").setAttribute("d", `M${plot.now.X(x)} 8V370`); show(x);
    });
  });
}

const TABS = [["calculator", "Calculator", calculator], ["plot", "Plot", plot], ["numbers", "Numbers", numbers], ["float", "Floating point", floats], ["logic", "Logic and K-maps", logic], ["circuits", "Circuits", circuits], ["resistors", "Resistors", resistors], ["cache", "Cache and CPU", cache], ["mips", "MIPS", mips], ["equations", "Equations", equations], ["units", "Units", units]];

/* "5 km to mi" */
const ALL = Object.entries(T.UNITS).flatMap(([k, u]) => Object.keys(u).map((n) => [n, k]));
function unitAnswer(q) {
  const m = /^(-?[\d.]+(?:e[+-]?\d+)?)\s*(\S.*?)\s+(?:to|in|as)\s+(\S.*)$/i.exec(q.trim());
  if (!m) return null;
  const alias = { c: "°C", f: "°F", kelvin: "K", miles: "mi", mile: "mi", feet: "ft", inches: "in", inch: "in", pounds: "lb", lbs: "lb", celsius: "°C", fahrenheit: "°F", meters: "m", hours: "h", minutes: "min", seconds: "s", days: "day", gallons: "gal", liters: "L" };
  const find = (t) => { t = alias[t.toLowerCase()] || t; const e = ALL.filter(([n]) => n === t); return e.length ? e : ALL.filter(([n]) => n.toLowerCase() === t.toLowerCase()); };
  for (const [from, k] of find(m[2])) for (const [to, k2] of find(m[3])) if (k === k2) { try { return `${T.fmtNum(T.convert(k, Number(m[1]), from, to), 8)} ${to}`; } catch { return null; } }
  return null;
}

Hub.feature("toolbox", {
  icons: { calc: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8.5 7h7M8.5 11.5h.01M12 11.5h.01M15.5 11.5h.01M8.5 15h.01M12 15h.01M15.5 15h.01M8.5 18h.01M12 18h3.5"/>' },
  pages: [{ id: "toolbox", title: "Toolbox", icon: "calc", group: "tools",
    async render(el, { path = [] }) {
      const tab = TABS.find((t) => t[0] === path[0]) || TABS[0];
      el.innerHTML = `<div class="page-head"><h1>Toolbox</h1></div><nav class="tb-tabs" aria-label="Tools">${TABS.map(([id, t]) => `<a class="chip ${id === tab[0] ? "accent" : ""}" href="#/toolbox/${id}" ${id === tab[0] ? 'aria-current="page"' : ""}>${t}</a>`).join("")}</nav><div class="tb-body stack"></div>`;
      const body = $(".tb-body", el);
      body.addEventListener("click", async (e) => { const c = e.target.closest("[data-copy]"); if (c) { try { await navigator.clipboard.writeText(c.dataset.copy); toast("Copied"); } catch { toast("Your browser blocked copying"); } } });
      await tab[2](body);
      $(".tb-tabs .accent", el)?.scrollIntoView({ block: "nearest", inline: "center" });
    } }],
  widgets: [{ id: "toolbox.calc", title: "Quick calculator", icon: "calc", size: "s", link: "#/toolbox",
    async render(el) {
      el.innerHTML = `<div class="card-pad"><input class="input mono" placeholder="10k || 4.7k" aria-label="Calculate" autocomplete="off" autocapitalize="off" spellcheck="false"><div class="tb-preview mono" aria-live="polite"></div></div>`;
      $("input", el).addEventListener("input", (e) => { const o = $(".tb-preview", el); if (!e.target.value.trim()) { o.textContent = ""; return; } try { o.textContent = `= ${showValue(T.evaluate(e.target.value, { deg, vars }).value)}`; } catch (x) { o.textContent = x.message; } });
    } }],
  actions: TABS.map(([id, title]) => ({ id: `toolbox.${id}`, title: `Toolbox: ${title}`, icon: "calc", keywords: { mips: "assembly instruction encode decode machine code", plot: "graph function bode roots zeros", numbers: "binary hex octal twos complement alu", float: "ieee 754 mantissa", logic: "truth table karnaugh boolean minterm", circuits: "ohm divider led rc rlc 555 op-amp", resistors: "color code smd capacitor", cache: "amat amdahl cpi", equations: "matrix nodal mesh solve", units: "convert", calculator: "scientific phasor complex" }[id], run: () => Hub.go(`#/toolbox/${id}`) })),
  palette(q) {
    const text = q.trim(), forced = text.startsWith("="), copy = (v) => async () => { try { await navigator.clipboard.writeText(v); toast(`Copied ${v}`); } catch { Hub.go("#/toolbox"); } };
    const u = !forced && unitAnswer(text);
    if (u) return [{ title: u, sub: "Convert, press Enter to copy", icon: "calc", run: copy(u) }];
    if (!forced && !(/\d/.test(text) && /[-+*/^%!(|∠]/.test(text) && !/^\d{1,4}[-/]\d{1,2}([-/]\d{1,4})?$/.test(text))) return [];
    try { const v = showValue(T.evaluate(text.replace(/^=/, ""), { deg, vars }).value); return [{ title: `= ${v}`, sub: "Calculator, press Enter to copy", icon: "calc", run: copy(v) }]; } catch { return []; }
  },
});
