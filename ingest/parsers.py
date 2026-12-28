"""Turn a source file into a list of (page_number, text). Originals are opened read-only."""
from __future__ import annotations

from pathlib import Path


def parse_pymupdf(path: Path) -> list[tuple[int, str]]:
    import pymupdf  # PyMuPDF

    pages = []
    with pymupdf.open(path) as doc:
        for i, page in enumerate(doc, start=1):
            # sort=True gives reading order (top-left to bottom-right), which suits slides.
            pages.append((i, page.get_text("text", sort=True)))
    return pages


def parse_docling(path: Path) -> list[tuple[int, str]]:
    """Optional higher-quality parser (tables, layout, .pptx). Install with `pip install docling`.

    Written against the Docling 2.x API (DocumentConverter, export_to_markdown(page_no=...)).
    Not exercised by the test suite, because Docling pulls in PyTorch. Check the installed
    version's docs if this raises.
    """
    try:
        from docling.document_converter import DocumentConverter
    except ImportError as e:
        raise RuntimeError("parser = 'docling' but Docling is not installed (pip install docling)") from e
    doc = DocumentConverter().convert(str(path)).document
    return [(n, doc.export_to_markdown(page_no=n)) for n in range(1, doc.num_pages() + 1)]


PARSERS = {"pymupdf": parse_pymupdf, "docling": parse_docling}


def parse(path: Path, parser: str = "pymupdf") -> list[tuple[int, str]]:
    if parser not in PARSERS:
        raise ValueError(f"Unknown parser '{parser}'. Choose one of {sorted(PARSERS)}")
    if parser == "pymupdf" and path.suffix.lower() != ".pdf":
        raise ValueError(f"PyMuPDF path handles PDFs only; export {path.name} to PDF or use parser = 'docling'")
    return PARSERS[parser](path)
