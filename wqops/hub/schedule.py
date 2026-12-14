"""The scheduling board (ADR-0036): jobs and their operations by work centre, moved by people, checked by code
(``schedule_rules``), progress from the shop floor's work reports. Plain code: no AI, no network.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from wqops.hub import quotes as QT
from wqops.hub import schedule_rules as SR
from wqops.hub.quality import records as Q
from wqops.i18n import say

SNAP_MIN = 15


class ScheduleError(ValueError):
    pass


def _iso(row) -> dict:
    return {k: (float(v) if isinstance(v, Decimal) else v.isoformat() if hasattr(v, "isoformat") else v)
            for k, v in dict(row).items()}


def log(conn, email: str, action: str, note: str = "", *, job_id=None, op_id=None) -> None:
    conn.execute("insert into sched_log (job_id, op_id, email, action, note) values (%s, %s, %s, %s, %s)",
                 (job_id, op_id, email, action, note[:2000]))


def _due(v) -> dt.date | None:
    if v in (None, ""):
        return None
    try:
        return dt.date.fromisoformat(str(v))
    except ValueError as exc:
        raise ScheduleError(say("the due date is YYYY-MM-DD")) from exc


def create(conn, email: str, d: dict) -> dict:
    """A job by hand: part, quantity, due date and its operations in order (operation, work centre, minutes)."""
    part = str(d.get("part") or "").strip()[:200]
    try:
        qty = int(d.get("qty"))
    except (TypeError, ValueError):
        qty = 0
    if not part or qty < 1:
        raise ScheduleError(say("a job needs the part and a quantity of at least 1"))
    ops = d.get("operations") or []
    if not isinstance(ops, list) or not ops:
        raise ScheduleError(say("a job needs its operations"))
    clean = []
    for i, o in enumerate(ops, start=1):
        name, wc = str(o.get("operation") or "").strip()[:120], str(o.get("work_center") or "").strip()[:80]
        try:
            minutes = float(o.get("minutes"))
        except (TypeError, ValueError):
            minutes = 0
        if not name or not wc or minutes <= 0:
            raise ScheduleError(say("step {i}: the operation, its work centre and minutes above 0", i=i))
        clean.append((i, name, wc, round(minutes, 1)))
    with conn.transaction():
        j = conn.execute("insert into sched_jobs (name, item_code, part, qty, due, estimate_id, created_by) values "
                         "(%s, %s, %s, %s, %s, %s, %s) returning *",
                         (Q._next_name(conn, "sched_jobs", "JOB"), str(d.get("item_code") or "").strip()[:140], part,
                          qty, _due(d.get("due")), d.get("estimate_id"), email)).fetchone()
        for i, name, wc, m in clean:
            conn.execute("insert into sched_ops (job_id, seq, operation, work_center, minutes) values "
                         "(%s, %s, %s, %s, %s)", (j["id"], i, name, wc, m))
        log(conn, email, "created", f"{part} x {qty}", job_id=j["id"])
    return j


def from_estimate(conn, email: str, eid: int, qty: int, due=None) -> dict:
    """A won estimate becomes a job: its operations with setup minutes + minutes per piece x quantity."""
    e = QT.get(conn, eid)
    if e["status"] != "won":
        raise ScheduleError(say("mark the estimate won first"))
    if qty not in (e["quantities"] or []):
        raise ScheduleError(say("{qty} is not one of the estimate's quantities", qty=qty))
    ops = [{"operation": o.get("name"), "work_center": o.get("work_center"),
            "minutes": float(o.get("setup_min") or 0) + float(o.get("run_min") or 0) * qty}
           for o in e["operations"] or []]
    return create(conn, email, {"part": e["part"], "item_code": e["item_code"], "qty": qty, "due": due,
                                "operations": ops, "estimate_id": eid})


def _snap(t: dt.datetime) -> dt.datetime:
    t = t.replace(second=0, microsecond=0)
    return t - dt.timedelta(minutes=t.minute % SNAP_MIN)


def move(conn, email: str, op_id: int, start) -> dict:
    o = conn.execute("select o.*, j.status from sched_ops o join sched_jobs j on j.id = o.job_id where o.id = %s",
                     (op_id,)).fetchone()
    if o is None:
        raise KeyError(op_id)
    if o["status"] != "open":
        raise ScheduleError(say("the job is {status}", status=o["status"]))
    if start in (None, ""):
        new = None
    else:
        try:
            new = _snap(dt.datetime.fromisoformat(str(start).replace("Z", "+00:00")))
        except ValueError as exc:
            raise ScheduleError(say("the start is a date and time")) from exc
        if new.tzinfo is None:
            new = new.replace(tzinfo=dt.UTC)
    conn.execute("update sched_ops set start_at = %s where id = %s", (new, op_id))
    log(conn, email, "moved", f"{o['start_at'].isoformat() if o['start_at'] else '-'} -> "
                              f"{new.isoformat() if new else '-'}", job_id=o["job_id"], op_id=op_id)
    return o


def _load(conn, jobs_only_open: bool = True) -> tuple[list[dict], dict]:
    jobs = {r["id"]: dict(r) for r in conn.execute(
        "select * from sched_jobs where status = 'open' order by id" if jobs_only_open else
        "select * from sched_jobs order by id")}
    ops = [{"id": r["id"], "job": r["job_id"], "seq": r["seq"], "operation": r["operation"],
            "work_center": r["work_center"], "minutes": float(r["minutes"]), "start": r["start_at"]}
           for r in conn.execute("select * from sched_ops where job_id = any(%s) order by job_id, seq",
                                 (list(jobs),))]
    return ops, jobs


def suggestion(conn, start: dt.datetime) -> dict[int, dt.datetime]:
    ops, jobs = _load(conn)
    return SR.plan(ops, jobs, _snap(start))


def apply(conn, email: str, start: dt.datetime) -> int:
    plan = suggestion(conn, start)
    with conn.transaction():
        for oid, s in plan.items():
            conn.execute("update sched_ops set start_at = %s where id = %s", (s, oid))
        log(conn, email, "applied the suggestion", say("{n} operations", n=len(plan)))
    return len(plan)


def progress(conn, item_code: str, operation: str, qty: int) -> dict:
    """Good pieces reported for this item and operation (voided reports left out) against the job's quantity."""
    r = conn.execute("select coalesce(sum(qty_good), 0) as good from work_reports w where item_code = %s and "
                     "operation = %s and voids is null and not exists (select 1 from work_reports v where "
                     "v.voids = w.id)", (item_code, operation)).fetchone()
    good = float(r["good"])
    return {"good": good, "pct": round(min(100.0, 100.0 * good / qty), 1) if item_code else None}


