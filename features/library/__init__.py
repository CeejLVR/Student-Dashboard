"""Library: everything Christian reads and collects. Imports files, notes and web pages, and serves the reader.

Rules kept here:
- Originals are only ever opened for reading. Uploads are stored byte-for-byte in the data folder.
- Everything the reader needs (page images, text) comes from the original or a derived "view" PDF in the
  data folder, so it can all be rebuilt.
- Every feature works with no AI. The one cloud job (handwriting) is optional and behind the cloud switch.
"""
from __future__ import annotations

import json
import re
import threading
from collections import OrderedDict
from pathlib import Path

from common import cloud as cloud_mod
from common.db import connect, get_or_create_course
from common.features import Feature, NotFound, Response, match_all
from features.library import classify, clip, handwriting, importer, watch
from features.library.convert import SUPPORTED, ConvertError
from ingest.chunking import LIGATURES
from features.library.schema import FTS, SCHEMA

feature = Feature("library", title="Library", icon="library", schema=SCHEMA, optional_schema=FTS, files=["library"])

COLORS = ("yellow", "green", "blue", "pink", "purple")
STATUSES = ("none", "to_read", "reading", "done")
_watchers: dict[str, watch.Watcher] = {}
_render_lock = threading.Lock()   # MuPDF is not thread-safe
_images: OrderedDict = OrderedDict()


@feature.migrate
def migrate(conn):
    importer.adopt(conn)


def _watcher(ctx) -> watch.Watcher | None:
    """The watcher starts with the first page load, so command-line jobs never start one."""
    if not ctx.cfg.get("library", {}).get("watch", True):
        return None
    key = str(ctx.data_dir)
    w = _watchers.get(key)
    if not w or not w.is_alive():
        w = _watchers[key] = watch.Watcher(ctx.cfg, lambda: connect(key))
        w.start()
    return w


# ------------------------------------------------------------ items

ITEM_SQL = """SELECT i.id, i.type, i.path, i.page_count, i.item_date, i.sha256, i.ocr_pages, i.course_id, co.name AS course,
    co.code, f.title, f.origin, f.source_url, f.author, f.site, f.published, f.sort_state, f.sort_reason, f.suggestions,
    f.view_path, f.missing, f.note, f.words, f.added_at, f.converter,
    COALESCE(r.status, 'none') AS status, COALESCE(r.priority, 0) AS priority, r.due, COALESCE(r.page, 0) AS page,
    COALESCE(r.furthest, 0) AS furthest, r.last_read_at, r.finished_at, r.listed_at,
    (SELECT COUNT(*) FROM lib_highlights h WHERE h.item_id = i.id) AS highlights
    FROM items i JOIN courses co ON co.id = i.course_id LEFT JOIN lib_files f ON f.item_id = i.id
    LEFT JOIN lib_reading r ON r.item_id = i.id"""


def _item(r, tags=(), collections=()) -> dict:
    d = dict(r)
    d["name"] = Path(d.pop("path")).name
    d["title"] = d["title"] or Path(d["name"]).stem
    d["suggestions"] = json.loads(d["suggestions"] or "[]")
    d["no_text"] = len(json.loads(d.pop("ocr_pages") or "[]"))
    d["version"] = d.pop("sha256")[:12]
    d["progress"] = round(100 * min(1, d["furthest"] / d["page_count"])) if d["page_count"] else 0
    if d["status"] == "done":
        d["progress"] = 100
    d.pop("view_path")
    d["tags"], d["collections"] = list(tags), list(collections)
    return d


