"""Bring files into the library: hash, convert, sort into a course, index. Originals are never changed."""
from __future__ import annotations

import io
import json
import re
import shutil
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

from common.db import get_or_create_course
from ingest import export
from ingest.chunking import chunk_page
from ingest.pipeline import sha256_file
from features.library import classify
from features.library.convert import SUPPORTED, ConvertError, Converted, _read_pdf, convert

MAX_ZIP_BYTES = 2_000_000_000


def root(cfg: dict) -> Path:
    return Path(cfg["paths"]["data_dir"]) / "library"


def safe_name(name: str) -> str:
    """A file name that is valid on Windows, with any folders removed."""
    name = re.split(r"[\\/]", name)[-1]
    name = re.sub(r'[<>:"|?*\x00-\x1f]+', "_", name).strip(" .") or "file"
    stem, dot, ext = name.rpartition(".")
    stem, ext = (stem, dot + ext) if dot else (name, "")
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem):
        stem += "_"
    return stem[:120] + ext[:12]


def store_upload(cfg: dict, name: str, tmp: Path) -> Path:
    """Move a finished upload into the library's own folder under a free name."""
    folder = root(cfg) / "files"
    folder.mkdir(parents=True, exist_ok=True)
    target, n = folder / safe_name(name), 2
    while target.exists():
        target = folder / f"{Path(safe_name(name)).stem} ({n}){Path(name).suffix}"
        n += 1
    shutil.move(str(tmp), target)
    return target


def add_upload(conn, cfg, name: str, tmp: Path, course_id: int | None = None, folder: str = "", **meta) -> list[dict]:
    """Import one uploaded file (or every supported file in a .zip). Returns one result per file."""
    if Path(name).suffix.lower() == ".zip":
        return _add_zip(conn, cfg, name, tmp, course_id, folder)
    if Path(name).suffix.lower() not in SUPPORTED:
        tmp.unlink(missing_ok=True)
        return [{"name": name, "error": f"{Path(name).suffix or 'This type of file'} isn't supported yet"}]
    digest = sha256_file(tmp)
    dup = conn.execute("SELECT i.id, co.name AS course FROM items i JOIN courses co ON co.id = i.course_id "
                       "WHERE i.sha256 = ? AND i.status = 'ok'", (digest,)).fetchone()
    if dup:
        tmp.unlink(missing_ok=True)
        return [{"name": name, "item_id": dup["id"], "course": dup["course"], "duplicate": True}]
    path = store_upload(cfg, name, tmp)
    try:
        return [index_file(conn, cfg, path, course_id=course_id, hint=f"{folder}/{name}", origin="upload", **meta)]
    except ConvertError as e:
        error = str(e)
    # Outside the except block, so nothing the error was holding is still open. Only the copy made above.
    path.unlink(missing_ok=True)
    return [{"name": name, "error": error}]


