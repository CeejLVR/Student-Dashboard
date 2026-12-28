/* Card and question text: light markup to safe HTML. Everything is escaped before any tag is added. */
const { esc } = Hub;

const SYMBOLS = { alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ε", theta: "θ", lambda: "λ", mu: "μ", pi: "π", rho: "ρ", sigma: "σ", tau: "τ",
  phi: "φ", omega: "ω", zeta: "ζ", eta: "η", Delta: "Δ", Omega: "Ω", Sigma: "Σ", Phi: "Φ", infty: "∞", int: "∫", sum: "∑", prod: "∏", partial: "∂", nabla: "∇", cdot: "·",
  times: "×", pm: "±", leq: "≤", le: "≤", geq: "≥", ge: "≥", neq: "≠", ne: "≠", approx: "≈", to: "→", rightarrow: "→", Rightarrow: "⇒", in: "∈", parallel: "∥", angle: "∠",
  oplus: "⊕", land: "∧", lor: "∨", neg: "¬", ldots: "…", dots: "…", degree: "°", quad: "  ", ",": " ", ";": " ", "!": "", left: "", right: "", "{": "{", "}": "}" };
// KaTeX comes from the Notes feature. Until it loads (or if Notes is missing) simple math still reads well.
let katex = null, loading = null;
const plain = (html) => { const t = document.createElement("textarea"); t.innerHTML = html; return t.value; };
const texHtml = (src) => katex.renderToString(src, { throwOnError: false, strict: false, trust: false, maxExpand: 500 });
function loadMath() {
  loading ||= import("/api/notes/vendor/katex.mjs").then((m) => {
    const css = document.createElement("link");
    css.rel = "stylesheet"; css.href = "/api/notes/vendor/katex.min.css";
    document.head.append(css);
    katex = m.default;
    document.querySelectorAll(".st-math[data-tex]").forEach((el) => { el.outerHTML = texHtml(el.dataset.tex); });
  }, () => {});
}
// Fallback: fractions, roots, powers, indexes and symbols.
function math(s) {
  if (katex) return texHtml(plain(s));
  loadMath();
  const source = s;
  const arg = "\\{((?:[^{}]|\\{[^{}]*\\})*)\\}";
  for (let i = 0; i < 4; i++) {
    s = s.replace(new RegExp(`\\\\[dt]?frac\\s*${arg}\\s*${arg}`, "g"), '<span class="st-frac"><span>$1</span><span>$2</span></span>')
      .replace(new RegExp(`\\\\sqrt\\s*${arg}`, "g"), '√<span class="st-root">$1</span>')
      .replace(new RegExp(`\\\\(?:text|mathrm|mathbf|operatorname)\\s*${arg}`, "g"), "<span class=\"st-up\">$1</span>");
  }
  for (let i = 0; i < 2; i++) s = s.replace(new RegExp(`\\^${arg}`, "g"), "<sup>$1</sup>").replace(new RegExp(`_${arg}`, "g"), "<sub>$1</sub>");
  s = s.replace(/\\([A-Za-z]+|[,;!{}])/g, (m, w) => SYMBOLS[w] ?? esc(w));
  return `<span class="st-math" data-tex="${source}">${s.replace(/\^(\w)/g, "<sup>$1</sup>").replace(/_(\w)/g, "<sub>$1</sub>")}</span>`;
}

export function rich(raw) {
  const kept = [];
  const keep = (html) => `\u0001${kept.push(html) - 1}\u0002`;
  let s = esc(String(raw ?? "").replace(/[\u0001\u0002]/g, ""));
  s = s.replace(/```\w*\n?([\s\S]*?)```/g, (_, c) => keep(`<pre class="st-code">${c.replace(/\n$/, "")}</pre>`));
  s = s.replace(/`([^`\n]+)`/g, (_, c) => keep(`<code>${c}</code>`));
  s = s.replace(/!\[[^\]]*\]\(media:([0-9a-f]{24}\.(?:png|jpg|gif|webp))\)/g, (_, n) => keep(`<img class="st-img" src="/api/study/media/${n}" alt="Card picture">`));
  s = s.replace(/\$\$([\s\S]+?)\$\$/g, (_, m) => keep(`<div>${math(m)}</div>`));
  s = s.replace(/\$(?!\s)([^$\n]+?)\$(?!\d)/g, (_, m) => keep(math(m)));
  s = s.replace(/\*\*([\s\S]+?)\*\*/g, "<b>$1</b>").replace(/\n/g, "<br>");
  return s.replace(/\u0001(\d+)\u0002/g, (_, i) => kept[+i]);
}

/* A picture with hidden boxes. `ask` is the box being asked about; with show, it is uncovered and named. */
export function maskedImage(image, masks, ask, show) {
  return `<div class="st-occ"><img src="/api/study/media/${esc(image)}" alt="Picture card">${(masks || []).map((m, i) =>
    `<div class="st-mask ${i === ask ? (show ? "open" : "ask") : ""}" style="left:${+m.x * 100}%;top:${+m.y * 100}%;width:${+m.w * 100}%;height:${+m.h * 100}%"></div>`).join("")}</div>`;
}

export const plainText = (s) => String(s ?? "").replace(/!\[[^\]]*\]\(media:[^)]*\)/g, "[picture]").replace(/\{\{c\d+::(.*?)(?:::.*?)?\}\}/g, "$1").replace(/[*`$]/g, "");
