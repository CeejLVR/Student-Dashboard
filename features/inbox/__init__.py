"""The inbox page and API. Storage and sorting live in features/notes/inbox.py."""
from common.features import Feature
from features.notes import add_routes, inbox

feature = Feature("inbox", title="Inbox", icon="file")
add_routes(feature)


@feature.search
def search(ctx, q, limit):
    from common.features import match_all
    where, args = match_all(q, "text")
    return [{"title": r["text"][:100], "url": "#/inbox", "at": r["created_at"]} for r in ctx.conn.execute(
        f"SELECT * FROM inbox WHERE status = 'new' AND {where} ORDER BY id DESC LIMIT ?", [*args, limit])]


@feature.tool("list", "Captures waiting to be sorted, each with a suggested place.")
def tool_list(ctx):
    return inbox.list_items(ctx.conn)


@feature.tool("add", "Drop a quick capture into the inbox.",
              {"text": {"type": "string"}, "author": {"type": "string"}}, required=["text"], writes=True)
def tool_add(ctx, text, author="agent"):
    return inbox.capture(ctx.conn, text, source="agent", author=author)
