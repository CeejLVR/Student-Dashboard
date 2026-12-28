"""The hub itself: one search across every feature, module status, and backup/restore."""
from __future__ import annotations

import sys
from urllib.parse import quote

from common import features as mods
from common.features import Ctx, Feature, Response, match_all
from features.hub import backup

feature = Feature("hub", title="Hub")

MAX_BACKUP_BYTES = 8_000_000_000


@feature.get("info")
def info(ctx):
    """Which modules are running, and why any was skipped (Settings > Backup and modules)."""
    return {"features": [{"id": f.id, "title": f.title} for f in mods.features().values() if f.id != "hub"],
            "errors": dict(mods.load_errors)}


@feature.get("search")
def search_everything(ctx):
    """Results from the core tables and from every module that registered a search provider."""
    q = " ".join(ctx.query.get("q", "").split())[:200]
    limit = max(1, min(int(ctx.query.get("limit") or 5), 50))
    only = ctx.query.get("in")
    groups, errors = [], {}
    if len(q) < 2:
        return {"q": q, "groups": [], "errors": {}}
    core = [("deadlines", "Deadlines", "tracker", _deadlines), ("courses", "Courses", "study", _courses),
            ("files", "Course files", "file", _files)]
    provided = [(f.id, f.title, f.icon, f.search_fn) for f in mods.features().values() if f.search_fn]
    for gid, title, icon, fn in [*provided, *core]:
        if only and gid != only:
            continue
        try:
            results = list(fn(Ctx(ctx.conn, ctx.cfg, ctx.query, feature=gid), q, limit))[:limit]
        except Exception as e:  # one broken provider must not hide everyone else's results
            errors[gid] = f"{e.__class__.__name__}: {e}"
            print(f"Search in '{gid}' failed: {errors[gid]}", file=sys.stderr)
            continue
        if results:
            groups.append({"id": gid, "title": title, "icon": icon, "results": results})
    return {"q": q, "groups": groups, "errors": errors}


def _deadlines(ctx, q, limit):
    where, args = match_all(q, "x.title", "x.kind", "co.code", "co.name")
    rows = ctx.conn.execute(f"""
        SELECT x.*, co.name AS course, co.code FROM (
            SELECT id, course_id, title, COALESCE(kind, 'assignment') AS kind, due_at AS at FROM assignments
            UNION ALL SELECT id, course_id, title, 'exam', exam_at FROM exams) x
        JOIN courses co ON co.id = x.course_id WHERE {where}
        ORDER BY (x.at IS NULL), ABS(julianday(x.at) - julianday('now', 'localtime')) LIMIT ?""", [*args, limit])
    return [{"title": r["title"], "meta": f"{r['code'] or r['course']} · {r['kind']}", "at": r["at"],
             "url": f"#/tracker?course={quote(r['course'])}"} for r in rows]


def _courses(ctx, q, limit):
    where, args = match_all(q, "name", "code")
    return [{"title": r["name"], "meta": r["term"] or "", "url": f"#/tracker?course={quote(r['name'])}"}
            for r in ctx.conn.execute(f"SELECT * FROM courses WHERE {where} LIMIT ?", [*args, limit])]


def _files(ctx, q, limit):
    from web.api import search_api

    found = search_api(ctx.conn, ctx.cfg, q, mode="keyword", k=limit)["results"]
    return [{"title": f"{r['source_name']}, p.{r['page']}", "snippet": r["snippet"], "meta": r["course"],
             "url": r["open_url"]} for r in found]


# ---- backup and restore

@feature.get("backups")
def list_backups(ctx):
    return backup.listing(ctx.data_dir)


@feature.post("backups")
def make_backup(ctx):
    path = backup.create(ctx.conn, ctx.data_dir, "manual")
    return {"name": path.name, **backup.listing(ctx.data_dir)}


@feature.get("backups/<str:name>")
def download_backup(ctx, name):
    return Response.download(backup.find(ctx.data_dir, name), name, "application/zip")


@feature.delete("backups/<str:name>")
def delete_backup(ctx, name):
    backup.find(ctx.data_dir, name).unlink()


@feature.post("backups/<str:name>/restore")
def restore_saved(ctx, name):
    return backup.restore(ctx.conn, ctx.data_dir, backup.find(ctx.data_dir, name))


@feature.post("restore", upload=True, limit=MAX_BACKUP_BYTES)
def restore_upload(ctx):
    return backup.restore(ctx.conn, ctx.data_dir, ctx.upload)


@feature.get("export")
def export_readable(ctx):
    """Every table as JSON and CSV, for reading elsewhere. Backups are what restore uses."""
    return Response.download(backup.export_tables(ctx.conn), f"study-hub-export-{ctx.now:%Y-%m-%d}.zip",
                             "application/zip")
