/* Markdown to HTML for notes. Raw HTML in a note is always shown as text, never run.
   Adds [[links]], #tags, $math$, checkboxes, callouts, ==highlight== and "question :: answer" lines. */
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/* ---------- Math: KaTeX is kept in the repo and loaded the first time a note needs it. */
let katex = null, loading = null;
export function loadMath() {
  return loading ||= new Promise((done) => {
    const css = document.createElement("link");
    css.rel = "stylesheet"; css.href = "/api/notes/vendor/katex.min.css";
    document.head.append(css);
    import("/api/notes/vendor/katex.mjs").then((m) => { window.katex = katex = m.default; done(); }, () => { loading = null; done(); });
  });
}
function tex(src, display) {
  if (!katex) return `<span class="nt-tex" data-tex="${esc(src)}" data-display="${display ? 1 : ""}">${esc(src)}</span>`;
  return katex.renderToString(src, { displayMode: display, throwOnError: false, strict: false, trust: false, maxExpand: 500 });
}
export async function finishMath(root) {
  if (!root.querySelector(".nt-tex")) return;
  await loadMath();
  if (katex) root.querySelectorAll(".nt-tex").forEach((el) => { el.outerHTML = tex(el.dataset.tex, !!el.dataset.display); });
}

/* ---------- Code colouring: comments, strings, numbers, keywords. */
const C = "auto break case char const continue default do double else enum extern float for goto if inline int long register return short signed sizeof static struct switch typedef union unsigned void volatile while bool true false NULL uint8_t uint16_t uint32_t uint64_t int8_t int16_t int32_t int64_t size_t";
const KEYWORDS = {
  c: C,
  cpp: `${C} class public private protected virtual override template typename namespace using new delete this try catch throw auto nullptr constexpr friend operator std`,
  java: `${C} class public private protected extends implements interface new this super try catch finally throw throws import package final abstract boolean null String var instanceof`,
  js: "const let var function return if else for while do switch case break continue new this class extends import export from default async await try catch finally throw typeof instanceof in of null undefined true false yield",
  python: "def class return if elif else for while break continue pass import from as with try except finally raise lambda yield global nonlocal assert del in is not and or None True False self async await match case print",
  verilog: "module endmodule input output inout wire reg logic assign always always_ff always_comb initial begin end if else case endcase default posedge negedge parameter localparam integer genvar generate endgenerate function endfunction task endtask for typedef enum struct packed",
  vhdl: "library use entity is port in out inout architecture of begin end signal process if then else elsif case when others std_logic std_logic_vector downto to rising_edge map generic component and or not xor variable",
  asm: "add addi addu addiu sub subu and andi or ori xor xori nor sll srl sra slt slti sltu lw sw lb sb lh sh lbu lui li la move beq bne blt bgt ble bge beqz bnez j jal jr jalr ret call mov push pop cmp jmp je jne jg jl jge jle lea mul div mult mflo mfhi syscall nop ld sd",
  sql: "select from where join left right inner outer on group by order having insert into values update set delete create table drop alter index primary key foreign references not null as and or in like limit distinct union",
  bash: "if then else elif fi for while do done case esac function return in echo cd export sudo exit",
  matlab: "function end if else elseif for while switch case otherwise return break continue true false zeros ones plot figure hold on off",
};
const ALIAS = { "c++": "cpp", h: "c", py: "python", javascript: "js", ts: "js", typescript: "js", json: "js", v: "verilog", sv: "verilog", systemverilog: "verilog", mips: "asm", riscv: "asm", x86: "asm", s: "asm", sh: "bash", shell: "bash", octave: "matlab" };
const WORDS = Object.fromEntries(Object.entries(KEYWORDS).map(([k, v]) => [k, new Set(v.split(" "))]));
export function highlight(code, lang) {
  lang = ALIAS[lang] || lang;
  const words = WORDS[lang];
  if (!words) return esc(code);
  const comment = { python: "#[^\\n]*", bash: "#[^\\n]*", asm: "[#;][^\\n]*", vhdl: "--[^\\n]*", sql: "--[^\\n]*", matlab: "%[^\\n]*" }[lang] || "\\/\\/[^\\n]*|\\/\\*[\\s\\S]*?(?:\\*\\/|$)";
  const str = lang === "verilog" || lang === "matlab" ? '"(?:[^"\\\\\\n]|\\\\.)*"' : '"(?:[^"\\\\\\n]|\\\\.)*"|\'(?:[^\'\\\\\\n]|\\\\.)*\'';
  const re = new RegExp(`(${comment})|(${str})|(\\b\\d+'[bhd][\\w]+|\\b0x[\\da-fA-F]+\\b|\\b\\d[\\d._]*\\w*\\b)|([A-Za-z_]\\w*)`, "g");
  let out = "", at = 0;
  for (const m of code.matchAll(re)) {
    out += esc(code.slice(at, m.index));
    const cls = m[1] ? "c" : m[2] ? "s" : m[3] ? "n" : words.has(m[4]) || ((lang === "sql" || lang === "vhdl") && words.has(m[4].toLowerCase())) ? "k" : "";
    out += cls ? `<i class="nt-${cls}">${esc(m[0])}</i>` : esc(m[0]);
    at = m.index + m[0].length;
  }
  return out + esc(code.slice(at));
}

