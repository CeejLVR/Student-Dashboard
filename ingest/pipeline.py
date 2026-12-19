"""Phase 1 ingest: PDFs and slides -> items, chunks, plain-text exports, optional embeddings.

Rules from the plan this follows:
- Originals are only ever opened for reading. Derived files go to data_dir, never next to them.
- Unchanged files (same SHA-256) are skipped; changed files are re-chunked in place.
- Files whose size is still changing (mid-sync) are skipped until the next run.
- Every chunk stores the embedding model name, so a model change is a deliberate rebuild.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from common.db import get_or_create_course
from common.embed import EmbedError, OllamaEmbedder, to_blob
from ingest import export
from ingest.chunking import chunk_page
from ingest.parsers import parse


@dataclass
class Report:
    ingested: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    unstable: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    chunks: int = 0
    embedded: int = 0
    ocr_pages: int = 0
    embed_note: str = ""

    def summary(self) -> str:
        lines = [
            f"Ingested {len(self.ingested)} file(s), {self.chunks} chunk(s); "
            f"skipped {len(self.skipped)} unchanged; {len(self.errors)} error(s).",
        ]
        if self.embed_note:
            lines.append(self.embed_note)
        if self.ocr_pages:
            lines.append(f"{self.ocr_pages} page(s) had no text layer (scanned?) and need OCR; they are not searchable yet.")
        if self.unstable:
            lines.append(f"{len(self.unstable)} file(s) still changing size (syncing?); run again later.")
        lines += [f"  error: {p}: {e}" for p, e in self.errors]
        return "\n".join(lines)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def find_files(root: Path, extensions: list[str]) -> list[Path]:
    exts = {e.lower() for e in extensions}
    return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in exts
                  and not p.name.startswith(("~$", ".")))


def course_for(path: Path, root: Path, explicit: str | None) -> str:
    """Explicit name wins; else the first folder under root; else the root folder's name."""
    if explicit:
        return explicit
    rel = path.relative_to(root)
    return rel.parts[0] if len(rel.parts) > 1 else root.name


def check_data_dir_outside(root: Path, data_dir: Path) -> None:
    if data_dir.resolve().is_relative_to(root.resolve()):
        raise ValueError(
            f"data_dir ({data_dir}) is inside the source folder ({root}). Derived files would sync "
            "back to your devices. Point data_dir somewhere else in config/local.toml."
        )


def embed_pending(conn: sqlite3.Connection, embedder: OllamaEmbedder, item_ids: list[int] | None = None,
                  batch: int = 32) -> int:
    """Embed chunks that have no embedding for the configured model. Returns count embedded."""
    sql = "SELECT id, text FROM chunks WHERE (embed_model IS NULL OR embed_model != ?)"
    args: list = [embedder.model]
    if item_ids is not None:
        if not item_ids:
            return 0
        sql += f" AND item_id IN ({','.join('?' * len(item_ids))})"
        args += item_ids
    rows = conn.execute(sql, args).fetchall()
    done = 0
    for i in range(0, len(rows), batch):
        part = rows[i : i + batch]
        vecs = embedder.embed([r["text"] for r in part])
        conn.executemany(
            "UPDATE chunks SET embedding = ?, embed_model = ? WHERE id = ?",
            [(to_blob(v), embedder.model, r["id"]) for v, r in zip(vecs, part)],
        )
        conn.commit()
        done += len(part)
    return done


