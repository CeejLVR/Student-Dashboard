"""Split page text into overlapping chunks that never cross a page boundary,
so every chunk cites exactly one page or slide."""
from __future__ import annotations

import re

_WS = re.compile(r"[ \t\f\v]+")


# PDFs often store "fi", "ffi" and so on as one joined character, which would hide "office" from search.
LIGATURES = str.maketrans({"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",
                           "\ufb05": "st", "\ufb06": "st"})


def clean(text: str) -> str:
    text = text.translate(LIGATURES)
    lines = [_WS.sub(" ", ln).strip() for ln in text.replace("\r", "").split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"-\n(?=[a-z])", "", text)  # re-join words hyphenated across lines
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _pieces(text: str, size: int) -> list[str]:
    """Paragraphs, with any paragraph longer than `size` split on sentence or word breaks."""
    out = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        while len(para) > size:
            cut = max(para.rfind(". ", 0, size), para.rfind("\n", 0, size))
            if cut < size // 2:
                cut = para.rfind(" ", 0, size)
            if cut <= 0:
                cut = size
            out.append(para[: cut + 1].strip())
            para = para[cut + 1 :].strip()
        if para:
            out.append(para)
    return out


def _tail(text: str, overlap: int) -> str:
    if overlap <= 0 or len(text) <= overlap:
        return ""
    tail = text[-overlap:]
    sp = tail.find(" ")
    return tail[sp + 1 :] if sp != -1 else tail


def chunk_page(text: str, size: int = 1200, overlap: int = 150) -> list[str]:
    text = clean(text)
    if not text:
        return []
    chunks, cur = [], ""
    for piece in _pieces(text, size):
        if cur and len(cur) + len(piece) + 2 > size:
            chunks.append(cur)
            prefix = _tail(cur, overlap)
            cur = f"{prefix} {piece}".strip() if prefix else piece
        else:
            cur = f"{cur}\n\n{piece}" if cur else piece
    if cur:
        chunks.append(cur)
    return chunks
