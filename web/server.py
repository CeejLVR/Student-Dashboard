"""Local web dashboard: `python cli.py serve` then open http://127.0.0.1:8765.

Standard library only (http.server), so there is nothing to install beyond requirements.txt.
Binds to 127.0.0.1 by default; pass --host 0.0.0.0 only on a trusted home network.
"""
from __future__ import annotations

import ipaddress
import json
import mimetypes
import os
import socket
import sqlite3
import tempfile
import threading
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from common import features as mods
from common.db import connect
from web import api

STATIC = Path(__file__).resolve().parent / "static"
# Set here because Windows takes these from the registry, where .js is sometimes text/plain and the
# browser then refuses to run it.
TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml", ".json": "application/json",
         ".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp",
         ".md": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8"}
# The only content types a POST may have. Other web pages can send some types without asking first (forms,
# but also browser reports and link pings), so anything not listed here is refused.
POST_TYPES = ("application/json", "application/pdf", "application/zip", "application/octet-stream")


def index_html() -> bytes:
    """The page, with a tag for every feature module's CSS and JavaScript."""
    css, js = [], []
    for f in mods.features().values():
        css += [f'<link rel="stylesheet" href="/features/{f.id}/{n}">' for n in f.assets(".css")]
        js += [f'<script type="module" src="/features/{f.id}/{n}"></script>' for n in f.assets(".js")]
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    return html.replace("<!-- feature styles -->", "\n  ".join(css)).replace(
        "<!-- feature scripts -->", "\n  ".join(js)).encode()


def sandbox(is_pdf: bool) -> dict:
    """Saved web pages and uploads must not run scripts here, where they could read everything in the
    app. PDFs are left out because the browser's own viewer doesn't open in a sandbox."""
    return {} if is_pdf else {"Content-Security-Policy": "sandbox"}


def host_allowed(host: str) -> bool:
    """Only answer to this PC's own names and IP addresses, so a web page whose domain is pointed at
    127.0.0.1 can't read the dashboard."""
    name = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    name = name.strip("[]").lower()
    if name in ("", "localhost", socket.gethostname().lower(), socket.gethostname().lower() + ".local"):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def from_this_app(headers) -> bool:
    """False when the browser says another web page sent the request. Programs that aren't browsers send
    neither header."""
    origin, site = headers.get("Origin"), headers.get("Sec-Fetch-Site")
    if origin is not None and urlparse(origin).netloc.lower() != (headers.get("Host") or "").lower():
        return False
    return site in (None, "same-origin", "none")


