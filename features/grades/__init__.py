"""GPA record and what-if grades. Course weights and scores come from the Tracker; this stores what the
Tracker doesn't have: credits, past courses and each syllabus's letter cutoffs. Maths is in toolbox/web/calc.js."""
import json
import re

from common import records as rec
from common.features import Feature, NotFound

LETTERS = ("A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "F", "P", "S", "U", "W", "I", "TR")
feature = Feature("grades", title="Grades", icon="cap", schema="""
CREATE TABLE IF NOT EXISTS grades_past (
    id INTEGER PRIMARY KEY, term TEXT NOT NULL DEFAULT '', code TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
    credits REAL NOT NULL, grade TEXT NOT NULL, major INTEGER NOT NULL DEFAULT 0, counts INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS grades_courses (
    course_id INTEGER PRIMARY KEY REFERENCES courses(id) ON DELETE CASCADE,
    credits REAL, major INTEGER NOT NULL DEFAULT 0, cutoffs TEXT, finished INTEGER NOT NULL DEFAULT 0
);""")

rec.routes(feature, "grades_past", {
    "term": rec.text(40), "code": rec.text(40, True), "title": rec.text(160), "credits": rec.number(0, 30, True),
    "grade": rec.choice(LETTERS, "A"), "major": rec.flag(), "counts": rec.flag()}, "past")


@feature.get()
def data(ctx):
    c = ctx.conn
    extra = {r["course_id"]: dict(r) for r in c.execute("SELECT * FROM grades_courses")}
    out = []
    for co in c.execute("SELECT id, name, code, term FROM courses ORDER BY name"):
        x = extra.get(co["id"], {})
        items = [dict(r) for r in c.execute(
            "SELECT 'assignment' AS type, id, title, weight, score, category, due_at AS at FROM assignments WHERE course_id = ? AND weight > 0 "
            "UNION ALL SELECT 'exam', id, title, weight, score, category, exam_at FROM exams WHERE course_id = ? AND weight > 0 ORDER BY at",
            (co["id"], co["id"]))]
        cats = [dict(r) for r in c.execute("SELECT name, weight, drop_lowest FROM grade_categories WHERE course_id = ?", (co["id"],))]
        out.append({**dict(co), "credits": x.get("credits"), "major": x.get("major", 0), "finished": x.get("finished", 0),
                    "cutoffs": json.loads(x["cutoffs"]) if x.get("cutoffs") else None, "items": items, "categories": cats})
    past = [dict(r) for r in c.execute("SELECT * FROM grades_past ORDER BY id DESC")]
    return {"courses": out, "past": past, "letters": LETTERS, "target": ctx.setting("target", 3.5),
            "guesses": ctx.setting("guesses", {})}


@feature.post("courses/<int:id>")
def save_course(ctx, id):
    if not ctx.conn.execute("SELECT 1 FROM courses WHERE id = ?", (id,)).fetchone():
        raise NotFound("no such course")
    f = rec.clean({"credits": rec.number(0, 30), "major": rec.flag(), "finished": rec.flag()}, ctx.body, False)
    if "cutoffs" in ctx.body:
        cut = ctx.body["cutoffs"]
        if cut:
            cut = {k: rec.number(0, 200, True)(cut.get(k), f"{k} cutoff") for k in LETTERS[:10]}
            vals = list(cut.values())
            if vals != sorted(vals, reverse=True):
                raise ValueError("each cutoff must be lower than the grade above it")
        f["cutoffs"] = json.dumps(cut) if cut else None
    ctx.conn.execute("INSERT OR IGNORE INTO grades_courses(course_id) VALUES (?)", (id,))
    if f:
        ctx.conn.execute(f"UPDATE grades_courses SET {', '.join(k + ' = ?' for k in f)} WHERE course_id = ?", [*f.values(), id])


@feature.post("guesses")
def set_guesses(ctx):
    """What-if scores, keyed "course:type:item". Never touches the Tracker's real scores."""
    g = ctx.body.get("guesses")
    if not isinstance(g, dict) or len(g) > 1000 or not all(re.fullmatch(r"\d+:(assignment|exam):\d+", k) for k in g):
        raise ValueError("guesses must map items to scores")
    ctx.set_setting("guesses", {k: rec.number(0, 150, True)(v, "score") for k, v in g.items()})


@feature.post("target")
def set_target(ctx):
    ctx.set_setting("target", rec.number(0, 4, True)(ctx.body.get("target"), "target GPA"))


@feature.tool("data", "Current courses with weights, scores and credits, plus past courses and grades.")
def tool_data(ctx):
    return data(ctx)


@feature.demo
def demo(ctx):
    for term, code, title, cr, g, mj in [("Fall 2025", "CSE 115", "Intro to CS I", 4, "A", 1), ("Fall 2025", "MTH 141", "Calculus I", 4, "B+", 0),
                                         ("Spring 2026", "CSE 116", "Intro to CS II", 4, "A-", 1), ("Spring 2026", "MTH 142", "Calculus II", 4, "B", 0),
                                         ("Spring 2026", "PHY 107", "Physics I", 4, "B+", 0)]:
        rec.insert(ctx.conn, "grades_past", {"term": term, "code": code, "title": title, "credits": cr, "grade": g, "major": mj})
    for r in ctx.conn.execute("SELECT id FROM courses").fetchall():
        ctx.conn.execute("INSERT OR IGNORE INTO grades_courses(course_id, credits, major) VALUES (?, 4, 1)", (r["id"],))