def _add_zip(conn, cfg, name, tmp, course_id, folder) -> list[dict]:
    out = []
    work = root(cfg) / "incoming"
    try:
        with zipfile.ZipFile(tmp) as z:
            members = [m for m in z.infolist() if not m.is_dir() and Path(m.filename).suffix.lower() in SUPPORTED
                       and "__MACOSX" not in m.filename and not Path(m.filename).name.startswith((".", "~$"))]
            if sum(m.file_size for m in members) > MAX_ZIP_BYTES:
                raise ConvertError("unpacks to more than 2 GB")
            for n, m in enumerate(members[:500]):
                part = work / f"zip-{tmp.name}-{n}"
                with z.open(m) as src, open(part, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                inner = f"{folder}/{Path(name).stem}/{Path(m.filename).parent.as_posix()}"
                out += add_upload(conn, cfg, Path(m.filename).name, part, course_id, inner)
    except (zipfile.BadZipFile, ConvertError, RuntimeError) as e:
        out.append({"name": name, "error": f"zip file problem: {e}"})
    finally:
        tmp.unlink(missing_ok=True)
    return out or [{"name": name, "error": "has no supported files inside"}]


def index_file(conn: sqlite3.Connection, cfg: dict, path: Path, *, course_id: int | None = None, hint: str = "",
               origin: str = "upload", force: bool = False, title: str | None = None, source_url: str | None = None,
               author: str | None = None, site: str | None = None, published: str | None = None) -> dict:
    """Create or update the item for `path`. Transcripts, highlights, tags and reading progress are kept."""
    path = Path(path).resolve()
    st, digest = path.stat(), sha256_file(path)
    old = conn.execute("SELECT i.*, f.view_path, f.item_id AS known FROM items i LEFT JOIN lib_files f "
                       "ON f.item_id = i.id WHERE i.path = ?", (str(path),)).fetchone()
    if old and old["known"] and old["sha256"] == digest and old["status"] == "ok" and not force:
        return {"name": path.name, "item_id": old["id"], "unchanged": True}
    c = convert(path, digest, root(cfg) / "views", cfg)  # slow part: no database lock held

    text = "\n".join((p.text or p.device_text) for p in c.pages[:15])
    guess = None
    if course_id is None and not old:
        guess = classify.suggest(conn, f"{hint or path.name} {title or c.title or ''} {site or ''}", text)
        course_id = guess["course_id"]
    if course_id is None:
        course_id = old["course_id"] if old else get_or_create_course(conn, classify.GENERAL)
    elif not conn.execute("SELECT 1 FROM courses WHERE id = ?", (course_id,)).fetchone():
        raise ValueError("that course doesn't exist")

    fields = dict(course_id=course_id, type=c.kind, sha256=digest, size_bytes=st.st_size, mtime=st.st_mtime,
                  item_date=datetime.fromtimestamp(st.st_mtime).date().isoformat(), page_count=len(c.pages),
                  parser=c.converter, status="ok", error=None)
    with conn:
        if old:
            item_id = old["id"]
            conn.execute(f"UPDATE items SET {', '.join(k + ' = ?' for k in fields)}, ingested_at = datetime('now') "
                         "WHERE id = ?", [*fields.values(), item_id])
        else:
            item_id = conn.execute(f"INSERT INTO items(path, {', '.join(fields)}) VALUES (?{', ?' * len(fields)})",
                                   [str(path), *fields.values()]).lastrowid
        conn.execute("""INSERT INTO lib_files(item_id, title, origin, source_url, author, site, published, view_path,
                        converter, toc, sort_state, sort_reason, suggestions) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(item_id) DO UPDATE SET view_path = excluded.view_path, missing = 0,
                        converter = excluded.converter, toc = excluded.toc,
                        source_url = COALESCE(excluded.source_url, source_url)""",
                     (item_id, title or c.title, origin, source_url, author or c.author, site, published,
                      str(c.view) if c.view else None, c.converter, json.dumps(c.toc),
                      guess["state"] if guess else "manual", guess["reason"] if guess else None,
                      classify.dumps(guess) if guess else None))
        _save_pages(conn, item_id, c)
    reindex(conn, cfg, item_id)
    if old and old["view_path"] and old["view_path"] != str(c.view):
        others = conn.execute("SELECT 1 FROM lib_files WHERE view_path = ?", (old["view_path"],)).fetchone()
        if not others:
            Path(old["view_path"]).unlink(missing_ok=True)  # derived file, rebuildable
    course = conn.execute("SELECT name FROM courses WHERE id = ?", (course_id,)).fetchone()["name"]
    return {"name": path.name, "item_id": item_id, "course": course, "pages": len(c.pages), "updated": bool(old),
            "state": guess["state"] if guess else "manual", "reason": guess["reason"] if guess else None}


def _save_pages(conn, item_id: int, c: Converted) -> None:
    """Store page text. When a file changed, transcripts and highlights follow their page to its new number."""
    before = {r["page_key"]: r["page"] for r in conn.execute(
        "SELECT page, page_key FROM lib_pages WHERE item_id = ? AND page_key IS NOT NULL", (item_id,))}
    had = conn.execute("SELECT COUNT(*) FROM lib_pages WHERE item_id = ?", (item_id,)).fetchone()[0]
    if had:
        now = {p.key: n for n, p in enumerate(c.pages, start=1) if p.key}
        moves = {old: now[k] for k, old in before.items() if k in now and now[k] != old}
        for table in ("transcripts", "lib_highlights"):
            rows = conn.execute(f"SELECT id, page FROM {table} WHERE item_id = ?", (item_id,)).fetchall()
            conn.executemany(f"UPDATE {table} SET page = ? WHERE id = ?",
                             [(moves[r["page"]], r["id"]) for r in rows if r["page"] in moves])
        flat = {n: re.sub(r"\s+", "", p.text) for n, p in enumerate(c.pages, start=1)}
        for h in conn.execute("SELECT id, page, quote FROM lib_highlights WHERE item_id = ? AND kind = 'text'",
                              (item_id,)).fetchall():
            q = re.sub(r"\s+", "", h["quote"])
            page = h["page"] if q in flat.get(h["page"], "") else next((n for n, t in flat.items() if q in t), None)
            conn.execute("UPDATE lib_highlights SET page = ?, detached = ? WHERE id = ?",
                         (page or min(h["page"], len(c.pages) or 1), int(page is None), h["id"]))
    conn.execute("DELETE FROM lib_pages WHERE item_id = ?", (item_id,))
    conn.executemany("INSERT INTO lib_pages(item_id, page, text, page_key) VALUES (?, ?, ?, ?)",
                     [(item_id, n, p.text, p.key) for n, p in enumerate(c.pages, start=1)])
    for n, p in enumerate(c.pages, start=1):
        if p.device_text:  # the Supernote's own recognition: free, local, and never over an edit
            save_transcript(conn, item_id, n, p.device_text, model="supernote", commit=False)


def save_transcript(conn, item_id: int, page: int, text: str, *, model: str | None, edited: bool = False,
                    source_hash: str | None = None, commit: bool = True) -> bool:
    """Write a page's transcript. Machine text never replaces text the user edited, nor cloud text with device text."""
    row = conn.execute("SELECT id, user_edited, model FROM transcripts WHERE item_id = ? AND page = ?",
                       (item_id, page)).fetchone()
    if row and not edited and (row["user_edited"] or (model == "supernote" and row["model"] != "supernote")):
        return False
    if row:
        conn.execute("UPDATE transcripts SET text = ?, model = COALESCE(?, model), user_edited = ?, "
                     "source_hash = COALESCE(?, source_hash), updated_at = datetime('now') WHERE id = ?",
                     (text, model, int(edited), source_hash, row["id"]))
    else:
        conn.execute("INSERT INTO transcripts(item_id, page, source_hash, text, model, user_edited) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (item_id, page, source_hash, text, model, int(edited)))
    if commit:
        conn.commit()
    return True


def page_texts(conn, item_id: int) -> list[tuple[int, str]]:
    """What search sees for each page: the transcript when there is one, plus the file's own text."""
    own = {r["page"]: r["text"] for r in conn.execute("SELECT page, text FROM lib_pages WHERE item_id = ?", (item_id,))}
    if not own:
        own = _fill_pages(conn, item_id)
    for t in conn.execute("SELECT page, text FROM transcripts WHERE item_id = ? AND page IS NOT NULL", (item_id,)):
        own[t["page"]] = "\n\n".join(x for x in (t["text"], own.get(t["page"], "")) if x.strip())
    return sorted(own.items())


def _fill_pages(conn, item_id: int) -> dict[int, str]:
    """Items indexed from the command line have passages but no page text yet. Read the PDF again, or, when it
    can't be read, put the text back together from its passages so nothing searchable is ever lost."""
    it = conn.execute("SELECT path, page_count FROM items WHERE id = ?", (item_id,)).fetchone()
    pages: dict[int, str] = {}
    if it and it["path"].lower().endswith(".pdf"):
        try:
            c = _read_pdf(Path(it["path"]), "pdf", None, "pymupdf")
            pages = {n: p.text for n, p in enumerate(c.pages, start=1)}
        except Exception:
            pages = {}
    if not any(t.strip() for t in pages.values()):
        pages = {n: "" for n in range(1, ((it and it["page_count"]) or 0) + 1)}
        for r in conn.execute("SELECT page, text FROM chunks WHERE item_id = ? ORDER BY seq", (item_id,)):
            pages[r["page"] or 1] = f"{pages.get(r['page'] or 1, '')}\n\n{r['text']}".strip()
    conn.executemany("INSERT OR IGNORE INTO lib_pages(item_id, page, text) VALUES (?, ?, ?)",
                     [(item_id, n, t) for n, t in pages.items()])
    return pages


def reindex(conn, cfg, item_id: int) -> int:
    """Rebuild an item's passages and plain-text export from its page text."""
    it = conn.execute("SELECT i.*, co.name AS course FROM items i JOIN courses co ON co.id = i.course_id "
                      "WHERE i.id = ?", (item_id,)).fetchone()
    icfg, path, data_dir = cfg["ingest"], Path(it["path"]), Path(cfg["paths"]["data_dir"])
    pages = page_texts(conn, item_id)
    chunks = [{"page": n, "text": piece, "link": export.source_link(path, n)} for n, text in pages
              for piece in chunk_page(text, icfg["chunk_chars"], icfg["chunk_overlap"])]
    for seq, ch in enumerate(chunks, start=1):
        ch["seq"] = seq
    empty = [n for n, t in pages if len(t.strip()) < icfg["min_page_chars"]]
    for old in conn.execute("SELECT DISTINCT export_path FROM chunks WHERE item_id = ?", (item_id,)):
        if old["export_path"]:
            export.remove_dir(Path(old["export_path"]).parent)
            break
    if chunks:
        export.write_item(export.item_export_dir(data_dir, it["course"], path, it["sha256"]), it["course"], path, chunks)
    with conn:
        # Unchanged passages keep their row, so embeddings and flashcard links survive an edit elsewhere.
        have = {}
        for r in conn.execute("SELECT id, page, text FROM chunks WHERE item_id = ?", (item_id,)):
            have.setdefault((r["page"], r["text"]), []).append(r["id"])
        for ch in chunks:
            ids = have.get((ch["page"], ch["text"]))
            if ids:
                conn.execute("UPDATE chunks SET seq = ?, export_path = ?, source_link = ? WHERE id = ?",
                             (ch["seq"], ch["export_path"], ch["link"], ids.pop(0)))
            else:
                conn.execute("INSERT INTO chunks(item_id, seq, page, text, export_path, source_link) "
                             "VALUES (?, ?, ?, ?, ?, ?)", (item_id, ch["seq"], ch["page"], ch["text"],
                                                           ch["export_path"], ch["link"]))
        conn.executemany("DELETE FROM chunks WHERE id = ?", [(i,) for ids in have.values() for i in ids])
        conn.execute("UPDATE items SET ocr_pages = ? WHERE id = ?", (json.dumps(empty), item_id))
        conn.execute("UPDATE lib_files SET words = ? WHERE item_id = ?", (sum(len(t.split()) for _, t in pages), item_id))
    return len(chunks)


def adopt(conn) -> None:
    """Items indexed from the command line get library rows, so they open in the reader too."""
    with conn:
        conn.execute("INSERT INTO lib_files(item_id) SELECT id FROM items WHERE id NOT IN (SELECT item_id FROM lib_files)")
