"""Internship and job applications: a board by stage, with follow-up reminders and a history per application."""
import csv
import io
from datetime import date, timedelta

from common import records as rec
from common.features import Feature, NotFound, Response, match_all
from features.money import clean_link

STAGES = ("saved", "applied", "assessment", "interview", "offer", "rejected", "withdrawn")
OPEN = STAGES[:5]
FOLLOW_UP_DAYS = 14
feature = Feature("career", title="Internships", icon="briefcase", schema="""
CREATE TABLE IF NOT EXISTS career_applications (
    id INTEGER PRIMARY KEY, company TEXT NOT NULL, role TEXT NOT NULL DEFAULT '', stage TEXT NOT NULL DEFAULT 'saved',
    url TEXT NOT NULL DEFAULT '', location TEXT NOT NULL DEFAULT '', pay TEXT NOT NULL DEFAULT '',
    deadline TEXT, applied_on TEXT, next_step TEXT NOT NULL DEFAULT '', next_on TEXT,
    contact TEXT NOT NULL DEFAULT '', resume TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS career_events (
    id INTEGER PRIMARY KEY, application_id INTEGER NOT NULL REFERENCES career_applications(id) ON DELETE CASCADE,
    at TEXT NOT NULL, stage TEXT NOT NULL
);""")

FIELDS = {"company": rec.text(120, True), "role": rec.text(160), "stage": rec.choice(STAGES, "saved"), "url": clean_link,
          "location": rec.text(120), "pay": rec.text(60), "deadline": rec.day(), "applied_on": rec.day(), "next_step": rec.text(200),
          "next_on": rec.day(), "contact": rec.text(200), "resume": rec.text(120), "notes": rec.text(8000)}


def save(ctx, body: dict, id: int | None = None) -> dict:
    f = rec.clean(FIELDS, body, id is None)
    old = None
    if id is not None:
        old = ctx.conn.execute("SELECT * FROM career_applications WHERE id = ?", (id,)).fetchone()
        if not old:
            raise NotFound("that application no longer exists")
    moved = f.get("stage") and (not old or old["stage"] != f["stage"])
    if moved and f["stage"] in OPEN[1:] and not (f.get("applied_on") or (old and old["applied_on"])):
        f["applied_on"] = ctx.now.date().isoformat()
    if id is None:
        id = rec.insert(ctx.conn, "career_applications", f)
    else:
        rec.update(ctx.conn, "career_applications", id, f)
    if moved:
        rec.insert(ctx.conn, "career_events", {"application_id": id, "at": ctx.now.isoformat(), "stage": f["stage"]})
    return {"id": id}


def attention(a: dict, today: date) -> str | None:
    """The one thing to act on, or None."""
    def days(k):
        return (date.fromisoformat(a[k]) - today).days if a[k] else None
    if a["stage"] not in OPEN:
        return None
    n, d = days("next_on"), days("deadline")
    if n is not None and n <= 3:
        return f"{a['next_step'] or 'Next step'}: " + ("overdue" if n < 0 else "today" if n == 0 else f"in {n} day{'s' * (n > 1)}")
    if a["stage"] == "saved" and d is not None and d <= 7:
        return "Deadline passed" if d < 0 else "Apply today" if d == 0 else f"Apply within {d} day{'s' * (d > 1)}"
    if a["stage"] == "applied" and a["applied_on"] and n is None and -days("applied_on") >= FOLLOW_UP_DAYS:
        return f"No reply in {-days('applied_on')} days, follow up"
    return None


@feature.get()
def board(ctx):
    today = ctx.now.date()
    events = {}
    for e in ctx.conn.execute("SELECT * FROM career_events ORDER BY id"):
        events.setdefault(e["application_id"], []).append({"at": e["at"], "stage": e["stage"]})
    items = [{**dict(r), "events": events.get(r["id"], [])} for r in ctx.conn.execute(
        "SELECT * FROM career_applications ORDER BY COALESCE(next_on, deadline, '9999'), id DESC")]
    for a in items:
        a["attention"] = attention(a, today)
    sent = [a for a in items if a["applied_on"]]
    heard = [a for a in sent if any(e["stage"] in ("assessment", "interview", "offer") for e in a["events"])]
    return {"items": items, "stages": STAGES, "stats": {
        "applied": len(sent), "heard": len(heard), "response_rate": round(100 * len(heard) / len(sent)) if sent else None,
        "interviews": sum(any(e["stage"] == "interview" for e in a["events"]) for a in items),
        "offers": sum(a["stage"] == "offer" for a in items), "attention": sum(bool(a["attention"]) for a in items),
        "this_week": sum(a["applied_on"] > (today - timedelta(days=7)).isoformat() for a in sent)}}


@feature.post()
def create(ctx):
    return save(ctx, ctx.body)


@feature.post("<int:id>")
def edit(ctx, id):
    return save(ctx, ctx.body, id)


@feature.delete("<int:id>")
def remove(ctx, id):
    if not ctx.conn.execute("DELETE FROM career_applications WHERE id = ?", (id,)).rowcount:
        raise NotFound("that application no longer exists")


@feature.get("export")
def export(ctx):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(FIELDS)
    for r in ctx.conn.execute("SELECT * FROM career_applications ORDER BY id"):
        # A leading ' stops spreadsheets from running a cell that looks like a formula.
        w.writerow([("'" + v if isinstance(v, str) and v[:1] in "=+-@" else v) if (v := r[k]) else "" for k in FIELDS])
    return Response.download(out.getvalue().encode("utf-8-sig"), "applications.csv", "text/csv")


@feature.search
def search(ctx, q, limit):
    where, args = match_all(q, "company", "role", "location", "contact", "notes")
    return [{"title": f"{r['company']}{', ' + r['role'] if r['role'] else ''}", "url": f"#/career/{r['id']}", "snippet": r["notes"][:160],
             "meta": r["stage"].capitalize(), "icon": "briefcase", "at": r["applied_on"]} for r in ctx.conn.execute(
        f"SELECT * FROM career_applications WHERE {where} ORDER BY id DESC LIMIT ?", [*args, limit])]


@feature.tool("list", "List internship applications with stage, dates and what needs attention.")
def tool_list(ctx):
    return board(ctx)


PARAMS = {k: {"type": "string"} for k in FIELDS} | {"stage": {"type": "string", "enum": list(STAGES)}}


@feature.tool("add", "Add an internship application.", PARAMS, required=["company"], writes=True)
def tool_add(ctx, **f):
    return save(ctx, f)


@feature.tool("update", "Change an application, for example its stage or next step.", {"id": {"type": "integer"}, **PARAMS},
              required=["id"], writes=True)
def tool_update(ctx, id, **f):
    return save(ctx, f, id)


@feature.demo
def demo(ctx):
    t = ctx.now.date()

    def d(n):
        return (t + timedelta(days=n)).isoformat()
    for a in [{"company": "Example Semiconductors", "role": "FPGA Intern", "stage": "interview", "applied_on": d(-20), "next_step": "Technical interview", "next_on": d(2)},
              {"company": "Sample Robotics", "role": "Embedded Software Intern", "stage": "applied", "applied_on": d(-17), "location": "Buffalo, NY"},
              {"company": "Demo Cloud", "role": "SWE Intern", "stage": "assessment", "applied_on": d(-6), "next_step": "Online assessment", "next_on": d(5)},
              {"company": "Placeholder Power", "role": "Hardware Intern", "stage": "saved", "deadline": d(6)}]:
        save(ctx, a)