def _all_items(conn, where: str = "", args=()) -> list[dict]:
    tags, cols = {}, {}
    for r in conn.execute("SELECT it.item_id, t.name FROM lib_item_tags it JOIN lib_tags t ON t.id = it.tag_id ORDER BY t.name"):
        tags.setdefault(r["item_id"], []).append(r["name"])
    for r in conn.execute("SELECT item_id, collection_id FROM lib_collection_items"):
        cols.setdefault(r["item_id"], []).append(r["collection_id"])
    return [_item(r, tags.get(r["id"], ()), cols.get(r["id"], ()))
            for r in conn.execute(f"{ITEM_SQL} {where} ORDER BY COALESCE(f.added_at, i.ingested_at) DESC, i.id DESC", args)]


def _one(conn, item_id: int) -> dict:
    found = _all_items(conn, "WHERE i.id = ?", (item_id,))
    if not found:
        raise NotFound("That file isn't in the library any more")
    return found[0]


@feature.get("items")
def list_items(ctx):
    _watcher(ctx)
    c = ctx.conn
    return {"items": _all_items(c),
            "collections": [dict(r) for r in c.execute("SELECT id, name, color, description FROM lib_collections ORDER BY name")],
            "tags": [r["name"] for r in c.execute("SELECT DISTINCT t.name FROM lib_tags t JOIN lib_item_tags i ON i.tag_id = t.id ORDER BY t.name")],
            "courses": [dict(r) for r in c.execute("SELECT id, name, code FROM courses ORDER BY name = 'General', name")],
            "supported": sorted(SUPPORTED)}


@feature.get("badge")
def badge(ctx):
    _watcher(ctx)
    return {"unsorted": ctx.conn.execute("SELECT COUNT(*) FROM lib_files WHERE sort_state IN ('guess', 'unsorted')").fetchone()[0]}


@feature.post("upload", upload=True, limit=600_000_000)
def upload(ctx):
    """Raw file body. Query: name, folder (as dropped), course_id."""
    _watcher(ctx)
    work = importer.root(ctx.cfg) / "incoming"
    work.mkdir(parents=True, exist_ok=True)
    tmp = work / f"up-{ctx.upload.name}"
    import shutil

    shutil.copyfile(ctx.upload, tmp)
    course = ctx.query.get("course_id")
    return {"results": importer.add_upload(ctx.conn, ctx.cfg, ctx.query.get("name") or "file", tmp,
                                           int(course) if course else None, ctx.query.get("folder", ""))}


@feature.post("items")
def change_items(ctx):
    """Change one or many items: {ids, course_id?, title?, note?, add_tags?, remove_tags?, tags?, collection_id?,
    in_collection?, status?, priority?, due?, confirm?}"""
    b, c = ctx.body, ctx.conn
    ids = [int(i) for i in b.get("ids", [])]
    for i in ids:
        it = _one(c, i)
        if b.get("course_id") or b.get("course_name"):
            cid = int(b["course_id"]) if b.get("course_id") else get_or_create_course(c, str(b["course_name"]).strip()[:200])
            if not c.execute("SELECT 1 FROM courses WHERE id = ?", (cid,)).fetchone():
                raise ValueError("that course doesn't exist")
            c.execute("UPDATE items SET course_id = ? WHERE id = ?", (cid, i))
            c.execute("UPDATE lib_files SET sort_state = 'manual', sort_reason = NULL WHERE item_id = ?", (i,))
            if it["course_id"] != cid or it["sort_state"] == "guess":
                classify.learn(c, f"{it['name']} {it['title']} {it['site'] or ''}", cid)
            importer.reindex(c, ctx.cfg, i)
        if b.get("confirm"):
            c.execute("UPDATE lib_files SET sort_state = 'manual' WHERE item_id = ?", (i,))
        for key in ("title", "note"):
            if key in b:
                c.execute(f"UPDATE lib_files SET {key} = ? WHERE item_id = ?", (str(b[key]).strip()[:5000] or None, i))
        if "tags" in b:
            c.execute("DELETE FROM lib_item_tags WHERE item_id = ?", (i,))
        for t in [*b.get("tags", []), *b.get("add_tags", [])]:
            t = str(t).strip().lstrip("#")[:40]
            if t:
                c.execute("INSERT OR IGNORE INTO lib_tags(name) VALUES (?)", (t,))
                c.execute("INSERT OR IGNORE INTO lib_item_tags SELECT id, ? FROM lib_tags WHERE name = ?", (i, t))
        if b.get("collection_id"):
            if b.get("in_collection", True):
                c.execute("INSERT OR IGNORE INTO lib_collection_items(collection_id, item_id) VALUES (?, ?)", (int(b["collection_id"]), i))
            else:
                c.execute("DELETE FROM lib_collection_items WHERE collection_id = ? AND item_id = ?", (int(b["collection_id"]), i))
        _reading(ctx, i, b)
    return {"changed": len(ids)}


