"""Plain-text export: one .txt per chunk plus a manifest.jsonl per source file.

Any front end (AnythingLLM, a custom page, grep) can consume these without touching
the database. Each file carries its course, source, page and a link to the original page.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path


def slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")
    return (s or "untitled")[:60]  # short, to stay clear of Windows path limits


def item_export_dir(data_dir: Path, course: str, path: Path, sha256: str) -> Path:
    return data_dir / "export" / slug(course) / f"{slug(path.stem)}-{sha256[:8]}"


def source_link(path: Path, page: int | None) -> str:
    uri = path.resolve().as_uri()
    return f"{uri}#page={page}" if page else uri


def write_item(out_dir: Path, course: str, path: Path, chunks: list[dict]) -> None:
    """chunks: dicts with seq, page, text, link. Sets 'export_path' on each."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    with open(out_dir / "manifest.jsonl", "w", encoding="utf-8", newline="\n") as manifest:
        for c in chunks:
            fname = f"p{c['page']:04d}-{c['seq']:04d}.txt"
            header = (
                f"Course: {course}\n"
                f"Source: {path.name}, page {c['page']}\n"
                f"Link: {c['link']}\n"
                "---\n"
            )
            (out_dir / fname).write_text(header + c["text"] + "\n", encoding="utf-8", newline="\n")
            c["export_path"] = str(out_dir / fname)
            manifest.write(json.dumps({
                "file": fname, "course": course, "source": str(path), "source_name": path.name,
                "page": c["page"], "link": c["link"], "chars": len(c["text"]),
            }) + "\n")


def remove_dir(out_dir: Path) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
