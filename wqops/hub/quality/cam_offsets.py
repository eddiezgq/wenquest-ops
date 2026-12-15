"""Tool-offset proposals from 问渠 CAM (ADR-0043 43c, step 3 of the decision).

Quality's measured values go to 问渠 CAM (``measured``); CAM drafts an offset proposal and runs its six checks
(freecad-ai-parts ADR-0163 §6: register belongs to the tool, basis records, significance, direction and gain, step
limit, total limit) and sends the proposal with each check's result (``wqo-cam-offset/1``). Here it waits for a
person:

- a proposal with any check failed cannot be approved (sent back);
- with a check unknown, the approver says why it is approved anyway;
- approved with the approver's password; a reason an AI drafted is shown as such until approved.

Not approved, it does not count: CAM reads only approved proposals and reports back the machining record it wrote
when it put the offset on the machine (``applied``), so the quality record and the CAM record name each other.
Plain code: no AI, no network.
"""

from __future__ import annotations

import math

from psycopg.types.json import Jsonb

from wqops.hub.quality import measurements as ME
from wqops.hub.quality import records as Q
from wqops.i18n import say

FORMAT = "wqo-cam-offset/1"
CHECKS = (1, 2, 3, 4, 5, 6)
RESULTS = ("pass", "fail", "unknown")
DRAFTERS = ("rule", "ai", "person")
COLS = ("id, item_code, operation, machine, tool, register, axis, delta_mm, characteristic, basis, checks, reason, "
        "drafted_by, source, created_by, created_at, status, decided_by, decided_at, decision_note, applied_record, "
        "applied_at")


class OffsetError(ValueError):
    pass


def _s(v, n: int = 200) -> str:
    return str(v if v is not None else "").strip()[:n]


def _out(r) -> dict:
    d = dict(r)
    for k in ("created_at", "decided_at", "applied_at"):
        if d.get(k) is not None:
            d[k] = d[k].isoformat()
    d["failed"] = [c["no"] for c in d["checks"] if c["result"] == "fail"]
    d["unknown"] = [c["no"] for c in d["checks"] if c["result"] == "unknown"]
    return d


def checks_of(raw) -> list[dict]:
    """The six checks as sent; a check not sent, or with a result other than pass / fail, is unknown."""
    given = {}
    for c in raw if isinstance(raw, list) else []:
        if isinstance(c, dict) and c.get("no") in CHECKS:
            given[c["no"]] = c
    out = []
    for no in CHECKS:
        c = given.get(no, {})
        res = c.get("result") if c.get("result") in RESULTS else "unknown"
        text = _s(c.get("text"), 500) or ("" if no in given else say("not sent by CAM"))
        out.append({"no": no, "result": res, "text": text})
    return out


def receive(conn, by: str, source: str, d: dict) -> dict:
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise OffsetError(say("send the proposal in the {f} format", f=FORMAT))
    f = {k: _s(d.get(k), 80) for k in ("item_code", "operation", "machine", "tool", "register", "axis",
                                        "characteristic")}
    for k, what in (("item_code", say("the item")), ("machine", say("the machine")), ("tool", say("the tool")),
                    ("register", say("the offset register")), ("axis", say("the axis"))):
        if not f[k]:
            raise OffsetError(say("give {what}", what=what))
    try:
        delta = float(d.get("delta_mm"))
    except (TypeError, ValueError):
        delta = math.nan
    if not math.isfinite(delta) or delta == 0 or abs(delta) >= 100:
        raise OffsetError(say("the change is a number of millimetres, not 0"))
    drafted = d.get("drafted_by") if d.get("drafted_by") in DRAFTERS else None
    if drafted is None:
        raise OffsetError(say("say who drafted it: {list}", list=", ".join(DRAFTERS)))
    basis = [_s(b, 120) for b in d.get("basis") or [] if _s(b, 120)][:200]
    with conn.transaction():
        r = conn.execute(
            "insert into cam_offsets (item_code, operation, machine, tool, register, axis, delta_mm, characteristic, "  # noqa: S608
            "basis, checks, reason, drafted_by, source, created_by) values "
            f"(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning {COLS}",
            (f["item_code"], f["operation"], f["machine"], f["tool"], f["register"], f["axis"], delta,
             f["characteristic"], Jsonb(basis), Jsonb(checks_of(d.get("checks"))), _s(d.get("reason"), 2000),
             drafted, source[:200], by)).fetchone()
    return _out(r)


