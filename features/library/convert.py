"""Turn any supported file into pages: text per page, plus a PDF the reader can show.

PDFs are shown as they are. Everything else gets a derived "view" PDF in the data folder. The original is
only ever opened for reading, and Office programs are handed a scratch copy, never the original.

PowerPoint and Word files look best when LibreOffice or Microsoft Office is installed: the first one found
does the conversion. With neither, a built-in renderer keeps the text, tables and pictures in place.
"""
from __future__ import annotations

import base64
import hashlib
import html
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from ingest.chunking import LIGATURES

CODE = {".py", ".c", ".h", ".cpp", ".hpp", ".cc", ".java", ".js", ".ts", ".v", ".sv", ".vhd", ".vhdl", ".s", ".asm",
        ".m", ".sql", ".sh", ".json", ".toml", ".yaml", ".yml", ".csv", ".tex", ".r", ".rs", ".go"}
TEXT = {".txt", ".log"}
MARKDOWN = {".md", ".markdown"}
WEB = {".html", ".htm"}
IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".heif"}
OFFICE_ONLY = {".ppt", ".doc", ".odt", ".odp", ".rtf"}  # need LibreOffice or Microsoft Office
KINDS = {".pdf": "pdf", ".pptx": "slides", ".ppt": "slides", ".odp": "slides", ".docx": "doc", ".doc": "doc",
         ".odt": "doc", ".rtf": "doc", ".note": "note", ".epub": "book", ".ipynb": "code",
         **{e: "text" for e in TEXT | MARKDOWN}, **{e: "code" for e in CODE}, **{e: "web" for e in WEB},
         **{e: "image" for e in IMAGES}}
SUPPORTED = frozenset(KINDS)
# The watcher leaves source code alone: a project folder would flood the library. Upload it by hand instead.
WATCHED = frozenset(e for e, k in KINDS.items() if k != "code")

CSS = """
body { font-family: sans-serif; font-size: 11.5px; line-height: 1.45; }
h1 { font-size: 20px; line-height: 1.2; } h2 { font-size: 16px; } h3 { font-size: 13.5px; }
pre, code { font-family: monospace; font-size: 9.5px; }
blockquote { margin-left: 18px; color: #444; }
td, th { padding: 3px 6px; border: 0.5px solid #999; }
.meta { color: #666; font-size: 10px; }
"""


class ConvertError(ValueError):
    """The file can't be read. The message is written for the user."""


@dataclass
class Page:
    text: str = ""
    key: str | None = None      # stays with the page when pages are inserted or moved
    device_text: str = ""       # Supernote's own handwriting recognition, when the note has it


@dataclass
class Converted:
    kind: str
    pages: list[Page]
    view: Path | None = None    # None = show the original PDF
    converter: str = "pymupdf"
    title: str | None = None
    author: str | None = None
    toc: list = field(default_factory=list)


def kind_of(path: Path) -> str | None:
    return KINDS.get(path.suffix.lower())


def convert(path: Path, sha256: str, views: Path, cfg: dict | None = None) -> Converted:
    """Read `path` and, when it isn't a PDF, write views/<hash>.pdf. Raises ConvertError."""
    ext = path.suffix.lower()
    kind = kind_of(path)
    if kind is None:
        raise ConvertError(f"{ext or 'This type of file'} isn't supported yet")
    views.mkdir(parents=True, exist_ok=True)
    out = views / f"{sha256[:20]}.pdf"
    try:
        if ext == ".pdf":
            return _read_pdf(path, kind, None, "pymupdf")
        if ext == ".note":
            return _supernote(path, out)
        if kind in ("slides", "doc"):
            return _office(path, out, kind, cfg or {})
        if kind == "image":
            _image_pdf(path, out)
            return _read_pdf(out, kind, out, "pillow")
        if ext == ".epub":
            return _epub(path, out)
        if ext in MARKDOWN:
            body = _markdown(_read_text(path))
        elif ext in WEB:
            body = _read_text(path)
        elif ext == ".ipynb":
            body = _notebook(path)
        elif ext in CODE:
            body = _code_html(_read_text(path))
        else:
            body = "".join(f"<p>{html.escape(p).replace(chr(10), '<br/>')}</p>"
                           for p in re.split(r"\n\s*\n", _read_text(path)))
        html_to_pdf(body, out)
        c = _read_pdf(out, kind, out, "built-in")
        m = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I) if ext in WEB else (
            re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S) if ext in MARKDOWN else None)
        c.title = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()[:300] or None if m else None
        return c
    except ConvertError:
        raise
    except Exception as e:  # one unreadable file must never stop an import
        raise ConvertError(f"could not be read ({e.__class__.__name__}: {str(e)[:160]})") from e


