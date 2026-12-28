"""Simple money tracking: spending and income, monthly budgets per category, subscriptions, bank CSV import.

Amounts are whole cents. A transaction's amount is always positive; `kind` says which way it went.
"""
import calendar
import csv
import io
import re
from collections import Counter
from datetime import date, datetime, timedelta

from common import records as rec
from common.features import Feature, NotFound, match_all

feature = Feature("money", title="Money", icon="wallet", schema="""
CREATE TABLE IF NOT EXISTS money_transactions (
    id INTEGER PRIMARY KEY, day TEXT NOT NULL, amount INTEGER NOT NULL, kind TEXT NOT NULL DEFAULT 'expense',
    category TEXT NOT NULL DEFAULT 'Other', note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS money_day ON money_transactions(day);
CREATE TABLE IF NOT EXISTS money_budgets (category TEXT PRIMARY KEY, amount INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS money_subscriptions (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, amount INTEGER NOT NULL, cycle TEXT NOT NULL DEFAULT 'monthly',
    anchor TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'Subscriptions', url TEXT NOT NULL DEFAULT '',
    trial_ends TEXT, active INTEGER NOT NULL DEFAULT 1, note TEXT NOT NULL DEFAULT ''
);""")

CATEGORIES = ["Food", "Groceries", "Rent and bills", "Transport", "School", "Fun", "Subscriptions", "Health", "Shopping", "Other"]
MONTHS = {"monthly": 1, "quarterly": 3, "semester": 6, "yearly": 12}
PER_YEAR = {"weekly": 52, "monthly": 12, "quarterly": 4, "semester": 2, "yearly": 1}


def clean_link(v, name):
    v = rec.text(500)(v, name)
    if v and not re.match(r"https?://", v, re.I):
        if ":" in v.split("/")[0]:
            raise ValueError("the link must be a web address")
        v = "https://" + v
    return v


rec.routes(feature, "money_transactions", {
    "day": rec.day(True), "amount": rec.cents(), "kind": rec.choice(("expense", "income"), "expense"),
    "category": rec.text(40), "note": rec.text(300)}, "transactions")