/* ---------- Inline */
const safeUrl = (u) => (/^(https?:|mailto:|\/api\/notes\/files\/|\/files\/|#)/i.test(u) ? u : null);
export const slug = (s) => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "");

function inline(text, ctx) {
  const held = [];
  const hold = (html) => `\u0001${held.push(html) - 1}\u0002`;
  let s = text.replace(/[\u0001\u0002]/g, "");
  s = s.replace(/(`+)(?!`)(.+?)(?<!`)\1(?!`)/g, (_, t, c) => hold(`<code>${esc(c.trim() || c)}</code>`));
  s = s.replace(/\\([\\`*_{}[\]()#+\-.!$|~=<>:])/g, (_, c) => hold(esc(c)));
  s = s.replace(/\$\$(.+?)\$\$/g, (_, t) => hold(tex(t, true)));
  s = s.replace(/(?<![$\w])\$(?![\s$])([^$\n]*?[^\s$])\$(?![\d$])/g, (_, t) => hold(tex(t.replace(/\u0001(\d+)\u0002/g, (_m, i) => "\\" + held[i].replace(/&(amp|lt|gt|quot|#39);/g, (e) => ({ "&amp;": "&", "&lt;": "<", "&gt;": ">" }[e] || e))), false)));
  s = s.replace(/\[\[([^[\]\n|]+)(?:\|([^[\]\n]*))?\]\]/g, (_, target, alias) => {
    const r = ctx.resolve(target.trim());
    return hold(`<a class="nt-link ${r.cls}" href="${esc(r.href)}" ${r.missing ? `data-missing="${esc(target.trim())}" title="Not written yet. Click to create it."` : ""} ${r.external ? 'target="_blank" rel="noopener"' : ""}>${esc(alias?.trim() || r.label)}</a>`);
  });
  s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (m, alt, url) => (safeUrl(url) ? hold(`<img src="${esc(url)}" alt="${esc(alt)}" loading="lazy">`) : m));
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, t, url) => (safeUrl(url) ? hold(`<a href="${esc(url)}" target="_blank" rel="noopener">`) + t + hold("</a>") : m));
  s = s.replace(/https?:\/\/[^\s<>\u0001\u0002]+[^\s<>.,;:!?)\]'"\u0001\u0002]/g, (u) => hold(`<a href="${esc(u)}" target="_blank" rel="noopener">${esc(u)}</a>`));
  s = s.replace(/(?<![\w/#&[(])#([A-Za-z][\w/-]*)/g, (_, t) => hold(`<a class="nt-tag" href="#/notes?tag=${encodeURIComponent(t.toLowerCase())}">#${esc(t)}</a>`));
  s = esc(s)
    .replace(/\*\*(?=\S)(.+?)(?<=\S)\*\*/g, "<strong>$1</strong>").replace(/(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)/g, "<strong>$1</strong>")
    .replace(/\*(?=[^\s*])(.+?)(?<=[^\s*])\*/g, "<em>$1</em>").replace(/(?<!\w)_(?=[^\s_])(.+?)(?<=[^\s_])_(?!\w)/g, "<em>$1</em>")
    .replace(/~~(.+?)~~/g, "<del>$1</del>").replace(/==(?=\S)(.+?)==/g, "<mark>$1</mark>");
  while (/\u0001\d+\u0002/.test(s)) s = s.replace(/\u0001(\d+)\u0002/g, (_, i) => held[i]);
  return s;
}

/* ---------- Blocks. Lines are {t: text, n: line number}, so a ticked box knows its line in the note. */
const ITEM = /^(\s*)([-*+]|\d{1,9}[.)])(\s+|$)(.*)$/;
const RULE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
const FENCE = /^(\s*)(`{3,}|~{3,})\s*([\w+#-]*)/;
const DIVIDER = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
const cells = (row) => row.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|(?![^[]*\]\])/).map((c) => c.trim());

function blocks(lines, ctx) {
  let out = "";
  for (let i = 0; i < lines.length;) {
    const line = lines[i].t;
    let m;
    if (!line.trim()) { i++; continue; }
    if ((m = FENCE.exec(line))) {
      const code = [], indent = m[1].length;
      for (i++; i < lines.length && !lines[i].t.trim().startsWith(m[2]); i++) code.push(lines[i].t.replace(new RegExp(`^\\s{0,${indent}}`), ""));
      i++;
      const lang = m[3].toLowerCase();
      out += `<div class="nt-code"><div class="nt-codebar"><span>${esc(lang)}</span><button type="button" data-copy>Copy</button></div><pre><code>${highlight(code.join("\n"), lang)}</code></pre></div>`;
      continue;
    }
    if (line.trim().startsWith("$$")) {
      let src = line.trim().slice(2);
      const n = i;
      while (!src.includes("$$") && i + 1 < lines.length) src += "\n" + lines[++i].t;
      if (src.includes("$$") && !src.slice(src.indexOf("$$") + 2).trim()) { i++; out += `<div class="nt-math">${tex(src.slice(0, src.indexOf("$$")).trim(), true)}</div>`; continue; }
      i = n;
    }
    if ((m = /^(#{1,6})\s+(.+?)\s*#*$/.exec(line))) {
      const k = m[1].length;
      out += `<h${k} id="h-${slug(m[2])}">${inline(m[2], ctx)}</h${k}>`;
      i++; continue;
    }
    if (RULE.test(line)) { out += "<hr>"; i++; continue; }
    if (/^\s{0,3}>/.test(line)) {
      const inner = [];
      for (; i < lines.length && /^\s{0,3}>/.test(lines[i].t); i++) inner.push({ t: lines[i].t.replace(/^\s{0,3}>\s?/, ""), n: lines[i].n });
      const call = /^\[!(\w+)\]\s*(.*)$/.exec(inner[0].t);
      if (call) {
        const kind = call[1].toLowerCase();
        const tone = /warn|caution|danger|bug|error|fail/.test(kind) ? "warn" : /tip|success|check|done/.test(kind) ? "good" : "info";
        out += `<div class="nt-call ${tone}"><b>${call[2] ? inline(call[2], ctx) : esc(kind[0].toUpperCase() + kind.slice(1))}</b>${blocks(inner.slice(1), ctx)}</div>`;
      } else out += `<blockquote>${blocks(inner, ctx)}</blockquote>`;
      continue;
    }
    if (line.includes("|") && DIVIDER.test(lines[i + 1]?.t || "") && lines[i + 1].t.includes("-")) {
      const align = cells(lines[i + 1].t).map((c) => (/^:-+:$/.test(c) ? "center" : /-:$/.test(c) ? "right" : ""));
      const row = (t, tag) => `<tr>${cells(t).map((c, k) => `<${tag}${align[k] ? ` style="text-align:${align[k]}"` : ""}>${inline(c.replace(/\\\|/g, "|"), ctx)}</${tag}>`).join("")}</tr>`;
      out += `<div class="nt-tablewrap"><table><thead>${row(line, "th")}</thead><tbody>`;
      for (i += 2; i < lines.length && lines[i].t.includes("|") && lines[i].t.trim(); i++) out += row(lines[i].t, "td");
      out += "</tbody></table></div>";
      continue;
    }
    if ((m = ITEM.exec(line))) {
      const indent = m[1].length, ordered = /\d/.test(m[2]);
      out += ordered ? `<ol start="${parseInt(m[2], 10)}">` : "<ul>";
      while (i < lines.length && (m = ITEM.exec(lines[i].t)) && m[1].length <= indent + 1 && m[1].length >= indent && /\d/.test(m[2]) === ordered) {
        const inset = m[1].length + m[2].length + 1, n = lines[i].n;
        const box = /^\[([ xX])\]\s+(.*)$/.exec(m[4]);
        const rest = [];
        for (i++; i < lines.length; i++) {
          const t = lines[i].t;
          if (!t.trim()) { if (/^\s{2,}\S/.test(lines[i + 1]?.t || "") && lines[i + 1].t.search(/\S/) > indent) { rest.push(lines[i]); continue; } break; }
          if (t.search(/\S/) <= indent + 1) break;
          rest.push({ t: t.slice(Math.min(inset, t.search(/\S/))), n: lines[i].n });
        }
        const head = card(box ? box[2] : m[4], ctx) || inline(box ? box[2] : m[4], ctx);
        out += box ? `<li class="nt-todo ${box[1] === " " ? "" : "done"}"><input type="checkbox" data-line="${n}" ${box[1] === " " ? "" : "checked"} aria-label="Done"><span>${head}</span>${blocks(rest, ctx)}</li>` : `<li>${head}${blocks(rest, ctx)}</li>`;
        while (i < lines.length && !lines[i].t.trim() && ITEM.test(lines[i + 1]?.t || "")) i++;
      }
      out += ordered ? "</ol>" : "</ul>";
      continue;
    }
    const para = [];
    for (; i < lines.length && lines[i].t.trim() && (!para.length || !(FENCE.test(lines[i].t) || /^(#{1,6}\s|\s{0,3}>)/.test(lines[i].t) || ITEM.test(lines[i].t) || RULE.test(lines[i].t) || lines[i].t.trim().startsWith("$$"))); i++) para.push(lines[i].t);
    if (para.some((t) => t.includes(" :: "))) out += para.map((t) => card(t, ctx) || `<p>${inline(t, ctx)}</p>`).join("");
    else out += `<p>${inline(para.join("\n"), ctx).replace(/\n/g, "<br>")}</p>`;
  }
  return out;
}
function card(text, ctx) {
  const m = /^\s*(.+?)\s+::\s+(.+?)\s*$/.exec(text);
  return m && !/`[^`]* :: [^`]*`/.test(text) ? `<details class="nt-card"><summary>${inline(m[1], ctx)}</summary><div>${inline(m[2], ctx)}</div></details>` : "";
}

/** ctx.resolve(target) -> { href, label, cls, missing, external } */
export function render(text, ctx) {
  return blocks(text.replace(/\t/g, "    ").split("\n").map((t, n) => ({ t, n })), ctx);
}
export function headings(text) {
  const out = [];
  let fence = null;
  for (const line of text.split("\n")) {
    const f = /^\s*(`{3,}|~{3,})/.exec(line);
    if (f) { fence = fence ? (line.trim().startsWith(fence) ? null : fence) : f[1]; continue; }
    const m = !fence && /^(#{1,6})\s+(.+?)\s*#*$/.exec(line);
    if (m) out.push({ level: m[1].length, text: m[2].replace(/[*_`]|\[\[|\]\]/g, ""), id: `h-${slug(m[2])}` });
  }
  return out;
}
