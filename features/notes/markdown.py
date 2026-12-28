"""Reading structure out of Markdown text: links, tags, checkboxes, flashcard lines, front matter.

Code blocks, inline code and math are blanked out first (same length, so offsets still match), so
`#include`, `a[[0]]` or `$\\#$` never count as a tag or a link.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

ENTITY_KINDS = ("course", "assignment", "exam", "source", "topic")

_FENCE = re.compile(r"^([ \t]*)(`{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*\2[`~]*[ \t]*$|\Z)", re.M | re.S)
_CODE = re.compile(r"(`+)(?!`).+?(?<!`)\1(?!`)")
_MATH = re.compile(r"\$\$.+?\$\$|(?<![\\$\w])\$(?![\s$])[^$\n]*?(?<![\s\\])\$(?![\d$])", re.S)
_LINK = re.compile(r"\[\[([^\[\]\n|]+)(?:\|([^\[\]\n]*))?\]\]")
_ENTITY = re.compile(r"^(" + "|".join(ENTITY_KINDS) + r"):(\d+)(?:#page=(\d+))?$")
_TAG = re.compile(r"(?<![\w/#&\[(])#([A-Za-z][\w/-]*)")
_TODO = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+\[)([ xX])(\]\s+)(.+)$")
_CARD = re.compile(r"^\s*(?:[-*+]\s+)?(.+?)\s+::\s+(.+?)\s*$")


@dataclass
class Link:
    kind: str          # note or one of ENTITY_KINDS
    target: str        # title as typed, or the row id as text
    alias: str | None
    page: int | None
    start: int
    end: int
    context: str


def _blank(m: re.Match) -> str:
    return re.sub(r"[^\n]", " ", m.group(0))


def mask(text: str) -> str:
    """The text with code and math replaced by spaces. Length and line breaks are unchanged."""
    return _MATH.sub(_blank, _CODE.sub(_blank, _FENCE.sub(_blank, text)))


def links(text: str) -> list[Link]:
    out = []
    masked = mask(text)
    for m in _LINK.finditer(masked):
        target, alias = m.group(1).strip(), (m.group(2) or "").strip() or None
        if not target:
            continue
        a, b = masked.rfind("\n", 0, m.start()) + 1, masked.find("\n", m.end())
        context = text[a : b if b != -1 else len(text)].strip()[:300]
        e = _ENTITY.match(target)
        if e:
            out.append(Link(e.group(1), e.group(2), alias, int(e.group(3)) if e.group(3) else None,
                            m.start(), m.end(), context))
        else:
            out.append(Link("note", target, alias, None, m.start(), m.end(), context))
    return out


def tags(text: str) -> list[str]:
    masked = _LINK.sub(_blank, mask(text))
    return sorted({t.lower().rstrip("/-") for t in _TAG.findall(masked)})


def todos(text: str) -> list[dict]:
    """Checkbox lines: 0-based line number, text and whether it is ticked."""
    out = []
    source = text.split("\n")
    for n, line in enumerate(mask(text).split("\n")):
        if _TODO.match(line):
            m = _TODO.match(source[n])
            out.append({"line": n, "text": m.group(4).strip(), "done": m.group(2) != " "})
    return out


def set_todo(text: str, line: int, done: bool) -> str:
    rows = text.split("\n")
    m = _TODO.match(rows[line]) if 0 <= line < len(rows) else None
    if not m:
        raise ValueError("that line is no longer a checkbox; reload the note")
    rows[line] = f"{m.group(1)}{'x' if done else ' '}{m.group(3)}{m.group(4)}"
    return "\n".join(rows)


def cards(text: str) -> list[dict]:
    """Question/answer lines written as `question :: answer`, for self-testing."""
    masked, source = mask(text).split("\n"), text.split("\n")
    out = []
    for n, line in enumerate(masked):
        if " :: " in line and not line.lstrip().startswith(("#", "|", ">")):
            m = _CARD.match(source[n])
            if m:
                out.append({"line": n, "front": m.group(1), "back": m.group(2)})
    return out


def excerpt(text: str, width: int = 160) -> str:
    """First readable words of a note, without Markdown marks."""
    text = _FENCE.sub(" ", text[:4000])
    text = re.sub(r"^\s*#{1,6}\s.*$|^\s*([-*_]\s*){3,}$|^\s*\|?[\s:|-]+\|?$", " ", text, flags=re.M)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = _LINK.sub(lambda m: m.group(2) or m.group(1), text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+(\[[ xX]\]\s*)?|^\s*>\s?(\[!\w+\])?|[*`|]|==", " ", text, flags=re.M)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:width].rstrip() + ("…" if len(text) > width else "")


# ---- front matter: the small YAML subset this app writes and Obsidian-style notes use

def _yaml(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def front_matter(fields: dict) -> str:
    rows = [f"{k}: {_yaml(v)}" for k, v in fields.items() if v not in (None, "", [], False)]
    return "---\n" + "\n".join(rows) + "\n---\n\n"


def _scalar(s: str):
    s = s.strip()
    if s[:1] in "\"[{" or s in ("true", "false", "null"):
        try:
            return json.loads(s)
        except ValueError:
            pass
    if s.startswith("[") and s.endswith("]"):
        return [_scalar(x) for x in s[1:-1].split(",") if x.strip()]
    return s.strip("'\"")


def split_front_matter(text: str) -> tuple[dict, str]:
    """(fields, body). Text without front matter comes back unchanged with no fields."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    m = re.match(r"---\n(.*?)\n---[ \t]*(?:\n|\Z)\n?", text, re.S)
    if not m:
        return {}, text
    fields: dict = {}
    key = None
    for line in m.group(1).split("\n"):
        item = re.match(r"\s+-\s+(.+)|-\s+(.+)", line)
        pair = re.match(r"([\w-]+):\s*(.*)$", line)
        if item and key:
            if not isinstance(fields.get(key), list):
                fields[key] = []
            fields[key].append(_scalar(item.group(1) or item.group(2)))
        elif pair:
            key = pair.group(1).lower()
            fields[key] = _scalar(pair.group(2))
        elif line.strip():
            return {}, text  # not simple key/value lines: keep it as part of the note
    return fields, text[m.end():]
