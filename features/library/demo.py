"""Sample library content for `serve --demo`."""
from features.library import importer

NOTE = """# Office hours: pipeline questions

- Forwarding fixes most data hazards, but a **load-use** hazard still stalls one cycle.
- Prof said the CSE 341 midterm will have a timing diagram.

| Hazard | Fix |
|---|---|
| Data | Forwarding |
| Control | Branch prediction |
"""
ARTICLE = """<!DOCTYPE html><html><head><title>How to read a textbook chapter</title></head><body><h1>How to read a textbook
chapter</h1><p>Skim the headings first, then read with one question in mind. Close the book and write down what you
remember. The gaps you notice are what to study next.</p><p>Spacing the sessions out beats one long evening.</p></body></html>"""


def seed(ctx, change_items, add_highlight) -> None:
    importer.adopt(ctx.conn)
    folder = importer.root(ctx.cfg) / "files"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "CSE 341 office hours.md").write_text(NOTE, encoding="utf-8")
    (folder / "How to read a textbook chapter.html").write_text(ARTICLE, encoding="utf-8")
    importer.index_file(ctx.conn, ctx.cfg, folder / "CSE 341 office hours.md")
    web = importer.index_file(ctx.conn, ctx.cfg, folder / "How to read a textbook chapter.html", origin="clip", site="example.edu",
                              source_url="https://example.edu/reading")["item_id"]
    item = lambda name: ctx.conn.execute("SELECT id FROM items WHERE path LIKE ?", (f"%{name}%",)).fetchone()["id"]
    pipe, greedy = item("Pipelining"), item("Greedy")
    ctx.conn.execute("INSERT INTO lib_collections(name) VALUES ('Midterm 2 review')")
    cid = ctx.conn.execute("SELECT id FROM lib_collections").fetchone()["id"]
    ctx.body = {"ids": [pipe, item("Caches")], "collection_id": cid, "add_tags": ["exam"]}
    change_items(ctx)
    ctx.body = {"ids": [pipe, web, greedy], "status": "to_read"}
    change_items(ctx)
    ctx.conn.execute("UPDATE lib_reading SET status = 'reading', page = 2, furthest = 2, last_read_at = datetime('now', 'localtime') "
                     "WHERE item_id = ?", (pipe,))
    ctx.body = {"page": 2, "kind": "text", "color": "yellow", "rects": [[0.205, 0.1062, 0.82, 0.1258]], "comment": "Likely on the midterm",
                "quote": "Forwarding (bypassing) passes the ALU result directly to the next instruction."}
    add_highlight(ctx, pipe)