# ------------------------------------------------------------ PDF

def _read_pdf(path: Path, kind: str, view: Path | None, converter: str) -> Converted:
    import pymupdf

    # From bytes, not the path: when opening fails, MuPDF keeps the file open, and Windows then can't delete it.
    with pymupdf.open(stream=path.read_bytes(), filetype="pdf") as doc:
        if doc.needs_pass:
            raise ConvertError("is password-protected. Save a copy without the password and add that")
        pages = [Page(p.get_text("text", sort=True).replace("\xa0", " ").translate(LIGATURES)) for p in doc]
        meta = doc.metadata or {}
        toc = [[lvl, t[:200], pg] for lvl, t, pg in doc.get_toc(simple=True) if pg >= 1][:500]
    for p in pages:
        p.key = hashlib.sha1(p.text.encode()).hexdigest()[:16] if len(p.text.strip()) >= 40 else None
    title = (meta.get("title") or "").strip()
    # Many PDFs carry the authoring tool's file name as their title; that is worse than the real file name.
    if re.search(r"\.(docx?|pptx?|tex|dvi|indd|pdf)$|^untitled|^microsoft|^slide ?1$|^powerpoint", title, re.I):
        title = ""
    return Converted(kind, pages, view, converter, title=title or None,
                     author=(meta.get("author") or "").strip()[:200] or None, toc=toc)


def _epub(path: Path, out: Path) -> Converted:
    import pymupdf

    with pymupdf.open(stream=path.read_bytes(), filetype="epub") as doc:  # bytes: see _read_pdf
        doc.layout(width=480, height=680, fontsize=12)
        meta = doc.metadata or {}
        toc = doc.get_toc(simple=True)
        with pymupdf.open("pdf", doc.convert_to_pdf()) as pdf:
            pdf.set_toc([t for t in toc if t[2] >= 1] if toc and toc[0][0] == 1 else [])
            pdf.save(out, garbage=3, deflate=True)
    c = _read_pdf(out, "book", out, "pymupdf")
    c.title, c.author = meta.get("title") or None, meta.get("author") or None
    return c


# ------------------------------------------------------------ text, Markdown, web pages, images

def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1252"):
        try:
            return raw.decode(enc).replace("\r\n", "\n")
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1").replace("\r\n", "\n")


def _markdown(text: str) -> str:
    from markdown_it import MarkdownIt

    text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)  # front matter
    return MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"]).render(text)


def _code_html(text: str) -> str:
    # One paragraph per line keeps indentation and still wraps long lines.
    rows = [html.escape(ln.expandtabs(4)).replace("  ", "&#160;&#160;") or "&#160;" for ln in text.split("\n")]
    return ("<div style='font-family:monospace;font-size:9px;line-height:1.35'>" + "<br/>".join(rows) + "</div>")


def _notebook(path: Path) -> str:
    out = []
    for cell in json.loads(_read_text(path)).get("cells", []):
        src = "".join(cell.get("source", []))
        if cell.get("cell_type") == "markdown":
            out.append(_markdown(src))
        elif src.strip():
            out.append(_code_html(src) + "<p></p>")
        for o in cell.get("outputs", []) or []:
            text = "".join(o.get("text", []) or (o.get("data") or {}).get("text/plain", []))
            if text.strip():
                out.append(f"<blockquote>{_code_html(text[:5000])}</blockquote>")
    return "".join(out)


