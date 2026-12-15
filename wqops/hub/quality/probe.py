"""On-machine probe results (ADR-0043 43d).

问渠 CAM generates the probe program for key characteristics (FANUC, Siemens, Heidenhain probe cycles; checked by
reading the program back, on the CAM side). What the probe measured comes here (``wqo-probe-results/1``): item,
operation, machine, lot, the characteristic numbers with the values, and what the control wrote, kept as sent.

Each value is judged by code against the item's accepted characteristic list (``cam_rules.judge_probe``): with the
expanded uncertainty U per ISO 14253-1, else the plain limits; no limits → unknown. The results wait as "to confirm":
a person confirms them (then they count, and show on SPC charts as the source "on-machine probe") or rejects them
with a reason (a probe not calibrated, a chip on the part...). Nothing is changed after it is received.
Plain code: no AI, no network.
"""

from __future__ import annotations

import datetime as dt
import math

from psycopg.types.json import Jsonb

from wqops.hub.quality import cam_rules as R
from wqops.i18n import say

FORMAT = "wqo-probe-results/1"
MAX_RESULTS, MAX_RAW = 500, 200_000


class ProbeError(ValueError):
    pass


def _s(v, n: int = 200) -> str:
    return str(v if v is not None else "").strip()[:n]


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _why(code: str) -> str:
    return {"no_limits": say("unknown: the accepted characteristic list has no limits for it"),
            "no_uncertainty": say("judged on the limits: no probe uncertainty given"),
            "inside_by_u": say("inside the limits by more than the uncertainty"),
            "outside_by_u": say("outside the limits by more than the uncertainty"),
            "within_u_of_limit": say("unknown: within the uncertainty of a limit"),
            "not_on_list": say("unknown: not on the accepted characteristic list")}[code]


def _limits(conn, item: str) -> dict[str, dict]:
    lst = conn.execute("select doc from char_lists where part_code = %s and status = 'accepted' "
                       "order by accepted_at desc, id desc limit 1", (item,)).fetchone()
    return {str(c["no"]): c for c in (lst["doc"].get("characteristics", []) if lst else [])}


def judge(conn, item: str, rows: list[dict]) -> list[dict]:
    chars = _limits(conn, item)
    out = []
    for r in rows:
        c = chars.get(r["characteristic"])
        lim = (c or {}).get("limits") or {}
        lsl, usl = _num(lim.get("lsl")), _num(lim.get("usl"))
        if c is None:
            verdict, code = "unknown", "not_on_list"
        else:
            verdict, code = R.judge_probe(r["value"], lsl, usl, r["U_mm"])
        out.append(r | {"description": (c or {}).get("description", ""), "lsl": lsl, "usl": usl,
                        "verdict": verdict, "why": code})
    return out


def receive(conn, by: str, source: str, d: dict) -> dict:
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise ProbeError(say("send the results in the {f} format", f=FORMAT))
    item = _s(d.get("item_code"))
    if not item:
        raise ProbeError(say("give {what}", what=say("the item")))
    raw_rows = d.get("results")
    if not isinstance(raw_rows, list) or not raw_rows or len(raw_rows) > MAX_RESULTS:
        raise ProbeError(say("give the results (1 to {n})", n=MAX_RESULTS))
    rows = []
    for x in raw_rows:
        if not isinstance(x, dict) or not _s(x.get("characteristic"), 20):
            raise ProbeError(say("each result names its characteristic number"))
        v = _num(x.get("value"))
        if v is None:
            raise ProbeError(say("characteristic {no}: the value is a number", no=_s(x.get("characteristic"), 20)))
        unit = _s(x.get("unit"), 10) or "mm"
        if unit != "mm":
            raise ProbeError(say("probe values are in mm"))
        u = _num(x.get("U_mm"))
        if u is not None and u < 0:
            raise ProbeError(say("the uncertainty is not negative"))
        rows.append({"characteristic": _s(x.get("characteristic"), 20), "value": v, "unit": "mm", "U_mm": u})
    sha = _s(d.get("program_sha256"), 64).lower() or None
    if sha is not None and not R.is_hash(sha):
        raise ProbeError(say("a program hash is 64 hexadecimal characters"))
    try:
        when = dt.datetime.fromisoformat(str(d.get("measured_at"))) if d.get("measured_at") else None
    except ValueError as exc:
        raise ProbeError(say("measured_at is a date and time (ISO 8601)")) from exc
    if when is not None and when.tzinfo is None:
        when = when.replace(tzinfo=dt.UTC)
    raw = d.get("raw") if isinstance(d.get("raw"), str) else ""
    if len(raw) > MAX_RAW:
        raise ProbeError(say("what the control wrote is longer than {n} characters", n=MAX_RAW))
    judged = judge(conn, item, rows)
    r = conn.execute(
        "insert into probe_results (item_code, operation, machine, lot_no, part_serial, program_sha256, measured_at, "
        "results, raw, source, created_by) values (%s, %s, %s, %s, %s, %s, coalesce(%s, now()), %s, %s, %s, %s) "
        "returning *",
        (item, _s(d.get("operation"), 40), _s(d.get("machine"), 80), _s(d.get("lot_no"), 80),
         _s(d.get("part_serial"), 80), sha, when, Jsonb(judged), raw, source[:200], by)).fetchone()
    return _out(r)


