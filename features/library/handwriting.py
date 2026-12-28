"""Optional cloud transcription of handwritten or scanned pages. Runs only when the user presses the button, and
only with the cloud switch on. The same page is never sent twice, and edited text is never replaced."""
from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

from common import cloud
from features.library import importer

BATCH = 5
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["pages"], "properties": {"pages": {
    "type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["page", "text"],
                               "properties": {"page": {"type": "integer"}, "text": {"type": "string"}}}}}}
PROMPT = ("Transcribe the handwriting on {n} page image(s) from a student's notes. For each image, in order, return "
          "its position (1 for the first image) and its text. Keep line breaks, lists and headings. Write maths as "
          "LaTeX between $ signs. Describe a diagram in one short line in [brackets]. Mark words you can't read as "
          "[?]. Never add, correct or explain anything.")


def transcribe(conn, cfg, item_id: int, view: Path, pages: list[int], runner=None) -> dict:
    import pymupdf

    todo, done, cached, skipped = [], 0, 0, 0
    with tempfile.TemporaryDirectory(prefix="studyhub-") as tmp, pymupdf.open(view) as doc:
        for n in pages:
            if not 1 <= n <= doc.page_count:
                continue
            row = conn.execute("SELECT user_edited FROM transcripts WHERE item_id = ? AND page = ?", (item_id, n)).fetchone()
            pix = doc[n - 1].get_pixmap(matrix=pymupdf.Matrix(*[1500 / max(doc[n - 1].rect.width, 1)] * 2),
                                        colorspace=pymupdf.csGRAY)
            blank = pix.color_topusage()[0] > 0.9995
            if (row and row["user_edited"]) or blank:
                skipped += 1
                continue
            digest = hashlib.sha256(pix.samples).hexdigest()
            hit = conn.execute("SELECT text, model FROM transcripts WHERE source_hash = ? AND model != 'supernote'",
                               (digest,)).fetchone()
            if hit:
                importer.save_transcript(conn, item_id, n, hit["text"], model=hit["model"], source_hash=digest)
                cached += 1
                continue
            img = Path(tmp) / f"p{n}.png"
            pix.save(img)
            todo.append((n, digest, img))
        for i in range(0, len(todo), BATCH):
            part = todo[i:i + BATCH]
            r = (runner or cloud.run)(conn, cfg, "handwriting", PROMPT.format(n=len(part)),
                                      images=[p[2] for p in part], schema=SCHEMA)
            for got in (r.structured or {}).get("pages", []):
                if 1 <= got["page"] <= len(part) and got["text"].strip():
                    n, digest, _ = part[got["page"] - 1]
                    done += importer.save_transcript(conn, item_id, n, got["text"].strip(),
                                                     model=r.model or r.provider, source_hash=digest)
    importer.reindex(conn, cfg, item_id)
    return {"done": done, "cached": cached, "skipped": skipped}
