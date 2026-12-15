"""Characteristics tied to the operation and tool that make them (ADR-0043 43b).

问渠 CAM sends, for an item, its machining operations with the steps, the tool of each step and the features each
step machines, and which features each characteristic (by its number on the drawing) is on (``wqo-cam-operations/1``).
The tie is worked out by code (``cam_rules.map_chars``): each characteristic is marked "made in operation 1050 by
T15"; a characteristic with no features, or whose features no step machines, stays not tied (never guessed). The
numbers are checked against the item's accepted characteristic list. The latest table received for an item is the
one used; every table is kept.

Used by the characteristic list (each characteristic shows where it is made) and by SPC (a chart of a
characteristic points at the finishing operation and its tools). Plain code: no AI, no network.
"""

from __future__ import annotations

import hashlib
import json

from psycopg.types.json import Jsonb

from wqops.hub.quality import cam_rules as R
from wqops.i18n import say

MAX_OPS, MAX_STEPS, MAX_CHARS, MAX_FEATS = 300, 200, 2000, 100


class OpsError(ValueError):
    pass


def _s(v, n: int = 200) -> str:
    return str(v if v is not None else "").strip()[:n]


def _feats(v, where: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > MAX_FEATS or not all(isinstance(f, (str, int)) for f in v):
        raise OpsError(say("{where}: features are a list of names", where=where))
    return list(dict.fromkeys(_s(f, 120) for f in v if _s(f, 120)))


def clean(d: dict) -> dict:
    """The table checked and trimmed; refused as a whole when it is malformed."""
    if not isinstance(d, dict) or d.get("format") != R.OPS_FORMAT:
        raise OpsError(say("send the table in the {f} format", f=R.OPS_FORMAT))
    item = _s(d.get("item_code"))
    if not item:
        raise OpsError(say("give {what}", what=say("the item")))
    raw_ops, raw_chars = d.get("operations"), d.get("characteristics")
    if not isinstance(raw_ops, list) or not raw_ops or len(raw_ops) > MAX_OPS:
        raise OpsError(say("give the operations (1 to {n})", n=MAX_OPS))
    if not isinstance(raw_chars, list) or len(raw_chars) > MAX_CHARS:
        raise OpsError(say("give the characteristics (up to {n})", n=MAX_CHARS))
    ops, seen = [], set()
    for o in raw_ops:
        if not isinstance(o, dict) or not _s(o.get("operation"), 40):
            raise OpsError(say("each operation has a number"))
        no = _s(o.get("operation"), 40)
        if no in seen:
            raise OpsError(say("operation {op} is given twice", op=no))
        seen.add(no)
        steps = o.get("steps") or []
        if not isinstance(steps, list) or len(steps) > MAX_STEPS:
            raise OpsError(say("operation {op}: steps are a list (up to {n})", op=no, n=MAX_STEPS))
        ops.append({"operation": no, "name": _s(o.get("name")), "machine": _s(o.get("machine")),
                    "program_no": _s(o.get("program_no"), 40),
                    "steps": [{"step": _s(s.get("step"), 40), "tool": _s(s.get("tool"), 40),
                               "content": _s(s.get("content"), 500),
                               "features": _feats(s.get("features"), say("operation {op}", op=no))}
                              for s in steps if isinstance(s, dict)]})
    chars, nos = [], set()
    for c in raw_chars:
        if not isinstance(c, dict) or not _s(c.get("no"), 20):
            raise OpsError(say("each characteristic has its number"))
        no = _s(c.get("no"), 20)
        if no in nos:
            raise OpsError(say("characteristic {no} is given twice", no=no))
        nos.add(no)
        chars.append({"no": no, "features": _feats(c.get("features"), say("characteristic {no}", no=no))})
    return {"format": R.OPS_FORMAT, "item_code": item, "drawing_no": _s(d.get("drawing_no")),
            "drawing_rev": _s(d.get("drawing_rev"), 40), "cam_version": _s(d.get("cam_version"), 80),
            "note": _s(d.get("note"), 2000), "operations": ops, "characteristics": chars}


def add(conn, by: str, source: str, d: dict) -> dict:
    doc = clean(d)
    fp = hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    last = _latest(conn, doc["item_code"])
    if last and last["fingerprint"] == fp:
        return {"table_id": last["id"], "duplicate": True, **summary(conn, last)}
    row = conn.execute(
        "insert into cam_operation_tables (item_code, drawing_no, drawing_rev, doc, fingerprint, source, created_by) "
        "values (%s, %s, %s, %s, %s, %s, %s) returning *",
        (doc["item_code"], doc["drawing_no"], doc["drawing_rev"], Jsonb(doc), fp, source[:200], by)).fetchone()
    return {"table_id": row["id"], "duplicate": False, **summary(conn, row)}


def receive(conn, tok: dict, d: dict) -> dict:
    """From 问渠 CAM through the integration centre (scope cam:send)."""
    return add(conn, tok["created_by"], f"token {tok['name']}", d)


def _latest(conn, item: str) -> dict | None:
    return conn.execute("select * from cam_operation_tables where item_code = %s order by id desc limit 1",
                        ((item or "").strip(),)).fetchone()


def _accepted_list(conn, item: str, drawing_no: str, drawing_rev: str) -> dict | None:
    if drawing_no or drawing_rev:
        r = conn.execute("select id, drawing_no, drawing_rev, doc from char_lists where part_code = %s and "
                         "drawing_no = %s and drawing_rev = %s and status = 'accepted'",
                         (item, drawing_no, drawing_rev)).fetchone()
        if r:
            return r
    return conn.execute("select id, drawing_no, drawing_rev, doc from char_lists where part_code = %s and "
                        "status = 'accepted' order by accepted_at desc, id desc limit 1", (item,)).fetchone()


def summary(conn, row: dict) -> dict:
    """The tie of each characteristic, and its numbers checked against the accepted characteristic list."""
    doc = row["doc"]
    mapped = R.map_chars(doc["operations"], doc["characteristics"])
    lst = _accepted_list(conn, row["item_code"], row["drawing_no"], row["drawing_rev"])
    check = None
    if lst:
        in_list = [str(c["no"]) for c in lst["doc"].get("characteristics", [])]
        sent = [c["no"] for c in doc["characteristics"]]
        check = {"list_id": lst["id"], "drawing_no": lst["drawing_no"], "drawing_rev": lst["drawing_rev"],
                 "not_in_list": [n for n in sent if n not in in_list],
                 "not_covered": [n for n in in_list if n not in sent]}
    return {"item_code": row["item_code"], "drawing_no": row["drawing_no"], "drawing_rev": row["drawing_rev"],
            "received_at": row["created_at"].isoformat(), "source": row["source"],
            "operations": [{k: o[k] for k in ("operation", "name", "machine", "program_no")} | {
                "tools": list(dict.fromkeys(s["tool"] for s in o["steps"] if s["tool"]))} for o in doc["operations"]],
            "characteristics": mapped,
            "counts": {s: sum(1 for m in mapped if m["status"] == s) for s in ("mapped", "no_features", "no_step")},
            "unused_features": R.unused_features(doc["operations"], doc["characteristics"]),
            "list_check": check}


def current(conn, item: str) -> dict | None:
    row = _latest(conn, item)
    if row is None:
        return None
    return {"table_id": row["id"], **summary(conn, row),
            "earlier": [r["id"] for r in conn.execute("select id from cam_operation_tables where item_code = %s and "
                                                      "id < %s order by id desc", (row["item_code"], row["id"]))]}


def items(conn) -> list[dict]:
    return [dict(r, received_at=r["received_at"].isoformat()) for r in conn.execute(
        "select distinct on (item_code) item_code, drawing_no, drawing_rev, created_at as received_at, id "
        "from cam_operation_tables order by item_code, id desc").fetchall()]


def made_by(conn, item: str, characteristic: str) -> dict | None:
    """Where a characteristic is finished, for an SPC chart: the characteristic is named by its number, or by its
    description on the accepted characteristic list. Not tied, or no table → None."""
    row = _latest(conn, item)
    name = (characteristic or "").strip()
    if row is None or not name:
        return None
    nos = {c["no"] for c in row["doc"]["characteristics"]}
    no = name if name in nos else None
    if no is None:
        lst = _accepted_list(conn, row["item_code"], row["drawing_no"], row["drawing_rev"])
        for c in (lst["doc"].get("characteristics", []) if lst else []):
            if name in (str(c.get("description") or "").strip(), f"{c.get('no')} {c.get('description') or ''}".strip()):
                no = str(c["no"])
                break
    m = next((x for x in R.map_chars(row["doc"]["operations"], row["doc"]["characteristics"]) if x["no"] == no), None)
    if m is None or m["finish"] is None:
        return None
    op = next(o for o in row["doc"]["operations"] if o["operation"] == m["finish"]["operation"])
    return {"no": no, "operation": op["operation"], "operation_name": op["name"], "machine": op["machine"],
            "tools": m["finish"]["tools"], "table_id": row["id"]}


def by_no(conn, item: str) -> dict[str, dict]:
    """Characteristic number → its tie, for the characteristic list page."""
    row = _latest(conn, item)
    if row is None:
        return {}
    return {m["no"]: m for m in R.map_chars(row["doc"]["operations"], row["doc"]["characteristics"])}
