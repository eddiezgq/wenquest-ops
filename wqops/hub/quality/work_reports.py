"""Work reports from the floor (ADR-0042 §2; ADR-0036's reporting folded in): an operator reports, per lot and
operation, how many good, how many scrap, how many minutes, on which machine and shift. Scanned or typed (marked).
Nothing is edited; a wrong report is voided with the reason. A report may name the program the lot ran with (ADR-0043
43a): a program number or hash of an approved program, kept as the hash; without it, which program is unknown.

``summary`` adds them up per operation for one lot; minutes per good piece is given only when every report of that
operation has its time (a report without time is unknown, not zero). Plain code, no AI, no network.
"""

from __future__ import annotations

from decimal import Decimal

from wqops.hub.quality import cam_programs as CP
from wqops.hub.quality import first_piece as FP
from wqops.i18n import say

FIELDS = ("item_code", "lot_no", "operation", "work_order", "machine", "shift", "note")


class WorkError(ValueError):
    pass


def _num(x):
    if x is None:
        return None
    d = Decimal(str(x))
    return int(d) if d == d.to_integral_value() else float(d)


def _qty(v, what: str, *, required: bool = True) -> Decimal | None:
    if v in (None, ""):
        if required:
            raise WorkError(say("give {what}", what=what))
        return None
    try:
        d = Decimal(str(v))
    except Exception as exc:
        raise WorkError(say("{what} is a number", what=what)) from exc
    if not d.is_finite() or d < 0:
        raise WorkError(say("{what} cannot be below 0", what=what))
    return d


def record(conn, email: str, d: dict) -> dict:
    f = {k: str(d.get(k) or "").strip() for k in FIELDS}
    for k, what in (("item_code", say("the item")), ("lot_no", say("the lot")), ("operation", say("the operation"))):
        if not f[k]:
            raise WorkError(say("give {what}", what=what))
    good = _qty(d.get("qty_good"), say("the good quantity"))
    scrap = _qty(d.get("qty_scrap"), say("the scrap quantity"), required=False) or Decimal(0)
    minutes = _qty(d.get("minutes"), say("the minutes"), required=False)
    if good + scrap <= 0:
        raise WorkError(say("report at least one piece, good or scrap"))
    if minutes is not None and minutes <= 0:
        raise WorkError(say("minutes are above 0, or leave them empty"))
    try:                                  # the program the lot ran with (ADR-0043 43a): only an approved one
        program = CP.for_report(conn, f["item_code"], str(d.get("program") or ""))
    except CP.ProgramError as exc:
        raise WorkError(str(exc)) from exc
    try:                                  # a first piece waiting after a change stops good parts (ADR-0043 43c)
        FP.block(conn, f["item_code"], f["operation"], f["machine"], good)
    except FP.FirstPieceError as exc:
        raise WorkError(str(exc)) from exc
    with conn.transaction():
        row = conn.execute(
            "insert into work_reports (item_code, lot_no, operation, work_order, qty_good, qty_scrap, minutes, "
            "machine, shift, scanned, note, email, program_sha256) values "
            "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning *",
            (f["item_code"], f["lot_no"], f["operation"], f["work_order"], good, scrap, minutes, f["machine"],
             f["shift"], bool(d.get("scanned", True)), f["note"], email, program)).fetchone()
        FP.after_report(conn, row)            # a different program than last time opens a first piece
    return row


def void(conn, report_id: int, email: str, reason: str) -> dict:
    r = conn.execute("select * from work_reports where id = %s", (report_id,)).fetchone()
    if r is None:
        raise KeyError(report_id)
    if r["voids"] is not None:
        raise WorkError(say("a void cannot be voided"))
    if conn.execute("select 1 from work_reports where voids = %s", (report_id,)).fetchone():
        raise WorkError(say("already voided"))
    if not (reason or "").strip():
        raise WorkError(say("say why the report is voided"))
    with conn.transaction():
        v = conn.execute(
            "insert into work_reports (item_code, lot_no, operation, work_order, qty_good, qty_scrap, scanned, note, "
            "voids, email) values (%s, %s, %s, %s, 0, 0, %s, %s, %s, %s) returning *",
            (r["item_code"], r["lot_no"], r["operation"], r["work_order"], r["scanned"], reason.strip(), report_id,
             email)).fetchone()
    return v


def _live(rows: list[dict]) -> list[dict]:
    voided = {r["voids"] for r in rows if r["voids"] is not None}
    return [r for r in rows if r["voids"] is None and r["id"] not in voided]


def _out(r: dict, voided: set) -> dict:
    return {"id": r["id"], "item_code": r["item_code"], "lot_no": r["lot_no"], "operation": r["operation"],
            "work_order": r["work_order"], "qty_good": _num(r["qty_good"]), "qty_scrap": _num(r["qty_scrap"]),
            "minutes": _num(r["minutes"]), "machine": r["machine"], "shift": r["shift"], "scanned": r["scanned"],
            "note": r["note"], "voids": r["voids"], "voided": r["id"] in voided, "email": r["email"],
            "program_sha256": r["program_sha256"],
            "at": r["at"].isoformat()}


def recent(conn, item: str | None = None, lot: str | None = None, limit: int = 100) -> list[dict]:
    if item and lot:
        rows = conn.execute("select * from work_reports where item_code = %s and lower(lot_no) = lower(%s) "
                            "order by id desc", (item.strip(), lot.strip())).fetchall()
    else:
        rows = conn.execute("select * from work_reports order by id desc limit %s", (limit,)).fetchall()
    voided = {r["voids"] for r in rows if r["voids"] is not None}
    if not (item and lot):
        voided |= {r["voids"] for r in conn.execute(
            "select voids from work_reports where voids = any(%s)", ([r["id"] for r in rows],)).fetchall()}
    return [_out(r, voided) for r in rows]


def summary(conn, item: str, lot: str) -> dict:
    """Per operation of one lot, in the order first reported: good, scrap, scrap share, minutes and minutes per good
    piece (unknown when a report has no time, with how many)."""
    rows = _live(conn.execute("select * from work_reports where item_code = %s and lower(lot_no) = lower(%s) "
                              "order by id", (item.strip(), lot.strip())).fetchall())
    ops: dict[str, dict] = {}
    for r in rows:
        o = ops.setdefault(r["operation"], {"operation": r["operation"], "good": Decimal(0), "scrap": Decimal(0),
                                            "minutes": Decimal(0), "no_time": 0, "reports": 0, "typed": 0})
        o["good"] += r["qty_good"]
        o["scrap"] += r["qty_scrap"]
        o["reports"] += 1
        o["typed"] += 0 if r["scanned"] else 1
        if r["minutes"] is None:
            o["no_time"] += 1
        else:
            o["minutes"] += r["minutes"]
    out = []
    for o in ops.values():
        done = o["good"] + o["scrap"]
        per = None
        if not o["no_time"] and o["good"] > 0:
            per = round(o["minutes"] / o["good"], 3)
        out.append({"operation": o["operation"], "good": _num(o["good"]), "scrap": _num(o["scrap"]),
                    "scrap_share": round(float(o["scrap"] / done), 4) if done else None,
                    "minutes": None if o["no_time"] else _num(o["minutes"]),
                    "minutes_per_good": None if per is None else _num(per),
                    "no_time": o["no_time"], "reports": o["reports"], "typed": o["typed"]})
    return {"item_code": item.strip(), "lot_no": lot.strip(), "operations": out}