def mark(conn, email: str, job_id: int, status: str, note: str = "") -> None:
    if status not in ("done", "void"):
        raise ScheduleError(say("a job is marked done or void"))
    if status == "void" and not (note or "").strip():
        raise ScheduleError(say("say why"))
    conn.execute("update sched_jobs set status = %s where id = %s and status = 'open'", (status, job_id))
    log(conn, email, status, note, job_id=job_id)


def board(conn, start: dt.datetime, days: int = 7) -> dict:
    ops, jobs = _load(conn)
    rows: dict[str, list[dict]] = {}
    for o in ops:
        j = jobs[o["job"]]
        e = SR.end(o)
        rows.setdefault(o["work_center"], []).append({
            **{k: v for k, v in o.items() if k != "start"}, "job_name": j["name"], "part": j["part"],
            "start": o["start"].isoformat() if o["start"] else None, "end": e.isoformat() if e else None,
            "due": j["due"].isoformat() if j["due"] else None,
            **progress(conn, j["item_code"], o["operation"], j["qty"])})
    found = SR.conflicts(ops, jobs)
    return {"from": _snap(start).isoformat(), "days": days, "work_centers": sorted(rows),
            "rows": rows, "conflicts": found, "jobs": [_iso(j) for j in jobs.values()],
            "won": [_iso(r) for r in conn.execute(
                "select e.id, e.name, e.part, e.quantities from quote_estimates e where e.status = 'won' and not "
                "exists (select 1 from sched_jobs j where j.estimate_id = e.id) order by e.id")],
            "log": [_iso(r) for r in conn.execute("select * from sched_log order by id desc limit 50")]}
