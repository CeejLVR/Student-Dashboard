"""Save web pages. The bookmarklet hands over the page as the browser sees it, so signed-in pages work too.
Without it, the page is fetched here. The article text is kept and the clutter around it dropped."""
from __future__ import annotations

import base64
import hashlib
import html
import http.client
import ipaddress
import re
import socket
import urllib.request
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from features.library import importer

MAX_PAGE = 60_000_000
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) StudyHub/1.0"
TRACKING = re.compile(r"^(utm_|fbclid$|gclid$|mc_|igshid$|ref$|ref_src$)")


def clean_url(url: str) -> str:
    u = urlparse((url or "").strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("That isn't a web address")
    query = urlencode([(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if not TRACKING.match(k)])
    return urlunparse((u.scheme, u.netloc.lower(), u.path or "/", u.params, query, ""))


def _public_addresses(host: str, port: int | None = None) -> list[str]:
    """The host's addresses. Refuses any on this PC or the home network, so a link can't be used to poke at them."""
    try:
        found = list(dict.fromkeys(a[4][0] for a in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
    except OSError:
        raise ValueError(f"Couldn't find {host}. Check the address or your connection")
    for a in found:
        ip = ipaddress.ip_address(a.split("%")[0])
        if not (getattr(ip, "ipv4_mapped", None) or ip).is_global:
            raise ValueError("That address is on a private network. Use the bookmarklet from the page itself")
    return found


def _check_public(url: str) -> None:
    _public_addresses(urlparse(url).hostname or "")


def _connect(address, timeout=None, source_address=None):
    """Connect to the very address that was checked. Looking the name up twice would let a site answer with a
    public address for the check and a private one for the connection."""
    host, port = address
    error = None
    for ip in _public_addresses(host, port):
        try:
            return socket.create_connection((ip, port), timeout, source_address)
        except OSError as e:
            error = e
    raise error or OSError("no address")


class _Http(http.client.HTTPConnection):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self._create_connection = _connect


class _Https(http.client.HTTPSConnection):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self._create_connection = _connect


def _proxied(req) -> bool:  # the proxy looks the name up itself, and may well be on the home network
    return req.has_proxy() or bool(getattr(req, "_tunnel_host", None))


class _HttpHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return super().http_open(req) if _proxied(req) else self.do_open(_Http, req)


class _HttpsHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return super().https_open(req) if _proxied(req) else self.do_open(_Https, req, context=self._context)


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlparse(newurl).scheme not in ("http", "https"):
            raise ValueError("That page redirects somewhere that isn't a web page")
        _check_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, limit: int = MAX_PAGE, timeout: int = 20) -> tuple[bytes, str, str]:
    """Return (body, content type, final address)."""
    _check_public(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/pdf,image/*,*/*;q=0.5"})
    try:
        with urllib.request.build_opener(_Redirects, _HttpHandler, _HttpsHandler).open(req, timeout=timeout) as r:
            body = r.read(limit + 1)
            if len(body) > limit:
                raise ValueError("That page is too large to save")
            return body, r.headers.get_content_type(), r.geturl()
    except OSError as e:
        raise ValueError(f"Couldn't open that page ({getattr(e, 'reason', e)}). "
                         "If it needs a sign-in, use the bookmarklet") from e


def extract(page: str | bytes, url: str) -> dict:
    import trafilatura

    body = trafilatura.extract(page, url=url, output_format="html", include_images=True, include_formatting=True,
                               include_tables=True, include_links=False, favor_recall=True) or ""
    body = re.sub(r"</?(html|body)\b[^>]*>|<\?xml[^>]*\?>|<!DOCTYPE[^>]*>", "", body).strip()
    m = trafilatura.extract_metadata(page, default_url=url)
    get = lambda k: (getattr(m, k, None) or "") if m else ""
    title = get("title") or urlparse(url).netloc
    if len(re.sub(r"<[^>]+>", "", body).strip()) < 80 and get("description"):
        body += f"<p>{html.escape(get('description'))}</p>"
    return {"title": title.strip()[:300], "author": get("author")[:200], "site": get("sitename") or urlparse(url).netloc,
            "published": get("date"), "body": body}


def _embed_images(body: str, url: str, get=fetch) -> str:
    left = 20

    def sub(m: re.Match) -> str:
        nonlocal left
        src = html.unescape(m.group(1))
        if left <= 0:
            return ""
        left -= 1
        try:
            data, ctype, _ = get(urljoin(url, src), 6_000_000, 8)
            if not ctype.startswith("image/") or "svg" in ctype:
                return ""
            return f'<p><img src="data:{ctype};base64,{base64.b64encode(data).decode()}"/></p>'
        except ValueError:
            return ""
    return re.sub(r"""<img\b[^>]*?src="(https?://[^"]+|/[^"]*|[^":]+)"[^>]*>""", sub, body)


def save(conn, cfg, url: str, page: str | None = None, *, course_id: int | None = None, title: str | None = None,
         images: bool = True, get=fetch) -> dict:
    url = clean_url(url)
    old = conn.execute("SELECT i.id, co.name AS course FROM lib_files f JOIN items i ON i.id = f.item_id "
                       "JOIN courses co ON co.id = i.course_id WHERE f.source_url = ?", (url,)).fetchone()
    if old:
        return {"item_id": old["id"], "course": old["course"], "duplicate": True, "name": title or url}
    raw: str | bytes = page or ""
    if not page:
        raw, ctype, final = get(url)
        if ctype == "application/pdf" or raw[:5] == b"%PDF-":
            tmp = importer.root(cfg) / "incoming" / hashlib.sha1(url.encode()).hexdigest()
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(raw)
            name = Path(urlparse(final).path).name or "paper"
            return importer.add_upload(conn, cfg, name if name.lower().endswith(".pdf") else f"{name}.pdf", tmp,
                                       course_id, source_url=url, title=title)[0]
        if "html" not in ctype and not ctype.startswith("text/"):
            raise ValueError(f"That link is a {ctype} file, not a page. Download it and drop it in the library")
    a = extract(raw, url)
    body = _embed_images(a["body"], url, get) if images else re.sub(r"<img\b[^>]*>", "", a["body"])
    title = (title or a["title"]).strip()
    by = " · ".join(html.escape(x) for x in (a["author"], a["site"], a["published"]) if x)
    heading = "" if re.search(r"<h1", body[:600]) else f"<h1>{html.escape(title)}</h1>"
    doc = (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title></head><body>"
           f"{heading}<p class='meta'>{by}<br/>{html.escape(url)}</p>{body}</body></html>")
    folder = importer.root(cfg) / "clips"
    folder.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w-]+", "-", title).strip("-")[:60] or "page"
    path = folder / f"{stem}-{hashlib.sha1(url.encode()).hexdigest()[:8]}.html"
    path.write_text(doc, encoding="utf-8")
    return importer.index_file(conn, cfg, path, course_id=course_id, hint=f"{title} {a['site']}", origin="clip",
                               title=title, source_url=url, author=a["author"] or None, site=a["site"],
                               published=a["published"] or None, force=True)