def _reading(ctx, i: int, b: dict) -> None:
    c, now = ctx.conn, ctx.now.isoformat(sep=" ")
    if not any(k in b for k in ("status", "priority", "due", "page")):
        return
    c.execute("INSERT OR IGNORE INTO lib_reading(item_id) VALUES (?)", (i,))
    if "status" in b:
        if b["status"] not in STATUSES:
            raise ValueError("unknown reading status")
        c.execute("UPDATE lib_reading SET status = ?, finished_at = ?, listed_at = COALESCE(listed_at, ?) WHERE item_id = ?",
                  (b["status"], now if b["status"] == "done" else None, now, i))
    if "priority" in b:
        c.execute("UPDATE lib_reading SET priority = ? WHERE item_id = ?", (int(bool(b["priority"])), i))
    if "due" in b:
        if b["due"] and not re.fullmatch(r"\d{4}-\d\d-\d\d", str(b["due"])):
            raise ValueError("the date should look like 2027-02-03")
        c.execute("UPDATE lib_reading SET due = ? WHERE item_id = ?", (b["due"] or None, i))
    if "page" in b:  # sent by the reader as pages come into view
        p = max(1, int(b["page"]))
        c.execute("UPDATE lib_reading SET page = ?, furthest = MAX(furthest, ?), last_read_at = ?, "
                  "status = CASE WHEN status = 'to_read' THEN 'reading' ELSE status END WHERE item_id = ?", (p, p, now, i))


@feature.delete("items/<int:id>")
def remove(ctx, id):
    """Take an item out of the library. A watched original is left alone; an uploaded copy moves to data/library/removed."""
    r = ctx.conn.execute("SELECT i.path, f.view_path FROM items i LEFT JOIN lib_files f ON f.item_id = i.id WHERE i.id = ?", (id,)).fetchone()
    if not r:
        raise NotFound("already removed")
    path, base = Path(r["path"]), importer.root(ctx.cfg)
    exported = ctx.conn.execute("SELECT export_path FROM chunks WHERE item_id = ? AND export_path IS NOT NULL LIMIT 1", (id,)).fetchone()
    ctx.conn.execute("INSERT OR REPLACE INTO lib_seen(path, state) VALUES (?, 'removed')", (str(path),))
    ctx.conn.execute("DELETE FROM items WHERE id = ?", (id,))
    ctx.conn.commit()
    if exported:
        importer.export.remove_dir(Path(exported["export_path"]).parent)
    if path.exists() and path.is_relative_to(base.resolve()):
        bin_ = base / "removed"
        bin_.mkdir(parents=True, exist_ok=True)
        path.replace(bin_ / f"{id}-{path.name}")
    if r["view_path"] and not ctx.conn.execute("SELECT 1 FROM lib_files WHERE view_path = ?", (r["view_path"],)).fetchone():
        Path(r["view_path"]).unlink(missing_ok=True)


# ------------------------------------------------------------ reader

def _view(conn, item_id: int) -> Path:
    r = conn.execute("SELECT i.path, f.view_path FROM items i LEFT JOIN lib_files f ON f.item_id = i.id WHERE i.id = ?", (item_id,)).fetchone()
    if not r:
        raise NotFound("That file isn't in the library any more")
    p = Path(r["view_path"] or r["path"])
    if not p.is_file():
        raise NotFound(f"The file is no longer at {p}")
    return p


