# Feature modules

A feature is one folder in `features/`. The app finds it by itself: **no shared file needs editing**
(not server.py, app.js, index.html, db.py or app.css). Working example: `features/_example/` (folders
starting with `_` are not loaded). A module that fails to load is skipped with a message.

```
features/snippets/
  __init__.py       must define `feature = Feature("snippets", ...)`
  anything.py       your own code
  web/snippets.js   loaded as an ES module (all *.js and *.css directly in web/ are loaded)
  web/snippets.css  prefix your classes, reuse the app's variables (--surface, --ink, --accent, --line ...)
tests/test_snippets.py
```

## Python (`from common.features import Feature, NotFound, Response, match_all`)

```python
feature = Feature("snippets", title="Snippets", icon="file",
    schema="CREATE TABLE IF NOT EXISTS snippets_items (...);",  # prefix tables with your id
    optional_schema="",                       # FTS5 tables; ignored where SQLite lacks FTS5
    columns=[("snippets_items", "tag", "TEXT")],  # columns added after the table first shipped
    files=["snippets"])                       # folders under data/ to put in backups

@feature.get()                 # GET    /api/snippets
@feature.get("<int:id>")       # GET    /api/snippets/5          -> fn(ctx, id)
@feature.post("<int:id>/pin")  # POST   JSON object in ctx.body (1 MB; pass limit= for more)
@feature.delete("<int:id>")    # DELETE
@feature.post("import", upload=True, limit=200_000_000)  # body streamed to temp file ctx.upload
@feature.post("image", raw=True)                         # body as bytes in ctx.body
```

- `ctx`: `conn` (sqlite3, Row), `cfg`, `query` (URL args), `body`, `now` (local time), `demo`, `data_dir`,
  `on_this_pc` (check it before anything that acts on the computer itself), `files_dir()`, `setting(key, default)`, `set_setting(key, value)`.
- Return a dict or list for JSON, `None` for `{"ok": true}`, or `Response(...)` / `Response.download(...)`.
- Success commits, an exception rolls back. `ValueError("message")` = 400 shown to the user, `NotFound` = 404.
- `@feature.search fn(ctx, q, limit)` -> `[{title, url, snippet?, meta?, icon?, at?}]`, best first. Plain text,
  not HTML. `match_all(q, "title", "body")` builds a simple "every word matches" condition.
- `@feature.tool("add", "What it does", {"text": {"type": "string"}}, required=["text"], writes=True)` on
  `fn(ctx, **args)`: an action AI agents may use. Set `writes=True` for anything that changes data.
- `@feature.demo fn(ctx)`: sample rows for `serve --demo`. Courses and deadlines already exist by then.
- `@feature.migrate fn(conn)`: runs after the schema at every start, so it must be safe to repeat.
- Uploads from the page need a Content-Type such as `application/octet-stream`; form posts are refused.

## JavaScript (`web/*.js`)

```js
const { esc, api, post, del, toast, icon, dialog, field } = Hub;
Hub.feature("snippets", {
  icons: { snip: '<path d="..."/>' },     // 24x24 stroke paths, then usable by name
  pages: [{ id: "snippets", title: "Snippets", icon: "snip", group: "tools",   // plan | study | knowledge | tools
            nav: true,                     // false = opened only by links (a reader, an editor)
            badge: async () => 3,          // optional count in the navigation
            async render(el, { params, path }) {   // #/snippets/5?tag=x -> path ["5"], params.get("tag")
              el.innerHTML = `...`;
              return () => {};             // optional clean-up when leaving (timers, listeners)
            } }],
  widgets: [{ id: "snippets.recent", title: "Recent snippets", icon: "snip", size: "s",  // s m l xl
              default: true,               // on Today until he customises it; use for your best one only
              link: "#/snippets", async render(el) { ... } }],     // the card and title are drawn for you
  actions: [{ id: "snippets.new", title: "New snippet", icon: "plus", keywords: "code save", run() { ... } }],
  captures: [{ id: "snippet", label: "Snippet", icon: "snip", prefixes: ["snip"], placeholder: "...",
               async submit(text, { url }) { await post("/api/snippets", { text });
                                    return { message: "Snippet saved", url: "#/snippets" }; } }],
  palette: (q) => [{ title, sub, icon, run }],   // optional instant answers while typing in Ctrl+K
  settings: { title: "Snippets", render(el) {} },  // optional section on the Settings page
});
```

- Registering a page or widget id that already exists **replaces** it (the study module can take over
  `study`, the library module `library`). Your routes also win over a core `/api/<id>` route.
- Find things inside `el` (`Hub.$(".x", el)`), not in the whole document. Pass all data through `esc()`.
- Helpers: `$`, `esc`, `api(path, opts)`, `post(path, body)`, `del(path)`, `toast(msg)`, `icon(name)`,
  `dialog(html, onMount)`, `dialogHead(title, sub)`, `field(label, control, hint)`, `parse`, `fmtTime`, `fmtDay`,
  `relDay`, `whenText`, `cap`, `plural(n, word)`, `num`, `courses()`, `courseChip(code, name)`, `courseColor(name)`,
  `go("#/page")`, `refresh()` (redraw page), `refreshWidget(id)`, `refreshBadges()`,
  `capture({ type, text })` (open the box), `captureTo(type, text)` (save through another feature, e.g. inbox item
  to a task), `on(event, fn)` / `emit(event, data)` between features.
- Existing styles: `card card-pad card-head page-head eyebrow btn primary small danger input chip good warn bad
  row wrap spacer grid2 grid3 list empty notice seg sw tabs muted faint small`.
- `python cli.py serve --demo` shows it. Text, layout and touch targets must also work at 390 px wide.