def html_to_pdf(body: str, out: Path, width: float = 520, height: float = 720) -> None:
    """Lay out simple HTML as a PDF. Pictures must be data: URIs; nothing is ever fetched from the network."""
    import pymupdf

    archive = pymupdf.Archive()
    count = 0

    def embed(m: re.Match) -> str:
        nonlocal count
        try:
            data = _shrink(base64.b64decode(m.group(2)), 1100)
        except Exception:
            return 'src=""'
        count += 1
        archive.add(data, f"img{count}.jpg")
        return f'src="img{count}.jpg"'

    body = re.sub(r"<(script|style|noscript|iframe|svg|head)\b.*?</\1>", "", body, flags=re.S | re.I)
    body = re.sub(r"""src=(["'])data:image/[\w.+-]+;base64,([A-Za-z0-9+/=\s]+)\1""", embed, body)
    body = re.sub(r"""<img\b(?![^>]*src="img\d+\.jpg")[^>]*>""", "", body, flags=re.I)  # not embedded: leave out
    story = pymupdf.Story(body or "<p></p>", user_css=CSS, archive=archive)
    page, where = pymupdf.Rect(0, 0, width, height), pymupdf.Rect(42, 42, width - 42, height - 42)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    more, n = 1, 0
    while more and n < 3000:
        dev = writer.begin_page(page)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
        n += 1
    writer.close()
    with pymupdf.open("pdf", buf.getvalue()) as doc:
        doc.save(out, garbage=3, deflate=True)


def _shrink(data: bytes, limit: int, quality: int = 85) -> bytes:
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im, mask=im.getchannel("A"))
            im = bg
        im = im.convert("RGB")
        im.thumbnail((limit, limit))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
        return buf.getvalue()


def _image_pdf(path: Path, out: Path) -> None:
    import pymupdf

    if path.suffix.lower() in (".heic", ".heif"):  # iPhone photos
        try:
            import pillow_heif
        except ImportError as e:
            raise ConvertError("is an iPhone photo, which needs an add-on. In the Study Hub folder run: "
                               "pip install -r requirements-optional.txt") from e
        pillow_heif.register_heif_opener()
    data = _shrink(path.read_bytes(), 2600, 90)
    pix = pymupdf.Pixmap(data)
    scale = 612 / max(pix.width, 1)
    with pymupdf.open() as doc:
        page = doc.new_page(width=612, height=max(pix.height * scale, 1))
        page.insert_image(page.rect, stream=data)
        doc.save(out, deflate=True)


# ------------------------------------------------------------ PowerPoint and Word

def find_soffice(cfg: dict) -> str | None:
    exe = cfg.get("library", {}).get("libreoffice_path") or shutil.which("soffice") or shutil.which("libreoffice")
    if not exe and sys.platform == "win32":
        for base in (r"C:\Program Files\LibreOffice", r"C:\Program Files (x86)\LibreOffice"):
            candidate = Path(base) / "program" / "soffice.exe"
            if candidate.exists():
                exe = str(candidate)
    return exe or None


# Microsoft Office through PowerShell, on a scratch copy opened read-only. 32 = save as PDF, 17 = export PDF.
_PS_SLIDES = ("$a=New-Object -ComObject PowerPoint.Application;"
              "$d=$a.Presentations.Open($env:HUB_IN,-1,0,0);$d.SaveAs($env:HUB_OUT,32);$d.Close();"
              "if($a.Presentations.Count -eq 0){$a.Quit()}")
_PS_DOC = ("$a=New-Object -ComObject Word.Application;$a.Visible=$false;$a.DisplayAlerts=0;"
           "$d=$a.Documents.Open($env:HUB_IN,$false,$true);$d.ExportAsFixedFormat($env:HUB_OUT,17);"
           "$d.Close($false);$a.Quit()")


