// Small LaTeX to MathML converter: covers what the formula sheet uses, works offline, builds safe markup only.
const SYM = { alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ϵ", varepsilon: "ε", zeta: "ζ", eta: "η", theta: "θ", lambda: "λ", mu: "μ", nu: "ν", xi: "ξ", pi: "π", rho: "ρ", sigma: "σ", tau: "τ", phi: "φ", varphi: "φ", chi: "χ", psi: "ψ", omega: "ω", kappa: "κ",
  Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ", Pi: "Π", Sigma: "Σ", Phi: "Φ", Psi: "Ψ", Omega: "Ω", infty: "∞", hbar: "ℏ", ell: "ℓ", nabla: "∇", partial: "∂" };
const OP = { times: "×", cdot: "·", div: "÷", pm: "±", mp: "∓", le: "≤", leq: "≤", ge: "≥", geq: "≥", ne: "≠", neq: "≠", approx: "≈", equiv: "≡", to: "→", rightarrow: "→", Rightarrow: "⇒", iff: "⇔", in: "∈", notin: "∉", subset: "⊂", cup: "∪", cap: "∩", oplus: "⊕", otimes: "⊗", land: "∧", lor: "∨", neg: "¬", ll: "≪", gg: "≫", propto: "∝", angle: "∠", parallel: "∥", ldots: "…", cdots: "⋯", forall: "∀", exists: "∃", degree: "°", "{": "{", "}": "}", "|": "‖" };
const BIG = { sum: "∑", prod: "∏", int: "∫", iint: "∬", iiint: "∭", oint: "∮", lim: "lim" };
const FN = ["sin", "cos", "tan", "sec", "csc", "cot", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "log", "ln", "exp", "max", "min", "det", "gcd"];
const SPACE = { quad: 1, qquad: 2, ",": 0.17, ";": 0.28, ":": 0.22, " ": 0.3, "!": 0 };
const e = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const mo = (s, a = "") => `<mo${a}>${e(s)}</mo>`, row = (s) => `<mrow>${s}</mrow>`, big = (x) => Object.hasOwn(BIG, x);

export function tex(src, block = true) {
  const t = String(src).match(/\\[A-Za-z]+|\\.|\d+(?:\.\d+)?|[^\s]/g) || [];
  let i = 0, depth = 0;
  const raw = () => { let s = ""; if (t[i] !== "{") return t[i++] || ""; i++; let d = 1; while (i < t.length) { if (t[i] === "{") d++; if (t[i] === "}" && !--d) { i++; break; } s += t[i++]; } return s; };
  const arg = () => { if (t[i] === "{") { i++; const s = list("}"); i++; return row(s); } return atom(); };
  const delim = () => { const d = t[i++] || ""; return d === "." ? "" : d[0] === "\\" ? OP[d.slice(1)] || d.slice(1) : d; };
  function list(end) {
    if (++depth > 60) throw new Error("too deep");
    let s = "";
    while (i < t.length && t[i] !== end) s += scripted();
    depth--; return s;
  }
  function scripted() {
    const limits = t[i][0] === "\\" && big(t[i].slice(1)) && !/int$/.test(t[i]);
    const base = atom(); let sub = "", sup = "", primes = "";
    for (;;) {
      if (t[i] === "'") { primes += "′"; i++; }
      else if (t[i] === "_" && !sub) { i++; sub = arg(); }
      else if (t[i] === "^" && !sup) { i++; sup = arg(); }
      else break;
    }
    if (primes) sup = row(mo(primes) + sup);
    if (!sub && !sup) return base;
    const [a, b, c] = limits && block ? ["munderover", "munder", "mover"] : ["msubsup", "msub", "msup"];
    return sub && sup ? `<${a}>${base}${sub}${sup}</${a}>` : sub ? `<${b}>${base}${sub}</${b}>` : `<${c}>${base}${sup}</${c}>`;
  }
  function atom() {
    const k = t[i++];
    if (k === undefined) return "<mrow></mrow>";
    if (k === "{") { const s = list("}"); i++; return row(s); }
    if (/^\d/.test(k)) return `<mn>${k}</mn>`;
    if (k[0] !== "\\") return /[A-Za-z]/.test(k) ? `<mi>${k}</mi>` : k === "-" ? mo("−") : k === "*" ? mo("∗") : /[()[\]|]/.test(k) ? mo(k, ' stretchy="false"') : mo(k);
    const c = k.slice(1);
    if (c === "frac" || c === "dfrac" || c === "tfrac") { const a = arg(); return `<mfrac>${a}${arg()}</mfrac>`; }
    if (c === "sqrt") { if (t[i] === "[") { i++; const n = row(list("]")); i++; return `<mroot>${arg()}${n}</mroot>`; } return `<msqrt>${arg()}</msqrt>`; }
    if (c === "overline" || c === "bar") return `<mover accent="true">${arg()}${mo("‾", ' stretchy="true"')}</mover>`;
    if (c === "hat" || c === "vec" || c === "dot") return `<mover accent="true">${arg()}${mo({ hat: "^", vec: "→", dot: "˙" }[c], ' stretchy="false"')}</mover>`;
    if (c === "text" || c === "mathrm" || c === "operatorname") return `<mtext>${e(raw())}</mtext>`;
    if (c === "mathbf") return `<mi style="font-weight:700">${e(raw())}</mi>`;
    if (c === "left") { const l = delim(), s = list("\\right"); i++; return row((l ? mo(l, ' fence="true" stretchy="true"') : "") + s + (i <= t.length ? ((r) => (r ? mo(r, ' fence="true" stretchy="true"') : ""))(delim()) : "")); }
    if (c in SPACE) return `<mspace width="${SPACE[c]}em"></mspace>`;
    if (Object.hasOwn(SYM, c)) return `<mi>${SYM[c]}</mi>`;
    if (Object.hasOwn(OP, c)) return mo(OP[c]);
    if (big(c)) return mo(BIG[c], c === "lim" ? "" : ' largeop="true"');
    if (FN.includes(c)) return `<mi>${c}</mi>`;
    return `<mtext>${e(k)}</mtext>`;
  }
  try { let s = ""; while (i < t.length) { s += list("}"); i++; } return `<math ${block ? 'display="block"' : ""}>${row(s)}</math>`; }
  catch { return `<code>${e(src)}</code>`; }
}
