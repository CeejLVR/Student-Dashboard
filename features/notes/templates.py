"""Built-in note templates and the {{placeholders}} they use.

Templates are rows in note_templates so they can be edited in the app. Built-ins are added when
missing; an edited or deleted one is left alone, and can be reset to the text here.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timedelta

BUILTIN = {
    "blank": ("Blank note", "note", "", ""),
    "daily": ("Daily note", "daily", "{{date}}", """## Focus
- [ ] 

## Notes


## Captured


## End of day
- What I learned: 
- Still confusing: 
"""),
    "lecture": ("Lecture notes", "lecture", "{{course}} lecture {{date}}", """**Course:** {{course_link}}  **Date:** {{date}}  **Topic:** 

## Before class
- What I expect this to cover: 

## Notes


## Key ideas
- 

## Formulas and definitions
term :: definition

## Questions to follow up
- [ ] 

## Summary in my own words

"""),
    "lab": ("Lab notebook", "lab", "{{course}} lab {{date}}", """**Course:** {{course_link}}  **Date:** {{date}}  **Partners:** 

## Goal


## Equipment and setup
| Part | Value | Notes |
| --- | --- | --- |
|  |  |  |

## Prelab
- [ ] 

## Procedure
1. 

## Data
| Trial | Expected | Measured | Error % |
| --- | --- | --- | --- |
| 1 |  |  |  |

## Code or schematic
```c

```

## What went wrong and how I fixed it


## Results and conclusion

"""),
    "problem": ("Worked problem", "problem", "", """**Course:** {{course_link}}  **From:** 

## Problem


## Given and unknown
- Given: 
- Find: 

## Which idea applies, and why


## Solution
$$

$$

## Check
- [ ] Units
- [ ] Limiting case or a quick estimate

## What I'd do faster next time

"""),
    "concept": ("Concept", "concept", "", """## In one sentence


## How it works


## Example


## Easy to confuse with


## Related
- 
"""),
    "reading": ("Reading or paper", "reading", "", """**Author:**   **Link:**   **Read:** {{date}}

## Main point


## Notes by section


## Quotes worth keeping
> 

## How this connects
- 
"""),
    "exam": ("Exam review sheet", "exam", "{{course}} exam review", """**Course:** {{course_link}}  **Exam:** 

## What it covers
- [ ] 

## Formulas


## Must know cold
question :: answer

## Mistakes I keep making
- 

## Practice problems done
- [ ] 
"""),
    "project": ("Project", "project", "", """## Goal


## Done means
- [ ] 

## Next actions
- [ ] 

## Decisions
| Date | Decision | Why |
| --- | --- | --- |
| {{date}} |  |  |

## Log
### {{date}}

"""),
    "debug": ("Debugging log", "debug", "", """## Symptom


## Expected and actual
- Expected: 
- Actual: 

## What I've ruled out
- [ ] 

## Hypotheses
1. 

## Root cause


## Fix
```

```
"""),
    "meeting": ("Meeting or office hours", "meeting", "Meeting {{date}}", """**With:**   **Date:** {{date}} {{time}}

## Questions to ask
- [ ] 

## Notes


## Follow up
- [ ] 
"""),
}


def ensure(conn: sqlite3.Connection) -> None:
    have = {r["key"] for r in conn.execute("SELECT key FROM note_templates WHERE key IS NOT NULL")}
    new = [(k, *v) for k, v in BUILTIN.items() if k not in have]
    if new:
        conn.executemany("INSERT OR IGNORE INTO note_templates(key, name, kind, title, body) VALUES (?, ?, ?, ?, ?)", new)
        conn.commit()


def _row(r: sqlite3.Row) -> dict:
    d = {k: r[k] for k in ("id", "key", "name", "kind", "title", "body")}
    d["edited"] = bool(r["key"]) and (r["name"], r["kind"], r["title"], r["body"]) != BUILTIN.get(r["key"])
    return d


def list_templates(conn: sqlite3.Connection) -> list[dict]:
    ensure(conn)
    return [_row(r) for r in conn.execute("SELECT * FROM note_templates WHERE deleted = 0 ORDER BY key IS NULL, id")]


def get_template(conn: sqlite3.Connection, ref) -> dict:
    """By id or built-in key."""
    ensure(conn)
    r = conn.execute("SELECT * FROM note_templates WHERE (id = ? OR key = ?) AND deleted = 0",
                     (ref if str(ref).isdigit() else -1, str(ref))).fetchone()
    if not r:
        raise KeyError(f"template {ref}")
    return _row(r)


def save_template(conn: sqlite3.Connection, template_id: int | None, data: dict) -> dict:
    ensure(conn)
    if template_id is not None:
        old = get_template(conn, template_id)
        if data.get("reset"):
            if not old["key"]:
                raise ValueError("only built-in templates can be reset")
            conn.execute("UPDATE note_templates SET name = ?, kind = ?, title = ?, body = ? WHERE id = ?",
                         (*BUILTIN[old["key"]], template_id))
            conn.commit()
            return get_template(conn, template_id)
        if data.get("delete"):
            if old["key"] in ("daily", "blank"):
                raise ValueError("this template is always kept; you can edit it instead")
            if old["key"]:
                conn.execute("UPDATE note_templates SET deleted = 1 WHERE id = ?", (template_id,))
            else:
                conn.execute("DELETE FROM note_templates WHERE id = ?", (template_id,))
            conn.commit()
            return {"deleted": True, "id": template_id}
        data = {**old, **data}
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("give the template a name")
    kind = re.sub(r"[^a-z0-9-]+", "-", str(data.get("kind") or "note").lower()).strip("-")[:30] or "note"
    values = (name[:80], kind, str(data.get("title") or "")[:200], str(data.get("body") or ""))
    if template_id is None:
        if kind == "daily":
            values = (values[0], "note", *values[2:])  # only the built-in daily template makes daily notes
        template_id = conn.execute("INSERT INTO note_templates(name, kind, title, body) VALUES (?, ?, ?, ?)",
                                   values).lastrowid
    else:
        conn.execute("UPDATE note_templates SET name = ?, kind = ?, title = ?, body = ? WHERE id = ?",
                     (*values, template_id))
    conn.commit()
    return get_template(conn, template_id)


def fill(text: str, *, title: str = "", course: sqlite3.Row | dict | None = None, now: datetime | None = None,
         day: date | None = None) -> str:
    now = now or datetime.now()
    day = day or now.date()
    code = (course["code"] or course["name"]) if course else ""
    values = {
        "title": title, "date": day.isoformat(), "time": now.strftime("%H:%M"), "weekday": day.strftime("%A"),
        "yesterday": (day - timedelta(days=1)).isoformat(), "tomorrow": (day + timedelta(days=1)).isoformat(),
        "course": code, "course_link": f"[[course:{course['id']}|{code}]]" if course else "",
    }
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: values.get(m.group(1).lower(), m.group(0)), text)
