"""The smallest complete feature module: a list of quotes. See docs/feature-modules.md.

Folders starting with _ are not loaded, so this never shows up in the app. Copy it to start a new one.
"""
from common.features import Feature, NotFound, match_all

feature = Feature("quotes", title="Quotes", icon="spark", schema="""
CREATE TABLE IF NOT EXISTS quotes_items (
    id         INTEGER PRIMARY KEY,
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL
);""")


@feature.get()  # GET /api/quotes
def list_quotes(ctx):
    return {"items": [dict(r) for r in ctx.conn.execute("SELECT * FROM quotes_items ORDER BY id DESC")]}


@feature.post()  # POST /api/quotes {"text": "..."}
def add_quote(ctx):
    text = str(ctx.body.get("text", "")).strip()
    if not text:
        raise ValueError("write something first")  # shown to the user, HTTP 400
    cur = ctx.conn.execute("INSERT INTO quotes_items(text, created_at) VALUES (?, ?)", (text, ctx.now.isoformat()))
    return {"id": cur.lastrowid}  # committed for you


@feature.delete("<int:id>")  # DELETE /api/quotes/3
def delete_quote(ctx, id):
    if not ctx.conn.execute("DELETE FROM quotes_items WHERE id = ?", (id,)).rowcount:
        raise NotFound("no such quote")


@feature.tool("list", "List saved quotes, newest first.")
def tool_list(ctx):
    return list_quotes(ctx)


@feature.tool("add", "Save a quote.", {"text": {"type": "string"}}, required=["text"], writes=True)
def tool_add(ctx, text):
    ctx.body = {"text": text}
    return add_quote(ctx)


@feature.search
def search(ctx, q, limit):
    where, args = match_all(q, "text")
    rows = ctx.conn.execute(f"SELECT * FROM quotes_items WHERE {where} ORDER BY id DESC LIMIT ?", [*args, limit])
    return [{"title": r["text"][:80], "url": f"#/quotes?id={r['id']}", "at": r["created_at"]} for r in rows]


@feature.demo
def demo(ctx):
    ctx.conn.execute("INSERT INTO quotes_items(text, created_at) VALUES ('Make it work, then make it right.', ?)",
                     (ctx.now.isoformat(),))
