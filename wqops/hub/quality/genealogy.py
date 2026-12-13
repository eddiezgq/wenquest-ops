"""Lot genealogy, step 42b (ADR-0042 §2).

Each shop-floor move of material is one row (lot_moves): issue, split, merge, rework, substitute, scrap, scanned or
typed. Together with the incoming lots production records used (17i) they form a graph of lots (item + lot number).

- forward: from a lot, every lot made from it (and where it was scrapped);
- backward: from a lot, every lot it was made from;
- recall: the smallest set of lots to contain if a lot is suspect - everything reachable forward. Lots reached only
  through a typed (not scanned) move are listed apart as unknown, with the move that makes them so: they may or may not
  contain the suspect material, and a person decides. Quantities that left a lot without a recorded move are shown
  (they may still be in stock, or went somewhere unrecorded).

A substitute is used only under an approved substitution (signed), for its product and before its end date.

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import datetime as dt
from collections import deque
from decimal import Decimal, InvalidOperation

from wqops.hub.quality import records as Q
from wqops.hub.quality import trace_rules as TR
from wqops.i18n import say

KINDS = ("issue", "split", "merge", "rework", "substitute", "scrap")


class LotError(ValueError):
    pass


def _iso(row: dict) -> dict:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else float(v) if isinstance(v, Decimal) else v)
            for k, v in row.items()}


def _text(v, n: int = 140) -> str:
    return str(v or "").strip()[:n]


def node(item: str, lot: str) -> tuple[str, str]:
    return (item.strip(), TR.lot_key(lot))


def _qty(v) -> Decimal:
    try:
        q = Decimal(str(v))
    except (InvalidOperation, ValueError):
        raise LotError(say("the quantity is a number")) from None
    if not q.is_finite() or q <= 0:
        raise LotError(say("the quantity is above 0"))
    return q


# ---- substitutes

def approve_substitute(conn, user: dict, data: dict, password: str) -> dict:
    item, sub = _text(data.get("item_code")), _text(data.get("substitute"))
    reason = _text(data.get("reason"), 1000)
    if not item or not sub or item == sub:
        raise LotError(say("give the item and a different item that may replace it"))
    if not reason:
        raise LotError(say("give the reason"))
    until = None
    if data.get("valid_until"):
        try:
            until = dt.date.fromisoformat(str(data["valid_until"]))
        except ValueError:
            raise LotError(say("the last day is a date")) from None
    Q.check_signer(conn, user, password)
    with conn.transaction():
        row = conn.execute("insert into lot_substitutes (item_code, substitute, for_item, valid_until, reason, "
                           "approved_by) values (%s, %s, %s, %s, %s, %s) returning *",
                           (item, sub, _text(data.get("for_item")) or None, until, reason, user["email"])).fetchone()
        Q._sign(conn, user, say("Substitute approved"), "substitute", row["id"], f"{sub} for {item}")
    return row


def substitutes(conn) -> list[dict]:
    return [_iso(r) for r in conn.execute("select * from lot_substitutes order by id desc")]


def _substitute_ok(conn, sid, used: str, product: str, today: dt.date) -> dict:
    s = conn.execute("select * from lot_substitutes where id = %s", (sid,)).fetchone() if sid else None
    if s is None:
        raise LotError(say("a substitute needs an approved substitution"))
    if s["withdrawn_at"] or (s["valid_until"] and s["valid_until"] < today):
        raise LotError(say("the substitution of {sub} for {item} is no longer valid", sub=s["substitute"],
                           item=s["item_code"]))
    if s["substitute"] != used or (s["for_item"] and s["for_item"] != product):
        raise LotError(say("{used} into {product} is not what that substitution allows ({sub} for {item}{only})",
                           used=used, product=product, sub=s["substitute"], item=s["item_code"],
                           only=say(", only in {p}", p=s["for_item"]) if s["for_item"] else ""))
    return s


# ---- moves

def record(conn, email: str, data: dict, *, today: dt.date) -> dict:
    """One move, as scanned (``scanned``: true) or typed."""
    kind = data.get("kind")
    if kind not in KINDS:
        raise LotError(say("the move is one of: {list}", list=Q.join(KINDS)))
    fi, fl = _text(data.get("from_item")), _text(data.get("from_lot"), 100)
    ti, tl = _text(data.get("to_item")), _text(data.get("to_lot"), 100)
    if not fi or not fl:
        raise LotError(say("which item and lot does it come from?"))
    qty = _qty(data.get("qty"))
    sid = None
    if kind == "scrap":
        ti = tl = None
    else:
        if not ti or not tl:
            raise LotError(say("which item and lot does it go to?"))
        if node(fi, fl) == node(ti, tl):
            raise LotError(say("a lot does not move into itself"))
        if kind in ("split", "merge", "rework") and fi != ti:
            raise LotError(say("a {kind} keeps the item: {a} is not {b}", kind=Q.word(kind), a=fi, b=ti))
        if kind == "rework" and not _text(data.get("route")):
            raise LotError(say("a rework names its route"))
        if kind == "substitute":
            sid = _substitute_ok(conn, data.get("substitute_id"), fi, ti, today)["id"]
    row = conn.execute("insert into lot_moves (kind, from_item, from_lot, to_item, to_lot, qty, scanned, route, "
                       "substitute_id, note, email) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning *",
                       (kind, fi, fl, ti, tl, qty, bool(data.get("scanned")), _text(data.get("route"), 300), sid,
                        _text(data.get("note"), 500), email)).fetchone()
    return _iso(row)


def moves(conn, item: str | None = None, lot: str | None = None, limit: int = 200) -> list[dict]:
    if item and lot:
        rows = conn.execute("select * from lot_moves where (from_item = %s and lower(btrim(from_lot)) = %s) or "
                            "(to_item = %s and lower(btrim(to_lot)) = %s) order by id desc limit %s",
                            (item, TR.lot_key(lot), item, TR.lot_key(lot), limit))
    else:
        rows = conn.execute("select * from lot_moves order by id desc limit %s", (limit,))
    return [_iso(r) for r in rows]


# ---- the graph

def edges(conn) -> list[dict]:
    """Every link between lots: the moves, and the incoming lots production records used (recorded on the record,
    so counted as scanned)."""
    out = [{"from": node(r["from_item"], r["from_lot"]),
            "to": None if r["to_lot"] is None else node(r["to_item"], r["to_lot"]),
            "labels": {node(r["from_item"], r["from_lot"]): r["from_lot"].strip(),
                       **({} if r["to_lot"] is None else {node(r["to_item"], r["to_lot"]): r["to_lot"].strip()})},
            "kind": r["kind"], "qty": r["qty"], "scanned": r["scanned"], "id": f"M{r['id']}"}
           for r in conn.execute("select * from lot_moves order by id")]
    out += [{"from": node(r["item_code"], r["lot_no"]), "to": node(r["p_item"], r["p_lot"]), "kind": "issue",
             "labels": {node(r["item_code"], r["lot_no"]): r["lot_no"].strip(),
                        node(r["p_item"], r["p_lot"]): r["p_lot"].strip()},
             "qty": r["qty"], "scanned": True, "id": f"R{r['record']}"}
            for r in conn.execute("select m.item_code, m.lot_no, m.qty, p.item_code as p_item, p.lot_no as p_lot, "
                                  "p.name as record from prod_materials m join prod_records p on p.id = m.record_id "
                                  "where p.status <> 'cancelled' and m.lot_no <> ''")]
    return out


def _walk(es: list[dict], start: tuple[str, str], forward: bool) -> dict:
    """Certain: reached by a path of scanned links. Unknown: reached only through a typed link (the first typed link
    on the way is the reason)."""
    nxt: dict[tuple, list[dict]] = {}
    for e in es:
        a, b = (e["from"], e["to"]) if forward else (e["to"], e["from"])
        if a is not None and b is not None:
            nxt.setdefault(a, []).append(dict(e, next=b))
    certain: dict[tuple, dict] = {}
    q = deque([start])
    while q:                                   # scanned links only
        cur = q.popleft()
        for e in nxt.get(cur, []):
            if e["scanned"] and e["next"] != start and e["next"] not in certain:
                certain[e["next"]] = e
                q.append(e["next"])
    unknown: dict[tuple, dict] = {}
    q = deque([(start, None)])
    seen = {start}
    while q:                                   # every link, remembering the first typed one
        cur, why = q.popleft()
        for e in nxt.get(cur, []):
            n = e["next"]
            if n in seen:
                continue
            seen.add(n)
            reason = why or (None if e["scanned"] else e)
            if n not in certain:
                unknown[n] = reason or e
            q.append((n, None if n in certain else reason))
    return {"certain": certain, "unknown": unknown}


_LABELS: dict[tuple, str] = {}


def _lot(n: tuple[str, str]) -> dict:
    """A lot as people wrote it (the first spelling seen); matched case- and space-insensitively."""
    return {"item": n[0], "lot": _LABELS.get(n, n[1])}


def _why(e: dict) -> str:
    a, b = _lot(e["from"]), _lot(e["to"])
    return say("{kind} {a} {al} → {b} {bl} was typed, not scanned ({id})", kind=Q.word(e["kind"]), a=a["item"],
               al=a["lot"], b=b["item"], bl=b["lot"], id=e["id"])


def trace(conn, item: str, lot: str, direction: str = "forward") -> dict:
    es = edges(conn)
    _LABELS.clear()
    for e in es:
        for k, v in e["labels"].items():
            _LABELS.setdefault(k, v)
    w = _walk(es, node(item, lot), direction == "forward")
    return {"from": _lot(node(item, lot)), "direction": direction,
            "certain": sorted(({**_lot(n), "via": e["id"], "key": n[1]} for n, e in w["certain"].items()),
                              key=lambda x: (x["item"], x["key"])),
            "unknown": sorted(({**_lot(n), "why": _why(e), "key": n[1]} for n, e in w["unknown"].items()),
                              key=lambda x: (x["item"], x["key"]))}


def balance(conn, nodes: list[tuple[str, str]]) -> list[dict]:
    """For each lot: what came in (moves in; the lot size of an incoming inspection), what left (moves out, issues
    to production, scrap); a positive rest is in stock or left without a record."""
    out = []
    es = edges(conn)
    for n in nodes:
        qin = sum((e["qty"] for e in es if e["to"] == n), Decimal(0))
        if not qin:
            r = conn.execute("select sum(lot_qty) as q from iqc_inspections where item_code = %s and "
                             "lower(btrim(lot_no)) = %s and status = 'released'", n).fetchone()
            qin = Decimal(r["q"] or 0)
        qout = sum((e["qty"] for e in es if e["from"] == n), Decimal(0))
        out.append({**_lot(n), "key": n[1], "in": float(qin), "out": float(qout),
                    "rest": None if not qin else float(qin - qout)})
    return out


def recall(conn, item: str, lot: str) -> dict:
    """The smallest set of lots to contain when this lot is suspect (ADR-0042 §2): every lot made from it, certain or
    unknown, with the quantities of each and of the suspect lot itself."""
    t = trace(conn, item, lot, "forward")
    lots = [node(item, lot)] + [(x["item"], x["key"]) for x in t["certain"] + t["unknown"]]
    bal = {(b["item"], b["key"]): b for b in balance(conn, lots)}
    return {**t, "suspect": bal[node(item, lot)],
            "certain": [dict(x, **{k: bal[(x["item"], x["key"])][k] for k in ("in", "out", "rest")})
                        for x in t["certain"]],
            "unknown": [dict(x, **{k: bal[(x["item"], x["key"])][k] for k in ("in", "out", "rest")})
                        for x in t["unknown"]]}
