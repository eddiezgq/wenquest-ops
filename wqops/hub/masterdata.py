"""Items, suppliers and customers kept in the hub when 问渠质量 is installed without ERPNext (ADR-0039 §2; #145).

They go in as the same documents the ERPNext sync records (erp_docs / erp_events, marked ``wqo_local``), so every
page that reads items, suppliers and customers works the same with or without ERPNext, and the ops hub objects can
still be rebuilt from the events. When ERPNext is installed it owns these records and this module refuses to write.
Adding ERPNext later moves them over (ADR-0039 §2; the migration step is issue #147/#148 work).
"""

from __future__ import annotations

import datetime as dt
import re

from wqops.hub import sync as Y
from wqops.i18n import say

# doctype -> (the key field people type, the name field, extra fields people may give, defaults ERPNext would use)
TYPES: dict[str, dict] = {
    "Item": {"name_field": "item_name", "extra": {"uom": "stock_uom", "group": "item_group",
                                                 "description": "description"},
             "defaults": {"stock_uom": "Nos", "is_stock_item": 1}},
    "Supplier": {"name_field": "supplier_name", "extra": {"group": "supplier_group"}, "defaults": {}},
    "Customer": {"name_field": "customer_name", "extra": {"group": "customer_group"}, "defaults": {}},
}
MAX_ROWS = 2000
_BAD = re.compile(r"[\x00-\x1f\x7f]")


class MasterDataError(ValueError):
    pass


def _text(v, what: str, *, limit: int = 140, required: bool = False) -> str | None:
    s = str(v).strip() if v is not None else ""
    if not s:
        if required:
            raise MasterDataError(say("{what} is missing", what=what))
        return None
    if _BAD.search(s):
        raise MasterDataError(say("{what} has a control character", what=what))
    if len(s) > limit:
        raise MasterDataError(say("{what} is longer than {n} characters", what=what, n=limit))
    return s


def _desc(v) -> str | None:
    """A longer text, several lines (an item description); no other control characters."""
    t = str(v or "").strip()
    if len(t) > 4000 or any(ord(c) < 32 and c not in "\n\t" for c in t):
        raise MasterDataError(say("the description is longer than 4000 characters or has control characters"))
    return t or None


def _doctype(t: str) -> str:
    for k in TYPES:
        if k.lower() == str(t).lower():
            return k
    raise MasterDataError(say("unknown record type {t}: use item, supplier or customer", t=t))


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M:%S.%f")


def _current(conn, doctype: str, code: str) -> dict | None:
    r = conn.execute("select data, deleted from erp_docs where doctype = %s and name = %s", (doctype, code)).fetchone()
    return dict(r["data"]) if r and not r["deleted"] else None


def build(conn, doctype: str, row: dict, email: str) -> dict:
    """The document for one row: ``code`` (required), ``name``, and for items ``uom`` and ``group``."""
    spec = TYPES[doctype]
    code = _text(row.get("code"), say("the code"), required=True)
    have = _current(conn, doctype, code)
    if have is not None and not have.get("wqo_local"):
        raise MasterDataError(say("{code} came from ERPNext; change it there", code=code))
    doc = dict(have or {})
    doc.update({"name": code, "wqo_local": 1, "wqo_by": email})
    for k, v in spec["defaults"].items():
        doc.setdefault(k, v)
    name = _text(row.get("name"), say("the name"))
    doc[spec["name_field"]] = name or doc.get(spec["name_field"]) or code
    for key, field in spec["extra"].items():
        v = _desc(row.get(key)) if key == "description" else _text(row.get(key), key, limit=60)
        if v:
            doc[field] = v
    if "disabled" in row:
        doc["disabled"] = 1 if row["disabled"] in (True, 1, "1", "true", "yes") else 0
    doc.setdefault("disabled", 0)
    doc["modified"] = _now()
    return doc


def save(conn, doctype: str, rows: list[dict], email: str) -> dict:
    """Add or change records; all rows or none. Returns how many were created, changed and left as they were."""
    doctype = _doctype(doctype)
    if not isinstance(rows, list) or not rows:
        raise MasterDataError(say("no rows"))
    if len(rows) > MAX_ROWS:
        raise MasterDataError(say("at most {n} rows at a time", n=MAX_ROWS))
    out = {"created": 0, "updated": 0, "unchanged": 0}
    seen: set[str] = set()
    with conn.transaction():
        for i, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                raise MasterDataError(say("row {i}: not a record", i=i))
            try:
                doc = build(conn, doctype, row, email)
            except MasterDataError as exc:
                raise MasterDataError(say("row {i}: {exc}", i=i, exc=exc)) from exc
            if doc["name"] in seen:
                raise MasterDataError(say("row {i}: {code} is given twice", i=i, code=doc["name"]))
            seen.add(doc["name"])
            before = _current(conn, doctype, doc["name"])
            if before is not None and {k: v for k, v in before.items() if k not in ("modified", "wqo_by")} == \
                    {k: v for k, v in doc.items() if k not in ("modified", "wqo_by")}:
                out["unchanged"] += 1
                continue
            kind = Y.record(conn, None, doctype, doc)
            out["created" if kind == "created" else "updated"] += 1
    return out


def listing(conn, doctype: str) -> list[dict]:
    doctype = _doctype(doctype)
    spec = TYPES[doctype]
    rows = conn.execute("select name, data from erp_docs where doctype = %s and not deleted order by name",
                        (doctype,)).fetchall()
    out = []
    for r in rows:
        d = r["data"]
        one = {"code": r["name"], "name": d.get(spec["name_field"]) or r["name"], "disabled": bool(d.get("disabled")),
               "local": bool(d.get("wqo_local"))}
        for key, field in spec["extra"].items():
            if d.get(field):
                one[key] = d[field]
        out.append(one)
    return out
