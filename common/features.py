"""Feature modules: drop a package in features/ and the app picks it up. Guide: docs/feature-modules.md.

A module declares one Feature with its tables, API routes, search provider and demo data. Its web/
folder holds the JavaScript and CSS (pages, Today widgets, palette actions, capture types), which the
dashboard loads by itself. No shared file needs editing, and a broken module is skipped with a
message instead of taking the app down.
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
import sys
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
FEATURES_DIR = ROOT / "features"
ID_RE = re.compile(r"[a-z][a-z0-9_]*\Z")


class NotFound(Exception):
    """Raise in a route to answer 404."""


@dataclass
class Response:
    """Return this from a route to send something other than JSON (a file, CSV, an image)."""
    body: bytes | str | Path
    content_type: str = "application/octet-stream"
    status: int = 200
    headers: dict = field(default_factory=dict)

    @classmethod
    def download(cls, body: bytes | str | Path, filename: str, content_type: str = "application/octet-stream"):
        safe = re.sub(r'[^A-Za-z0-9 ._()-]+', "_", filename)
        return cls(body, content_type, headers={"Content-Disposition": f'attachment; filename="{safe}"'})


@dataclass
class Ctx:
    """What a route, search provider or demo seeder gets."""
    conn: sqlite3.Connection
    cfg: dict
    query: dict = field(default_factory=dict)   # URL query string, last value wins
    body: Any = field(default_factory=dict)     # JSON object, or bytes for raw=True routes
    upload: Path | None = None                  # temp file for upload=True routes (deleted afterwards)
    feature: str = ""
    on_this_pc: bool = False                    # the browser runs on the same computer as the server

    @property
    def now(self) -> datetime:
        return datetime.now().replace(microsecond=0)  # local wall-clock time, like the rest of the app

    @property
    def data_dir(self) -> Path:
        return Path(self.cfg["paths"]["data_dir"])

    @property
    def demo(self) -> bool:
        return bool(self.cfg.get("demo"))

    def files_dir(self, name: str | None = None) -> Path:
        """A folder under data/ for this feature's files. List it in Feature(files=[...]) to back it up."""
        path = self.data_dir / (name or self.feature)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def setting(self, key: str, default=None):
        """A small saved value that belongs to this feature."""
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (f"{self.feature}:{key}",)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value) -> None:
        self.conn.execute("INSERT INTO settings(key, value, updated_at) VALUES (?, ?, datetime('now')) "
                          "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                          (f"{self.feature}:{key}", json.dumps(value)))


@dataclass
class Route:
    method: str
    parts: list[tuple[str, str]]  # (kind, text): ("lit", "items"), ("int", "id"), ("str", "name")
    handler: Callable
    raw: bool = False
    upload: bool = False
    limit: int = 1_000_000

    def match(self, parts: list[str]) -> dict | None:
        if len(parts) != len(self.parts):
            return None
        args: dict = {}
        for (kind, name), got in zip(self.parts, parts):
            if kind == "lit":
                if name != got:
                    return None
            elif kind == "int":
                if not (got.isascii() and got.isdigit()):
                    return None
                args[name] = int(got)
            else:
                args[name] = got
        return args


def _pattern(path: str) -> list[tuple[str, str]]:
    out = []
    for seg in path.strip("/").split("/"):
        if not seg:
            continue
        m = re.fullmatch(r"<(?:(int|str):)?([a-z_]+)>", seg)
        out.append((m.group(1) or "str", m.group(2)) if m else ("lit", seg))
    return out


@dataclass
class Tool:
    """Something an AI agent may do with this feature. `writes` marks anything that changes data."""
    name: str           # "<feature id>.<action>"
    description: str
    handler: Callable   # fn(ctx, **args)
    params: dict        # JSON Schema "properties"
    required: list[str]
    writes: bool = False

    def schema(self) -> dict:
        return {"type": "object", "properties": self.params, "required": self.required,
                "additionalProperties": False}


class Feature:
    """One module. Create it as `feature = Feature("snippets", title="Snippets", schema=...)`."""

    def __init__(self, id: str, title: str = "", schema: str = "", optional_schema: str = "",
                 columns: list[tuple[str, str, str]] = (), files: list[str] = (), icon: str = "file"):
        if not ID_RE.match(id):
            raise ValueError(f"feature id must be lower-case letters, digits or _: {id!r}")
        self.id = id
        self.title = title or id.replace("_", " ").capitalize()
        self.icon = icon                        # used as the heading icon in "search everything"
        self.schema = schema                    # CREATE ... IF NOT EXISTS statements
        self.optional_schema = optional_schema  # e.g. FTS5 tables: ignored if SQLite lacks FTS5
        self.columns = list(columns)            # (table, column, type) added later to an existing table
        self.files = list(files)                # folder names under data/ to include in backups
        self.routes: list[Route] = []
        self.tools: list[Tool] = []
        self.search_fn: Callable | None = None
        self.demo_fn: Callable | None = None
        self.migrate_fn: Callable | None = None
        self.web_dir: Path | None = None

    # ---- decorators
    def route(self, method: str, path: str = "", *, raw: bool = False, upload: bool = False,
              limit: int = 1_000_000):
        def add(fn):
            self.routes.append(Route(method.upper(), _pattern(path), fn, raw, upload, limit))
            return fn
        return add

    def get(self, path: str = ""):
        return self.route("GET", path)

    def post(self, path: str = "", **kw):
        return self.route("POST", path, **kw)

    def delete(self, path: str = ""):
        return self.route("DELETE", path)

    def search(self, fn):
        """fn(ctx, q, limit) -> list of {title, url, snippet?, meta?, icon?, at?}, best first."""
        self.search_fn = fn
        return fn

    def tool(self, action: str, description: str, params: dict | None = None, *, required: list[str] = (),
             writes: bool = False):
        """Let agents call fn(ctx, **args). params is the JSON Schema "properties" object."""
        def add(fn):
            self.tools.append(Tool(f"{self.id}.{action}", description, fn, dict(params or {}), list(required),
                                   writes))
            return fn
        return add

    def demo(self, fn):
        """fn(ctx): fill this feature's tables for `serve --demo`. Never runs on the real database."""
        self.demo_fn = fn
        return fn

    def migrate(self, fn):
        """fn(conn): runs after the schema each time the app starts, so it must be safe to repeat."""
        self.migrate_fn = fn
        return fn

    # ---- used by the app
    def match(self, method: str, parts: list[str]) -> tuple[Route, dict] | None:
        found = []
        for r in self.routes:
            args = r.match(parts) if r.method == method else None
            if args is not None:
                found.append((sum(k == "lit" for k, _ in r.parts), r, args))
        if not found:
            return None
        _, r, args = max(found, key=lambda f: f[0])  # the most literal route wins ("new" beats "<name>")
        return r, args

    def assets(self, suffix: str) -> list[str]:
        if not self.web_dir or not self.web_dir.is_dir():
            return []
        return sorted(p.name for p in self.web_dir.iterdir() if p.suffix == suffix)


def match_all(q: str, *columns: str) -> tuple[str, list[str]]:
    """SQL condition and values for "every word appears in one of these columns", for simple searches.

    where, args = match_all(q, "title", "body");  conn.execute(f"SELECT ... WHERE {where}", args)
    """
    words = q.split()[:8]
    esc = lambda w: "%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    one = "(" + " OR ".join(f"COALESCE({c}, '') LIKE ? ESCAPE '\\'" for c in columns) + ")"
    return (" AND ".join([one] * len(words)) or "0"), [esc(w) for w in words for _ in columns]


_loaded: dict[str, Feature] | None = None
load_errors: dict[str, str] = {}


def discover(folder: Path = FEATURES_DIR, extra: tuple[str, ...] = ()) -> dict[str, Feature]:
    """Import every features/<name>/ package. Names starting with _ are skipped unless in `extra`."""
    out: dict[str, Feature] = {}
    load_errors.clear()
    for pkg in sorted(p for p in folder.iterdir() if (p / "__init__.py").exists()) if folder.is_dir() else []:
        if pkg.name.startswith("_") and pkg.name not in extra:
            continue
        try:
            feature = importlib.import_module(f"features.{pkg.name}").feature
            if feature.id in out:
                raise ValueError(f"feature id {feature.id!r} is already used")
            feature.web_dir = pkg / "web"
            out[feature.id] = feature
        except Exception as e:
            load_errors[pkg.name] = f"{e.__class__.__name__}: {e}"
            print(f"Feature '{pkg.name}' was skipped: {load_errors[pkg.name]}", file=sys.stderr)
            traceback.print_exc()
    return out


def features() -> dict[str, Feature]:
    """The loaded modules, by id. Imported once per process."""
    global _loaded
    if _loaded is None:
        _loaded = discover()
    return _loaded


def setup_schema(conn: sqlite3.Connection) -> None:
    """Create every module's tables and add new columns. One module's bad SQL doesn't stop the rest."""
    for f in features().values():
        try:
            conn.executescript(f.schema)
            if f.optional_schema:
                try:
                    conn.executescript(f.optional_schema)
                except sqlite3.OperationalError:
                    pass
            for table, column, ctype in f.columns:
                have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
                if column not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ctype}")
            if f.migrate_fn:
                f.migrate_fn(conn)
            conn.commit()
        except Exception as e:
            conn.rollback()
            load_errors[f.id] = f"tables: {e}"
            print(f"Feature '{f.id}' could not set up its tables: {e}", file=sys.stderr)


def agent_tools() -> dict[str, Tool]:
    """Every action agents may use, by name. The agent-facing server decides how to expose them."""
    return {t.name: t for f in features().values() for t in f.tools}


def seed_demo(conn: sqlite3.Connection, cfg: dict) -> None:
    for f in features().values():
        if not f.demo_fn:
            continue
        try:
            f.demo_fn(Ctx(conn, cfg, feature=f.id))
            conn.commit()
        except Exception as e:  # the demo opens without this module's samples
            conn.rollback()
            load_errors[f.id] = f"demo data: {e}"
            print(f"Feature '{f.id}' could not add its demo data: {e}", file=sys.stderr)
