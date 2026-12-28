"""Formula sheet and code snippets. Both start with a built-in set he can edit, delete or add to."""
from common import records as rec
from common.features import Feature, match_all
from features.reference.builtin import FORMULAS, SNIPPETS

feature = Feature("reference", title="Reference", icon="sigma", schema="""
CREATE TABLE IF NOT EXISTS reference_formulas (
    id INTEGER PRIMARY KEY, subject TEXT NOT NULL DEFAULT '', title TEXT NOT NULL, tex TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '', pinned INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reference_snippets (
    id INTEGER PRIMARY KEY, lang TEXT NOT NULL DEFAULT '', title TEXT NOT NULL, code TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '', pinned INTEGER NOT NULL DEFAULT 0, uses INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reference_seeded (key TEXT PRIMARY KEY);   -- so a deleted built-in stays deleted
""")

rec.routes(feature, "reference_formulas", {"subject": rec.text(60), "title": rec.text(160, True), "tex": rec.text(3000, True),
                                           "notes": rec.text(2000), "pinned": rec.flag()}, "formulas")
rec.routes(feature, "reference_snippets", {"lang": rec.text(30), "title": rec.text(160, True), "code": rec.text(50000, True, strip=False),
                                           "notes": rec.text(2000), "pinned": rec.flag()}, "snippets")


def seed(conn):
    """Adds built-ins not added before. Runs on first use, not at startup, so a new database stays empty."""
    done = {r[0] for r in conn.execute("SELECT key FROM reference_seeded")}
    for subject, title, tex, notes in FORMULAS:
        key = f"f:{subject}:{title}"
        if key not in done:
            rec.insert(conn, "reference_formulas", {"subject": subject, "title": title, "tex": tex, "notes": notes})
            conn.execute("INSERT INTO reference_seeded VALUES (?)", (key,))
    for lang, title, notes, code in SNIPPETS:
        key = f"s:{lang}:{title}"
        if key not in done:
            rec.insert(conn, "reference_snippets", {"lang": lang, "title": title, "notes": notes, "code": code.strip("\n") + "\n"})
            conn.execute("INSERT INTO reference_seeded VALUES (?)", (key,))


@feature.get()
def everything(ctx):
    seed(ctx.conn)
    return {"formulas": [dict(r) for r in ctx.conn.execute("SELECT * FROM reference_formulas ORDER BY pinned DESC, id")],
            "snippets": [dict(r) for r in ctx.conn.execute("SELECT * FROM reference_snippets ORDER BY pinned DESC, uses DESC, id")]}


@feature.post("snippets/<int:id>/used")
def used(ctx, id):
    ctx.conn.execute("UPDATE reference_snippets SET uses = uses + 1 WHERE id = ?", (id,))


@feature.search
def search(ctx, q, limit):
    seed(ctx.conn)
    where, args = match_all(q, "title", "subject", "tex", "notes")
    out = [{"title": r["title"], "url": f"#/reference?id={r['id']}", "snippet": r["notes"], "meta": f"Formula, {r['subject']}", "icon": "sigma"}
           for r in ctx.conn.execute(f"SELECT * FROM reference_formulas WHERE {where} LIMIT ?", [*args, limit])]
    where, args = match_all(q, "title", "lang", "code", "notes")
    return (out + [{"title": r["title"], "url": f"#/reference?tab=snippets&id={r['id']}", "snippet": r["code"][:120], "meta": f"Snippet, {r['lang']}",
                    "icon": "code"} for r in ctx.conn.execute(f"SELECT * FROM reference_snippets WHERE {where} LIMIT ?", [*args, limit])])[:limit]


@feature.tool("find", "Search the formula sheet and code snippets, with full contents.", {"query": {"type": "string"}}, required=["query"])
def find(ctx, query):
    seed(ctx.conn)
    where, args = match_all(query, "title", "subject", "tex", "notes")
    f = [dict(r) for r in ctx.conn.execute(f"SELECT * FROM reference_formulas WHERE {where} LIMIT 20", args)]
    where, args = match_all(query, "title", "lang", "code", "notes")
    return {"formulas": f, "snippets": [dict(r) for r in ctx.conn.execute(f"SELECT * FROM reference_snippets WHERE {where} LIMIT 20", args)]}


@feature.tool("add_snippet", "Save a code snippet.", {k: {"type": "string"} for k in ("title", "lang", "code", "notes")},
              required=["title", "code"], writes=True)
def add_snippet(ctx, title, code, lang="", notes=""):
    return {"id": rec.insert(ctx.conn, "reference_snippets", {"title": rec.text(160, True)(title, "title"), "code": rec.text(50000, True, False)(code, "code"),
                                                              "lang": rec.text(30)(lang, "lang"), "notes": rec.text(2000)(notes, "notes")})}


@feature.tool("add_formula", "Save a formula written in LaTeX.", {k: {"type": "string"} for k in ("title", "tex", "subject", "notes")},
              required=["title", "tex"], writes=True)
def add_formula(ctx, title, tex, subject="", notes=""):
    return {"id": rec.insert(ctx.conn, "reference_formulas", {"title": rec.text(160, True)(title, "title"), "tex": rec.text(3000, True)(tex, "tex"),
                                                              "subject": rec.text(60)(subject, "subject"), "notes": rec.text(2000)(notes, "notes")})}