def _office_pdf(path: Path, kind: str, cfg: dict) -> tuple[bytes, str] | None:
    """PDF bytes from LibreOffice or Microsoft Office, or None when neither is installed or both fail."""
    import os

    mode = cfg.get("library", {}).get("office", "auto")
    if mode == "builtin":
        return None
    with tempfile.TemporaryDirectory(prefix="studyhub-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        src, dst = work / f"in{path.suffix.lower()}", work / "in.pdf"
        shutil.copyfile(path, src)
        soffice = find_soffice(cfg)
        if soffice:
            profile = (work / "profile").as_uri()  # own profile: works while LibreOffice is open
            try:
                subprocess.run([soffice, f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf",
                                "--outdir", str(work), str(src)], capture_output=True, timeout=180)
            except (OSError, subprocess.SubprocessError):
                pass
            if dst.exists():
                return dst.read_bytes(), "libreoffice"
        if sys.platform == "win32" and shutil.which("powershell"):
            try:
                subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                _PS_SLIDES if kind == "slides" else _PS_DOC],
                               capture_output=True, timeout=180, creationflags=0x08000000,  # no console window
                               env={**os.environ, "HUB_IN": str(src), "HUB_OUT": str(dst)})
            except (OSError, subprocess.SubprocessError):
                pass
            if dst.exists():
                return dst.read_bytes(), "microsoft-office"
    return None


def _office(path: Path, out: Path, kind: str, cfg: dict) -> Converted:
    ext = path.suffix.lower()
    made = _office_pdf(path, kind, cfg)
    if made:
        out.write_bytes(made[0])
        converter = made[1]
    elif ext == ".pptx":
        _pptx_pdf(path, out)
        converter = "built-in"
    elif ext == ".docx":
        import mammoth

        with open(path, "rb") as f:
            html_to_pdf(mammoth.convert_to_html(f).value, out)
        converter = "built-in"
    else:
        raise ConvertError(f"is an older {ext} file, which needs LibreOffice or Microsoft Office on this PC. "
                           "Or save it as .pptx, .docx or .pdf")
    c = _read_pdf(out, kind, out, converter)
    if ext == ".pptx":
        _add_slide_facts(path, c)
    return c


def _add_slide_facts(path: Path, c: Converted) -> None:
    """Speaker notes become searchable text on their slide, and slide titles become the outline."""
    from pptx import Presentation

    prs = Presentation(str(path))
    slides = [s for s in prs.slides if s._element.get("show") != "0"]  # hidden slides aren't exported
    if len(slides) != len(c.pages):
        slides = list(prs.slides)
    if len(slides) != len(c.pages):
        return
    c.toc = []
    for n, (slide, page) in enumerate(zip(slides, c.pages), start=1):
        title = slide.shapes.title
        if title is not None and title.has_text_frame and title.text_frame.text.strip():
            c.toc.append([1, " ".join(title.text_frame.text.split())[:200], n])
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                page.text = f"{page.text.rstrip()}\n\nSpeaker notes: {notes}"
    c.title = (prs.core_properties.title or "").strip() or None
    if c.title and c.title.lower() in ("powerpoint presentation", "untitled"):
        c.title = None


