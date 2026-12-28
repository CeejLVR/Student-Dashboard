"""Launcher: the sites and apps he opens every day, in groups, most used first."""
import os
import re
import subprocess
import sys
from pathlib import Path

from common import records as rec
from common.features import Feature, NotFound, match_all

feature = Feature("links", title="Launcher", icon="rocket", schema="""
CREATE TABLE IF NOT EXISTS links_items (
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL, grp TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '', pinned INTEGER NOT NULL DEFAULT 0,
    uses INTEGER NOT NULL DEFAULT 0, last_used TEXT
);""")

# Schemes that would run code inside the dashboard page or read local files through it.
BLOCKED = ("javascript", "data", "vbscript", "blob", "about", "file", "view-source", "program")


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


# ---------------------------------------------------------------- programs on this computer
# Stored as "program:<path>". Saving and starting one both need ctx.on_this_pc, and clean_url refuses the
# prefix, so a phone or another device on the network can never add or start a program.
PROGRAM = "program:"


def open_path(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606  (the same as a double-click in Explorer)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])


def local_only(ctx):
    if not ctx.on_this_pc:
        raise ValueError("programs can only be added and started from the computer Study Hub runs on")


def clean_path(v) -> str:
    v = str(v or "").strip().strip('"')
    if not v or len(v) > 1000 or v.startswith(("\\\\", "//")) or not Path(v).is_absolute():
        raise ValueError("enter the full path, such as C:\\Program Files\\App\\app.exe")
    if not Path(v).exists():
        raise ValueError("nothing was found at that path")
    return v


def start_menu() -> list[dict]:
    """Start Menu shortcuts, the easiest way to pick an installed program. Empty off Windows."""
    found = {}
    for base in (os.environ.get("ProgramData"), os.environ.get("APPDATA")):
        folder = Path(base, "Microsoft", "Windows", "Start Menu", "Programs") if base else None
        if folder and folder.is_dir():
            for p in folder.rglob("*.lnk"):
                if not re.search(r"uninstall|readme|release notes|website", p.stem, re.I):
                    found[p.stem] = str(p)
    return [{"name": k, "path": v} for k, v in sorted(found.items(), key=lambda kv: kv[0].lower())]


@feature.get("programs")
def programs(ctx):
    return {"available": ctx.on_this_pc, "programs": start_menu() if ctx.on_this_pc else []}


@feature.post("programs")
def add_program(ctx):
    local_only(ctx)
    path = clean_path(ctx.body.get("path"))
    f = rec.clean({"title": rec.text(100), "grp": rec.text(40), "pinned": rec.flag()}, ctx.body, False)
    f["title"] = f.get("title") or Path(path).stem[:100] or path[:100]
    return {"id": rec.insert(ctx.conn, "links_items", {**f, "url": PROGRAM + path})}


@feature.post("<int:id>/start")
def start(ctx, id):
    local_only(ctx)
    r = ctx.conn.execute("SELECT url FROM links_items WHERE id = ?", (id,)).fetchone()
    if not r or not r["url"].startswith(PROGRAM):
        raise NotFound("no such program")
    path = clean_path(r["url"][len(PROGRAM):])
    try:
        open_path(path)
    except OSError as e:
        raise ValueError(f"could not start it: {e.strerror or e}")
    used(ctx, id)


@feature.get()
def items(ctx):
    return {"on_this_pc": ctx.on_this_pc, "items": [dict(r) for r in ctx.conn.execute(
        "SELECT * FROM links_items ORDER BY pinned DESC, uses DESC, title COLLATE NOCASE")]}


@feature.post("<int:id>/used")
def used(ctx, id):
    if not ctx.conn.execute("UPDATE links_items SET uses = uses + 1, last_used = ? WHERE id = ?",
                            (ctx.now.isoformat(), id)).rowcount:
        raise NotFound("no such link")


@feature.search
def search(ctx, q, limit):
    where, args = match_all(q, "title", "url", "grp", "note")
    return [{"title": r["title"], "url": "#/links" if r["url"].startswith(PROGRAM) else r["url"], "snippet": r["note"], "meta": r["grp"] or "Launcher", "icon": "rocket"}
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