def _highlights(conn, where="1", args=()) -> list[dict]:
    rows = conn.execute(f"""SELECT h.*, COALESCE(f.title, i.path) AS title, co.name AS course, co.code FROM lib_highlights h
        JOIN items i ON i.id = h.item_id JOIN courses co ON co.id = i.course_id LEFT JOIN lib_files f ON f.item_id = i.id
        WHERE {where} ORDER BY h.item_id, h.page, h.id""", args)
    return [{**dict(r), "rects": json.loads(r["rects"]), "title": re.split(r"[\\/]", r["title"])[-1]} for r in rows]


@feature.get("items/<int:id>")
def open_item(ctx, id):
    import pymupdf

    d = _one(ctx.conn, id)
    try:
        with _render_lock, pymupdf.open(_view(ctx.conn, id)) as doc:
            d["sizes"] = [[round(p.rect.width, 1), round(p.rect.height, 1)] for p in doc]
    except NotFound as e:
        d["sizes"], d["problem"] = [], str(e)
    row = ctx.conn.execute("SELECT toc FROM lib_files WHERE item_id = ?", (id,)).fetchone()
    d["toc"] = json.loads((row and row["toc"]) or "[]")
    d["marks"] = _highlights(ctx.conn, "h.item_id = ?", (id,))
    d["transcripts"] = {r["page"]: {"text": r["text"], "model": r["model"], "edited": bool(r["user_edited"])} for r in
                        ctx.conn.execute("SELECT * FROM transcripts WHERE item_id = ? AND page IS NOT NULL", (id,))}
    d["cloud"] = cloud_mod.enabled(ctx.conn, ctx.cfg)
    return d


@feature.get("items/<int:id>/page/<int:page>")
def page_image(ctx, id, page):
    import pymupdf

    width = min(2600, max(120, int(ctx.query.get("w", 1200))))
    path = _view(ctx.conn, id)
    key = (str(path), path.stat().st_mtime, page, width)
    with _render_lock:
        if key in _images:
            _images.move_to_end(key)
        else:
            with pymupdf.open(path) as doc:
                if not 1 <= page <= doc.page_count:
                    raise NotFound("no such page")
                z = width / max(doc[page - 1].rect.width, 1)
                _images[key] = doc[page - 1].get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False).tobytes("png")
            if len(_images) > 80:
                _images.popitem(last=False)
        body = _images[key]
    return Response(body, "image/png", headers={"Cache-Control": "private, max-age=86400"})


@feature.get("items/<int:id>/words/<int:page>")
def page_words(ctx, id, page):
    """Word boxes as fractions of the page, so text can be selected on top of the page image."""
    import pymupdf

    with _render_lock, pymupdf.open(_view(ctx.conn, id)) as doc:
        if not 1 <= page <= doc.page_count:
            raise NotFound("no such page")
        p = doc[page - 1]
        w, h, m = p.rect.width, p.rect.height, p.rotation_matrix
        out = []
        for x0, y0, x1, y1, text, block, line, _ in p.get_text("words"):
            r = pymupdf.Rect(x0, y0, x1, y1) * m
            out.append([round(r.x0 / w, 5), round(r.y0 / h, 5), round(r.x1 / w, 5), round(r.y1 / h, 5), text.translate(LIGATURES), block * 1000 + line])
    return {"words": out}


@feature.get("items/<int:id>/find")
def find(ctx, id):
    q = " ".join(ctx.query.get("q", "").lower().split())
    hits = []
    for n, text in importer.page_texts(ctx.conn, id) if q else []:
        flat = " ".join(text.split())
        at = flat.lower().find(q)
        if at >= 0:
            hits.append({"page": n, "count": flat.lower().count(q), "snippet": flat[max(0, at - 50):at + len(q) + 70]})
    return {"hits": hits}


