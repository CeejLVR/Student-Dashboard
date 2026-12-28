"""Anki decks in and out (.apkg / .colpkg). Import reads the file directly; export uses genanki."""
from __future__ import annotations

import hashlib
import html
import io
import json
import re
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

from fsrs import Card, State

from study import cards as cards_mod
from study.util import course_and_topic, now_local

MAX_DB = 1_500_000_000
SOUND = re.compile(r"\[(?:sound|anki:play)[^\]]*\]")


# ---------------------------------------------------------------- HTML to card text

class _Text(HTMLParser):
    """Turns a field's HTML into the light markup cards use."""

    def __init__(self, image):
        super().__init__(convert_charrefs=True)
        self.out, self.image, self.hide = [], image, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("style", "script"):
            self.hide += 1
        elif tag == "img" and a.get("src"):
            name = self.image(a["src"])
            self.out.append(f"![](media:{name})" if name else "[picture missing]")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in ("br", "div", "p", "tr", "ul", "ol", "pre", "h1", "h2", "h3"):
            self.out.append("\n")
        elif tag in ("b", "strong"):
            self.out.append("**")
        elif tag == "code":
            self.out.append("`")
        elif tag == "td":
            self.out.append(" ")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.hide = max(0, self.hide - 1)
        elif tag in ("b", "strong"):
            self.out.append("**")
        elif tag == "code":
            self.out.append("`")
        elif tag in ("div", "p", "li"):
            self.out.append("\n")

    def handle_data(self, data):
        if not self.hide:
            self.out.append(data)


def html_to_text(s: str, image=lambda src: None) -> str:
    s = SOUND.sub("", s)
    s = re.sub(r"\[\$\$?\](.*?)\[/\$\$?\]", r"$\1$", s, flags=re.S)
    s = re.sub(r"\[latex\](.*?)\[/latex\]", r"\1", s, flags=re.S)
    p = _Text(image)
    p.feed(s)
    p.close()
    t = "".join(p.out).replace("\xa0", " ").replace("****", "")
    t = re.sub(r"\\\((.*?)\\\)", r"$\1$", t, flags=re.S)
    t = re.sub(r"\\\[(.*?)\\\]", r"$$\1$$", t, flags=re.S)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", t)).strip()


# ---------------------------------------------------------------- import

def _unzstd(src, dst, limit: int) -> None:
    import zstandard

    total = 0
    with zstandard.ZstdDecompressor().stream_reader(src) as r:
        while chunk := r.read(1 << 20):
            total += len(chunk)
            if total > limit:
                raise ValueError("that deck is too large")
            dst.write(chunk)


def _varint(b: bytes, i: int) -> tuple[int, int]:
    n = shift = 0
    while True:
        n |= (b[i] & 127) << shift
        shift += 7
        i += 1
        if b[i - 1] < 128:
            return n, i


def _proto(b: bytes):
    """Yield (field number, value) from a protobuf message; enough for Anki's media list."""
    i = 0
    while i < len(b):
        key, i = _varint(b, i)
        if key & 7 == 0:
            v, i = _varint(b, i)
        elif key & 7 == 2:
            n, i = _varint(b, i)
            v, i = b[i:i + n], i + n
        else:
            size = 8 if key & 7 == 1 else 4
            v, i = b[i:i + size], i + size
        yield key >> 3, v


def _media_index(z: zipfile.ZipFile, new_format: bool) -> dict[str, str]:
    """{file name used in cards: entry name in the zip}"""
    if "media" not in z.namelist():
        return {}
    if not new_format:
        return {name: entry for entry, name in json.loads(z.read("media") or b"{}").items()}
    buf = io.BytesIO()
    with z.open("media") as f:
        _unzstd(f, buf, 50_000_000)
    out = {}
    for n, (field, entry) in enumerate(p for p in _proto(buf.getvalue()) if p[0] == 1):
        parts = dict(_proto(entry))
        out[parts[1].decode()] = str(parts.get(255, n))
    return out


