"""Watched folders. Polls instead of using a file-system hook, because OneDrive, Dropbox and network folders
deliver files late and in pieces. A file is imported once its size and date hold still for two looks."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from common.config import ROOT
from ingest.pipeline import sha256_file
from features.library import classify, importer
from features.library.convert import WATCHED, ConvertError

SKIP_DIRS = {"node_modules", "__pycache__", "venv", "$recycle.bin", "system volume information"}


def add_folder(conn, cfg, path: str) -> dict:
    p = Path(path.strip().strip('"')).expanduser()
    if not p.is_absolute() or not p.is_dir():
        raise ValueError("That folder doesn't exist. Paste its full path, like C:\\Users\\you\\Courses")
    p = p.resolve()
    if Path(cfg["paths"]["data_dir"]).resolve().is_relative_to(p):
        raise ValueError("Study Hub keeps its own data inside that folder. Pick a sub-folder with just your course files")
    if p.is_relative_to(Path(cfg["paths"]["data_dir"]).resolve()):
        raise ValueError("That is Study Hub's own data folder")
    if p.parent == p:
        raise ValueError("Pick a folder, not a whole drive")
    with conn:
        conn.execute("INSERT INTO lib_folders(path) VALUES (?) ON CONFLICT(path) DO UPDATE SET active = 1", (str(p),))
    return {"path": str(p)}


def files_in(folder: Path):
    for base, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(".") and Path(base, d) != ROOT]
        for n in names:
            if Path(n).suffix.lower() in WATCHED and not n.startswith((".", "~$")):
                yield Path(base, n)


def course_from_folder(conn, folder: Path, path: Path) -> int | None:
    """A folder named after a course decides the course. One with a course code but no course yet creates it."""
    parts = path.relative_to(folder).parts[:-1]
    courses = conn.execute("SELECT id, name, code FROM courses").fetchall()
    for part in parts:
        for c in courses:
            pat = classify.code_pattern(c["code"] or c["name"])
            if part.lower() == c["name"].lower() or (pat and pat.search(part)):
                return c["id"]
    for part in parts:
        if classify.code_pattern(part):
            with conn:
                return importer.get_or_create_course(conn, part.strip())
    return None


def scan(conn, cfg, pending: dict, folder_id: int | None = None) -> dict:
    """One look at every watched folder. `pending` carries sizes between looks."""
    done = {"added": 0, "updated": 0, "errors": 0, "waiting": 0}
    for f in conn.execute("SELECT * FROM lib_folders WHERE active = 1").fetchall():
        if folder_id and f["id"] != folder_id:
            continue
        folder, error, present = Path(f["path"]), None, set()
        if not folder.is_dir():
            error = "Folder not found"
        else:
            seen = {r["path"]: r for r in conn.execute("SELECT * FROM lib_seen")}
            for path in files_in(folder):
                present.add(str(path))
                try:
                    st = path.stat()
                except OSError:
                    continue
                was = seen.get(str(path))
                if was and (was["state"] == "removed" or (was["size"], was["mtime"]) == (st.st_size, st.st_mtime)):
                    continue
                if pending.get(str(path)) != (st.st_size, st.st_mtime) or not st.st_size:
                    pending[str(path)] = (st.st_size, st.st_mtime)  # still arriving: look again next time
                    done["waiting"] += 1
                    continue
                state, msg = "ok", None
                try:
                    r = _take(conn, cfg, folder, path)
                    done["updated" if r.get("updated") else "added"] += not r.get("unchanged")
                except (ConvertError, ValueError, OSError) as e:
                    conn.rollback()
                    state, msg = "error", str(e)[:300]
                    done["errors"] += 1
                pending.pop(str(path), None)
                with conn:
                    conn.execute("INSERT OR REPLACE INTO lib_seen VALUES (?, ?, ?, ?, ?)",
                                 (str(path), st.st_size, st.st_mtime, state, msg))
            _mark_missing(conn, folder, present)
        with conn:
            conn.execute("UPDATE lib_folders SET last_scan = datetime('now', 'localtime'), last_error = ? WHERE id = ?",
                         (error, f["id"]))
    return done


def _take(conn, cfg, folder: Path, path: Path) -> dict:
    # A file that was moved or renamed keeps its highlights: same content, and the old path is gone.
    if not conn.execute("SELECT 1 FROM items WHERE path = ?", (str(path),)).fetchone():
        for r in conn.execute("SELECT id, path FROM items WHERE sha256 = ?", (sha256_file(path),)).fetchall():
            if not Path(r["path"]).exists():
                with conn:
                    conn.execute("UPDATE items SET path = ? WHERE id = ?", (str(path), r["id"]))
                    conn.execute("UPDATE lib_files SET missing = 0 WHERE item_id = ?", (r["id"],))
                importer.reindex(conn, cfg, r["id"])
                return {"item_id": r["id"], "updated": True}
            return {"item_id": r["id"], "unchanged": True}  # a second copy of something already here
    return importer.index_file(conn, cfg, path, course_id=course_from_folder(conn, folder, path),
                               hint=str(path.relative_to(folder)), origin="watch")


def _mark_missing(conn, folder: Path, present: set) -> None:
    with conn:
        for r in conn.execute("SELECT i.id, i.path, f.missing FROM items i JOIN lib_files f ON f.item_id = i.id"):
            if Path(r["path"]).is_relative_to(folder):
                gone = int(r["path"] not in present and not Path(r["path"]).exists())
                if gone != r["missing"]:
                    conn.execute("UPDATE lib_files SET missing = ? WHERE item_id = ?", (gone, r["id"]))


class Watcher(threading.Thread):
    def __init__(self, cfg: dict, open_db):
        super().__init__(daemon=True, name="library-watcher")
        self.cfg, self.open_db, self.wake, self.pending = cfg, open_db, threading.Event(), {}
        self.busy = False

    def run(self) -> None:
        conn = self.open_db()
        while True:
            self.busy = True
            try:
                waiting = scan(conn, self.cfg, self.pending)["waiting"]
            except Exception as e:  # keep watching whatever happens
                print(f"library watcher: {e.__class__.__name__}: {e}")
                conn.rollback()
                waiting = 0
            self.busy = False
            self.wake.wait(3 if waiting else self.cfg.get("library", {}).get("watch_seconds", 30))
            self.wake.clear()
            time.sleep(0.2)