@feature.get("items/<int:id>/related")
def related(ctx, id):
    """Pages in other files that share this page's distinctive words. Local keyword match, no AI."""
    from collections import Counter

    from ask.search import keyword_search, snippet

    page = int(ctx.query.get("page", 1))
    counts = Counter(classify.words(dict(importer.page_texts(ctx.conn, id)).get(page, "")))
    terms = [w for w, _ in counts.most_common(25)]
    if len(terms) < 3:
        return {"pages": []}
    out, seen = [], {id}
    for row, _ in keyword_search(ctx.conn, " ".join(terms), None, 60):
        r = ctx.conn.execute("SELECT c.item_id, f.title FROM chunks c LEFT JOIN lib_files f ON f.item_id = c.item_id WHERE c.id = ?",
                             (row["id"],)).fetchone()
        text = set(classify.words(row["text"]))
        shared = [t for t in terms if t in text]
        if r["item_id"] in seen or len(shared) < 3:
            continue
        seen.add(r["item_id"])
        out.append({"item_id": r["item_id"], "page": row["page"] or 1, "title": r["title"] or Path(row["path"]).stem,
                    "course": row["course"], "shared": shared[:5], "snippet": snippet(row["text"], shared, 140)})
        if len(out) == 6:
            break
    return {"pages": out}


@feature.get("items/<int:id>/original")
def original(ctx, id):
    r = ctx.conn.execute("SELECT path FROM items WHERE id = ?", (id,)).fetchone()
    if not r or not Path(r["path"]).is_file():
        raise NotFound("The original file isn't there any more")
    return Response.download(Path(r["path"]), Path(r["path"]).name)


@feature.post("items/<int:id>/read")
def read_page(ctx, id):
    _one(ctx.conn, id)
    _reading(ctx, id, {"page": ctx.body.get("page", 1)})


@feature.post("items/<int:id>/transcript/<int:page>")
def edit_transcript(ctx, id, page):
    _one(ctx.conn, id)
    importer.save_transcript(ctx.conn, id, page, str(ctx.body.get("text", "")).strip()[:50000], model=None, edited=True)
    importer.reindex(ctx.conn, ctx.cfg, id)


@feature.post("items/<int:id>/transcribe")
def transcribe(ctx, id):
    it = _one(ctx.conn, id)
    pages = [int(p) for p in ctx.body.get("pages") or range(1, (it["page_count"] or 0) + 1)]
    try:
        return handwriting.transcribe(ctx.conn, ctx.cfg, id, _view(ctx.conn, id), pages)
    except (cloud_mod.CloudDisabled, cloud_mod.CloudError) as e:
        raise ValueError(str(e))


# ------------------------------------------------------------ highlights

@feature.get("highlights")
def highlights(ctx):
    return {"highlights": _highlights(ctx.conn)}


@feature.post("items/<int:id>/highlights")
def add_highlight(ctx, id):
    it, b = _one(ctx.conn, id), ctx.body
    page = int(b.get("page", 0))
    rects = [[round(min(1, max(0, float(v))), 5) for v in r] for r in b.get("rects", [])][:300]
    kind = b.get("kind", "text")
    if not 1 <= page <= max(1, it["page_count"] or 1) or kind not in ("text", "area", "page") or any(len(r) != 4 for r in rects):
        raise ValueError("couldn't save that highlight")
    color = b.get("color") if b.get("color") in COLORS else "yellow"
    cur = ctx.conn.execute("INSERT INTO lib_highlights(item_id, page, kind, color, quote, comment, rects) VALUES (?,?,?,?,?,?,?)",
                           (id, page, kind, color, str(b.get("quote", "")).strip()[:8000], str(b.get("comment", "")).strip()[:8000], json.dumps(rects)))
    return _highlights(ctx.conn, "h.id = ?", (cur.lastrowid,))[0]