def listing(conn, status: str | None = None, machine: str | None = None) -> list[dict]:
    where, args = [], []
    if status:
        where.append("status = %s")
        args.append(status)
    if machine:
        where.append("machine = %s")
        args.append(machine.strip())
    sql = f"select {COLS} from cam_offsets" + (" where " + " and ".join(where) if where else "")  # noqa: S608
    return [_out(r) for r in conn.execute(sql + " order by id desc limit 300", args).fetchall()]


def _get(conn, oid: int, lock: bool = False):
    r = conn.execute(f"select {COLS} from cam_offsets where id = %s" + (" for update" if lock else ""),  # noqa: S608
                     (oid,)).fetchone()
    if r is None:
        raise KeyError(oid)
    return r


def get(conn, oid: int) -> dict:
    out = _out(_get(conn, oid))
    out["signatures"] = Q.signatures(conn, "cam_offset", oid)
    return out


def approve(conn, user: dict, oid: int, password: str, note: str = "") -> dict:
    r = _out(_get(conn, oid))
    if r["status"] != "pending":
        raise OffsetError(say("the proposal is {status}", status=Q.word(r["status"])))
    if r["failed"]:
        raise OffsetError(say("checks {nos} failed: send it back, it cannot be approved",
                              nos=", ".join(str(n) for n in r["failed"])))
    if r["unknown"] and not (note or "").strip():
        raise OffsetError(say("checks {nos} are unknown: say why it is approved anyway",
                              nos=", ".join(str(n) for n in r["unknown"])))
    Q.check_signer(conn, user, password)
    with conn.transaction():
        if _get(conn, oid, lock=True)["status"] != "pending":
            raise OffsetError(say("the proposal changed since you opened it: look at it again"))
        row = conn.execute("update cam_offsets set status = 'approved', decided_by = %s, decided_at = now(), "  # noqa: S608
                           f"decision_note = %s where id = %s returning {COLS}",
                           (user["email"], _s(note, 2000), oid)).fetchone()
        Q._sign(conn, user, say("offset approved"), "cam_offset", oid,
                f"{r['machine']} {r['tool']} {r['register']} {r['axis']} {r['delta_mm']:+g} mm")
    return _out(row)


def reject(conn, email: str, oid: int, note: str) -> dict:
    r = _get(conn, oid)
    if r["status"] != "pending":
        raise OffsetError(say("the proposal is {status}", status=Q.word(r["status"])))
    if not (note or "").strip():
        raise OffsetError(say("say why the proposal is sent back"))
    row = conn.execute("update cam_offsets set status = 'rejected', decided_by = %s, decided_at = now(), "  # noqa: S608
                       f"decision_note = %s where id = %s returning {COLS}",
                       (email, _s(note, 2000), oid)).fetchone()
    return _out(row)


def approved_for(conn, machine: str) -> list[dict]:
    """What CAM may put on a machine: approved and not yet applied. A pending proposal is never here."""
    return listing(conn, "approved", machine)


def applied(conn, oid: int, record_id: str) -> dict:
    """CAM reports the machining record it wrote when it put the offset on the machine."""
    rec = _s(record_id, 120)
    if not rec:
        raise OffsetError(say("give the machining record id"))
    with conn.transaction():
        r = _get(conn, oid, lock=True)
        if r["status"] != "approved":
            raise OffsetError(say("only an approved proposal can be applied; this one is {status}",
                                  status=Q.word(r["status"])))
        row = conn.execute("update cam_offsets set status = 'applied', applied_record = %s, applied_at = now() "  # noqa: S608
                           f"where id = %s returning {COLS}", (rec, oid)).fetchone()
    return _out(row)


def measured(conn, item: str, characteristic: str, limit: int = 50) -> dict:
    """The recorded production measurements and confirmed on-machine probe values of a characteristic, for CAM to
    base a proposal on."""
    if not (item or "").strip() or not (characteristic or "").strip():
        raise OffsetError(say("give the item and the characteristic"))
    item, characteristic = item.strip(), characteristic.strip()
    values = []
    for source in ("production", "machine"):
        for g in ME.subgroups(conn, source, item, characteristic, limit):
            values += [{"source": source, "record": g["inspection"], "date": g["date"], "value": v,
                        "min": g["min"], "max": g["max"]} for v in g["values"]]
    values.sort(key=lambda x: x["date"])
    return {"item_code": item, "characteristic": characteristic, "values": values[-limit:]}
