"""Backups: one zip with a consistent copy of the database plus the files modules keep under data/.

Restoring copies the saved database back over the live one through SQLite itself, so nothing has to be
closed or renamed (Windows can't replace an open file). A safety backup is always taken first.
Not included: original course files (only ever read), caches, and Google sign-in tokens.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
import zlib
from datetime import datetime
from pathlib import Path, PurePosixPath

from common.db import SCHEMA_VERSION, init_schema
from common.features import NotFound, features

CORE_FILES = ["syllabi"]
NAME_RE = re.compile(r"studyhub-(auto|manual|before-restore)-[0-9-]+\.zip\Z")
KEEP = {"auto": 7, "before-restore": 5}  # manual backups are never deleted for you


def folder(data_dir: Path) -> Path:
    path = Path(data_dir) / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def file_folders() -> list[str]:
    names = [*CORE_FILES, *(n for f in features().values() for n in f.files)]
    return sorted({n for n in names if re.fullmatch(r"[A-Za-z0-9_-]+", n)})


def find(data_dir: Path, name: str) -> Path:
    path = folder(data_dir) / name
    if not NAME_RE.match(name) or not path.is_file():
        raise NotFound("no such backup")
    return path


def listing(data_dir: Path) -> dict:
    items = [{"name": p.name, "kind": NAME_RE.match(p.name).group(1), "size": p.stat().st_size,
              "at": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")}
             for p in folder(data_dir).glob("*.zip") if NAME_RE.match(p.name)]
    return {"folder": str(folder(data_dir)), "backups": sorted(items, key=lambda b: b["at"], reverse=True)}


def create(conn: sqlite3.Connection, data_dir: Path, kind: str) -> Path:
    data_dir = Path(data_dir)
    conn.commit()
    out = folder(data_dir) / f"studyhub-{kind}-{datetime.now():%Y-%m-%d-%H%M%S-%f}.zip"
    with tempfile.TemporaryDirectory(dir=folder(data_dir)) as tmp:
        copy = Path(tmp) / "studyhub.db"
        dst = sqlite3.connect(copy)
        try:
            conn.backup(dst)
            dst.execute("PRAGMA journal_mode = DELETE")  # one self-contained file, no -wal beside it
        finally:
            dst.close()
        part = Path(tmp) / "backup.zip"
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps({
                "app": "study-hub", "schema_version": SCHEMA_VERSION, "kind": kind,
                "created_at": datetime.now().isoformat(timespec="seconds"), "features": sorted(features())}, indent=2))
            z.write(copy, "studyhub.db")
            for name in file_folders():
                root = data_dir / name
                for f in sorted(root.rglob("*")) if root.is_dir() else []:
                    if f.is_file() and not f.is_symlink():
                        z.write(f, f"files/{f.relative_to(data_dir).as_posix()}")
        shutil.move(part, out)  # appears under its real name only when complete
    old = sorted(folder(data_dir).glob(f"studyhub-{kind}-*.zip"), reverse=True)[KEEP.get(kind, 10**6):]
    for p in old:
        p.unlink(missing_ok=True)
    return out


def auto(conn: sqlite3.Connection, data_dir: Path) -> Path | None:
    """One automatic backup per day, made when the app starts."""
    today = f"studyhub-auto-{datetime.now():%Y-%m-%d}-"
    if any(p.name.startswith(today) for p in folder(data_dir).glob("*.zip")):
        return None
    return create(conn, data_dir, "auto")


def _safe_member(name: str, allowed: list[str]) -> PurePosixPath | None:
    """files/<allowed folder>/... only: no absolute paths, "..", drive letters or backslashes."""
    p = PurePosixPath(name)
    if "\\" in name or ":" in name or p.is_absolute() or ".." in p.parts or len(p.parts) < 3:
        return None
    return PurePosixPath(*p.parts[1:]) if p.parts[0] == "files" and p.parts[1] in allowed else None


def restore(conn: sqlite3.Connection, data_dir: Path, zip_path: Path) -> dict:
    """Everything is unpacked and checked before anything live is touched, so a bad backup changes nothing."""
    data_dir = Path(data_dir)
    if not zipfile.is_zipfile(zip_path):
        raise ValueError("that file is not a Study Hub backup")
    with tempfile.TemporaryDirectory(dir=folder(data_dir)) as tmp:
        copy, staged = Path(tmp) / "studyhub.db", []
        try:
            with zipfile.ZipFile(zip_path) as z:
                manifest = _manifest(z)
                _unpack(z, "studyhub.db", copy)
                allowed = file_folders()
                for info in z.infolist():
                    rel = _safe_member(info.filename, allowed)
                    if rel is not None and not info.is_dir():
                        part = Path(tmp) / f"file-{len(staged)}"
                        _unpack(z, info, part)  # reading to the end also checks the checksum
                        staged.append((part, rel))
        except (zipfile.BadZipFile, zlib.error, EOFError):
            raise ValueError("that backup is damaged, so nothing was changed")
        saved = sqlite3.connect(copy)
        try:
            try:
                ok = saved.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                ok = ok and saved.execute("SELECT 1 FROM sqlite_master WHERE name = 'courses'").fetchone()
            except sqlite3.DatabaseError:
                ok = False
            if not ok:
                raise ValueError("the database inside that backup is damaged, so nothing was changed")
            safety = create(conn, data_dir, "before-restore")
            saved.backup(conn)
        finally:
            saved.close()
        init_schema(conn)  # an older backup gets today's tables
        skipped = []
        for part, rel in staged:
            target = data_dir / rel
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(part, target)
            except OSError:  # open in another program: Windows won't replace it
                skipped.append(rel.as_posix())
    return {"restored_from": manifest.get("created_at"), "files": len(staged) - len(skipped), "skipped": skipped,
            "safety_backup": safety.name}


def _manifest(z: zipfile.ZipFile) -> dict:
    if not {"manifest.json", "studyhub.db"} <= set(z.namelist()):
        raise ValueError("that file is not a Study Hub backup")
    manifest = json.loads(z.read("manifest.json"))
    if manifest.get("app") != "study-hub":
        raise ValueError("that file is not a Study Hub backup")
    if int(manifest.get("schema_version", 0)) > SCHEMA_VERSION:
        raise ValueError("that backup is from a newer version of Study Hub. Update the app first.")
    return manifest


def _unpack(z: zipfile.ZipFile, member, target: Path) -> None:
    with z.open(member) as src, open(target, "wb") as dst:
        shutil.copyfileobj(src, dst)


def _tables(conn: sqlite3.Connection) -> list[str]:
    """Real tables, without full-text search internals."""
    rows = conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall()
    virtual = [r[0] for r in rows if (r[1] or "").upper().startswith("CREATE VIRTUAL")]
    return sorted(r[0] for r in rows
                  if r[0] not in virtual and not any(r[0].startswith(v + "_") for v in virtual))


def export_tables(conn: sqlite3.Connection) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for t in _tables(conn):
            cur = conn.execute(f'SELECT * FROM "{t}"')
            cols = [c[0] for c in cur.description]
            rows = [[None if isinstance(v, bytes) else v for v in r] for r in cur]  # embeddings are left out
            z.writestr(f"json/{t}.json", json.dumps([dict(zip(cols, r)) for r in rows], indent=1, ensure_ascii=False))
            text = io.StringIO()
            w = csv.writer(text)
            w.writerow(cols)
            w.writerows(rows)
            z.writestr(f"csv/{t}.csv", "\ufeff" + text.getvalue())  # BOM so Excel reads it as UTF-8
    return buf.getvalue()