@feature.post("highlights/<int:id>")
def edit_highlight(ctx, id):
    b = ctx.body
    if "color" in b and b["color"] not in COLORS:
        raise ValueError("unknown colour")
    for k in ("color", "comment"):
        if k in b:
            ctx.conn.execute(f"UPDATE lib_highlights SET {k} = ?, updated_at = datetime('now', 'localtime') WHERE id = ?", (str(b[k])[:8000], id))
    found = _highlights(ctx.conn, "h.id = ?", (id,))
    if not found:
        raise NotFound("that highlight is gone")
    return found[0]


@feature.get("highlights/<int:id>/image")
def highlight_image(ctx, id):
    """The marked area as a picture, for notes."""
    import pymupdf

    found = _highlights(ctx.conn, "h.id = ?", (id,))
    if not found or not found[0]["rects"]:
        raise NotFound("that highlight is gone")
    h = found[0]
    xs0, ys0, xs1, ys1 = zip(*h["rects"])
    with _render_lock, pymupdf.open(_view(ctx.conn, h["item_id"])) as doc:
        if h["page"] > doc.page_count:
            raise NotFound("no such page")
        page = doc[h["page"] - 1]
        w, ht = page.rect.width, page.rect.height
        clip_box = pymupdf.Rect(min(xs0) * w, min(ys0) * ht, max(xs1) * w, max(ys1) * ht)
        z = min(4, 1400 / max(clip_box.width, 1))
        body = page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=clip_box, alpha=False).tobytes("png")
    return Response(body, "image/png", headers={"Cache-Control": "private, max-age=3600"})


@feature.delete("highlights/<int:id>")
def delete_highlight(ctx, id):
    ctx.conn.execute("DELETE FROM lib_highlights WHERE id = ?", (id,))


@feature.get("highlights.md")
def export_highlights(ctx):
    """All highlights, or one item's (?item=5), as Markdown."""
    item = ctx.query.get("item")
    rows = _highlights(ctx.conn, "h.item_id = ?", (int(item),)) if item else _highlights(ctx.conn)
    out, last = [], None
    for h in rows:
        if h["item_id"] != last:
            out.append(f"\n# {h['title']}\n{h['course']}\n")
            last = h["item_id"]
        quote = " ".join(h["quote"].split()) or ("(marked area)" if h["kind"] == "area" else "(page note)")
        out.append(f"> {quote} (p. {h['page']})\n" + (f"\n{h['comment']}\n" if h["comment"] else ""))
    return Response.download("\n".join(out).strip() + "\n", "highlights.md", "text/markdown; charset=utf-8")


# ------------------------------------------------------------ web pages, collections, watched folders

@feature.post("clip", limit=40_000_000)
def save_clip(ctx):
    b = ctx.body
    try:
        r = clip.save(ctx.conn, ctx.cfg, str(b.get("url", "")), b.get("html") or None, title=b.get("title") or None,
                      course_id=int(b["course_id"]) if b.get("course_id") else None)
    except ConvertError as e:
        raise ValueError(f"That page {e}")
    if r.get("item_id") and (b.get("tags") or b.get("read_later")):
        ctx.body = {"ids": [r["item_id"]], "add_tags": b.get("tags") or []}
        if b.get("read_later"):
            ctx.body["status"] = "to_read"
        change_items(ctx)
    return r


@feature.post("collections")
def add_collection(ctx):
    name = str(ctx.body.get("name", "")).strip()[:80]
    if not name:
        raise ValueError("give the collection a name")
    ctx.conn.execute("INSERT OR IGNORE INTO lib_collections(name, color) VALUES (?, ?)", (name, ctx.body.get("color")))
    return dict(ctx.conn.execute("SELECT id, name FROM lib_collections WHERE name = ?", (name,)).fetchone())


