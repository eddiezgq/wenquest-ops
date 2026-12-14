"""Estimates and quotes (ADR-0037): the shop's rates, estimates with their lines and bases, costing by code
(``quote_rules``), confirming, and turning a confirmed estimate into ERPNext drafts a person confirms.
Plain code: no AI, no network (the AI drafting is in ``quote_ai``).
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal

from psycopg.types.json import Jsonb

from wqops.hub import drafts as D
from wqops.hub import quote_rules as R
from wqops.hub.quality import records as Q
from wqops.i18n import say

MAX_LINES = 60
_WORD = re.compile(r"[A-Za-z0-9一-鿿]{3,}")


class QuoteError(ValueError):
    pass


def _iso(row) -> dict:
    out = {}
    for k, v in dict(row).items():
        out[k] = float(v) if isinstance(v, Decimal) else v.isoformat() if hasattr(v, "isoformat") else v
    return out


def log(conn, eid: int | None, email: str | None, action: str, note: str = "") -> None:
    conn.execute("insert into quote_log (estimate_id, email, action, note) values (%s, %s, %s, %s)",
                 (eid, email, action, note[:2000]))


# ---------------------------------------------------------------- the shop's rates

def rates(conn) -> dict[str, float]:
    rows = conn.execute("select distinct on (work_center) work_center, rate from quote_rates "
                        "order by work_center, id desc").fetchall()
    return {r["work_center"]: float(r["rate"]) for r in rows if r["rate"] is not None}


def set_rate(conn, email: str, work_center: str, rate) -> dict[str, float]:
    wc = str(work_center or "").strip()[:80]
    if not wc:
        raise QuoteError(say("name the work centre"))
    v = None if rate in (None, "") else R._d(rate)
    if rate not in (None, "") and (v is None or v < 0):
        raise QuoteError(say("the rate is a number per hour, 0 or more"))
    conn.execute("insert into quote_rates (work_center, rate, email) values (%s, %s, %s)", (wc, v, email))
    log(conn, None, email, "rate", f"{wc}: {v if v is not None else 'removed'}")
    return rates(conn)


def settings(conn) -> dict[str, float | None]:
    rows = conn.execute("select distinct on (key) key, value from quote_settings order by key, id desc").fetchall()
    have = {r["key"]: (float(r["value"]) if r["value"] is not None else None) for r in rows}
    return {k: have.get(k) for k in R.MARKUPS}


def set_setting(conn, email: str, key: str, value) -> dict:
    if key not in R.MARKUPS:
        raise QuoteError(say("one of {list}", list=", ".join(R.MARKUPS)))
    v = None if value in (None, "") else R._d(value)
    if value not in (None, "") and (v is None or v < 0):
        raise QuoteError(say("a markup is a percent, 0 or more"))
    conn.execute("insert into quote_settings (key, value, email) values (%s, %s, %s)", (key, v, email))
    log(conn, None, email, "setting", f"{key}: {v}")
    return settings(conn)


# ---------------------------------------------------------------- history from the shop floor (42 work reports)

def history(conn, item_code: str = "", part: str = "", limit: int = 30) -> list[dict]:
    """Actual minutes per good piece by item and operation, from the work reports (voided ones left out); the
    item asked for first, then items whose name or code shares a word with the part. Lots with a report that has no
    time are left out (unknown, not zero)."""
    words = {w.lower() for w in _WORD.findall(f"{item_code} {part}")}
    rows = conn.execute(
        "select w.item_code, w.operation, w.lot_no, sum(w.qty_good) as good, sum(w.minutes) as minutes, "
        "bool_and(w.minutes is not null) as timed, coalesce(max(d.data->>'item_name'), '') as item_name "
        "from work_reports w left join erp_docs d on d.doctype = 'Item' and d.name = w.item_code "
        "where w.voids is null and not exists (select 1 from work_reports v where v.voids = w.id) "
        "group by w.item_code, w.operation, w.lot_no").fetchall()
    agg: dict[tuple, dict] = {}
    for r in rows:
        if not r["timed"] or not r["good"]:
            continue
        name = f"{r['item_code']} {r['item_name']}".lower()
        same = r["item_code"] == item_code
        if not same and not any(w in name for w in words):
            continue
        a = agg.setdefault((r["item_code"], r["operation"]), {"item_code": r["item_code"], "item_name": r["item_name"],
                                                              "operation": r["operation"], "good": Decimal(0),
                                                              "minutes": Decimal(0), "lots": 0, "same": same})
        a["good"] += r["good"]
        a["minutes"] += r["minutes"]
        a["lots"] += 1
    out = [{**{k: v for k, v in a.items() if k not in ("good", "minutes")}, "good": float(a["good"]),
            "min_per_piece": round(float(a["minutes"] / a["good"]), 3),
            "ref": f"history:{a['item_code']}/{a['operation']}"} for a in agg.values()]
    return sorted(out, key=lambda x: (not x["same"], x["item_code"], x["operation"]))[:limit]


# ---------------------------------------------------------------- estimates

def get(conn, eid: int) -> dict:
    r = conn.execute("select * from quote_estimates where id = %s", (eid,)).fetchone()
    if r is None:
        raise KeyError(eid)
    return r


def _text(v, limit: int = 200) -> str:
    return str(v or "").strip()[:limit]


def _lines(raw, kind: str, old: list[dict], refs: set[str]) -> list[dict]:
    """Lines as a person saved them: a line changed by the person becomes theirs; an AI line kept as it was keeps
    its source and whether its basis was found."""
    if raw is None:
        return old
    if not isinstance(raw, list) or len(raw) > MAX_LINES:
        raise QuoteError(say("at most {n} lines", n=MAX_LINES))
    fields = {"operations": ("name", "work_center", "setup_min", "run_min"),
              "materials": ("name", "item_code", "qty_per_piece", "unit", "unit_cost"),
              "outside": ("name", "vendor", "cost_per_piece")}[kind]
    out = []
    for x in raw:
        if not isinstance(x, dict):
            raise QuoteError(say("each line is a row"))
        y = {f: x.get(f) for f in fields}
        for f in fields:
            if f in ("setup_min", "run_min", "qty_per_piece", "unit_cost", "cost_per_piece"):
                if y[f] not in (None, "") and (R._d(y[f]) is None or R._d(y[f]) < 0):
                    raise QuoteError(say("{name}: {field} is a number, 0 or more", name=y.get("name") or "?",
                                         field=f))
                y[f] = None if y[f] in (None, "") else float(R._d(y[f]))
            else:
                y[f] = _text(y[f], 120)
        y["basis"] = _text(x.get("basis"), 300)
        same = next((o for o in old if {f: o.get(f) for f in fields} == {f: y[f] for f in fields}
                     and o.get("basis") == y["basis"]), None)
        if same is not None and same.get("source") == "ai":
            y.update(source="ai", basis_ok=same.get("basis_ok", False), ref=same.get("ref"))
        else:
            y.update(source="person", basis_ok=True, ref=x.get("ref") if x.get("ref") in refs else None)
            if not y["basis"]:
                y["basis"] = say("entered by a person")
        out.append(y)
    return out


def create(conn, email: str, d: dict) -> dict:
    part = _text(d.get("part"))
    if not part:
        raise QuoteError(say("say what the part is"))
    with conn.transaction():
        name = Q._next_name(conn, "quote_estimates", "EST")
        e = conn.execute("insert into quote_estimates (name, customer, item_code, part, quantities, note, created_by) "
                         "values (%s, %s, %s, %s, %s, %s, %s) returning *",
                         (name, _text(d.get("customer"), 140), _text(d.get("item_code"), 140), part,
                          _qtys(d.get("quantities") or []), _text(d.get("note"), 2000), email)).fetchone()
        log(conn, e["id"], email, "created")
    return e


def _qtys(raw) -> list[int]:
    try:
        qs = sorted({int(q) for q in raw})
    except (TypeError, ValueError) as exc:
        raise QuoteError(say("quantities: whole numbers, at least 1")) from exc
    if any(q < 1 for q in qs) or len(qs) > 8:
        raise QuoteError(say("quantities: whole numbers, at least 1"))
    return qs


def update(conn, email: str, eid: int, d: dict) -> dict:
    e = get(conn, eid)
    if e["status"] != "draft":
        raise QuoteError(say("{name} is confirmed: it is kept as it is", name=e["name"]))
    refs = {h["ref"] for h in history(conn, e["item_code"], e["part"])} | {f"rate:{k}" for k in rates(conn)}
    vals = {"customer": _text(d.get("customer", e["customer"]), 140),
            "item_code": _text(d.get("item_code", e["item_code"]), 140),
            "part": _text(d.get("part", e["part"])) or e["part"],
            "quantities": _qtys(d["quantities"]) if "quantities" in d else e["quantities"],
            "note": _text(d.get("note", e["note"]), 2000)}
    lines = {k: _lines(d.get(k), k, e[k], refs) for k in ("operations", "materials", "outside")}
    with conn.transaction():
        e = conn.execute("update quote_estimates set customer = %(customer)s, item_code = %(item_code)s, part = "
                         "%(part)s, quantities = %(quantities)s, note = %(note)s, operations = %(operations)s, "
                         "materials = %(materials)s, outside = %(outside)s, updated_at = now() where id = %(id)s "
                         "returning *", {**vals, **{k: Jsonb(v) for k, v in lines.items()}, "id": eid}).fetchone()
        log(conn, eid, email, "changed")
    return e


def set_lines_from_ai(conn, eid: int, lines: dict, run_id: int) -> dict:
    with conn.transaction():
        return conn.execute("update quote_estimates set operations = %s, materials = %s, outside = %s, ai_runs = "
                            "array_append(ai_runs, %s), updated_at = now() where id = %s and status = 'draft' "
                            "returning *", (Jsonb(lines["operations"]), Jsonb(lines["materials"]),
                                            Jsonb(lines["outside"]), run_id, eid)).fetchone()


def prices(conn, e: dict) -> list[dict]:
    rt, st = rates(conn), settings(conn)
    return [R.cost(e, rt, st, q) for q in e["quantities"]]


def fingerprint(e: dict, priced: list[dict]) -> str:
    keep = {k: e[k] for k in ("customer", "item_code", "part", "quantities", "operations", "materials", "outside")}
    return hashlib.sha256(json.dumps({"e": keep, "p": priced}, sort_keys=True, default=str).encode()).hexdigest()


def confirm(conn, user: dict, eid: int) -> dict:
    e = get(conn, eid)
    if e["status"] != "draft":
        raise QuoteError(say("{name} is confirmed: it is kept as it is", name=e["name"]))
    errs = R.check(e)
    pr = prices(conn, e)
    errs += [say("{qty} pieces: not priced, missing: {list}", qty=p["qty"], list=", ".join(p["unknown"]))
             for p in pr if p["price"] is None]
    if errs:
        raise QuoteError(Q.join(errs, "; "))
    with conn.transaction():
        e = conn.execute("update quote_estimates set status = 'confirmed', priced = %s, fingerprint = %s, "
                         "confirmed_by = %s, confirmed_at = now() where id = %s returning *",
                         (Jsonb(pr), fingerprint(e, pr), user["email"], eid)).fetchone()
        log(conn, eid, user["email"], "confirmed")
    return e


def mark(conn, email: str, eid: int, status: str, note: str = "") -> dict:
    e = get(conn, eid)
    allowed = {"won": ("confirmed",), "lost": ("confirmed",), "void": ("draft", "confirmed")}
    if status not in allowed or e["status"] not in allowed[status]:
        raise QuoteError(say("{name} is {status}", name=e["name"], status=e["status"]))
    if status in ("lost", "void") and not (note or "").strip():
        raise QuoteError(say("say why"))
    e = conn.execute("update quote_estimates set status = %s, updated_at = now() where id = %s returning *",
                     (status, eid)).fetchone()
    log(conn, eid, email, status, note)
    return e


def _priced(e: dict, qty: int) -> dict:
    p = next((x for x in e["priced"] or [] if x["qty"] == qty), None)
    if p is None:
        raise QuoteError(say("{qty} is not one of the estimate's quantities", qty=qty))
    return p


def draft_quotation(conn, user: dict, eid: int, qty: int) -> dict:
    e = get(conn, eid)
    if e["status"] not in ("confirmed", "won"):
        raise QuoteError(say("confirm the estimate first"))
    if e["quotation_draft"]:
        raise QuoteError(say("already drafted: draft #{n}", n=e["quotation_draft"]))
    if not e["customer"] or not e["item_code"]:
        raise QuoteError(say("an ERPNext quotation needs the customer and the item code"))
    p = _priced(e, qty)
    d = D.propose(conn, user, "Quotation", {"quotation_to": "Customer", "party_name": e["customer"], "items": [
        {"item_code": e["item_code"], "qty": qty, "rate": p["unit_price"]}]},
        summary=say("{name}: {qty} x {item} at {price} each", name=e["name"], qty=qty, item=e["item_code"],
                    price=p["unit_price"]))
    conn.execute("update quote_estimates set quotation_draft = %s where id = %s", (d["id"], eid))
    log(conn, eid, user["email"], "quotation drafted", f"draft #{d['id']}")
    return d


def draft_work_order(conn, user: dict, eid: int, qty: int) -> dict:
    e = get(conn, eid)
    if e["status"] != "won":
        raise QuoteError(say("mark the estimate won first"))
    if e["work_order_draft"]:
        raise QuoteError(say("already drafted: draft #{n}", n=e["work_order_draft"]))
    if not e["item_code"]:
        raise QuoteError(say("an ERPNext work order needs the item code"))
    _priced(e, qty)
    d = D.propose(conn, user, "Work Order", {"production_item": e["item_code"], "qty": qty},
                  summary=say("{name}: make {qty} x {item}", name=e["name"], qty=qty, item=e["item_code"]))
    conn.execute("update quote_estimates set work_order_draft = %s where id = %s", (d["id"], eid))
    log(conn, eid, user["email"], "work order drafted", f"draft #{d['id']}")
    return d


def view(conn, eid: int) -> dict:
    e = get(conn, eid)
    return _iso(e) | {"prices": e["priced"] if e["status"] != "draft" else prices(conn, e),
                      "rates": rates(conn), "settings": settings(conn),
                      "history": history(conn, e["item_code"], e["part"]), "problems": R.check(e),
                      "log": [_iso(r) for r in conn.execute("select * from quote_log where estimate_id = %s "
                                                            "order by id", (eid,))]}


def listing(conn) -> list[dict]:
    return [_iso(r) for r in conn.execute("select id, name, customer, item_code, part, quantities, status, created_by, "
                                          "created_at from quote_estimates order by id desc limit 200")]
