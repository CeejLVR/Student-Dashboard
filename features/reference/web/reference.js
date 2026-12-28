import { edit, copy } from "/features/toolbox/forms.js";
import { tex } from "./tex.js";
const { esc, api, post, toast, $ } = Hub;
const KW = "and|always|assign|auto|begin|break|case|char|class|const|continue|def|default|do|double|elif|else|end|endcase|endmodule|enum|except|extern|float|for|from|if|import|in|initial|inout|input|int|is|lambda|let|localparam|long|module|negedge|not|or|output|parameter|pass|posedge|reg|repeat|return|short|signed|sizeof|static|struct|switch|try|typedef|unsigned|void|volatile|while|wire|with|yield|None|True|False|NULL";
function paint(code, lang) {
  const c = /python|shell|git|bash|matlab|r$/i.test(lang) ? "#[^\\n]*" : /latex|matlab/i.test(lang) ? "%[^\\n]*" : "\\/\\/[^\\n]*|\\/\\*[\\s\\S]*?\\*\\/";
  const re = new RegExp(`(${c})|("(?:\\\\.|[^"\\\\\\n])*"|'(?:\\\\.|[^'\\\\\\n])*')|\\b(${KW})\\b|\\b(\\d[\\w.']*)`, "g");
  let out = "", at = 0;
  for (const m of code.matchAll(re)) { const k = m[1] ? "c" : m[2] ? "s" : m[3] ? "k" : "n"; out += esc(code.slice(at, m.index)) + `<i class="rf-${k}">${esc(m[0])}</i>`; at = m.index + m[0].length; }
  return out + esc(code.slice(at));
}
const uniq = (l) => [...new Set(l.filter(Boolean))];
const formula = (v = {}, all = []) => { const dlg = edit({ title: v.id ? "Edit formula" : "Add formula", url: "/api/reference/formulas", value: v, fields: [["title", "Name", "text", { required: true }], ["subject", "Subject", "text", { options: uniq(all.map((f) => f.subject)) }], ["tex", "Formula (LaTeX)", "code", { required: true, placeholder: "V_{out} = \\frac{R_2}{R_1 + R_2} V_{in}" }], ["notes", "Notes", "textarea"], ["pinned", "Pin to the top", "check"]], extra: `<div class="rf-math" id="tex-pv"></div>` });
  const root = dlg || document.querySelector("dialog[open]"), box = root && $("[name=tex]", root); if (box) { const f = () => { $("#tex-pv", root).innerHTML = box.value.trim() ? tex(box.value) : ""; }; box.addEventListener("input", f); f(); } };
const snippet = (v = {}, all = []) => edit({ title: v.id ? "Edit snippet" : "Add snippet", url: "/api/reference/snippets", value: v, fields: [["title", "Name", "text", { required: true }], ["lang", "Language", "text", { options: uniq([...all.map((s) => s.lang), "C", "C++", "Python", "Verilog", "Shell", "MATLAB"]) }], ["code", "Code", "code", { required: true, rows: 12 }], ["notes", "Notes", "text", { wide: true }], ["pinned", "Pin to the top", "check"]] });

Hub.feature("reference", {
  icons: { sigma: '<path d="M18 6V4H6l7 8-7 8h12v-2"/>', code: '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16"/>' },
  pages: [{ id: "reference", title: "Formulas and code", icon: "sigma", group: "knowledge", async render(el, { params }) {
    const d = await api("/api/reference"), tab = params.get("tab") === "snippets" ? "snippets" : "formulas", list = d[tab], key = tab === "formulas" ? "subject" : "lang", groups = uniq(list.map((x) => x[key]));
    let group = params.get("group") || "", q = params.get("q") || ""; const only = +params.get("id") || 0;
    const add = () => (tab === "formulas" ? formula({}, list) : snippet({}, list));
    el.innerHTML = `<div class="page-head"><h1>Formulas and code</h1><button class="btn primary" id="add">Add ${tab === "formulas" ? "formula" : "snippet"}</button></div>
      <div class="row wrap rf-head"><div class="seg"><button aria-pressed="${tab === "formulas"}" data-tab="formulas">Formulas</button><button aria-pressed="${tab === "snippets"}" data-tab="snippets">Snippets</button></div><input class="input rf-find" placeholder="Search ${tab}" aria-label="Search ${tab}" value="${esc(q)}"></div>
      <div class="row wrap rf-groups">${["", ...groups].map((g) => `<button class="chip" data-g="${esc(g)}" aria-pressed="${g === group}">${esc(g || "All")}</button>`).join("")}</div><div id="out"></div>`;
    const draw = (id = 0) => {
      const words = q.toLowerCase().split(/\s+/).filter(Boolean);
      const show = list.filter((x) => (id ? x.id === id : (!group || x[key] === group) && words.every((w) => `${x.title} ${x[key]} ${x.notes} ${x.tex || x.code}`.toLowerCase().includes(w))));
      $("#out", el).innerHTML = `${id ? `<button class="btn small" data-all>Show all</button>` : ""}<div class="${tab === "formulas" ? "rf-grid" : "stack"}">${show.map((x) => `<article class="card card-pad rf-item"><div class="row"><h3>${esc(x.title)}</h3><span class="spacer"></span><span class="chip">${esc(x[key] || "Other")}</span></div>
        ${tab === "formulas" ? `<div class="rf-math">${tex(x.tex)}</div>` : `<pre class="rf-code"><code>${paint(x.code, x.lang)}</code></pre>`}${x.notes ? `<p class="small muted">${esc(x.notes)}</p>` : ""}
        <div class="row"><button class="btn small" data-copy="${x.id}">Copy${tab === "formulas" ? " LaTeX" : ""}</button><button class="btn small" data-pin="${x.id}">${x.pinned ? "Unpin" : "Pin"}</button><button class="btn small" data-edit="${x.id}">Edit</button></div></article>`).join("") || `<div class="empty">Nothing matches.</div>`}</div>`;
    };
    draw(list.some((x) => x.id === only) ? only : 0);
    $("#add", el).addEventListener("click", add);
    $(".rf-find", el).addEventListener("input", (e) => { q = e.target.value; draw(); });
    el.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b) return; const x = (id) => list.find((i) => i.id === +id);
      if (b.dataset.tab) Hub.go(`#/reference?tab=${b.dataset.tab}`);
      else if (b.dataset.g !== undefined) { group = b.dataset.g; el.querySelectorAll("[data-g]").forEach((c) => c.setAttribute("aria-pressed", c === b)); draw(); }
      else if (b.dataset.all !== undefined) draw();
      else if (b.dataset.copy) { const i = x(b.dataset.copy); copy(i.tex || i.code); if (i.code) post(`/api/reference/snippets/${i.id}/used`, {}).catch(() => {}); }
      else if (b.dataset.pin) { const i = x(b.dataset.pin); try { await post(`/api/reference/${tab}/${i.id}`, { pinned: !i.pinned }); i.pinned = !i.pinned; list.sort((m, n) => n.pinned - m.pinned); draw(); } catch (err) { toast(err.message); } }
      else if (b.dataset.edit) (tab === "formulas" ? formula : snippet)(x(b.dataset.edit), list);
    });
  } }],
  actions: [{ id: "reference.formula", title: "Add a formula", icon: "sigma", keywords: "equation latex", run: () => formula() }, { id: "reference.snippet", title: "Add a code snippet", icon: "code", keywords: "save code", run: () => snippet() }, { id: "reference.snippets", title: "Open code snippets", icon: "code", run: () => Hub.go("#/reference?tab=snippets") }],
});
