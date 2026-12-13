"""Inspection follows the drawing revision, step 42a (ADR-0042 §1).

- When a change (17g, with its design change 26d) is implemented, each part it changes that has a released
  inspection specification or an enabled incoming inspection plan is put on hold.
- While on hold, new inspections of the part are refused, saying why: a first article report (to the specification)
  and an incoming inspection (to the plan). The page says "the drawing changed under CHG-..; the inspection
  specification is still vN; waiting for a new version".
- The hold clears by itself when a new version made after the change is released (specification) or enabled
  (incoming plan).
- Lots record the revisions they were made and inspected to (drawing revision and specification).
- Concessions and trial lots are registered separately: a part, a quantity limit, an end date, which lots, why, and
  who agreed (signed). They run out by date or quantity; they never lift a hold.

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation

from wqops.hub.quality import records as Q
from wqops.i18n import say


class HoldError(ValueError):
    pass


def _iso(row: dict | None) -> dict | None:
    return None if row is None else {k: (v.isoformat() if hasattr(v, "isoformat") else
                                         float(v) if isinstance(v, Decimal) else v) for k, v in row.items()}


def parts_of_change(conn, change: dict) -> list[str]:
    """The item codes a change changes: the PLM parts of its design change."""
    rows = conn.execute("select distinct p.item_code from plm_change_items i join plm_parts p on p.id = i.part_id "
                        "where i.change_id = %s and p.item_code is not null", (change["id"],)).fetchall()
    return sorted(r["item_code"] for r in rows)


def on_implemented(conn, change: dict) -> list[dict]:
    """Called inside the transaction that marks the change implemented: one hold per part that has something to
    hold. Returns the holds made."""
    made = []
    for code in parts_of_change(conn, change):
        spec = conn.execute("select id, version from inspection_specs where part_code = %s and status = 'released'",
                            (code,)).fetchone()
        plan = conn.execute("select id, version from iqc_plans where item_code = %s and status = 'enabled'",
                            (code,)).fetchone()
        if spec is None and plan is None:
            continue
        row = conn.execute(
            "insert into inspection_holds (part_code, change_id, change_name, spec_id, plan_id, spec_open, plan_open) "
            "values (%s, %s, %s, %s, %s, %s, %s) on conflict (part_code, change_id) do nothing returning *",
            (code, change["id"], change["name"], spec and spec["id"], plan and plan["id"], spec is not None,
             plan is not None)).fetchone()
        if row:
            made.append(row)
    return made


def open_holds(conn, part_code: str | None = None) -> list[dict]:
    rows = conn.execute(
        "select h.*, s.version as spec_version, p.version as plan_version from inspection_holds h "
        "left join inspection_specs s on s.id = h.spec_id left join iqc_plans p on p.id = h.plan_id "
        "where (h.spec_open or h.plan_open) and (%s::text is null or h.part_code = %s) order by h.id",
        (part_code, part_code)).fetchall()
    return [_iso(r) for r in rows]


def why_held(conn, part_code: str, what: str) -> str | None:
    """The reason new inspections of ``what`` ('spec' or 'plan') for the part are refused, or None."""
    col = "spec_open" if what == "spec" else "plan_open"
    h = conn.execute(f"select h.change_name, s.version as sv, p.version as pv from inspection_holds h "  # noqa: S608
                     f"left join inspection_specs s on s.id = h.spec_id left join iqc_plans p on p.id = h.plan_id "
                     f"where h.part_code = %s and h.{col} order by h.id limit 1", (part_code,)).fetchone()
    if h is None:
        return None
    if what == "spec":
        return say("the drawing of {part} changed under {change}; the inspection specification is still version {v}: "
                   "inspect to a new version once it is released", part=part_code, change=h["change_name"], v=h["sv"])
    return say("the drawing of {part} changed under {change}; the incoming inspection plan is still version {v}: "
               "inspect to a new version once it is enabled", part=part_code, change=h["change_name"], v=h["pv"])


def check(conn, part_code: str, what: str) -> None:
    why = why_held(conn, part_code, what)
    if why:
        raise HoldError(why)


def on_spec_released(conn, spec: dict) -> None:
    """A specification version released after the hold was made clears the specification side."""
    conn.execute("update inspection_holds set spec_open = false, spec_cleared_by = %s, "
                 "cleared_at = case when plan_open then cleared_at else now() end "
                 "where part_code = %s and spec_open and created_at < %s",
                 (spec["id"], spec["part_code"], spec["created_at"]))


def on_plan_enabled(conn, plan: dict) -> None:
    conn.execute("update inspection_holds set plan_open = false, plan_cleared_by = %s, "
                 "cleared_at = case when spec_open then cleared_at else now() end "
                 "where part_code = %s and plan_open and created_at < %s",
                 (plan["id"], plan["item_code"], plan["created_at"]))


def current_revision(conn, part_code: str) -> tuple[str | None, int | None]:
    """The drawing revision and specification a lot of this part is made / inspected to now."""
    s = conn.execute("select s.id, l.drawing_rev from inspection_specs s join char_lists l on l.id = s.char_list_id "
                     "where s.part_code = %s and s.status = 'released'", (part_code,)).fetchone()
    if s is None:
        return None, None
    return s["drawing_rev"], s["id"]


# ---- concessions and trial lots

def _qty(v) -> Decimal:
    try:
        q = Decimal(str(v))
    except (InvalidOperation, ValueError):
        raise HoldError(say("the quantity is a number")) from None
    if not q.is_finite() or q <= 0:
        raise HoldError(say("the quantity is above 0"))
    return q


def register(conn, user: dict, data: dict, password: str, *, today: dt.date) -> dict:
    """A concession (use nonconforming product within limits) or a trial lot, signed by the person agreeing."""
    kind = data.get("kind")
    if kind not in ("concession", "trial"):
        raise HoldError(say("a concession or a trial lot"))
    part = str(data.get("part_code") or "").strip()[:140]
    reason = str(data.get("reason") or "").strip()[:1000]
    if not part or not reason:
        raise HoldError(say("give the part and the reason"))
    try:
        until = dt.date.fromisoformat(str(data.get("valid_until") or ""))
    except ValueError:
        raise HoldError(say("give the last day it is valid")) from None
    if until < today:
        raise HoldError(say("the last day is in the past"))
    qty = _qty(data.get("qty_limit"))
    Q.check_signer(conn, user, password)
    with conn.transaction():
        name = Q._next_name(conn, "concessions", "CON")
        row = conn.execute("insert into concessions (name, kind, part_code, qty_limit, valid_until, lots, reason, "
                           "approved_by, created_by) values (%s, %s, %s, %s, %s, %s, %s, %s, %s) returning *",
                           (name, kind, part, qty, until, str(data.get("lots") or "").strip()[:500], reason,
                            user["email"], user["email"])).fetchone()
        Q._sign(conn, user, say("Concession agreed") if kind == "concession" else say("Trial lot agreed"),
                "concession", row["id"], name)
    return row


def _settle(conn, row: dict, today: dt.date) -> dict:
    """Active ones past their date or quantity are closed when read."""
    if row["status"] == "active" and (row["valid_until"] < today or row["qty_used"] >= row["qty_limit"]):
        st = "expired" if row["valid_until"] < today else "used_up"
        row = conn.execute("update concessions set status = %s where id = %s and status = 'active' returning *",
                           (st, row["id"])).fetchone() or row
    return row


def concessions(conn, today: dt.date, part_code: str | None = None) -> list[dict]:
    rows = conn.execute("select * from concessions where %s::text is null or part_code = %s order by id desc",
                        (part_code, part_code)).fetchall()
    return [_iso(_settle(conn, r, today)) for r in rows]


def use(conn, email: str, cid: int, lot_no: str, qty, *, today: dt.date) -> dict:
    """A lot covered by the concession; refused past its date or beyond its quantity."""
    lot = str(lot_no or "").strip()[:100]
    if not lot:
        raise HoldError(say("which lot?"))
    q = _qty(qty)
    with conn.transaction():
        row = conn.execute("select * from concessions where id = %s for update", (cid,)).fetchone()
        if row is None:
            raise KeyError(cid)
        row = _settle(conn, row, today)
        if row["status"] != "active":
            raise HoldError(say("{name} is {status}", name=row["name"], status=Q.word(row["status"])))
        if row["qty_used"] + q > row["qty_limit"]:
            raise HoldError(say("{name} has {left} left", name=row["name"],
                                left=format(row["qty_limit"] - row["qty_used"], "f")))
        conn.execute("insert into concession_uses (concession_id, lot_no, qty, email) values (%s, %s, %s, %s)",
                     (cid, lot, q, email))
        row = conn.execute("update concessions set qty_used = qty_used + %s where id = %s returning *",
                           (q, cid)).fetchone()
        return _iso(_settle(conn, row, today))


def cancel(conn, email: str, cid: int, reason: str) -> dict:
    if not str(reason or "").strip():
        raise HoldError(say("give the reason"))
    row = conn.execute("update concessions set status = 'cancelled', cancel_reason = %s where id = %s and "
                       "status = 'active' returning *", (str(reason).strip()[:500], cid)).fetchone()
    if row is None:
        raise HoldError(say("only an active one is cancelled"))
    return _iso(row)


def uses(conn, cid: int) -> list[dict]:
    return [_iso(r) for r in conn.execute("select lot_no, qty, at, email from concession_uses where concession_id = %s "
                                          "order by id", (cid,))]
