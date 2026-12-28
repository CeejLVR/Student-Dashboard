import { edit } from "/features/toolbox/forms.js";
const { esc, api, post, icon, toast, dialog, dialogHead, field, fmtDay, parse, plural, $ } = Hub;
const usd = (c) => (c < 0 ? "-" : "") + `$${(Math.abs(c) / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const today = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
const CYCLES = [["monthly", "Monthly"], ["yearly", "Yearly"], ["semester", "Every 6 months"], ["quarterly", "Every 3 months"], ["weekly", "Weekly"]];
const CATS = ["Food", "Groceries", "Rent and bills", "Transport", "School", "Fun", "Subscriptions", "Health", "Shopping", "Other"];
const dollars = (r) => ({ ...r, amount: r.amount == null ? "" : (r.amount / 100).toFixed(2) });
const txForm = (v, cats = CATS) => edit({ title: v.id ? "Edit transaction" : "Add transaction", url: "/api/money/transactions", value: dollars(v), fields: [["amount", "Amount ($)", "number", { required: true, step: "0.01" }], ["kind", "Type", [["expense", "Spent"], ["income", "Received"]]],
  ["category", "Category", "text", { options: cats, default: "Food" }], ["day", "Date", "date", { required: true, default: today() }], ["note", "What for", "text", { wide: true }]], transform: (b) => ({ ...b, category: b.category || "Other" }) });
const subForm = (v) => edit({ title: v.id ? "Edit subscription" : "Add subscription", url: "/api/money/subscriptions", value: { active: 1, ...dollars(v) }, fields: [["name", "Name", "text", { required: true }], ["amount", "Price ($)", "number", { required: true, step: "0.01" }],
  ["cycle", "Billed", CYCLES], ["anchor", "A billing date", "date", { required: true, default: today(), hint: "Any past or coming charge" }], ["trial_ends", "Free trial ends", "date"], ["category", "Category", "text", { default: "Subscriptions", options: CATS }], ["url", "Manage or cancel link", "url", { wide: true }], ["active", "Active", "check"]] });

function budgetDialog(d) {
  const has = Object.fromEntries(d.categories.map((c) => [c.category, c.budget]));
  dialog(`<form method="dialog" class="sheet-body">${dialogHead("Monthly budgets", "Leave a box empty for no budget")}<div class="grid2">${d.all_categories.map((c, i) => field(esc(c), `<input class="input" type="number" min="0" step="0.01" inputmode="decimal" data-cat="${esc(c)}" value="${has[c] ? has[c] / 100 : ""}">`)).join("")}</div><div class="sheet-foot"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`, (dlg) => $("form", dlg).addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await post("/api/money/budgets", { budgets: Object.fromEntries([...dlg.querySelectorAll("[data-cat]")].map((i) => [i.dataset.cat, i.value])) }); dlg.close(); toast("Budgets saved"); Hub.refresh(); } catch (x) { toast(x.message); }
  }));
}
function importDialog() {
  dialog(`<form method="dialog" class="sheet-body">${dialogHead("Import from your bank", "Download a CSV from your bank or card site. It stays on this computer.")}${field("CSV file", `<input class="input" type="file" accept=".csv,text/csv" required>`)}<label class="row small"><input type="checkbox" id="flip"> Spending shows as income below, flip it</label><div id="pv"></div><div class="sheet-foot"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary" disabled>Import</button></div></form>`, (dlg) => {
    let csv = ""; const go = $(".btn.primary", dlg), body = (commit) => ({ csv, flip: $("#flip", dlg).checked, commit });
    const preview = async () => {
      if (!csv) return;
      try { const r = await post("/api/money/import", body(false)); go.disabled = !r.new; go.textContent = `Import ${r.new}`;
        $("#pv", dlg).innerHTML = `<p class="small">${plural(r.new, "new row")}, ${r.duplicates} already here.</p><ul class="mn-list">${r.rows.slice(0, 8).map((t) => `<li><span>${esc(t.note)}<small class="faint"> ${t.day}, ${esc(t.category)}</small></span><b>${t.kind === "income" ? "+" : "-"}${usd(t.amount)}</b></li>`).join("")}</ul>`;
      } catch (x) { go.disabled = true; $("#pv", dlg).innerHTML = `<div class="notice">${esc(x.message)}</div>`; }
    };
    $("[type=file]", dlg).addEventListener("change", async (e) => { csv = e.target.files[0] ? await e.target.files[0].text() : ""; preview(); });
    $("#flip", dlg).addEventListener("change", preview);
    $("form", dlg).addEventListener("submit", async (e) => { e.preventDefault(); go.disabled = true; try { const r = await post("/api/money/import", body(true)); dlg.close(); toast(`Imported ${r.new}`); Hub.refresh(); } catch (x) { toast(x.message); go.disabled = false; } });
  });
}
const bar = (c) => { const p = c.budget ? Math.min(100, c.spent / c.budget * 100) : 0, over = c.budget && c.spent > c.budget; return `<div class="mn-cat"><div class="row"><span>${esc(c.category)}</span><span class="spacer"></span><b>${usd(c.spent)}</b>${c.budget ? `<span class="faint small">of ${usd(c.budget)}</span>` : ""}</div>${c.budget ? `<div class="bar" style="--cc:var(--${over ? "bad" : p > 85 ? "warn" : "good"})"><i style="width:${p}%"></i></div>` : ""}</div>`; };
const shift = (m, n) => { const [y, k] = m.split("-").map(Number), d = new Date(y, k - 1 + n, 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`; };
const monthName = (m, o = { month: "long", year: "numeric" }) => new Date(`${m}-01T00:00`).toLocaleDateString([], o);

Hub.feature("money", {
  icons: { wallet: '<rect x="3" y="6" width="18" height="13" rx="2.5"/><path d="M3 10h18M16 14.5h2"/>' },
  pages: [{ id: "money", title: "Money", icon: "wallet", group: "tools", async render(el, { params }) {
    const d = await api(`/api/money?month=${encodeURIComponent(params.get("month") || "")}`), top = Math.max(1, ...d.trend.map((t) => t.spent));
    el.innerHTML = `<div class="page-head"><div><h1>Money</h1></div><div class="row wrap"><a class="btn" href="#/money?month=${shift(d.month, -1)}" aria-label="Previous month">‹</a><b>${monthName(d.month)}</b><a class="btn" href="#/money?month=${shift(d.month, 1)}" aria-label="Next month">›</a><button class="btn primary" id="add">Add</button></div></div>
      <div class="stats"><div class="card stat"><div class="label">Spent</div><div class="value">${usd(d.spent)}</div><div class="sub">${d.budget ? `of ${usd(d.budget)} budget` : "no budget set"}</div></div>
      <div class="card stat"><div class="label">Left to spend</div><div class="value">${d.left == null ? "–" : usd(d.left)}</div><div class="sub">${d.per_day != null ? `${usd(d.per_day)} a day for ${plural(d.days_left, "day")}` : d.left == null ? "set a budget first" : d.left < 0 ? "over budget" : ""}</div></div>
      <div class="card stat"><div class="label">Received</div><div class="value">${usd(d.income)}</div><div class="sub">net ${usd(d.income - d.spent)}</div></div>
      <div class="card stat"><div class="label">Subscriptions</div><div class="value">${usd(d.subs_monthly)}<small>/mo</small></div><div class="sub">${usd(d.subs_yearly)} a year</div></div></div>
      <div class="grid cols-main"><div class="stack"><section class="card"><div class="card-head"><h2>Transactions</h2><button class="btn small" id="import">Import bank CSV</button></div><ul class="mn-list card-pad">${d.transactions.map((t) => `<li><button data-tx="${t.id}"><span>${esc(t.note || t.category)}<small class="faint">${fmtDay(parse(t.day))} · ${esc(t.category)}</small></span><b class="${t.kind === "income" ? "mn-in" : ""}">${t.kind === "income" ? "+" : ""}${usd(t.amount)}</b></button></li>`).join("") || `<li class="muted">Nothing this month yet.</li>`}</ul></section></div>
      <div class="stack"><section class="card"><div class="card-head"><h2>By category</h2><button class="btn small" id="budget">Budgets</button></div><div class="card-pad stack">${d.categories.map(bar).join("") || `<p class="muted small">Set a monthly budget to see what's left.</p>`}</div></section>
      <section class="card"><div class="card-head"><h2>Subscriptions</h2><button class="btn small" id="sub">Add</button></div><ul class="mn-list card-pad">${d.subscriptions.map((s) => `<li class="${s.active ? "" : "mn-off"}"><button data-sub="${s.id}"><span>${esc(s.name)}<small class="faint">${s.active ? `${s.days === 0 ? "Today" : s.days === 1 ? "Tomorrow" : `In ${s.days} days`}, ${fmtDay(parse(s.next))}` : "Cancelled"}</small>${s.trial_days != null ? `<em class="chip warn">Trial ends in ${plural(s.trial_days, "day")}</em>` : ""}</span><b>${usd(s.amount)}<small class="faint">${s.cycle}</small></b></button>${s.active && s.amount ? `<button class="btn small" data-paid="${s.id}" title="Record this payment today">Paid</button>` : ""}</li>`).join("") || `<li class="muted">Add what renews so it never surprises you.</li>`}</ul></section>
      <section class="card card-pad"><h2>Last six months</h2><div class="mn-trend">${d.trend.map((t) => `<div title="${monthName(t.month)}: ${usd(t.spent)}"><small>${t.spent ? `$${Math.round(t.spent / 100)}` : ""}</small><i style="height:${t.spent / top * 90}px"></i><span>${monthName(t.month, { month: "short" })}</span></div>`).join("")}</div></section></div></div>`;
    $("#add", el).addEventListener("click", () => txForm({}, d.all_categories)); $("#import", el).addEventListener("click", importDialog);
    $("#budget", el).addEventListener("click", () => budgetDialog(d)); $("#sub", el).addEventListener("click", () => subForm({}));
    el.addEventListener("click", async (e) => {
      const t = e.target.closest("[data-tx]"), s = e.target.closest("[data-sub]"), p = e.target.closest("[data-paid]");
      if (t) txForm(d.transactions.find((x) => x.id === +t.dataset.tx), d.all_categories);
      if (s) subForm(d.subscriptions.find((x) => x.id === +s.dataset.sub));
      if (p) try { await post(`/api/money/subscriptions/${p.dataset.paid}/paid`, {}); toast("Payment recorded"); Hub.refresh(); } catch (x) { toast(x.message); }
    });
  } }],
  widgets: [{ id: "money.month", title: "Money this month", icon: "wallet", size: "s", link: "#/money", async render(el) {
    const d = await api("/api/money"), next = d.subscriptions.find((s) => s.active);
    el.innerHTML = `<div class="card-pad"><div class="stat" style="padding:0"><div class="value">${usd(d.left ?? d.spent)}</div><div class="sub">${d.left == null ? "spent so far" : `left${d.per_day != null ? `, ${usd(d.per_day)} a day` : ""}`}</div></div>${next ? `<p class="small muted">Next: ${esc(next.name)} ${usd(next.amount)}, ${fmtDay(parse(next.next))}</p>` : ""}</div>`;
  } }],
  actions: [{ id: "money.new", title: "Add a transaction", icon: "wallet", keywords: "spent expense buy budget", run: () => txForm({}) }, { id: "money.sub", title: "Add a subscription", icon: "wallet", keywords: "renewal trial", run: () => subForm({}) }],
  captures: [{ id: "expense", label: "Expense", icon: "wallet", prefixes: ["spent"], placeholder: "12.50 lunch #food", async submit(text) {
    const m = /\$?(\d[\d,]*(?:\.\d{1,2})?)/.exec(text); if (!m) throw new Error("Include an amount, such as 12.50 lunch");
    const tag = /#([\w-]+)/.exec(text)?.[1], category = tag ? CATS.find((c) => c.toLowerCase().startsWith(tag.toLowerCase())) || tag : "Other";
    await post("/api/money/transactions", { amount: m[1], day: today(), category, note: text.replace(m[0], "").replace(/#[\w-]+/, "").replace(/\s+/g, " ").trim() }); return { message: `Saved $${m[1]} in ${category}`, url: "#/money" };
  } }],
});
