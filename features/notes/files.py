"""Attachments, plain-Markdown export and Markdown import."""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import re
import sqlite3
import zipfile
from pathlib import Path

from features.notes import markdown as md
from features.notes import schema, store

MAX_FILE = 25_000_000
# Shown in the page; anything else is offered as a download. SVG is left out: it can carry scripts.
INLINE = {"image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf"}
FILE_LINK = re.compile(r"/api/notes/files/([0-9a-f]{64})")


def _folder(cfg: dict) -> Path:
    return Path(cfg["paths"]["data_dir"]) / "note_files"


def save_file(conn: sqlite3.Connection, cfg: dict, name: str, mime: str, data_base64: str) -> dict:
    schema.ensure(conn)
    try:
        data = base64.b64decode(data_base64 or "", validate=True)
    except (binascii.Error, TypeError, ValueError):
        raise ValueError("that file did not arrive intact; try again")
    if not data or len(data) > MAX_FILE:
        raise ValueError(f"files must be between 1 byte and {MAX_FILE // 1_000_000} MB")
    name = re.sub(r'[\\/:*?"<>|\[\]()\x00-\x1f]+', "-", str(name or "file")).strip(" .")[-120:] or "file"
    mime = mime if re.fullmatch(r"[\w.+-]+/[\w.+-]+", str(mime or "")) else "application/octet-stream"
    sha = hashlib.sha256(data).hexdigest()
    path = _folder(cfg) / sha
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    conn.execute("INSERT OR IGNORE INTO note_files VALUES (?, ?, ?, ?, ?)", (sha, name, mime, len(data), store.now_text()))
    conn.commit()
    url = f"/api/notes/files/{sha}"
    return {"sha256": sha, "name": name, "url": url, "markdown": f"{'!' if mime.startswith('image/') else ''}[{name}]({url})"}


def read_file(conn: sqlite3.Connection, cfg: dict, sha: str) -> tuple[bytes, str, str] | None:
    """(bytes, mime, name), or None."""
    schema.ensure(conn)
    row = conn.execute("SELECT * FROM note_files WHERE sha256 = ?", (sha,)).fetchone()
    path = _folder(cfg) / sha if row else None
    return (path.read_bytes(), row["mime"], row["name"]) if row and path.exists() else None


def _safe(name: str) -> str:
    """A file name Windows accepts."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", name).strip(" .")[:120] or "Untitled"
    return f"_{name}" if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name) else name


def export_files(conn: sqlite3.Connection, cfg: dict, note_ids: list[int] | None = None) -> dict[str, bytes]:
    """{relative path: bytes}: one .md per note in a folder per course, plus the attachments used.

    [[Title]] links stay as they are (Obsidian and similar apps read them). Links to app items become
    readable text, since nothing outside this app can open them.
    """
    schema.ensure(conn)
    out: dict[str, bytes] = {}
    used: set[str] = set()
    rows = conn.execute("SELECT n.*, COALESCE(c.code, c.name) AS course FROM notes n LEFT JOIN courses c ON c.id = n.course_id "
                        "WHERE n.trashed_at IS NULL ORDER BY n.id").fetchall()
    for r in rows:
        if note_ids is not None and r["id"] not in note_ids:
            continue
        body = r["body"]
        for ln in reversed(md.links(body)):
            if ln.kind == "note":
                continue
            e = store.entity(conn, ln.kind, int(ln.target))
            label = ln.alias or (e["label"] if e else f"deleted {ln.kind}")
            if ln.kind == "source" and ln.page and not ln.alias:
                label += f", p.{ln.page}"
            body = body[:ln.start] + label + body[ln.end:]
        folder = "Daily" if r["daily_date"] else _safe(r["course"]) if r["course"] else "Notes"
        for sha in set(FILE_LINK.findall(body)):
            f = read_file(conn, cfg, sha)
            if f:
                name = f"{sha[:8]}-{f[2]}"
                out[f"attachments/{name}"] = f[0]
                body = body.replace(f"/api/notes/files/{sha}", "../attachments/" + name.replace(" ", "%20"))
        fields = {"title": r["title"], "course": r["course"], "kind": r["kind"], "created": r["created_at"],
                  "updated": r["updated_at"], "pinned": bool(r["pinned"]), "author": None if r["author"] == "me" else r["author"]}
        base, n = _safe(r["title"]), 1
        path = f"{folder}/{base}.md"
        while path.lower() in used:  # Windows file names ignore case
            n += 1
            path = f"{folder}/{base} ({n}).md"
        used.add(path.lower())
        out[path] = (md.front_matter(fields) + body).encode("utf-8")
    return out


def export_zip(conn: sqlite3.Connection, cfg: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, data in export_files(conn, cfg).items():
            z.writestr(path, data)
    return buf.getvalue()


def export_folder(conn: sqlite3.Connection, cfg: dict, folder: Path) -> int:
    """Write the export under a folder. Files already there with the same name are replaced."""
    files = export_files(conn, cfg)
    for path, data in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return sum(p.endswith(".md") for p in files)


def import_markdown(conn: sqlite3.Connection, name: str, text: str, *, author: str = "me") -> dict:
    """Make a note from a Markdown file. A note with the same title and text is not added twice."""
    schema.ensure(conn)
    fields, body = md.split_front_matter(text)
    title = store.clean_title(fields.get("title") or Path(str(name).replace("\\", "/")).stem)
    tags = fields.get("tags") or []
    tags = tags if isinstance(tags, list) else str(tags).replace(",", " ").split()
    have = set(md.tags(body))
    extra = [t for t in (re.sub(r"[^\w/-]+", "-", str(x).lstrip("#")).strip("-") for x in tags) if t and t[0].isalpha() and t.lower() not in have]
    if extra:
        body = body.rstrip("\n") + "\n\n" + " ".join(f"#{t}" for t in extra) + "\n"
    same = store.find_note(conn, title)
    if same and same["body"].strip() == body.strip():
        return {**same, "skipped": True}
    try:
        course = store._course(conn, fields.get("course"))
    except ValueError:
        course = None
    kind = str(fields.get("kind") or "note")
    return store.create_note(conn, title, body, course=course["id"] if course else None,
                             kind="note" if kind == "daily" else kind, author=author, pinned=fields.get("pinned") is True)