def _models(db) -> dict[int, dict]:
    """{model id: {names: [...], cloze: bool, templates: n}} for both Anki schemas."""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master")}
    if "notetypes" in tables:
        out = {}
        for r in db.execute("SELECT id, config FROM notetypes").fetchall():
            names = [x[0] for x in db.execute("SELECT name FROM fields WHERE ntid = ? ORDER BY ord", (r[0],))]
            n = db.execute("SELECT COUNT(*) FROM templates WHERE ntid = ?", (r[0],)).fetchone()[0]
            out[r[0]] = {"names": names, "cloze": dict(_proto(r[1])).get(1) == 1, "templates": n}
        return out
    models = json.loads(db.execute("SELECT models FROM col").fetchone()[0])
    return {int(k): {"names": [f["name"] for f in m["flds"]], "cloze": m.get("type") == 1, "templates": len(m["tmpls"])}
            for k, m in models.items()}


def _decks(db) -> dict[int, str]:
    if "decks" in {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}:
        return {r[0]: r[1].replace("\x1f", "::") for r in db.execute("SELECT id, name FROM decks")}
    return {int(k): d["name"] for k, d in json.loads(db.execute("SELECT decks FROM col").fetchone()[0]).items()}


def _progress(row, crt: int, now: datetime) -> tuple[str, str, str] | None:
    """(state, fsrs JSON, due) for a card already in review in Anki, else None (starts as new)."""
    if row["type"] != 2 or row["ivl"] < 1:
        return None
    try:
        data = json.loads(row["data"] or "{}")
    except ValueError:
        data = {}
    due = datetime.fromtimestamp(crt, timezone.utc) + timedelta(days=row["odue"] or row["due"])
    # Without FSRS data: the interval is a fair stand-in for stability, and ease maps to difficulty.
    difficulty = data.get("d") or max(1.0, min(10.0, 5 + (2500 - (row["factor"] or 2500)) / 200))
    card = Card(card_id=1, state=State.Review, stability=float(data.get("s") or row["ivl"]), difficulty=float(difficulty),
                due=due, last_review=min(due - timedelta(days=row["ivl"]), now.astimezone(timezone.utc)))
    blob, local_due = cards_mod.dump_fsrs(card)
    return "review", blob, local_due


def import_apkg(conn, cfg: dict, path: Path, data: dict) -> dict:
    """Add a deck's notes. Importing the same deck again skips notes you already have."""
    course, topic = course_and_topic(conn, data)
    keep = str(data.get("progress", "1")) not in ("0", "false", "")
    now = now_local()
    if not zipfile.is_zipfile(path):
        raise ValueError("that file is not an Anki deck (.apkg or .colpkg)")
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path) as z:
        names, new_format = set(z.namelist()), "collection.anki21b" in z.namelist()
        source = next((n for n in ("collection.anki21b", "collection.anki21", "collection.anki2") if n in names), None)
        if not source:
            raise ValueError("no Anki collection found in that file")
        db_path = Path(tmp) / "deck.db"
        with z.open(source) as src, open(db_path, "wb") as dst:
            if new_format:
                _unzstd(src, dst, MAX_DB)
            elif z.getinfo(source).file_size > MAX_DB:
                raise ValueError("that deck is too large")
            else:
                shutil.copyfileobj(src, dst)
        media, saved = _media_index(z, new_format), {}

        def image(src: str) -> str | None:
            entry = media.get(src) or media.get(unquote(src))
            if entry is None or entry not in names or z.getinfo(entry).file_size > cards_mod.MAX_MEDIA:
                return None
            if entry not in saved:
                buf = io.BytesIO()
                try:
                    with z.open(entry) as f:
                        if new_format:
                            _unzstd(f, buf, cards_mod.MAX_MEDIA)
                        else:
                            shutil.copyfileobj(f, buf)
                    saved[entry] = cards_mod.save_media(cfg, buf.getvalue())["name"]
                except ValueError:
                    saved[entry] = None
            return saved[entry]

        db = sqlite3.connect(db_path)
        try:
            db.row_factory = sqlite3.Row
            db.create_collation("unicase", lambda a, b: (a.lower() > b.lower()) - (a.lower() < b.lower()))
            result = _copy_notes(conn, cfg, db, image, course, topic, keep, now)
            conn.commit()
        except sqlite3.DatabaseError as e:
            conn.rollback()
            raise ValueError(f"could not read that deck: {e}")
        except Exception:
            conn.rollback()
            raise
        finally:
            db.close()
    result["pictures"] = sum(1 for v in saved.values() if v)
    return result


