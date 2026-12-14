"""What our own other systems send, ADR-0041 step 41d. Both wait in the "from machines" inbox; a person accepts with
their password, and only then is anything written.

Training (scope training:send), from the learning platform (WenQuest Learn, Moodle) when someone completes a course:

    {"person": "lee@demo.example", "name": "Lee Warehouse", "course": "Receiving inspection basics",
     "course_id": "WQ-QA-101", "completed_on": "2026-12-10", "grade": 92, "valid_until": "2028-12-10",
     "certificate": "https://learn.example.com/cert/123"}

Accepted, it becomes an entry of the training register: the person, the course as the topic, the date, "competent",
the learning platform as the trainer, the date it is valid until; signed at once when the register is signed.

Purchased part (scope parts:send), from the parts library (freecad-ai-parts): one component record as the library
keeps it (``schema/component.schema.json``: id, category, vendor, model, params with their sources). Accepted with the
item code the person chooses, it becomes an item named "<vendor> <model>" with the sourced parameters in its
description, and its vendor a supplier when not known yet. Without ERPNext they are written in the hub; with ERPNext
they become drafts a buyer confirms. Parameters are taken as the library has them (value, unit in the field name,
source); nothing is added or estimated.
"""

from __future__ import annotations

import datetime as dt
import re

from wqops.hub import drafts as D
from wqops.hub import masterdata as MD
from wqops.hub import modules as MOD
from wqops.i18n import say

MAX_PARAMS = 40
_UNIT = re.compile(r"_(mm|nm|rpm|kg|kg_m2|w|v|a|n|m_s|arcmin|pct|deg|s|ms|hz|bar|mpa|um)$")


class IntakeError(ValueError):
    pass


def _s(v, what: str, limit: int = 200, required: bool = True) -> str:
    t = str(v or "").strip()
    if required and not t:
        raise IntakeError(say("{what} is needed", what=what))
    if len(t) > limit or any(ord(c) < 32 for c in t):
        raise IntakeError(say("{what} is too long or has control characters", what=what))
    return t


def _date(v, what: str, required: bool = True) -> str | None:
    if v in (None, "") and not required:
        return None
    try:
        return dt.date.fromisoformat(str(v)).isoformat()
    except ValueError as exc:
        raise IntakeError(say("{what} is a date (YYYY-MM-DD)", what=what)) from exc


def check_training(d: dict) -> tuple[str, dict]:
    if not isinstance(d, dict):
        raise IntakeError(say("send a JSON object"))
    out = {"person": _s(d.get("person"), "person").lower(), "name": _s(d.get("name"), "name", required=False),
           "course": _s(d.get("course"), "course"), "course_id": _s(d.get("course_id"), "course_id", 60, False),
           "completed_on": _date(d.get("completed_on"), "completed_on"),
           "valid_until": _date(d.get("valid_until"), "valid_until", required=False),
           "certificate": _s(d.get("certificate"), "certificate", 500, False)}
    if d.get("grade") not in (None, ""):
        try:
            out["grade"] = float(d["grade"])
        except (TypeError, ValueError) as exc:
            raise IntakeError(say("grade is a number")) from exc
    if out["valid_until"] and out["valid_until"] < out["completed_on"]:
        raise IntakeError(say("valid_until is before completed_on"))
    return out["person"], {k: v for k, v in out.items() if v not in (None, "")}


def _params(params) -> list[dict]:
    """The parameters with a value, as the library has them: name, value, condition, source document and page."""
    out = []
    for k, p in (params or {}).items() if isinstance(params, dict) else []:
        if not isinstance(p, dict) or p.get("value") in (None, "") or isinstance(p.get("value"), (dict, list)):
            continue
        src = p.get("source") if isinstance(p.get("source"), dict) else {}
        out.append({"name": str(k)[:80], "value": p["value"], "condition": str(p.get("condition") or "")[:120],
                    "source": str(src.get("doc") or "")[:120], "page": src.get("page"),
                    "reviewed": bool(p.get("reviewed"))})
    return out[:MAX_PARAMS]


def check_part(d: dict) -> tuple[str, dict]:
    if not isinstance(d, dict):
        raise IntakeError(say("send a JSON object"))
    cid = _s(d.get("id"), "id", 200)
    out = {"id": cid, "category": _s(d.get("category"), "category", 60), "vendor": _s(d.get("vendor"), "vendor"),
           "model": _s(d.get("model"), "model", 140), "series": _s(d.get("series"), "series", 140, False),
           "status": _s(d.get("status"), "status", 40, False), "license": _s(d.get("license"), "license", 40, False),
           "params": _params(d.get("params"))}
    return cid, {k: v for k, v in out.items() if v not in (None, "")}