def _pptx_pdf(path: Path, out: Path) -> None:
    """Built-in slide renderer: text, tables and pictures at their real positions. No themes or charts."""
    import pymupdf
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    prs = Presentation(str(path))
    emu = 960 / prs.slide_width
    size = (960, prs.slide_height * emu)

    def draw(page, shape, sx, sy, dx, dy):
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            x = shape._element.grpSpPr.xfrm
            if x is not None and x.chExt is not None and x.chExt.cx and x.chExt.cy:
                gx, gy = sx * shape.width / x.chExt.cx, sy * shape.height / x.chExt.cy
                for child in shape.shapes:
                    draw(page, child, gx, gy, dx + sx * shape.left - gx * x.chOff.x, dy + sy * shape.top - gy * x.chOff.y)
            return
        if shape.left is None or not shape.width or not shape.height:
            return
        r = pymupdf.Rect(dx + shape.left * sx, dy + shape.top * sy, dx + (shape.left + shape.width) * sx,
                         dy + (shape.top + shape.height) * sy)
        if hasattr(shape, "image"):
            try:
                page.insert_image(r, stream=_shrink(shape.image.blob, 1600))
            except Exception:
                page.draw_rect(r, color=(0.7, 0.7, 0.7))  # e.g. WMF pictures
        elif getattr(shape, "has_table", False) and shape.has_table:
            rows = "".join("<tr>" + "".join(f"<td>{html.escape(cell.text)}</td>" for cell in row.cells) + "</tr>"
                           for row in shape.table.rows)
            page.insert_htmlbox(r, f"<table>{rows}</table>", css=CSS + "td{font-size:15px}")
        elif shape.has_text_frame and shape.text_frame.text.strip():
            is_title = shape.is_placeholder and shape.placeholder_format.type in (1, 3)
            paras = []
            for p in shape.text_frame.paragraphs:
                text = "".join(r_.text for r_ in p.runs) or p.text
                pts = next((r_.font.size.pt for r_ in p.runs if r_.font.size), None) or (36 if is_title else 22)
                px = pts * 12700 * emu
                bullet = "" if is_title or not shape.is_placeholder or not text.strip() else "• "
                paras.append(f"<p style='margin:0 0 {px * .3:.1f}px {p.level * 24}px;font-size:{px:.1f}px;line-height:1.15"
                             f"{';font-weight:bold' if is_title else ''}'>{bullet}{html.escape(text) or '&#160;'}</p>")
            page.insert_htmlbox(r, "".join(paras), css="body{font-family:sans-serif}")

    with pymupdf.open() as doc:
        for slide in prs.slides:
            page = doc.new_page(width=size[0], height=size[1])
            for shape in slide.shapes:
                try:
                    draw(page, shape, emu, emu, 0, 0)
                except Exception:
                    continue  # one odd shape must not lose the slide
        doc.save(out, garbage=3, deflate=True)


# ------------------------------------------------------------ Supernote

def _supernote(path: Path, out: Path) -> Converted:
    """Page images plus whatever text the device already recognised. No cloud and no AI here."""
    import pymupdf

    try:
        import supernotelib as sn
    except ImportError as e:
        raise ConvertError("needs the Supernote add-on. In the Study Hub folder run: "
                           "pip install -r requirements-optional.txt") from e
    from supernotelib.converter import ImageConverter
    from supernotelib.decoder import TextDecoder

    try:
        note = sn.load_notebook(str(path), policy="loose")
    except sn.UnsupportedFileFormat as e:
        raise ConvertError("isn't a Supernote file this version can read. Export it to PDF on the device, or "
                           "update supernotelib") from e
    images = ImageConverter(note)
    keywords: dict[int, list[str]] = {}
    for k in note.get_keywords():
        if k.get_keyword():
            keywords.setdefault(k.get_page_number(), []).append(k.get_keyword().strip())
    pages = []
    with pymupdf.open() as doc:
        for n in range(note.get_total_pages()):
            img = images.convert(n).convert("L")
            buf = io.BytesIO()
            img.quantize(16).save(buf, "PNG")  # e-ink greys: tiny files, no visible loss
            w, h = img.size
            page = doc.new_page(width=w * 0.4, height=h * 0.4)
            page.insert_image(page.rect, stream=buf.getvalue())
            src = note.get_page(n)
            text = ""
            try:
                found = TextDecoder().decode(src.get_recogn_text()) or []
                text = "\n".join(e["label"] if isinstance(e, dict) else str(e) for e in found)
            except Exception:
                pass  # recognition data is optional and its format varies by firmware
            pages.append(Page(text="", key=src.get_pageid() or hashlib.sha1(img.tobytes()).hexdigest()[:16],
                              device_text=text.strip()))
            if keywords.get(n):
                pages[-1].text = "Keywords: " + ", ".join(keywords[n])
        doc.save(out, garbage=3, deflate=True)
    return Converted("note", pages, out, "supernotelib")
