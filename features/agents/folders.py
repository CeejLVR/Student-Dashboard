"""Connected project folders and repos. Agents get their notes files; nothing is copied or changed.

Only text notes are readable (README, NOTES, STATUS, docs/*.md and similar), never code, .env or other files.
"""
from __future__ import annotations

import configparser
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from features.agents.db import clean, now
from features.agents.memory import clean_about

TOP_NAMES = ("NOTES", "STATUS", "README", "CLAUDE", "AGENTS", "TODO", "PLAN", "ROADMAP", "DECISIONS")
EXTENSIONS = (".md", ".txt")
MAX_DOCS, MAX_BYTES = 60, 300_000


def _public(r) -> dict:
    d = dict(r)
    d["ref"] = f"folder:{r['id']}"
    d["exists"] = Path(r["path"]).is_dir()
    return d


def list_all(conn) -> list[dict]:
    return [_public(r) for r in conn.execute("SELECT * FROM agent_folders ORDER BY name COLLATE NOCASE")]


def get(conn, folder_id) -> dict:
    r = conn.execute("SELECT * FROM agent_folders WHERE id = ?", (folder_id,)).fetchone()
    if not r:
        raise ValueError(f"no connected folder with id {folder_id}")
    return _public(r)


def _check(path) -> Path:
    p = Path(clean(path, "folder", 1000).strip('"')).expanduser()
    if not p.is_absolute():
        raise ValueError("Give the full path, like C:\\Users\\you\\Projects\\robot")
    p = p.resolve()
    if not p.is_dir():
        raise ValueError("That folder doesn't exist on this PC.")
    if p == Path(p.anchor) or p == Path.home().resolve():
        raise ValueError("Pick a project folder, not the whole drive or your home folder.")
    return p


def add(conn, body: dict) -> dict:
    p = _check(body.get("path"))
    if conn.execute("SELECT 1 FROM agent_folders WHERE path = ?", (str(p),)).fetchone():
        raise ValueError("That folder is already connected.")
    cur = conn.execute("INSERT INTO agent_folders(path, name, summary, project_ref, created_at) VALUES (?,?,?,?,?)",
                       (str(p), clean(body.get("name"), "name", 100, False) or p.name,
                        clean(body.get("summary"), "summary", 500, False), clean_about(body.get("project_ref")), now()))
    conn.commit()
    return get(conn, cur.lastrowid)


def update(conn, folder_id: int, body: dict) -> dict:
    old = get(conn, folder_id)
    conn.execute("UPDATE agent_folders SET name=?, summary=?, project_ref=? WHERE id=?",
                 (clean(body.get("name", old["name"]), "name", 100),
                  clean(body.get("summary", old["summary"]), "summary", 500, False),
                  clean_about(body.get("project_ref", old["project_ref"])), folder_id))
    conn.commit()
    return get(conn, folder_id)


def remove(conn, folder_id: int) -> dict:
    get(conn, folder_id)
    conn.execute("DELETE FROM agent_folders WHERE id = ?", (folder_id,))
    conn.commit()
    return {"disconnected": folder_id}


def find_projects(conn, path) -> list[dict]:
    """Sub-folders that look like projects (a repo, or a notes file), to connect several at once."""
    root = _check(path)
    have = {r["path"] for r in conn.execute("SELECT path FROM agent_folders")}
    out = []
    for p in [root, *sorted(x for x in root.iterdir() if x.is_dir() and not x.name.startswith("."))][:300]:
        try:
            if (p / ".git").exists() or any((p / f"{n}.md").is_file() for n in TOP_NAMES):
                out.append({"path": str(p), "name": p.name, "connected": str(p.resolve()) in have})
        except OSError:
            continue
    return out


def docs(folder: dict) -> list[Path]:
    """Readable notes files, most useful first. Links that lead outside the folder are skipped."""
    root = Path(folder["path"])
    if not root.is_dir():
        return []
    found = []
    try:
        top = [f for f in root.iterdir() if f.suffix.lower() in EXTENSIONS and f.stem.upper() in TOP_NAMES]
        found = sorted(top, key=lambda f: TOP_NAMES.index(f.stem.upper()))
        for name in ("docs", "notes"):
            for base, dirs, files in os.walk(root / name):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "node_modules")
                found += [Path(base) / f for f in sorted(files) if Path(f).suffix.lower() in EXTENSIONS]
                if len(found) > MAX_DOCS:
                    break
    except OSError:
        pass
    real = root.resolve()
    seen, out = set(), []
    for f in found:
        try:
            r = f.resolve()
            if r in seen or not r.is_relative_to(real) or not r.is_file() or r.stat().st_size > MAX_BYTES:
                continue
        except OSError:
            continue
        seen.add(r)
        out.append(f)
    return out[:MAX_DOCS]


def doc_name(folder: dict, f: Path) -> str:
    return f.relative_to(folder["path"]).as_posix()


def read_doc(folder: dict, name: str) -> str:
    """Only files that docs() lists can be read, so a made-up path can't reach anything else."""
    for f in docs(folder):
        if doc_name(folder, f).lower() == name.lower():
            return f.read_text(encoding="utf-8", errors="replace")
    raise ValueError(f"no readable notes file called {name} in {folder['name']}")


def git_info(folder: dict) -> dict:
    """Branch, web address and last commit, read from .git without running git."""
    g = Path(folder["path"]) / ".git"
    out: dict = {}
    if not g.is_dir():
        return out
    try:
        head = (g / "HEAD").read_text(encoding="utf-8").strip()
        out["branch"] = head.removeprefix("ref: refs/heads/") if head.startswith("ref:") else head[:10]
        cp = configparser.ConfigParser(strict=False, interpolation=None)
        cp.read(g / "config", encoding="utf-8")
        url = cp.get('remote "origin"', "url", fallback="")
        url = re.sub(r"^git@([^:]+):", r"https://\1/", url)
        url = re.sub(r"^(https?://)[^/@]*@", r"\1", url)  # never pass on a sign-in stored in the address
        if url.startswith("http"):
            out["url"] = url.removesuffix(".git")
        log = g / "logs" / "HEAD"
        if log.is_file():
            last = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1]
            meta, _, msg = last.partition("\t")
            m = re.search(r"> (\d+) [+-]\d{4}$", meta)
            if m:
                out["last_change"] = datetime.fromtimestamp(int(m.group(1)), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                out["last_message"] = re.sub(r"^commit( \([\w ]+\))?: ", "", msg)[:200]
    except (OSError, IndexError, configparser.Error, UnicodeDecodeError):
        pass
    return out
