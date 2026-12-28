// Shared add/edit dialog for the simple lists (links, money, internships, reference, grades).
const { esc, post, del, toast, dialog, dialogHead, field, $ } = Hub;

/* fields: [name, label, type, extra]. type: text, number, date, textarea, code, check, url, or an array of [value, label]. */
export function edit({ title, sub = "", fields, value = {}, url, extra = "", transform, saved = "Saved", done = Hub.refresh }) {
  const id = value.id, control = ([name, , type = "text", o = {}]) => {
    const v = value[name] ?? o.default ?? "", at = `name="${name}" ${o.required ? "required" : ""} ${o.placeholder ? `placeholder="${esc(o.placeholder)}"` : ""}`;
    if (Array.isArray(type)) return `<select class="input" ${at}>${type.map(([k, t]) => `<option value="${esc(k)}" ${String(k) === String(v) ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>`;
    if (type === "textarea" || type === "code") return `<textarea class="input ${type === "code" ? "mono" : ""}" rows="${o.rows || 3}" ${type === "code" ? 'spellcheck="false" autocapitalize="off"' : ""} ${at}>\n${esc(v)}</textarea>`;
    if (type === "check") return `<input type="checkbox" name="${name}" ${v ? "checked" : ""}>`;
    const list = o.options ? `list="dl-${name}"` : "";
    return `<input class="input" type="${type === "url" ? "text" : type === "number" ? "number" : type}" ${type === "number" ? `step="${o.step || "any"}" inputmode="decimal"` : ""} ${list} ${at} value="${esc(v)}">${o.options ? `<datalist id="dl-${name}">${o.options.map((x) => `<option value="${esc(x)}">`).join("")}</datalist>` : ""}`;
  };
  return dialog(`<form method="dialog" class="sheet-body">${dialogHead(esc(title), sub)}
    <div class="grid2">${fields.map((f) => `<div ${f[3]?.wide || f[2] === "textarea" || f[2] === "code" ? 'style="grid-column:1/-1"' : ""}>${f[2] === "check" ? `<label class="row small">${control(f)} ${esc(f[1])}</label>` : field(esc(f[1]), control(f), f[3]?.hint ? esc(f[3].hint) : "")}</div>`).join("")}</div>${extra}
    <div class="sheet-foot">${id ? `<button type="button" class="btn danger" data-remove>Delete</button>` : ""}<span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => {
    const f = $("form", dlg);
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      let body = {};
      for (const [name, , type] of fields) { const c = f.elements[name]; body[name] = type === "check" ? c.checked : c.value; }
      try { if (transform) body = transform(body); await post(id ? `${url}/${id}` : url, body); dlg.close(); toast(saved); done(); } catch (x) { toast(x.message); }
    });
    $("[data-remove]", dlg)?.addEventListener("click", async (e) => {
      if (e.target.dataset.sure) { try { await del(`${url}/${id}`); dlg.close(); toast("Deleted"); done(); } catch (x) { toast(x.message); } }
      else { e.target.dataset.sure = 1; e.target.textContent = "Delete for good?"; }
    });
  });
}
export const copy = async (text) => { try { await navigator.clipboard.writeText(text); toast("Copied"); } catch { toast("Your browser blocked copying"); } };