def _copy_notes(conn, cfg, db, image, course, topic, keep, now) -> dict:
    models, deck_names = _models(db), _decks(db)
    crt = db.execute("SELECT crt FROM col").fetchone()[0]
    by_note: dict = {}
    for c in db.execute("SELECT * FROM cards"):
        by_note.setdefault(c["nid"], []).append(c)
    have = {r[0] for r in conn.execute("SELECT guid FROM study_notes WHERE guid IS NOT NULL")}
    out = {"added": 0, "cards": 0, "already_here": 0, "skipped": 0, "with_progress": 0}
    for n in db.execute("SELECT id, guid, mid, tags, flds FROM notes"):
        if n["guid"] in have:
            out["already_here"] += 1
            continue
        model, theirs = models.get(n["mid"]), by_note.get(n["id"], [])
        fields = [html_to_text(f, image) for f in n["flds"].split("\x1f")]
        if not model or not theirs or not fields[0].strip():
            out["skipped"] += 1
            continue
        extra = "\n\n".join(f"**{name}:** {f}" for name, f in list(zip(model["names"], fields))[2:] if f)
        back = "\n\n".join(x for x in (fields[1] if len(fields) > 1 else "", extra) if x)
        cloze = model["cloze"] or bool(cards_mod.cloze_numbers(fields[0]))
        kind = "cloze" if cloze else "reversed" if len(theirs) == 2 and model["templates"] == 2 and not extra else "basic"
        deck = deck_names.get(theirs[0]["odid"] or theirs[0]["did"], "")
        try:
            note = cards_mod.save_note(conn, cfg, {"kind": kind, "front": fields[0], "back": back, "deck": deck[:300],
                                                   "tags": n["tags"][:500], "course_id": course, "topic_id": topic},
                                       now=now, commit=False, guid=n["guid"])
        except ValueError:          # e.g. an empty back, or a cloze note with no markers
            out["skipped"] += 1
            continue
        have.add(n["guid"])
        out["added"] += 1
        out["cards"] += len(note["cards"])
        if keep:
            theirs_by_ord = {c["ord"] + (1 if cloze else 0): c for c in theirs}
            for cid in note["cards"]:
                mine = conn.execute("SELECT ord FROM cards WHERE id = ?", (cid,)).fetchone()[0]
                c = theirs_by_ord.get(mine)
                p = _progress(c, crt, now) if c else None
                if p:
                    conn.execute("UPDATE cards SET state = ?, fsrs_state = ?, due_at = ?, reps = ?, lapses = ?, suspended = ? "
                                 "WHERE id = ?", (*p, c["reps"], c["lapses"], int(c["queue"] == -1), cid))
                    out["with_progress"] += 1
    return out


# ---------------------------------------------------------------- export

def _field_html(s: str, media: set) -> str:
    """Card text back to the HTML Anki shows."""
    def picture(m):
        media.add(m[1])
        return f'<img src="{m[1]}">'
    s = html.escape(s, quote=False)
    s = re.sub(r"```\w*\n?(.*?)```", r"<pre><code>\1</code></pre>", s, flags=re.S)
    s = re.sub(r"!\[[^\]]*\]\(media:([0-9a-f]{24}\.\w+)\)", picture, s)
    s = re.sub(r"\$\$(.+?)\$\$", r"\\[\1\\]", s, flags=re.S)
    s = re.sub(r"(?<!\$)\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\d)", r"\\(\1\\)", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s, flags=re.S)
    s = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", s)
    return s.replace("\n", "<br>")


def _masked(note, ord_: int, show: bool) -> str:
    boxes = []
    for i, m in enumerate(json.loads(note["masks"])):
        if show and i == ord_:
            continue
        color = "#e0592a" if i == ord_ else "#ffd54a"
        boxes.append(f'<div style="position:absolute;left:{m["x"] * 100:.2f}%;top:{m["y"] * 100:.2f}%;width:{m["w"] * 100:.2f}%;'
                     f'height:{m["h"] * 100:.2f}%;background:{color}"></div>')
    return (f'<div style="position:relative;display:inline-block"><img src="{note["image"]}" style="display:block;max-width:100%">'
            + "".join(boxes) + "</div>")