def _out(r) -> dict:
    d = dict(r)
    for k in ("measured_at", "created_at", "decided_at"):
        if d.get(k) is not None:
            d[k] = d[k].isoformat()
    d["results"] = [x | {"why_text": _why(x["why"])} for x in d["results"]]
    d["counts"] = {v: sum(1 for x in d["results"] if x["verdict"] == v) for v in ("pass", "fail", "unknown")}
    return d


def listing(conn, status: str | None = "pending") -> list[dict]:
    rows = conn.execute("select * from probe_results where %s::text is null or status = %s order by id desc limit 200",
                        (status, status)).fetchall()
    return [_out(r) | {"raw": ""} for r in rows]


def get(conn, pid: int) -> dict:
    r = conn.execute("select * from probe_results where id = %s", (pid,)).fetchone()
    if r is None:
        raise KeyError(pid)
    return _out(r)


def decide(conn, email: str, pid: int, confirm: bool, note: str = "") -> dict:
    """Confirmed results count (SPC, offsets); rejected ones are kept with the reason."""
    if not confirm and not (note or "").strip():
        raise ProbeError(say("say why the results are rejected"))
    with conn.transaction():
        r = conn.execute("select status from probe_results where id = %s for update", (pid,)).fetchone()
        if r is None:
            raise KeyError(pid)
        if r["status"] != "pending":
            raise ProbeError(say("these results were already decided"))
        row = conn.execute("update probe_results set status = %s, decided_by = %s, decided_at = now(), "
                           "decision_note = %s where id = %s returning *",
                           ("confirmed" if confirm else "rejected", email, _s(note, 2000), pid)).fetchone()
    return _out(row)


def parameters(conn) -> list[dict]:
    """Item and characteristic pairs with confirmed probe values, for the SPC page."""
    return [dict(r, source="machine") for r in conn.execute(
        "select p.item_code, x->>'characteristic' as parameter, count(distinct p.id) as inspections "
        "from probe_results p, jsonb_array_elements(p.results) x where p.status = 'confirmed' "
        "group by 1, 2 order by 1, 2")]


def subgroups(conn, item: str, characteristic: str, limit: int = 100) -> list[dict]:
    """One subgroup per confirmed probe report, in time order, with the limits it was judged against."""
    rows = conn.execute(
        "select p.id, p.lot_no, p.machine, p.measured_at, x from probe_results p, jsonb_array_elements(p.results) x "
        "where p.status = 'confirmed' and p.item_code = %s and x->>'characteristic' = %s "
        "order by p.measured_at, p.id", (item, characteristic)).fetchall()
    groups: dict[int, dict] = {}
    for r in rows:
        g = groups.setdefault(r["id"], {
            "inspection": say("probe {id}", id=r["id"]) + (f" · {r['lot_no']}" if r["lot_no"] else ""),
            "date": r["measured_at"].date().isoformat(), "values": [], "min": r["x"].get("lsl"),
            "max": r["x"].get("usl")})
        g["values"].append(float(r["x"]["value"]))
    return list(groups.values())[-limit:]
