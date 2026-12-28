"""Create, edit and delete routes for a feature's simple tables, with one validator per column.

    records.routes(feature, "links_items", {"title": text(200, required=True), ...})
adds POST /api/<id>, POST /api/<id>/<n> (only the fields sent change) and DELETE /api/<id>/<n>.
"""
from __future__ import annotations

import math
from datetime import date

from common.features import Feature, NotFound


def text(limit: int = 2000, required: bool = False, strip: bool = True):
    def clean(v, name):
        v = "" if v is None else str(v)
        v = v.strip() if strip else v
        if required and not v.strip():
            raise ValueError(f"{name} is required")
        if len(v) > limit:
            raise ValueError(f"{name} is too long (max {limit} characters)")
        return v
    clean.required = required
    return clean


def number(lo: float = 0, hi: float = 1e9, required: bool = False):
    def clean(v, name):
        if v in (None, ""):
            if required:
                raise ValueError(f"{name} is required")
            return None
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{name} must be a number")
        if not math.isfinite(f) or not lo <= f <= hi:
            raise ValueError(f"{name} must be between {lo:g} and {hi:g}")
        return f
    clean.required = required
    return clean


def cents(required: bool = True, minimum: int = 1):
    """Dollars in (12.5 or "$1,200.00"), whole cents stored, so sums never drift."""
    def clean(v, name):
        if isinstance(v, str):
            v = v.replace("$", "").replace(",", "").strip()
        f = number(-1e8, 1e8, required)(v, name)
        if f is None:
            return None
        c = round(f * 100)
        if c < minimum:
            raise ValueError(f"{name} must be at least ${minimum / 100:.2f}")
        return c
    clean.required = required
    return clean


def day(required: bool = False):
    def clean(v, name):
        if v in (None, ""):
            if required:
                raise ValueError(f"{name} is required")
            return None
        try:
            return date.fromisoformat(str(v)[:10]).isoformat()
        except ValueError:
            raise ValueError(f"{name} must be a date like 2027-02-03")
    clean.required = required
    return clean


def choice(options, default=None):
    def clean(v, name):
        v = default if v in (None, "") else v
        if v not in options:
            raise ValueError(f"{name} must be one of: {', '.join(options)}")
        return v
    clean.required = default is not None
    return clean


def flag():
    return lambda v, name: int(bool(v))


def clean(fields: dict, body: dict, creating: bool) -> dict:
    """Validated columns. When creating, required columns are checked even if missing from the body."""
    return {k: fn(body.get(k), k.replace("_", " ")) for k, fn in fields.items()
            if k in body or (creating and getattr(fn, "required", False))}


def insert(conn, table: str, values: dict) -> int:
    return conn.execute(f"INSERT INTO {table}({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                        list(values.values())).lastrowid


def update(conn, table: str, id: int, values: dict) -> None:
    if not values:
        raise ValueError("nothing to change")
    if not conn.execute(f"UPDATE {table} SET {', '.join(k + ' = ?' for k in values)} WHERE id = ?",
                        [*values.values(), id]).rowcount:
        raise NotFound("that item no longer exists")


def routes(feature: Feature, table: str, fields: dict, path: str = "") -> None:
    base = f"{path}/" if path else ""

    @feature.post(path)
    def create(ctx):
        return {"id": insert(ctx.conn, table, clean(fields, ctx.body, True))}

    @feature.post(f"{base}<int:id>")
    def edit(ctx, id):
        update(ctx.conn, table, id, clean(fields, ctx.body, False))
        return {"id": id}

    @feature.delete(f"{base}<int:id>")
    def remove(ctx, id):
        if not ctx.conn.execute(f"DELETE FROM {table} WHERE id = ?", (id,)).rowcount:
            raise NotFound("that item no longer exists")
