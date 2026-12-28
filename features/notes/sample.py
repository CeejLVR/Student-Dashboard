"""Sample notes for `python cli.py serve --demo`."""
from __future__ import annotations

from datetime import timedelta

from features.notes import inbox, store


def seed(ctx) -> None:
    conn = ctx.conn
    one = lambda sql, *a: (conn.execute(sql, a).fetchone() or [None])[0]
    cse = one("SELECT id FROM courses WHERE code = 'CSE 341'")
    ee = one("SELECT id FROM courses WHERE code = 'EE 202'")
    mth = one("SELECT id FROM courses WHERE code = 'MTH 306'")
    src = one("SELECT id FROM items WHERE path LIKE '%Pipelining%'")
    source = f"[[source:{src}#page=2|Lecture 03, p.2]]" if src else "Lecture 03"
    add = lambda title, body, course=None, **kw: store.create_note(conn, title, body, course=course, **kw)
    add("Load-use hazard", f"""## In one sentence
A load followed right away by an instruction that uses the loaded value needs **one stall**, even with [[Forwarding]].

## Example
```mips
lw   $t0, 0($s1)
add  $t2, $t0, $t3   # needs $t0 before MEM has finished
```

> [!warning] Exam trap
> Forwarding fixes ALU-to-ALU hazards, not this one.

Seen in {source}. Part of [[Pipelining]]. #cpu/pipeline #exam

Which hazard still needs a stall with forwarding? :: The load-use hazard
""", cse, kind="concept")
    add("Forwarding", """Sends an ALU result straight to the next instruction instead of waiting for write-back.

Does not remove the [[Load-use hazard]]. Belongs with [[Pipelining]]. #cpu/pipeline
""", cse, kind="concept")
    add("Pipelining", """## Speedup
With $k$ stages and $n$ instructions:

$$S = \\frac{nk}{k + n - 1} \\longrightarrow k \\text{ as } n \\to \\infty$$

## What breaks it
| Hazard | Cause | Fix |
| --- | --- | --- |
| Data | value not ready | [[Forwarding]] |
| Load-use | value still in memory | one stall, see [[Load-use hazard]] |
| Control | branch not decided | [[Branch prediction]] |

- [ ] Redo the speedup problem with uneven stage times

Ideal speedup of a k-stage pipeline? :: $k$
#cpu/pipeline #exam
""", cse, kind="lecture", pinned=True)
    add("AMAT", """$$\\text{AMAT} = t_{hit} + r_{miss} \\times t_{penalty}$$

With two levels, the L1 penalty is the L2 AMAT. Compare with stalls in Pipelining. #cpu/cache #exam

AMAT formula? :: hit time + miss rate x miss penalty
""", cse, kind="concept")
    add("RC circuit lab", """**Partners:** Sam

## Data
| Trial | Expected | Measured | Error % |
| --- | --- | --- | --- |
| 1 | 1.00 ms | 1.07 ms | 7 |

- [x] Measure the real resistor value
- [ ] Explain the 7% error

The decay solves the same kind of equation as [[Integrating factors]]. #circuits #lab
""", ee, kind="lab")
    add("Integrating factors", """For $y' + p(x)y = q(x)$ multiply by $\\mu(x) = e^{\\int p(x)\\,dx}$.

1. Put it in standard form
2. Find $\\mu$
3. Integrate $(\\mu y)' = \\mu q$

Shows up in [[RC circuit lab]]. #math/ode
""", mth, kind="concept")
    day = store.daily_note(conn)
    store.append_to_note(conn, day["id"], "- [ ] Make a review sheet from [[Pipelining]]", heading="Focus")
    store.daily_note(conn, (ctx.now.date() - timedelta(days=1)).isoformat())
    for text in ("CSE 341 homework 6 due friday 11:59", "Ask in office hours why the branch delay slot disappeared",
                 "https://godbolt.org compare -O0 and -O2 output", "email prof about lab makeup tomorrow"):
        inbox.capture(conn, text)