rec.routes(feature, "money_subscriptions", {
    "name": rec.text(100, True), "amount": rec.cents(minimum=0), "cycle": rec.choice(tuple(PER_YEAR), "monthly"),
    "anchor": rec.day(True), "category": rec.text(40), "url": clean_link, "trial_ends": rec.day(), "active": rec.flag(),
    "note": rec.text(300)}, "subscriptions")


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def next_charge(anchor: date, cycle: str, today: date) -> date:
    """First charge on or after today. Counts from the anchor each time, so a plan billed on the 31st
    goes to Feb 28 and then back to Mar 31."""
    if anchor >= today:
        return anchor
    if cycle == "weekly":
        return anchor + timedelta(days=-(-(today - anchor).days // 7) * 7)
    step = MONTHS[cycle]
    k = ((today.year - anchor.year) * 12 + today.month - anchor.month) // step
    while add_months(anchor, k * step) < today:
        k += 1
    return add_months(anchor, k * step)


def subscriptions(conn, today: date) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM money_subscriptions"):
        nxt = next_charge(date.fromisoformat(r["anchor"]), r["cycle"], today)
        trial = date.fromisoformat(r["trial_ends"]) if r["trial_ends"] else None
        out.append({**dict(r), "next": nxt.isoformat(), "days": (nxt - today).days,
                    "yearly": r["amount"] * PER_YEAR[r["cycle"]], "monthly": round(r["amount"] * PER_YEAR[r["cycle"]] / 12),
                    "trial_days": (trial - today).days if trial and trial >= today else None})
    return sorted(out, key=lambda s: (not s["active"], s["next"], s["name"].lower()))


def month_view(conn, month: str, today: date) -> dict:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise ValueError("month must look like 2027-02")
    y, m = map(int, month.split("-"))
    last = date(y, m, calendar.monthrange(y, m)[1])
    tx = [dict(r) for r in conn.execute("SELECT * FROM money_transactions WHERE day BETWEEN ? AND ? ORDER BY day DESC, id DESC",
                                        (f"{month}-01", last.isoformat()))]
    spent = Counter()
    for t in tx:
        if t["kind"] == "expense":
            spent[t["category"]] += t["amount"]
    budgets = {r["category"]: r["amount"] for r in conn.execute("SELECT * FROM money_budgets")}
    cats = [{"category": c, "spent": spent[c], "budget": budgets.get(c)} for c in sorted(set(spent) | set(budgets),
                                                                                       key=lambda c: (-spent[c], c))]
    subs = subscriptions(conn, today)
    current = month == today.isoformat()[:7]
    due = [s for s in subs if s["active"] and current and s["next"] <= last.isoformat()]
    # A charge due today that is already logged must not be counted twice.
    logged = {(t["day"], t["note"], t["amount"]) for t in tx}
    upcoming = sum(s["amount"] for s in due if (s["next"], s["name"], s["amount"]) not in logged)
    total_budget, total = sum(budgets.values()), sum(spent.values())
    left = total_budget - total - upcoming if budgets else None
    days_left = (last - today).days + 1 if current else None
    trend = []
    for k in range(5, -1, -1):
        d = add_months(date(y, m, 1), -k).isoformat()[:7]
        trend.append({"month": d, "spent": conn.execute("SELECT COALESCE(SUM(amount), 0) FROM money_transactions "
                                                        "WHERE kind = 'expense' AND substr(day, 1, 7) = ?", (d,)).fetchone()[0]})
    return {"month": month, "transactions": tx, "categories": cats, "spent": total,
            "income": sum(t["amount"] for t in tx if t["kind"] == "income"), "budget": total_budget if budgets else None,
            "upcoming_subs": upcoming, "left": left, "days_left": days_left,
            "per_day": left // days_left if left is not None and days_left and left > 0 else None, "trend": trend,
            "subscriptions": subs, "subs_monthly": round(sum(s["yearly"] for s in subs if s["active"]) / 12),
            "subs_yearly": sum(s["yearly"] for s in subs if s["active"]), "all_categories": sorted(
                set(CATEGORIES) | set(spent) | set(budgets), key=lambda c: (c not in CATEGORIES, CATEGORIES.index(c) if c in CATEGORIES else 0, c))}


@feature.get()
def overview(ctx):
    today = ctx.now.date()
    return month_view(ctx.conn, ctx.query.get("month") or today.isoformat()[:7], today)


@feature.post("budgets")
def set_budgets(ctx):
    b = ctx.body.get("budgets")
    if not isinstance(b, dict):
        raise ValueError("budgets must be an object")
    for cat, amount in b.items():
        cat = rec.text(40, True)(cat, "category")
        c = rec.cents(False, 0)(amount, cat)
        if c:
            ctx.conn.execute("INSERT OR REPLACE INTO money_budgets(category, amount) VALUES (?, ?)", (cat, c))
        else:
            ctx.conn.execute("DELETE FROM money_budgets WHERE category = ?", (cat,))


@feature.post("subscriptions/<int:id>/paid")
def log_payment(ctx, id):
    r = ctx.conn.execute("SELECT * FROM money_subscriptions WHERE id = ?", (id,)).fetchone()
    if not r:
        raise NotFound("no such subscription")
    if not r["amount"]:
        raise ValueError("a free plan has nothing to log")
    return {"id": rec.insert(ctx.conn, "money_transactions", {
        "day": ctx.now.date().isoformat(), "amount": r["amount"], "category": r["category"] or "Subscriptions", "note": r["name"]})}


# ---------------------------------------------------------------- bank CSV import

def _amount(v):
    s = str(v or "").replace("$", "").replace(",", "").strip()
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")")
    try:
        f = float(s.strip("()"))
    except ValueError:
        return None
    return round((-f if neg else f) * 100)


def _day(v):
    v = str(v or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y"):
        try:
            return datetime.strptime(v[:10], fmt).date().isoformat()
        except ValueError:
            pass
    return None


def parse_csv(text: str, flip: bool = False) -> list[dict]:
    """Rows from a bank export. Negative amounts are spending unless `flip` (some cards export it reversed)."""
    rows = [r for r in csv.reader(io.StringIO(text.lstrip("\ufeff"))) if any(c.strip() for c in r)]

    def col(head, *names):
        return next((i for n in names for i, h in enumerate(head) if n in h), None)
    for at, r in enumerate(rows[:15]):
        head = [c.strip().lower() for c in r]
        d = col(head, "transaction date", "posting date", "date")
        n, a = col(head, "description", "merchant", "payee", "name", "memo"), col(head, "amount")
        debit, credit = col(head, "debit", "withdraw"), col(head, "credit", "deposit")
        if d is not None and n is not None and (a is not None or debit is not None):
            break
    else:
        raise ValueError("could not find date, description and amount columns in that file")
    out = []
    for r in rows[at + 1:]:
        r = r + [""] * (len(head) - len(r))
        day = _day(r[d])
        if a is not None:
            cents = _amount(r[a])
        else:
            out_c, in_c = _amount(r[debit]), _amount(r[credit]) if credit is not None else None
            cents = -abs(out_c) if out_c else abs(in_c) if in_c else None
        if not day or not cents:
            continue
        cents = -cents if flip else cents
        out.append({"day": day, "amount": abs(cents), "kind": "expense" if cents < 0 else "income", "note": " ".join(r[n].split())[:300]})
    return out


def merchant(note: str) -> str:
    """Name without store numbers, so "TIM HORTONS #1234" and "#881" share a category."""
    return " ".join(re.sub(r"[^a-z ]", " ", note.lower()).split()[:3])


@feature.post("import", limit=5_000_000)
def import_csv(ctx):
    """Preview by default; with commit=true, saves rows that are not already there."""
    rows = parse_csv(str(ctx.body.get("csv", "")), bool(ctx.body.get("flip")))
    known, have = {}, Counter()
    for r in ctx.conn.execute("SELECT * FROM money_transactions ORDER BY id"):
        have[(r["day"], r["amount"], r["kind"], r["note"])] += 1
        known[merchant(r["note"])] = r["category"]
    new = []
    for r in rows:
        key = (r["day"], r["amount"], r["kind"], r["note"])
        if have[key]:
            have[key] -= 1
            continue
        new.append({**r, "category": known.get(merchant(r["note"]), "Other")})
    if ctx.body.get("commit"):
        for r in new:
            rec.insert(ctx.conn, "money_transactions", r)
    return {"found": len(rows), "new": len(new), "duplicates": len(rows) - len(new), "rows": new[:300]}


@feature.search
def search(ctx, q, limit):
    where, args = match_all(q, "note", "category")
    hits = [{"title": f"{r['note'] or r['category']}: ${r['amount'] / 100:,.2f}", "url": f"#/money?month={r['day'][:7]}", "at": r["day"],
             "meta": r["category"], "icon": "wallet"} for r in ctx.conn.execute(
        f"SELECT * FROM money_transactions WHERE {where} ORDER BY day DESC LIMIT ?", [*args, limit])]
    where, args = match_all(q, "name", "note")
    return [{"title": r["name"], "url": "#/money", "meta": "Subscription", "icon": "wallet"} for r in ctx.conn.execute(
        f"SELECT * FROM money_subscriptions WHERE {where} LIMIT ?", [*args, limit])] + hits


@feature.tool("month", "Spending, budgets and subscriptions for a month. Amounts are in cents.", {"month": {"type": "string", "description": "YYYY-MM, default this month"}})
def tool_month(ctx, month=""):
    ctx.query = {"month": month}
    return overview(ctx)


@feature.tool("add_expense", "Record a purchase in dollars.", {"amount": {"type": "number"}, "category": {"type": "string"},
              "note": {"type": "string"}, "day": {"type": "string", "description": "YYYY-MM-DD, default today"}}, required=["amount"], writes=True)
def tool_add(ctx, amount, category="Other", note="", day=""):
    return {"id": rec.insert(ctx.conn, "money_transactions", {
        "day": rec.day(True)(day or ctx.now.date().isoformat(), "day"), "amount": rec.cents()(amount, "amount"),
        "category": rec.text(40)(category, "category") or "Other", "note": rec.text(300)(note, "note")})}


@feature.demo
def demo(ctx):
    t = ctx.now.date()
    for back, amt, cat, note in [(0, 1245, "Food", "Tim Hortons"), (1, 6430, "Groceries", "Wegmans"), (3, 1899, "Food", "Moe's"),
                                 (6, 3500, "Transport", "Gas"), (12, 8900, "School", "Textbook"), (33, 21000, "Groceries", "Wegmans"),
                                 (40, 5200, "Fun", "Concert"), (65, 18000, "Food", "Dining"), (95, 24000, "School", "Lab kit")]:
        rec.insert(ctx.conn, "money_transactions", {"day": (t - timedelta(days=back)).isoformat(), "amount": amt, "category": cat, "note": note})
    for c, a in [("Food", 20000), ("Groceries", 25000), ("Transport", 8000), ("Fun", 6000)]:
        ctx.conn.execute("INSERT INTO money_budgets VALUES (?, ?)", (c, a))
    for n, a, cyc, ahead in [("Spotify Student", 599, "monthly", 4), ("Claude Pro", 2000, "monthly", 11), ("Amazon Prime Student", 6900, "yearly", 60)]:
        rec.insert(ctx.conn, "money_subscriptions", {"name": n, "amount": a, "cycle": cyc, "anchor": (t + timedelta(days=ahead)).isoformat()})