def describe_part(p: dict) -> str:
    """The item description: category, then each parameter as the library has it, with its source."""
    lines = [f"{p['vendor']} {p['model']} ({p['category'].replace('_', ' ')})"]
    for x in p.get("params", []):
        unit = _UNIT.search(x["name"])
        name = x["name"][: unit.start()] if unit else x["name"]
        txt = f"{name.replace('_', ' ')}: {x['value']}{' ' + unit.group(1).replace('_', '·') if unit else ''}"
        if x["condition"]:
            txt += f" ({x['condition']})"
        if x["source"]:
            txt += f" [{x['source']}{', p. ' + str(x['page']) if x.get('page') else ''}]"
        lines.append(txt)
    lines.append(say("From the parts library ({id})", id=p["id"]))
    return "\n".join(lines)


def view(conn, kind: str, p: dict) -> dict:
    """What accepting would do, and what stops it."""
    blocks: list[str] = []
    if kind == "training":
        known = conn.execute("select name from users where email = %s", (p["person"],)).fetchone()
        return {"target_status": "ready", "replaces": [], "blocks": blocks,
                "will": say("a training record: {person}, {course}, {date}", person=p.get("name") or p["person"],
                            course=p["course"], date=p["completed_on"]),
                "note": "" if known else say("{person} has no account here; the record names them as sent",
                                             person=p["person"])}
    sup = conn.execute("select 1 from erp_docs where doctype = 'Supplier' and not deleted and "
                       "(lower(name) = lower(%s) or lower(data->>'supplier_name') = lower(%s))",
                       (p["vendor"], p["vendor"])).fetchone()
    same = conn.execute("select name from erp_docs where doctype = 'Item' and not deleted and "
                        "lower(data->>'item_name') = lower(%s)", (f"{p['vendor']} {p['model']}",)).fetchone()
    if same:
        blocks.append(say("item {code} is already {name}", code=same["name"], name=f"{p['vendor']} {p['model']}"))
    return {"target_status": "ready", "replaces": [], "blocks": blocks, "description": describe_part(p),
            "supplier_known": bool(sup), "erp": MOD.has("erp"),
            "will": say("an item and its supplier as drafts for a buyer to confirm") if MOD.has("erp")
            else say("an item, and its vendor as a supplier when new")}


def accept(conn, user: dict, kind: str, p: dict, choices: dict | None) -> str:
    """Write what was sent, as the person who accepts it. Returns what was written."""
    from wqops.hub.system import registers as RG  # noqa: PLC0415

    if kind == "training":
        vals = {"person": p.get("name") or p["person"], "topic": p["course"], "trained_on": p["completed_on"],
                "result": "competent", "trainer": say("Learning platform") + (f" ({p['course_id']})"
                                                                              if p.get("course_id") else "")}
        if p.get("valid_until"):
            vals["valid_until"] = p["valid_until"]
        try:
            e = RG.create(conn, user["email"], "training", vals,
                          note=say("from the learning platform") + (f": {p['certificate']}" if p.get("certificate")
                                                                    else ""))
        except RG.RegisterError as exc:
            raise IntakeError(str(exc)) from exc
        return say("training record {id}", id=e["id"])
    c = choices or {}
    code = _s(c.get("item_code") or p["model"], "item code", 140)
    uom = _s(c.get("uom") or "Nos", "unit", 20)
    name = f"{p['vendor']} {p['model']}"[:140]
    desc = describe_part(p)
    if MOD.has("erp"):
        out = []
        try:
            d = D.propose(conn, user, "Item", {"item_code": code, "item_name": name, "stock_uom": uom,
                                               "description": desc, "is_stock_item": 1},
                          summary=say("purchased part from the parts library: {name}", name=name))
            out.append(say("item draft {id}", id=d["id"]))
            if not view(conn, "part", p)["supplier_known"]:
                s = D.propose(conn, user, "Supplier", {"supplier_name": p["vendor"]},
                              summary=say("vendor of {name}", name=name))
                out.append(say("supplier draft {id}", id=s["id"]))
        except D.DraftError as exc:
            raise IntakeError(str(exc)) from exc
        return ", ".join(out)
    try:
        MD.save(conn, "Item", [{"code": code, "name": name, "uom": uom, "description": desc}], user["email"])
        made = [say("item {code}", code=code)]
        if not view(conn, "part", p)["supplier_known"]:
            MD.save(conn, "Supplier", [{"code": p["vendor"], "name": p["vendor"]}], user["email"])
            made.append(say("supplier {name}", name=p["vendor"]))
    except MD.MasterDataError as exc:
        raise IntakeError(str(exc)) from exc
    return ", ".join(made)
