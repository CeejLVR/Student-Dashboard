"""Second-brain notes: linked Markdown notes, daily notes, templates, history, and the inbox's storage.

Plain functions for other code (including agents) live in features.notes.store and features.notes.inbox:
search, get_note, create_note, update_note, append_to_note, link_notes, capture, sort_item.
Every write takes `author` ("me" for Christian, or an agent's name), which version history records.
"""
from common.features import Feature, NotFound, Response
from features.notes import inbox, routes, schema, store, templates

feature = Feature("notes", title="Notes", icon="file", schema=schema.SCHEMA, optional_schema=schema.FTS,
                  files=["note_files"])


def dispatch(name: str):
    """Hand every /api/<name>/... address to routes.handle, which returns None for ones it doesn't know."""
    def run(method: str):
        def handler(ctx, **parts):
            body = ctx.body if isinstance(ctx.body, dict) else {}
            try:
                out = routes.handle(ctx.conn, ctx.cfg, method, [name, *parts.values()], ctx.query, body)
            except KeyError as e:
                raise NotFound(f"not found: {e.args[0] if e.args else ''}")
            if out is None:
                raise NotFound("not found")
            return Response(out.data, out.mime, headers=out.headers) if isinstance(out, routes.File) else out
        return handler
    return run


def add_routes(f: Feature) -> None:
    run = dispatch(f.id)
    for path in ("", "<a>", "<a>/<b>", "<a>/<b>/<c>"):
        f.get(path)(run("GET"))
        f.post(path, limit=routes.MAX_BODY_BYTES)(run("POST"))


add_routes(feature)


@feature.search
def search(ctx, q, limit):
    return [{"title": n["title"], "url": f"#/notes?id={n['id']}", "snippet": n["snippet"], "at": n["updated_at"],
             "meta": " ".join(f"#{t}" for t in n["tags"][:4])} for n in store.search(ctx.conn, q, limit)]


@feature.demo
def demo(ctx):
    from features.notes.sample import seed
    seed(ctx)


# ---- What agents may do. Edits need the rev they read, so they never overwrite a newer change.
_ID = {"type": "integer", "description": "note id"}
_TEXT = {"type": "string"}
_AUTHOR = {"type": "string", "description": "the agent's name, shown in version history"}


@feature.tool("search", "Search notes by words and #tags; empty query lists the latest.",
              {"query": _TEXT, "limit": {"type": "integer"}, "tag": _TEXT, "course": _TEXT})
def tool_search(ctx, query="", limit=20, tag=None, course=None):
    return {"notes": store.search(ctx.conn, query, limit, tag=tag, course=course)}


@feature.tool("read", "Read one note: Markdown text, rev, tags, links out and backlinks.", {"id": _ID}, required=["id"])
def tool_read(ctx, id):
    return {**store.get_note(ctx.conn, id), "outgoing": store.outgoing(ctx.conn, id), "backlinks": store.backlinks(ctx.conn, id)}


@feature.tool("health", "Notes nothing links to, links to missing notes, and empty notes.")
def tool_health(ctx):
    return store.health(ctx.conn)


@feature.tool("create", "Create a Markdown note. Link with [[Title]], tag with #tag.",
              {"title": _TEXT, "body": _TEXT, "course": _TEXT, "author": _AUTHOR}, required=["title", "body"], writes=True)
def tool_create(ctx, title, body, course=None, author="agent"):
    return store.create_note(ctx.conn, title, body, course=course, author=author)


@feature.tool("update", "Replace a note's title or text. rev must be the one you read; a newer change is never overwritten.",
              {"id": _ID, "rev": {"type": "integer"}, "title": _TEXT, "body": _TEXT, "author": _AUTHOR},
              required=["id", "rev"], writes=True)
def tool_update(ctx, id, rev, title=None, body=None, author="agent"):
    return store.update_note(ctx.conn, id, title=title, body=body, base_rev=rev, author=author)


@feature.tool("append", "Add Markdown to the end of a note, or under one of its headings.",
              {"id": _ID, "text": _TEXT, "heading": _TEXT, "author": _AUTHOR}, required=["id", "text"], writes=True)
def tool_append(ctx, id, text, heading=None, author="agent"):
    return store.append_to_note(ctx.conn, id, text, heading=heading, author=author)