def ingest_folder(conn: sqlite3.Connection, cfg: dict, root: Path, course: str | None = None,
                  embedder: OllamaEmbedder | None = None, force: bool = False) -> Report:
    root = Path(root).expanduser().resolve()
    data_dir = Path(cfg["paths"]["data_dir"])
    if not root.is_dir():
        raise FileNotFoundError(f"Folder not found: {root}")
    check_data_dir_outside(root, data_dir)
    icfg = cfg["ingest"]
    files = find_files(root, icfg["extensions"])

    # Skip files that are still being written by a sync client.
    sizes = {p: p.stat().st_size for p in files}
    if files and icfg.get("stable_wait_s", 0) > 0:
        time.sleep(icfg["stable_wait_s"])
    report = Report()
    stable = []
    for p in files:
        if p.stat().st_size != sizes[p] or sizes[p] == 0:
            report.unstable.append(str(p))
        else:
            stable.append(p)

    new_item_ids = []
    for path in stable:
        try:
            item_id = _ingest_file(conn, cfg, path, course_for(path, root, course), data_dir, force, report)
            if item_id:
                new_item_ids.append(item_id)
        except Exception as e:  # one bad file must not stop the run
            conn.rollback()
            report.errors.append((str(path), f"{e.__class__.__name__}: {e}"))

    if embedder is not None:
        ok, msg = embedder.status()
        if ok:
            try:
                report.embedded = embed_pending(conn, embedder, new_item_ids)
                report.embed_note = f"Embedded {report.embedded} chunk(s) with {embedder.model}."
            except EmbedError as e:
                report.embed_note = f"Embedding stopped ({e}). Keyword search still works; run `embed` later."
        else:
            report.embed_note = f"{msg}. Keyword search works; run `python cli.py embed` once Ollama is up."
    return report


def _ingest_file(conn, cfg, path: Path, course: str, data_dir: Path, force: bool, report: Report) -> int | None:
    icfg = cfg["ingest"]
    st = path.stat()
    digest = sha256_file(path)
    row = conn.execute("SELECT id, sha256, status, course_id FROM items WHERE path = ?", (str(path),)).fetchone()
    course_id = get_or_create_course(conn, course)
    if row and row["sha256"] == digest and row["status"] == "ok" and row["course_id"] == course_id and not force:
        report.skipped.append(str(path))
        conn.commit()
        return None

    pages = parse(path, icfg["parser"])
    chunks, ocr_pages = [], []
    for page_no, text in pages:
        if len(text.strip()) < icfg["min_page_chars"]:
            ocr_pages.append(page_no)
        for piece in chunk_page(text, icfg["chunk_chars"], icfg["chunk_overlap"]):
            chunks.append({"seq": len(chunks) + 1, "page": page_no, "text": piece,
                           "link": export.source_link(path, page_no)})

    fields = dict(course_id=course_id, type="pdf", sha256=digest, size_bytes=st.st_size, mtime=st.st_mtime,
                  item_date=datetime.fromtimestamp(st.st_mtime).date().isoformat(), page_count=len(pages),
                  parser=icfg["parser"], ocr_pages=json.dumps(ocr_pages), status="ok", error=None)
    if row:
        item_id = row["id"]
        # Update in place (never delete the item) so transcripts flagged user_edited survive.
        conn.execute(f"UPDATE items SET {', '.join(k + ' = ?' for k in fields)}, ingested_at = datetime('now') "
                     "WHERE id = ?", [*fields.values(), item_id])
        conn.execute("DELETE FROM chunks WHERE item_id = ?", (item_id,))
        old = conn.execute("SELECT name FROM courses WHERE id = ?", (row["course_id"],)).fetchone()
        export.remove_dir(export.item_export_dir(data_dir, old["name"], path, row["sha256"]))
    else:
        cur = conn.execute(f"INSERT INTO items(path, {', '.join(fields)}) VALUES (?{', ?' * len(fields)})",
                           [str(path), *fields.values()])
        item_id = cur.lastrowid

    export.write_item(export.item_export_dir(data_dir, course, path, digest), course, path, chunks)
    conn.executemany(
        "INSERT INTO chunks(item_id, seq, page, text, export_path, source_link) VALUES (?, ?, ?, ?, ?, ?)",
        [(item_id, c["seq"], c["page"], c["text"], c["export_path"], c["link"]) for c in chunks],
    )
    conn.commit()
    report.ingested.append(str(path))
    report.chunks += len(chunks)
    report.ocr_pages += len(ocr_pages)
    return item_id
