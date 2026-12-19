"""Local web dashboard: `python cli.py serve` then open http://127.0.0.1:8765.

Standard library only (http.server), so there is nothing to install beyond requirements.txt.
Binds to 127.0.0.1 by default; pass --host 0.0.0.0 only on a trusted home network.
"""
from __future__ import annotations

import json
import mimetypes
import sqlite3
import threading
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from common.db import connect
from web import api

STATIC = Path(__file__).resolve().parent / "static"


class App:
    """Holds config and opens one SQLite connection per thread (sqlite3 objects are per-thread)."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.local = threading.local()
        self.thumbs = Path(cfg["paths"]["data_dir"]) / "thumbs"
        # Demo mode answers syllabus parsing from a canned response (no cloud call).
        self.syllabus_runner = None
        if cfg.get("demo"):
            from web.sample import demo_syllabus_runner

            self.syllabus_runner = demo_syllabus_runner

    def db(self) -> sqlite3.Connection:
        if getattr(self.local, "conn", None) is None:
            self.local.conn = connect(self.cfg["paths"]["data_dir"])
        return self.local.conn

    def thumbnail(self, item_id: int, page: int) -> Path | None:
        """Render a page of the original to a cached PNG (originals are opened read-only)."""
        row = self.db().execute("SELECT path, sha256 FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row or not Path(row["path"]).exists():
            return None
        out = self.thumbs / f"{row['sha256'][:12]}-p{page}.png"
        if not out.exists():
            import pymupdf

            self.thumbs.mkdir(parents=True, exist_ok=True)
            with pymupdf.open(row["path"]) as doc:
                if not 1 <= page <= doc.page_count:
                    return None
                p = doc[page - 1]
                zoom = 360 / max(p.rect.width, 1)
                p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(out)
        return out


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "StudyHub/0.1"

        def log_message(self, fmt, *args):  # quieter console: only errors
            pass

        # ---- helpers
        def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data, status: int = 200) -> None:
            self._send(status, json.dumps(data, default=str).encode(), "application/json; charset=utf-8",
                       {"Cache-Control": "no-store"})

        def _file(self, path: Path, ctype: str | None = None, cache: str = "no-cache") -> None:
            ctype = ctype or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self._send(200, path.read_bytes(), ctype, {"Cache-Control": cache})

        def _raw(self, limit: int) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            if n > limit:
                raise ValueError(f"file too large (max {limit // 1_000_000} MB)")
            return self.rfile.read(n)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 100_000:
                raise ValueError("request too large")
            data = json.loads(self.rfile.read(n) or b"{}") if n else {}
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            return data

        # ---- routes
        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def _route(self, method: str) -> None:
            url = urlparse(self.path)
            q = {k: v[-1] for k, v in parse_qs(url.query).items()}
            parts = [unquote(p) for p in url.path.strip("/").split("/") if p]
            conn = app.db()
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if method == "POST" and ctype not in ("application/json", "application/pdf"):
                # A non-simple content type forces a CORS preflight, which this server never answers, so
                # other web pages open in the browser cannot post to the dashboard.
                return self._json({"error": "POST needs Content-Type application/json"}, 415)
            try:
                if method == "GET" and (not parts or parts == ["index.html"]):
                    return self._file(STATIC / "index.html", "text/html; charset=utf-8")
                if method == "GET" and parts[0] == "static" and len(parts) == 2:
                    f = (STATIC / parts[1]).resolve()
                    if f.parent == STATIC and f.is_file():
                        return self._file(f)
                if parts[:1] == ["api"]:
                    return self._api(method, parts[1:], q, conn)
                if method == "GET" and parts[0] == "files" and len(parts) == 2 and parts[1].isdigit():
                    row = conn.execute("SELECT path FROM items WHERE id = ?", (int(parts[1]),)).fetchone()
                    if row and Path(row["path"]).is_file():
                        return self._file(Path(row["path"]))
                if method == "GET" and parts[0] == "thumb" and len(parts) == 3 and parts[1].isdigit():
                    page = parts[2].removesuffix(".png")
                    if page.isdigit():
                        f = app.thumbnail(int(parts[1]), int(page))
                        if f:
                            return self._file(f, "image/png", "max-age=86400")
                self._json({"error": "not found"}, 404)
            except (ValueError, KeyError) as e:
                self._json({"error": str(e)}, 400)
            except Exception as e:  # keep serving; show the error in the console
                traceback.print_exc()
                self._json({"error": f"{e.__class__.__name__}: {e}"}, 500)

        def _api(self, method: str, parts: list[str], q: dict, conn) -> None:
            cfg = app.cfg
            if method == "GET":
                routes = {
                    "overview": lambda: api.overview(conn, cfg),
                    "courses": lambda: api.courses(conn),
                    "tracker": lambda: api.tracker(conn),
                    "study": lambda: api.study(conn),
                    "library": lambda: api.library(conn, cfg),
                    "cloud": lambda: api.cloud(conn, cfg),
                    "settings": lambda: api.get_settings(conn),
                    "search": lambda: api.search_api(conn, cfg, q.get("q", ""), q.get("course"), q.get("mode")),
                }
                if parts == ["cloud", "status"]:
                    return self._json(api.cloud_status(conn, cfg))
                if parts == ["calendar"]:
                    return self._json(api.calendar_status(conn, cfg))
                if len(parts) == 3 and parts[:2] == ["syllabus", "drafts"] and parts[2].isdigit():
                    return self._json(api.syllabus_mod.get_draft(conn, int(parts[2])))
                if len(parts) == 3 and parts[0] == "courses" and parts[1].isdigit() and parts[2] == "needed":
                    return self._json(api.grade_needed(conn, int(parts[1]), q.get("target", "90")))
                if len(parts) == 1 and parts[0] in routes:
                    return self._json(routes[parts[0]]())
            if method == "POST" and parts == ["syllabus", "parse"]:
                # Raw PDF body; course and file name in the query string.
                data = self._raw(15_000_000)
                return self._json(api.syllabus_parse(conn, cfg, data, q.get("course", ""), q.get("name", ""),
                                                     runner=app.syllabus_runner))
            if method == "POST":
                body = self._body()
                if parts == ["calendar", "sync"]:
                    return self._json(api.calendar_run(conn, cfg, body))
                if len(parts) == 4 and parts[:2] == ["syllabus", "drafts"] and parts[2].isdigit():
                    did = int(parts[2])
                    if parts[3] == "apply":
                        return self._json(api.syllabus_mod.apply_draft(conn, did, body.get("draft")))
                    if parts[3] == "discard":
                        return self._json(api.syllabus_mod.discard_draft(conn, did))
                if parts in (["assignments"], ["exams"]):
                    return self._json(api.save_item(conn, parts[0][:-1], None, body))
                if len(parts) == 2 and parts[0] == "exams" and parts[1].isdigit():
                    return self._json(api.save_item(conn, "exam", int(parts[1]), body))
                if parts == ["courses"]:
                    return self._json(api.save_course(conn, None, body))
                if len(parts) == 2 and parts[0] == "courses" and parts[1].isdigit():
                    return self._json(api.save_course(conn, int(parts[1]), body))
                if parts == ["cloud"]:
                    return self._json(api.set_cloud(conn, cfg, body))
                if parts == ["settings"]:
                    return self._json(api.save_settings(conn, body.get("settings")))
                if parts == ["chat"]:
                    aid = body.get("assignment_id")
                    return self._json(api.chat_preview(conn, cfg, str(body.get("message", "")),
                                                       body.get("course") or None, int(aid) if aid else None))
                if len(parts) == 2 and parts[0] == "assignments" and parts[1].isdigit():
                    return self._json(api.save_item(conn, "assignment", int(parts[1]), body))
            self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    return Handler


def serve(cfg: dict, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    app = App(cfg)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '') else host}:{port}"
    print(f"Study Hub dashboard at {url}  (database: {Path(cfg['paths']['data_dir']) / 'studyhub.db'})")
    print("Press Ctrl+C to stop.")
    if open_browser:
        import webbrowser

        threading.Timer(0.5, webbrowser.open, (url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
