"""First piece after a tool, program or fixture change (ADR-0043 43c, step 4 of the decision).

A change opens a "first piece to check" for the item, operation and machine:

- 问渠 CAM or the machine sends the change (``raise_trigger``: tool_change, program_change, fixture_change);
- a work report that names a different approved program than the last report for the same item, operation and
  machine opens a program_change by itself.

While one is open, work reports with good parts for that item and operation on that machine (or with the machine
not given) are refused: the batch boundary is the first piece. Quality records the first piece's result; a pass
releases it, a fail is kept and leaves it open (make and check another first piece). Every result is kept.
Plain code: no AI, no network.
"""

from __future__ import annotations

from wqops.i18n import say

KINDS = ("tool_change", "program_change", "fixture_change")


class FirstPieceError(ValueError):
    pass


def _s(v, n: int = 200) -> str:
    return str(v if v is not None else "").strip()[:n]


def _out(r) -> dict:
    d = dict(r)
    for k in ("at", "released_at"):
        if d.get(k) is not None:
            d[k] = d[k].isoformat()
    return d


def raise_trigger(conn, source: str, d: dict) -> dict:
    """Open a first piece to check; the same change already open is not opened twice."""
    if not isinstance(d, dict):
        d = {}
    item, op, machine = _s(d.get("item_code")), _s(d.get("operation"), 40), _s(d.get("machine"), 80)
    kind = d.get("kind")
    if not item:
        raise FirstPieceError(say("give {what}", what=say("the item")))
    if kind not in KINDS:
        raise FirstPieceError(say("the change is one of: {list}", list=", ".join(KINDS)))
    old = conn.execute("select * from first_piece_triggers where item_code = %s and operation = %s and machine = %s "
                       "and kind = %s and status = 'open' order by id limit 1", (item, op, machine, kind)).fetchone()
    if old:
        return dict(_out(old), duplicate=True)
    r = conn.execute("insert into first_piece_triggers (item_code, operation, machine, kind, detail, source) values "
                     "(%s, %s, %s, %s, %s, %s) returning *",
                     (item, op, machine, kind, _s(d.get("detail"), 500), source[:200])).fetchone()
    return dict(_out(r), duplicate=False)


def open_for(conn, item: str, operation: str, machine: str) -> list[dict]:
    """Open first pieces that stop good parts being reported: same item and operation; same machine, or either
    machine not given (cannot tell them apart)."""
    return [_out(r) for r in conn.execute(
        "select * from first_piece_triggers where status = 'open' and item_code = %s and operation = %s "
        "and (machine = %s or machine = '' or %s = '') order by id", (item, operation, machine, machine)).fetchall()]


def block(conn, item: str, operation: str, machine: str, qty_good: float) -> None:
    """Refuse good parts while a first piece is waiting (work_reports.record)."""
    if qty_good <= 0:
        return
    waiting = open_for(conn, item, operation, machine)
    if waiting:
        w = waiting[0]
        raise FirstPieceError(say("first piece to check after {kind} ({detail}): good parts can be reported once "
                                  "quality releases it", kind=say(w["kind"].replace("_", " ")),
                                  detail=w["detail"] or w["machine"] or "—"))


def after_report(conn, report: dict) -> dict | None:
    """A work report naming a different program than the last one for the same item, operation and machine opens a
    program change."""
    if not report.get("program_sha256"):
        return None
    last = conn.execute(
        "select program_sha256 from work_reports w where item_code = %s and operation = %s and machine = %s "
        "and id < %s and program_sha256 is not null and voids is null "
        "and not exists (select 1 from work_reports v where v.voids = w.id) order by id desc limit 1",
        (report["item_code"], report["operation"], report["machine"], report["id"])).fetchone()
    if last is None or last["program_sha256"] == report["program_sha256"]:
        return None
    return raise_trigger(conn, say("work report {id}", id=report["id"]), {
        "item_code": report["item_code"], "operation": report["operation"], "machine": report["machine"],
        "kind": "program_change", "detail": f"{last['program_sha256'][:12]} → {report['program_sha256'][:12]}"})


def record(conn, email: str, tid: int, result: str, note: str = "") -> dict:
    """The first piece's result: pass releases, fail is kept and leaves it open."""
    if result not in ("pass", "fail"):
        raise FirstPieceError(say("the result is pass or fail"))
    if result == "fail" and not (note or "").strip():
        raise FirstPieceError(say("say what was wrong with the first piece"))
    with conn.transaction():
        t = conn.execute("select * from first_piece_triggers where id = %s for update", (tid,)).fetchone()
        if t is None:
            raise KeyError(tid)
        if t["status"] != "open":
            raise FirstPieceError(say("this first piece was already released"))
        conn.execute("insert into first_piece_checks (trigger_id, result, note, email) values (%s, %s, %s, %s)",
                     (tid, result, _s(note, 2000), email))
        if result == "pass":
            t = conn.execute("update first_piece_triggers set status = 'released', released_by = %s, "
                             "released_at = now() where id = %s returning *", (email, tid)).fetchone()
    return get(conn, tid) | {"status": t["status"]}


def get(conn, tid: int) -> dict:
    t = conn.execute("select * from first_piece_triggers where id = %s", (tid,)).fetchone()
    if t is None:
        raise KeyError(tid)
    return _out(t) | {"checks": [_out(c) for c in conn.execute(
        "select result, note, email, at from first_piece_checks where trigger_id = %s order by id", (tid,))]}


def listing(conn, status: str | None = "open") -> list[dict]:
    rows = conn.execute("select * from first_piece_triggers where %s::text is null or status = %s "
                        "order by id desc limit 200", (status, status)).fetchall()
    return [_out(r) for r in rows]
