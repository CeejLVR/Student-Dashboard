"""Skills library in the open Agent Skills format (SKILL.md: name, description, instructions).

Agents see every name and description up front and load the full text only when a task needs it.
"""
from __future__ import annotations

import re
from pathlib import Path

from features.agents.db import clean, now, score, words

NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_BODY = 40_000


def parse_skill_md(text: str) -> dict:
    """Read a SKILL.md: simple YAML front matter (plain, quoted or multi-line values) and the body."""
    m = re.match(r"^\ufeff?---\s*\n(.*?)\n---\s*(?:\n|$)(.*)$", text.replace("\r\n", "\n"), re.S)
    if not m:
        raise ValueError("no front matter (the file should start with ---)")
    fields: dict[str, str] = {}
    key, block = None, False
    for line in m.group(1).split("\n"):
        kv = re.match(r"^([A-Za-z][\w-]*):\s*(.*)$", line)
        if kv:
            key, value = kv.group(1), kv.group(2).strip()
            block = bool(re.match(r"^[>|][+-]?$", value))
            fields[key] = "" if block else value
        elif key and line.startswith((" ", "\t")):
            fields[key] = (fields[key] + " " + line.strip()).strip()
    for k, v in fields.items():
        if len(v) > 1 and v[0] == v[-1] and v[0] in "\"'":
            fields[k] = v[1:-1].replace('\\"', '"') if v[0] == '"' else v[1:-1].replace("''", "'")
    return {"name": fields.get("name", ""), "description": fields.get("description", ""), "body": m.group(2).strip()}


def to_skill_md(s: dict) -> str:
    desc = s["description"].replace("\\", "\\\\").replace('"', '\\"')
    return f'---\nname: {s["name"]}\ndescription: "{desc}"\n---\n\n{s["body"]}\n'


def _fields(data: dict) -> dict:
    name = clean(data.get("name"), "name", 64)
    if not NAME.match(name):
        raise ValueError("a skill name uses lowercase letters, numbers and single hyphens, like weekly-review")
    desc = re.sub(r"\s+", " ", clean(data.get("description"), "description", 1024))
    return {"name": name, "description": desc, "body": clean(data.get("body"), "instructions", MAX_BODY)}


def list_all(conn, enabled_only: bool = False) -> list[dict]:
    where = "WHERE enabled = 1 " if enabled_only else ""
    return [{**dict(r), "enabled": bool(r["enabled"])}
            for r in conn.execute(f"SELECT * FROM agent_skills {where}ORDER BY name")]


def get(conn, name: str) -> dict | None:
    r = conn.execute("SELECT * FROM agent_skills WHERE name = ?", (name,)).fetchone()
    return {**dict(r), "enabled": bool(r["enabled"])} if r else None


def save(conn, data: dict, origin: str = "you", overwrite: bool = False, commit: bool = True) -> dict:
    f = _fields(data)
    old = get(conn, f["name"])
    if old and not overwrite:
        raise ValueError(f"there is already a skill called {f['name']}")
    if old:
        conn.execute("UPDATE agent_skills SET description=?, body=?, updated_at=? WHERE id=?",
                     (f["description"], f["body"], now(), old["id"]))
    else:
        conn.execute("INSERT INTO agent_skills(name, description, body, origin, updated_at) VALUES (?,?,?,?,?)",
                     (f["name"], f["description"], f["body"], origin, now()))
    if commit:
        conn.commit()
    return get(conn, f["name"])


def edit(conn, name: str, data: dict) -> dict:
    """Your edits: change the text, rename, or switch it on and off."""
    old = get(conn, name)
    if not old:
        raise ValueError(f"no skill called {name}")
    f = _fields({k: data.get(k, old[k]) for k in ("name", "description", "body")})
    if f["name"] != name and get(conn, f["name"]):
        raise ValueError(f"there is already a skill called {f['name']}")
    on = data.get("enabled", old["enabled"])
    if not isinstance(on, bool):
        raise ValueError("enabled must be true or false")
    conn.execute("UPDATE agent_skills SET name=?, description=?, body=?, enabled=?, updated_at=? WHERE id=?",
                 (f["name"], f["description"], f["body"], int(on), now(), old["id"]))
    conn.commit()
    return get(conn, f["name"])


def delete(conn, name: str) -> dict:
    if not conn.execute("DELETE FROM agent_skills WHERE name = ?", (name,)).rowcount:
        raise ValueError(f"no skill called {name}")
    conn.commit()
    return {"deleted": name}


def load(conn, name: str) -> dict:
    s = get(conn, name)
    if not s or not s["enabled"]:
        names = ", ".join(x["name"] for x in list_all(conn, True))
        raise ValueError(f"no skill called {name}. Available: {names or 'none yet'}")
    conn.execute("UPDATE agent_skills SET uses = uses + 1, last_used = ? WHERE id = ?", (now(), s["id"]))
    conn.commit()
    return s


def find(conn, query: str, limit: int = 5) -> list[tuple[float, dict]]:
    q = words(query)
    hits = [(score(q, s["name"] + " " + s["description"], s["body"]), s) for s in list_all(conn, True)]
    return sorted([h for h in hits if h[0] >= 1], key=lambda h: -h[0])[:limit]


# ---------------------------------------------------------------- import from disk (files are only read)

def skill_folders(conn, home: Path | None = None) -> list[Path]:
    """Where Claude Code keeps skills: your own, and those inside connected project folders."""
    roots = [(home or Path.home()) / ".claude" / "skills"]
    roots += [Path(r["path"]) / ".claude" / "skills" for r in conn.execute("SELECT path FROM agent_folders ORDER BY id")]
    return roots


def scan(conn, home: Path | None = None) -> list[dict]:
    """Skills on this PC that could be imported, with their full text so you can read them first."""
    out = []
    for root in skill_folders(conn, home):
        if not root.is_dir():
            continue
        for f in sorted(root.glob("*/SKILL.md"))[:200]:
            entry = {"path": str(f), "folder": str(root), "name": f.parent.name}
            try:
                if f.stat().st_size > MAX_BODY * 4:
                    raise ValueError("file is too large")
                s = _fields(parse_skill_md(f.read_text(encoding="utf-8", errors="replace")))
                have = get(conn, s["name"])
                entry.update(s, status="same" if have and have["body"] == s["body"] else "differs" if have else "new",
                             extra_files=sum(1 for x in f.parent.iterdir() if x.name != "SKILL.md"))
            except (ValueError, OSError) as e:
                entry.update(status="error", error=str(e))
            out.append(entry)
    return out


def import_from(conn, paths: list, home: Path | None = None) -> dict:
    """Copy chosen skills into the library. Only paths that scan() lists are accepted."""
    found = {s["path"]: s for s in scan(conn, home)}
    done, errors = [], []
    for p in paths:
        s = found.get(p)
        if not s or s["status"] == "error":
            errors.append(f"{p}: {(s or {}).get('error', 'not found')}")
            continue
        save(conn, s, origin=s["folder"], overwrite=True)
        done.append(s["name"])
    return {"imported": done, "errors": errors}
