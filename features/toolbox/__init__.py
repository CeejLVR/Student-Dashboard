"""Engineering toolbox. The maths runs in the browser (web/calc.js); this keeps the calculator history."""
from common.features import Feature

KEEP = 200
feature = Feature("toolbox", title="Toolbox", icon="calc", schema="""
CREATE TABLE IF NOT EXISTS toolbox_history (
    id INTEGER PRIMARY KEY, expression TEXT NOT NULL, result TEXT NOT NULL, at TEXT NOT NULL
);""")


@feature.get("history")
def history(ctx):
    return {"items": [dict(r) for r in ctx.conn.execute(
        "SELECT * FROM toolbox_history ORDER BY id DESC LIMIT ?", (KEEP,))]}


@feature.post("history")
def remember(ctx):
    expr, result = (str(ctx.body.get(k, "")).strip()[:500] for k in ("expression", "result"))
    if not expr or not result:
        raise ValueError("expression and result are required")
    cur = ctx.conn.execute("INSERT INTO toolbox_history(expression, result, at) VALUES (?, ?, ?)",
                           (expr, result, ctx.now.isoformat()))
    ctx.conn.execute("DELETE FROM toolbox_history WHERE id <= ?", (cur.lastrowid - KEEP,))
    return {"id": cur.lastrowid}


@feature.delete("history")
def clear(ctx):
    ctx.conn.execute("DELETE FROM toolbox_history")