@feature.delete("collections/<int:id>")
def delete_collection(ctx, id):
    ctx.conn.execute("DELETE FROM lib_collections WHERE id = ?", (id,))  # its files stay in the library


@feature.get("folders")
def folders(ctx):
    w = _watcher(ctx)
    return {"folders": [dict(r) for r in ctx.conn.execute("SELECT * FROM lib_folders WHERE active = 1 ORDER BY path")],
            "errors": [dict(r) for r in ctx.conn.execute("SELECT path, error FROM lib_seen WHERE state = 'error' LIMIT 50")],
            "busy": bool(w and w.busy)}


@feature.post("folders")
def add_folder(ctx):
    r = watch.add_folder(ctx.conn, ctx.cfg, str(ctx.body.get("path", "")))
    if w := _watcher(ctx):
        w.wake.set()
    return r


@feature.post("folders/scan")
def scan_now(ctx):
    if w := _watcher(ctx):
        w.wake.set()


@feature.delete("folders/<int:id>")
def stop_folder(ctx, id):
    ctx.conn.execute("DELETE FROM lib_folders WHERE id = ?", (id,))  # files already imported stay


# ------------------------------------------------------------ search, agent tools, demo

@feature.search
def search(ctx, q, limit):
    where, args = match_all(q, "h.quote", "h.comment")
    out = [{"title": " ".join((h["comment"] or h["quote"] or "Marked area").split())[:100], "url": f"#/library/{h['item_id']}?page={h['page']}&hl={h['id']}",
            "snippet": " ".join(h["quote"].split())[:200], "meta": f"Highlight · {h['title']}, p. {h['page']}", "icon": "pen", "at": h["created_at"]}
           for h in _highlights(ctx.conn, where, args)[:limit]]
    where, args = match_all(q, "f.title", "i.path", "f.author", "f.site", "f.note",
                            "(SELECT group_concat(t.name) FROM lib_item_tags x JOIN lib_tags t ON t.id = x.tag_id WHERE x.item_id = i.id)")
    out += [{"title": i["title"], "url": f"#/library/{i['id']}", "meta": f"{i['course']} · {i['page_count'] or 0} pages", "icon": "file",
             "at": i["added_at"]} for i in _all_items(ctx.conn, f"WHERE {where}", args)[:limit]]
    return out[:limit]


@feature.tool("list", "List library files with course, tags and reading progress.", {"query": {"type": "string"}})
def tool_list(ctx, query=""):
    keep = ("id", "title", "type", "course", "tags", "status", "progress", "page_count", "source_url")
    return [{k: i[k] for k in keep} for i in _all_items(ctx.conn) if query.lower() in f"{i['title']} {i['course']}".lower()][:100]


@feature.tool("read", "Read the text of a library file, by page.", {"item_id": {"type": "integer"}, "first_page": {"type": "integer"},
              "last_page": {"type": "integer"}}, required=["item_id"])
def tool_read(ctx, item_id, first_page=1, last_page=None):
    it = _one(ctx.conn, item_id)
    return {"title": it["title"], "pages": [{"page": n, "text": t} for n, t in importer.page_texts(ctx.conn, item_id)
                                            if first_page <= n <= (last_page or first_page + 9)]}


@feature.tool("highlights", "List highlights and comments, optionally for one file.", {"item_id": {"type": "integer"}})
def tool_highlights(ctx, item_id=None):
    rows = _highlights(ctx.conn, "h.item_id = ?", (item_id,)) if item_id else _highlights(ctx.conn)
    return [{k: h[k] for k in ("item_id", "title", "page", "quote", "comment", "course")} for h in rows]


@feature.tool("save_page", "Save a web page to the library.", {"url": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}}},
              required=["url"], writes=True)
def tool_save(ctx, url, tags=()):
    ctx.body = {"url": url, "tags": list(tags)}
    return save_clip(ctx)


@feature.demo
def demo(ctx):
    from features.library.demo import seed

    seed(ctx, change_items, add_highlight)
