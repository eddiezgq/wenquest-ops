"""The scheduling board's rules (ADR-0036). Plain code: no AI, no network, no database.

An operation is ``{"id", "job", "seq", "work_center", "minutes", "start"}`` (start: a datetime or None); a job is
``{"id", "name", "due": date or None}``. Time is a continuous clock (no shift calendar yet).

- ``conflicts``: two operations overlapping on one work centre; an operation starting before the one before it in its
  job has finished; a job finishing after its due date; an operation not scheduled.
- ``plan``: a forward schedule — jobs by due date (none last), each operation in order, at the earliest time its work
  centre is free and the previous operation has finished, not before ``start``. A suggestion only.
"""

from __future__ import annotations

import datetime as dt
from itertools import pairwise

from wqops.i18n import say


def end(op: dict) -> dt.datetime | None:
    return op["start"] + dt.timedelta(minutes=float(op["minutes"])) if op.get("start") else None


def conflicts(ops: list[dict], jobs: dict) -> list[dict]:
    out = []
    by_wc: dict[str, list[dict]] = {}
    for o in ops:
        if o.get("start") is None:
            out.append({"kind": "unscheduled", "ops": [o["id"]],
                        "text": say("{job} {seq}: not scheduled", job=jobs[o["job"]]["name"], seq=o["seq"])})
        else:
            by_wc.setdefault(o["work_center"], []).append(o)
    for wc, lst in sorted(by_wc.items()):
        lst.sort(key=lambda x: (x["start"], x["id"]))
        a = lst[0]                                   # the one that ends last so far
        for b in lst[1:]:
            if b["start"] < end(a):
                out.append({"kind": "overlap", "ops": [a["id"], b["id"]],
                            "text": say("{wc}: {a} and {b} overlap", wc=wc, a=f"{jobs[a['job']]['name']}/{a['seq']}",
                                        b=f"{jobs[b['job']]['name']}/{b['seq']}")})
            if end(b) > end(a):
                a = b
    by_job: dict[int, list[dict]] = {}
    for o in ops:
        by_job.setdefault(o["job"], []).append(o)
    for jid, lst in by_job.items():
        lst.sort(key=lambda x: x["seq"])
        for a, b in pairwise(lst):
            if a.get("start") and b.get("start") and b["start"] < end(a):
                out.append({"kind": "sequence", "ops": [a["id"], b["id"]],
                            "text": say("{job}: step {b} starts before step {a} ends", job=jobs[jid]["name"],
                                        a=a["seq"], b=b["seq"])})
        due = jobs[jid].get("due")
        last = end(lst[-1]) if lst and lst[-1].get("start") else None
        if due and last and last.date() > due:
            out.append({"kind": "late", "ops": [lst[-1]["id"]],
                        "text": say("{job}: finishes {when}, due {due}", job=jobs[jid]["name"],
                                    when=last.strftime("%Y-%m-%d %H:%M"), due=due.isoformat())})
    return out


def plan(ops: list[dict], jobs: dict, start: dt.datetime) -> dict[int, dt.datetime]:
    """Suggested start for every operation."""
    free: dict[str, dt.datetime] = {}
    out: dict[int, dt.datetime] = {}
    order = sorted(jobs, key=lambda j: (jobs[j].get("due") is None, jobs[j].get("due") or dt.date.max, j))
    for jid in order:
        ready = start
        for o in sorted((x for x in ops if x["job"] == jid), key=lambda x: x["seq"]):
            s = max(ready, free.get(o["work_center"], start))
            out[o["id"]] = s
            ready = s + dt.timedelta(minutes=float(o["minutes"]))
            free[o["work_center"]] = ready
    return out
