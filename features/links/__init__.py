"""Launcher: the sites and apps he opens every day, in groups, most used first."""
import re

from common import records as rec
from common.features import Feature, NotFound, match_all

feature = Feature("links", title="Launcher", icon="rocket", schema="""
CREATE TABLE IF NOT EXISTS links_items (
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL, grp TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '', pinned INTEGER NOT NULL DEFAULT 0,
    uses INTEGER NOT NULL DEFAULT 0, last_used TEXT
);""")

# Schemes that would run code inside the dashboard page or read local files through it.
BLOCKED = ("javascript", "data", "vbscript", "blob", "about", "file", "view-source")


def clean_url(v, name="address"):
    v = str(v or "").strip()
    if not v or len(v) > 2000 or re.search(r"[\s\x00-\x1f]", v):
        raise ValueError("enter a web address or an app link such as vscode://")
    m = re.match(r"^([a-z][a-z0-9+.\-]*):(?!\d+(/|$))", v, re.I)
    if not m:
        return "https://" + v
    if m[1].lower() in BLOCKED:
        raise ValueError(f"{m[1]}: links are not allowed")
    return v


clean_url.required = True
rec.routes(feature, "links_items", {"title": rec.text(100, True), "url": clean_url, "grp": rec.text(40),
                                    "note": rec.text(300), "pinned": rec.flag()})


@feature.get()
def items(ctx):
    return {"items": [dict(r) for r in ctx.conn.execute(
        "SELECT * FROM links_items ORDER BY pinned DESC, uses DESC, title COLLATE NOCASE")]}


@feature.post("<int:id>/used")
def used(ctx, id):
    if not ctx.conn.execute("UPDATE links_items SET uses = uses + 1, last_used = ? WHERE id = ?",
                            (ctx.now.isoformat(), id)).rowcount:
        raise NotFound("no such link")


@feature.search
def search(ctx, q, limit):
    where, args = match_all(q, "title", "url", "grp", "note")
    return [{"title": r["title"], "url": r["url"], "snippet": r["note"], "meta": r["grp"] or "Launcher", "icon": "rocket"}
            for r in ctx.conn.execute(f"SELECT * FROM links_items WHERE {where} ORDER BY uses DESC LIMIT ?", [*args, limit])]


@feature.tool("list", "List the saved sites and app links.")
def tool_list(ctx):
    return items(ctx)


@feature.tool("add", "Save a site or app link to the launcher.",
              {"title": {"type": "string"}, "url": {"type": "string"}, "group": {"type": "string"}},
              required=["title", "url"], writes=True)
def tool_add(ctx, title, url, group=""):
    return {"id": rec.insert(ctx.conn, "links_items", {"title": rec.text(100, True)(title, "title"), "url": clean_url(url),
                                                       "grp": rec.text(40)(group, "group")})}


@feature.demo
def demo(ctx):
    for t, u, g, p, n in [("UB Learns", "https://ublearns.buffalo.edu/", "School", 1, 42), ("GitHub", "https://github.com/", "Code", 1, 30),
                          ("VS Code", "vscode://", "Code", 1, 25), ("Claude", "https://claude.ai/", "Code", 0, 18),
                          ("Notion", "https://www.notion.so/", "School", 0, 9)]:
        rec.insert(ctx.conn, "links_items", {"title": t, "url": u, "grp": g, "pinned": p, "uses": n})