class App:
    """Holds config and opens one SQLite connection per thread (sqlite3 objects are per-thread)."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.local = threading.local()
        self.lock = threading.Lock()
        self.ready = False
        self.thumbs = Path(cfg["paths"]["data_dir"]) / "thumbs"
        # Demo mode answers syllabus parsing from a canned response (no cloud call).
        self.syllabus_runner = None
        if cfg.get("demo"):
            from web.sample import demo_syllabus_runner

            self.syllabus_runner = demo_syllabus_runner

    def db(self) -> sqlite3.Connection:
        """This request's connection. Tables are checked once per server, not on every request."""
        if getattr(self.local, "conn", None) is None:
            with self.lock:
                self.local.conn = connect(self.cfg["paths"]["data_dir"], init=not self.ready)
                self.ready = True
        return self.local.conn

    def done(self) -> None:
        conn = getattr(self.local, "conn", None)
        if conn is not None:
            conn.close()
            self.local.conn = None

    def thumbnail(self, item_id: int, page: int) -> Path | None:
        """Render a page of the original to a cached PNG (originals are opened read-only)."""
        row = self.db().execute("SELECT path, sha256 FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row or not Path(row["path"]).exists():
            return None
        source = Path(row["path"])
        if "library" in mods.features():  # slides, documents and web pages have a PDF made by the library
            view = self.db().execute("SELECT view_path FROM lib_files WHERE item_id = ?", (item_id,)).fetchone()
            if view and view["view_path"] and Path(view["view_path"]).exists():
                source = Path(view["view_path"])
        if source.suffix.lower() != ".pdf":
            return None
        out = self.thumbs / f"{row['sha256'][:12]}-p{page}.png"
        if not out.exists():
            import pymupdf

            self.thumbs.mkdir(parents=True, exist_ok=True)
            with pymupdf.open(source) as doc:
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

        def _file(self, path: Path, ctype: str | None = None, cache: str = "no-cache",
                  extra: dict | None = None) -> None:
            ctype = ctype or TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self._send(200, path.read_bytes(), ctype, {"Cache-Control": cache, **(extra or {})})

        def _raw(self, limit: int) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            if n > limit:
                raise ValueError(f"file too large (max {limit // 1_000_000} MB)")
            return self.rfile.read(n)

        def _body(self, limit: int = 100_000) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > limit:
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

        def do_DELETE(self):
            self._route("DELETE")

        def _route(self, method: str) -> None:
            url = urlparse(self.path)
            q = {k: v[-1] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
            parts = [unquote(p) for p in url.path.strip("/").split("/") if p]
            if not host_allowed(self.headers.get("Host") or ""):
                return self._json({"error": "open the dashboard at http://127.0.0.1 or the PC's IP address"}, 403)
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if method != "GET" and not from_this_app(self.headers):
                return self._json({"error": "only the dashboard's own page can change things"}, 403)
            if method == "POST" and ctype not in POST_TYPES:
                return self._json({"error": "POST needs Content-Type application/json"}, 415)
            conn = app.db()
            try:
                if method == "GET" and (not parts or parts == ["index.html"]):
                    return self._send(200, index_html(), TYPES[".html"], {
                        "Cache-Control": "no-cache",
                        "Content-Security-Policy": "frame-ancestors 'self'"})  # no hidden copy inside another site
                if method == "GET" and parts[0] == "static" and len(parts) == 2:
                    f = (STATIC / parts[1]).resolve()
                    if f.parent == STATIC and f.is_file():
                        return self._file(f)
                if method == "GET" and parts[0] == "features" and len(parts) == 3:
                    f = mods.features().get(parts[1])
                    if f and parts[2] in f.assets(".js") + f.assets(".css"):
                        return self._file(f.web_dir / parts[2])
                if parts[:1] == ["api"] and len(parts) > 1 and parts[1] in mods.features():
                    if self._feature(mods.features()[parts[1]], method, parts[2:], q, conn):
                        return None
                if parts[:1] == ["api"]:
                    return self._api(method, parts[1:], q, conn)
                if method == "GET" and parts[0] == "files" and len(parts) == 2 and parts[1].isdigit():
                    row = conn.execute("SELECT path FROM items WHERE id = ?", (int(parts[1]),)).fetchone()
                    if row and Path(row["path"]).is_file():
                        return self._file(Path(row["path"]), extra=sandbox(Path(row["path"]).suffix.lower() == ".pdf"))
                if method == "GET" and parts[0] == "thumb" and len(parts) == 3 and parts[1].isdigit():
                    page = parts[2].removesuffix(".png")
                    if page.isdigit():
                        f = app.thumbnail(int(parts[1]), int(page))
                        if f:
                            return self._file(f, "image/png", "max-age=86400")
                self._json({"error": "not found"}, 404)
            except mods.NotFound as e:
                self._json({"error": str(e) or "not found"}, 404)
            except (ValueError, KeyError) as e:
                self._json({"error": str(e)}, 400)
            except Exception as e:  # keep serving; show the error in the console
                traceback.print_exc()
                self._json({"error": f"{e.__class__.__name__}: {e}"}, 500)
            finally:
                app.done()

        def _feature(self, feature: mods.Feature, method: str, parts: list[str], q: dict, conn) -> bool:
            """Run a module's route. False if it has none for this address, so the core routes get a turn."""
            hit = feature.match(method, parts)
            if not hit:
                return False
            route, args = hit
            ctx = mods.Ctx(conn, app.cfg, q, feature=feature.id, on_this_pc=self._on_this_pc())
            try:
                if route.upload:
                    ctx.upload = self._save_upload(route.limit)
                elif route.raw:
                    ctx.body = self._raw(route.limit)
                elif method == "POST":
                    ctx.body = self._body(route.limit)
                try:
                    out = route.handler(ctx, **args)
                    conn.commit()
                except BaseException:
                    conn.rollback()
                    raise
                if isinstance(out, mods.Response):
                    body = out.body.read_bytes() if isinstance(out.body, Path) else out.body
                    self._send(out.status, body.encode() if isinstance(body, str) else body, out.content_type,
                               {"Cache-Control": "no-store", **sandbox("pdf" in out.content_type), **out.headers})
                else:
                    self._json({"ok": True} if out is None else out)
            finally:
                if ctx.upload:
                    ctx.upload.unlink(missing_ok=True)
            return True

        def _on_this_pc(self) -> bool:
            """True only for a direct request from this computer: not the network, not through a proxy or tunnel."""
            host = (self.headers.get("Host") or "").lower()
            name = host.rsplit(":", 1)[0] if not host.endswith("]") else host
            forwarded = any(h.lower() == "forwarded" or h.lower().startswith("x-forwarded") for h in self.headers.keys())
            return (self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1") and not forwarded
                    and name in ("localhost", "127.0.0.1", "[::1]"))

        def _save_upload(self, limit: int) -> Path:
            """Stream the request body to a temp file, so a large upload never sits in memory."""
            left = int(self.headers.get("Content-Length") or 0)
            if left > limit:
                raise ValueError(f"file too large (max {limit // 1_000_000} MB)")
            folder = Path(app.cfg["paths"]["data_dir"]) / "tmp"
            folder.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(dir=folder)
            try:
                with os.fdopen(fd, "wb") as f:
                    while left > 0:
                        chunk = self.rfile.read(min(left, 1 << 20))
                        if not chunk:
                            raise ValueError("the upload was cut off")
                        f.write(chunk)
                        left -= len(chunk)
            except BaseException:
                Path(name).unlink(missing_ok=True)
                raise
            return Path(name)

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


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse would let a second copy silently share the port with the first.
    allow_reuse_address = os.name != "nt"


def already_running(url: str) -> bool:
    from urllib.request import urlopen

    try:
        with urlopen(url + "/api/hub/info", timeout=3) as r:
            return "features" in json.loads(r.read())
    except (OSError, ValueError):
        return False


def serve(cfg: dict, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '') else host}:{port}"
    app = App(cfg)
    try:
        httpd = Server((host, port), make_handler(app))
    except OSError:
        if not already_running(url):
            raise SystemExit(f"Port {port} is in use by another program. Try: python cli.py serve --port {port + 1}")
        print(f"Study Hub is already running at {url}")
        if open_browser:
            import webbrowser

            webbrowser.open(url)
        return
    if not cfg.get("demo"):
        from features.hub import backup

        try:
            backup.auto(app.db(), Path(cfg["paths"]["data_dir"]))  # once a day, keeps the last 7
        except Exception as e:  # a full disk must not stop the app from opening
            print(f"Today's automatic backup failed: {e}")
        app.done()
        if "agents" in mods.features():
            from features.agents import schedule

            schedule.start_clock(cfg)  # agent jobs you turned on; the demo never runs any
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