def export_apkg(conn, cfg: dict, course_id: int | None = None) -> tuple[bytes, str]:
    """A deck for Anki with stable ids, so exporting again updates cards instead of doubling them.

    Cards you have learned take their due date and memory state with them (Anki asks whether to
    import learning progress).
    """
    import genanki

    where, args = ("WHERE n.course_id = ?", [course_id]) if course_id else ("", [])
    rows = conn.execute("SELECT n.*, co.name AS course, t.name AS topic FROM study_notes n LEFT JOIN courses co ON "
                        f"co.id = n.course_id LEFT JOIN topics t ON t.id = n.topic_id {where} ORDER BY n.id", args).fetchall()
    if not rows:
        raise ValueError("there are no cards to export yet")
    decks, media, guids = {}, set(), {}
    for n in rows:
        name = "Study Hub::" + (n["course"] or n["deck"] or "Other")
        if name not in decks:
            # Deck ids must be stable between exports, so they come from the name.
            decks[name] = genanki.Deck(int.from_bytes(hashlib.sha256(name.encode()).digest()[:4], "big") + 1, name)
        guid = n["guid"] or f"studyhub-{n['id']}-{re.sub(r'[^0-9]', '', n['created_at'])}"
        guids[n["id"]] = (guid, n["kind"])
        tags = [t for t in n["tags"].split()] + ([re.sub(r"\s+", "_", n["topic"])] if n["topic"] else [])
        front, back = _field_html(n["front"], media), _field_html(n["back"], media)
        if n["kind"] == "image":
            media.add(n["image"])
            for i, m in enumerate(json.loads(n["masks"])):
                label = _field_html(m["label"] or n["back"], media)
                decks[name].add_note(genanki.Note(genanki.BASIC_MODEL, [f"{front}<br>{_masked(n, i, False)}", f"{label}<br>{_masked(n, i, True)}"],
                                                  guid=f"{guid}-{i}", tags=tags))
        else:
            model = {"basic": genanki.BASIC_MODEL, "reversed": genanki.BASIC_AND_REVERSED_CARD_MODEL,
                     "cloze": genanki.CLOZE_MODEL}[n["kind"]]
            decks[name].add_note(genanki.Note(model, [front, back], guid=guid, tags=tags))
    files = [str(p) for p in (cards_mod.media_path(cfg, m) for m in media) if p]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "deck.apkg"
        genanki.Package(list(decks.values()), media_files=files).write_to_file(str(out))
        return _with_progress(out, _anki_schedule(conn, guids), Path(tmp)), "study-hub-cards.apkg"


def _anki_schedule(conn, guids: dict[int, tuple[str, str]]) -> dict[tuple[str, int], dict]:
    """{(Anki note guid, card number): state} for every card in long-term review."""
    out = {}
    for k in conn.execute("SELECT note_id, ord, state, due_at, reps, lapses, suspended, fsrs_state FROM cards WHERE state = 'review'"):
        if k["note_id"] in guids:
            guid, kind = guids[k["note_id"]]
            key = (f"{guid}-{k['ord']}", 0) if kind == "image" else (guid, k["ord"] - (kind == "cloze"))
            out[key] = {**dict(k), **json.loads(k["fsrs_state"])}
    return out


def _with_progress(apkg: Path, schedule: dict, tmp: Path) -> bytes:
    """Write schedules into the deck genanki made (it can only create new cards)."""
    if not schedule:
        return apkg.read_bytes()
    db_path, out = tmp / "collection.anki2", tmp / "with-progress.apkg"
    with zipfile.ZipFile(apkg) as z:
        z.extract("collection.anki2", tmp)
        db = sqlite3.connect(db_path)
        try:
            crt = datetime.fromtimestamp(db.execute("SELECT crt FROM col").fetchone()[0], timezone.utc)
            for cid, guid, n in db.execute("SELECT c.id, n.guid, c.ord FROM cards c JOIN notes n ON n.id = c.nid").fetchall():
                s = schedule.get((guid, n))
                if not s:
                    continue
                due = datetime.fromisoformat(s["due_utc"])
                ivl = max(1, round((due - datetime.fromisoformat(s["last_review"])).total_seconds() / 86400))
                db.execute("UPDATE cards SET type = 2, queue = ?, due = ?, ivl = ?, factor = 2500, reps = ?, lapses = ?, data = ? "
                           "WHERE id = ?", (-1 if s["suspended"] else 2, (due - crt).days, ivl, s["reps"], s["lapses"],
                                            json.dumps({"s": round(s["stability"], 4), "d": round(s["difficulty"], 3)}), cid))
            db.commit()
        finally:
            db.close()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
            for name in z.namelist():
                new.writestr(name, db_path.read_bytes() if name == "collection.anki2" else z.read(name))
    return out.read_bytes()
