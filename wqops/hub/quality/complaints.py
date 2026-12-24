"""Complaints, step 17e (ADR-0017; dee-qms PLAN-COMPLAINT).

A complaint is recorded, investigated (or, with an approved reason, not), assessed for reporting by someone other
than its owner who answers three questions and decides, signed (WenQuest Ops only shows the deadline and asks the
questions; it never decides), reported by a person outside WenQuest Ops with the reference entered here, answered,
and closed with a signature by someone other than the owner. A nonconformance report or a corrective action can be
opened from it. Nothing is deleted; a duplicate or something that is not a complaint is cancelled with a reason.

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import datetime as dt

from psycopg.types.json import Jsonb

from wqops import i18n as I18N
from wqops.hub import accounts as A
from wqops.hub.quality import complaint_rules as CR
from wqops.hub.quality import records as Q
from wqops.i18n import say

SOURCES = ("customer", "distributor", "field", "other")
YNU = ("yes", "no", "unknown")
EDITABLE = {"received_on", "aware_on", "source", "customer", "contact", "item_code", "lot_no", "quantity",
            "description", "injury", "malfunction", "owner", "root_cause", "investigation", "response", "report_ref",
            "reported_on", "risk_severity", "risk_likelihood", "no_capa_reason", "reports"}
REQUIRED = ("received_on", "aware_on", "customer", "description")
TRACED = {"owner", "report_ref", "reported_on", "responded_on", "risk_level"}  # old and new values are logged
BEFORE_ASSESSMENT = {"received_on", "aware_on", "description", "injury", "malfunction", "item_code", "root_cause",
                     "investigation", "risk_severity", "risk_likelihood"}


class ComplaintError(ValueError):
    pass


FIELD_NAMES = {"received_on": "field::received on", "aware_on": "field::aware on", "reported_on": "field::reported on",
               "injury": "field::injury", "malfunction": "field::malfunction", "customer": "field::customer",
               "description": "field::description"}


def _field(k: str) -> str:
    """A field's name inside a message, in the reader's language."""
    return say(FIELD_NAMES[k]) if k in FIELD_NAMES else k.replace("_", " ")


def _join(items: list[str], sep: str = "; ") -> str:
    """A list inside a sentence, with the separator of the reader's language."""
    if I18N.current() == "zh":
        sep = {", ": "、", "; ": "；"}.get(sep, sep)
    return sep.join(items)


def _iso(row: dict) -> dict:
    return {k: (float(v) if k == "quantity" and v is not None else v.isoformat() if hasattr(v, "isoformat") else v)
            for k, v in row.items()}


def log(conn, cid: int, email: str | None, action: str, note: str = "") -> None:
    conn.execute("insert into complaint_log (complaint_id, email, action, note) values (%s, %s, %s, %s)",
                 (cid, email, action, (note or "")[:2000]))


def history(conn, cid: int) -> list[dict]:
    return [_iso(r) for r in conn.execute("select at, email, action, note from complaint_log where complaint_id = %s "
                                          "order by id", (cid,)).fetchall()]


def get(conn, cid: int) -> dict:
    row = conn.execute("select * from complaints where id = %s", (cid,)).fetchone()
    if row is None:
        raise KeyError(cid)
    return row


def settings(conn) -> dict:
    """The company's risk table, whether to ask if the product is legally a medical device, and who reports go to."""
    r = conn.execute("select risk, ask_device, recipients, set_by, set_at from complaint_settings").fetchone()
    return {**r, "set_at": r["set_at"].isoformat()} if r else {"risk": None, "ask_device": False, "recipients": [],
                                                              "set_by": None, "set_at": None}


def set_settings(conn, email: str, risk, ask_device, recipients) -> dict:
    if risk is not None:
        errs = CR.check_risk(risk)
        if errs:
            raise ComplaintError(errs[0])
        named = [{"name": str(x["name"]).strip()[:60], "text": str(x.get("text") or "").strip()[:600]}
                 for x in risk["severity"]], [{"name": str(x["name"]).strip()[:60],
                                               "text": str(x.get("text") or "").strip()[:600]}
                                              for x in risk["likelihood"]]
        risk = {"severity": named[0], "likelihood": named[1], "cells": risk["cells"],
                "levels": [{"name": str(x["name"]).strip()[:60], "rule": x["rule"]} for x in risk["levels"]]}
    if type(ask_device) is not bool:
        raise ComplaintError(say("say whether to ask if the product is legally a medical device"))
    if not isinstance(recipients, list) or len(recipients) > 6 or not all(isinstance(x, str) for x in recipients):
        raise ComplaintError(say("reports go to at most 6 recipients, each with a name"))
    names = [x.strip()[:80] for x in recipients if x.strip()]
    if len({x.lower() for x in names}) != len(names):
        raise ComplaintError(say("a recipient is there twice"))
    with conn.transaction():
        conn.execute("insert into complaint_settings (risk, ask_device, recipients, set_by) values (%s, %s, %s, %s) on "
                     "conflict (only_one) do update set risk = excluded.risk, ask_device = excluded.ask_device, "
                     "recipients = excluded.recipients, set_by = excluded.set_by, set_at = now()",
                     (Jsonb(risk) if risk else None, ask_device, Jsonb(names), email))
        A.event(conn, email, "complaint_settings_saved", f"{len(risk['levels']) if risk else 0} risk levels, "
                                                         f"{len(names)} recipients")
    return settings(conn)


def _reports(v, c: dict, today: dt.date) -> dict:
    """Each recipient's reference and day, as a person entered them; only those the report goes to."""
    if not isinstance(v, dict) or not all(isinstance(x, dict) for x in v.values()):
        raise ComplaintError(say("a report has a reference and a day for each recipient"))
    if set(v) - set(c["report_to"]):
        raise ComplaintError(say("this complaint is not reported to {who}",
                                 who=sorted(set(v) - set(c["report_to"]))[0]))
    out = {}
    for who, x in v.items():
        on = _day(x.get("on"), _field("reported_on"))
        if on and on > today:
            raise ComplaintError(say("{k} cannot be after today", k=_field("reported_on")))
        out[who] = {"ref": str(x.get("ref") or "").strip()[:200], "on": on.isoformat() if on else None}
    return out


def _day(v, what: str) -> dt.date | None:
    if v in (None, ""):
        return None
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError as exc:
        raise ComplaintError(say("{what} is a date like 2026-10-31", what=what)) from exc


def _clean(conn, data: dict, today: dt.date) -> dict:  # noqa: PLR0912 - one branch per kind of field
    out = {}
    for k, v in data.items():
        if k not in EDITABLE:
            raise ComplaintError(say("a complaint has no field {k} to change", k=repr(k)))
        if k in ("received_on", "aware_on", "reported_on"):
            out[k] = _day(v, _field(k))
            if out[k] and out[k] > today:
                raise ComplaintError(say("{k} cannot be after today", k=_field(k)))
        elif k == "source":
            if v not in SOURCES:
                raise ComplaintError(say("the source is customer, distributor, field or other"))
            out[k] = v
        elif k in ("injury", "malfunction"):
            if v not in YNU:
                raise ComplaintError(say("{k}: yes, no or unknown", k=_field(k)))
            out[k] = v
        elif k == "quantity":
            if v in (None, ""):
                out[k] = None
            else:
                try:
                    q = float(v)
                except (TypeError, ValueError) as exc:
                    raise ComplaintError(say("the quantity is a number")) from exc
                if not q > 0:
                    raise ComplaintError(say("the quantity is above 0"))
                out[k] = q
        elif k in ("risk_severity", "risk_likelihood"):
            if v in (None, ""):
                out[k] = None
            elif not str(v).isdigit() or not 1 <= int(v) <= 6:
                raise ComplaintError(say("choose the severity and the likelihood from the company's table"))
            else:
                out[k] = int(v)
        elif k == "reports":
            out[k] = v                                  # checked in update(), against who the report goes to
        elif k == "owner":
            o = str(v or "").strip().lower() or None
            if o and not conn.execute("select 1 from users where email = %s and active", (o,)).fetchone():
                raise ComplaintError(say("{o} is not a person in the company", o=o))
            out[k] = o
        else:
            out[k] = str(v or "").strip()[:4000] or ("" if k != "item_code" else None)
    return out


def create(conn, email: str, data: dict, *, today: dt.date) -> dict:
    d = _clean(conn, {k: v for k, v in data.items() if k not in ("reports", "risk_severity", "risk_likelihood")}, today)
    for need, what in (("received_on", say("the day it was received")), ("customer", say("the customer")),
                       ("description", say("what happened"))):
        if not d.get(need):
            raise ComplaintError(say("give {what}", what=what))
    d.setdefault("aware_on", d["received_on"])
    if d["aware_on"] is None:
        d["aware_on"] = d["received_on"]
    if d["aware_on"] > d["received_on"]:
        raise ComplaintError(say("the company knew of it on or before the day it was received"))
    with conn.transaction():
        name = Q._next_name(conn, "complaints", "CMP")
        cols = ["name", "created_by", *d]
        row = conn.execute(f"insert into complaints ({', '.join(cols)}) values "  # noqa: S608 - fixed column names
                           f"({', '.join(['%s'] * len(cols))}) returning *", [name, email, *d.values()]).fetchone()
        log(conn, row["id"], email, say("received"),
            say("from {customer} on {day}", customer=row["customer"], day=row["received_on"]))
    return row


def _derived(conn, c: dict, d: dict, today: dt.date) -> None:
    """What follows from the change: the report as a whole from its recipients, the level from the table."""
    if c["report_to"] and set(d) & {"report_ref", "reported_on"}:
        raise ComplaintError(say("enter the report under each recipient"))
    if "reports" in d:
        d["reports"] = {**c["reports"], **_reports(d["reports"], c, today)}
        done = {**c, "reports": d["reports"]}
        every = bool(c["report_to"]) and all(CR.reported(done, r) for r in c["report_to"])
        d["report_ref"] = "; ".join(f"{r}: {d['reports'][r]['ref']}" for r in c["report_to"]) if every else ""
        d["reported_on"] = dt.date.fromisoformat(max(d["reports"][r]["on"] for r in c["report_to"])) if every else None
    if {"risk_severity", "risk_likelihood"} & set(d):
        r = CR.risk(settings(conn)["risk"], d.get("risk_severity", c["risk_severity"]),
                    d.get("risk_likelihood", c["risk_likelihood"]))
        d["risk_level"], d["risk_rule"] = (r["level"], r["rule"]) if r else (None, None)


def update(conn, user: dict, cid: int, data: dict, *, today: dt.date) -> dict:
    """Change details while the complaint is open; what the reporting decision rests on is fixed once assessed;
    the owner changes, once the investigation has started, only by someone who configures the quality system."""
    from wqops.hub import permissions as P  # noqa: PLC0415 - permissions are a plain table

    c = get(conn, cid)
    if c["status"] in ("closed", "cancelled"):
        raise ComplaintError(say("the complaint is {status}", status=c['status']))
    d = _clean(conn, data, today)
    for k in REQUIRED:
        if k in d and d[k] in (None, ""):
            raise ComplaintError(say("{k} cannot be emptied", k=_field(k)))
    if (d.get("aware_on") or c["aware_on"]) > (d.get("received_on") or c["received_on"]):
        raise ComplaintError(say("the company knew of it on or before the day it was received"))
    if c["status"] == "assessed" and set(d) & (BEFORE_ASSESSMENT | {"owner"}):
        raise ComplaintError(say("the complaint is assessed: what the decision rests on, and its owner, are fixed"))
    _derived(conn, c, d, today)
    d = {k: v for k, v in d.items() if v != c[k]}
    if "owner" in d and c["status"] != "new":
        if not P.allows(user["roles"], "qms:configure"):
            raise PermissionError(say("once the investigation has started, Quality changes the owner"))
        if user["email"] == c["owner"]:
            raise PermissionError(say("someone other than the owner reassigns it"))
    if "response" in d:
        d["responded_on"] = today if d["response"] else None
    if not d:
        return c
    with conn.transaction():
        row = conn.execute("update complaints set " + ", ".join(f"{k} = %({k})s" for k in d)  # noqa: S608
                           + ", updated_at = now() where id = %(id)s and status = %(st)s returning *",
                           {**d, **({"reports": Jsonb(d["reports"])} if "reports" in d else {}), "id": cid,
                            "st": c["status"]}).fetchone()
        if row is None:
            raise ComplaintError(say("the complaint changed meanwhile: open it again"))
        log(conn, cid, user["email"], say("changed"), "; ".join(
            f"{k}: {c[k] or '-'} -> {d[k] or '-'}" if k in TRACED else k for k in sorted(d)))
    return row


def start(conn, email: str, cid: int) -> dict:
    c = get(conn, cid)
    if c["status"] != "new":
        raise ComplaintError(say("the complaint is {status}", status=c['status']))
    missing = CR.to_investigate(c)
    if missing:
        raise ComplaintError(say("still needed: {list}", list=_join(missing, ", ")))
    with conn.transaction():
        row = conn.execute("update complaints set status = 'investigation', updated_at = now() where id = %s and "
                           "status = 'new' returning *", (cid,)).fetchone()
        log(conn, cid, email, say("investigation started"), say("owner {owner}", owner=c["owner"]))
    return row


def no_investigation(conn, email: str, cid: int, reason: str) -> dict:
    """Quality approves not investigating, with the reason (for example, the same event was already investigated)."""
    c = get(conn, cid)
    if c["status"] != "investigation":
        raise ComplaintError(say("only a complaint under investigation"))
    if not reason.strip():
        raise ComplaintError(say("give the reason"))
    if email == c["owner"]:
        raise PermissionError(say("someone other than the owner approves not investigating"))
    with conn.transaction():
        row = conn.execute("update complaints set investigate = false, no_investigation_reason = %s, "
                           "no_investigation_by = %s, updated_at = now() where id = %s and status = 'investigation' "
                           "returning *", (reason.strip()[:2000], email, cid)).fetchone()
        if row is None:
            raise ComplaintError(say("the complaint changed meanwhile: open it again"))
        log(conn, cid, email, say("no investigation"), reason.strip())
    return row


def deadlines(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("select * from complaint_deadlines order by sort, id")]


def save_deadline(conn, email: str, did: int | None, label: str, days, *, active: bool = True) -> list[dict]:
    if not label.strip() or type(days) is not int or not 1 <= days <= 365 or type(active) is not bool:
        raise ComplaintError(say("a deadline has a name and 1 to 365 days"))
    if did is None:
        conn.execute("insert into complaint_deadlines (label, days, active, sort) values (%s, %s, %s, "
                     "(select coalesce(max(sort), 0) + 1 from complaint_deadlines))", (label.strip()[:200], days,
                                                                                      active))
    elif conn.execute("update complaint_deadlines set label = %s, days = %s, active = %s where id = %s returning id",
                      (label.strip()[:200], days, active, did)).fetchone() is None:
        raise KeyError(did)
    return deadlines(conn)


def _decision(conn, c: dict, answers: dict, *, reportable, reason: str, report_to: list | None) -> tuple:
    """The answers that count, the risk from the company's table and who it is reported to; or what is missing."""
    st = settings(conn)
    a = CR.assessment(answers, reportable, reason, ask_device=st["ask_device"])
    if a["errors"]:
        raise ComplaintError(_join(a["errors"]))
    if not st["ask_device"]:
        answers = {**answers, "q_device": None}
    elif answers["q_device"] == "no":
        answers = {"q_device": "no"}
    risk = CR.risk(st["risk"], c["risk_severity"], c["risk_likelihood"])
    if st["risk"] and risk is None:
        raise ComplaintError(say("choose the severity and the likelihood from the company's table"))
    to = []
    if reportable and st["recipients"]:
        to = [r for r in st["recipients"] if r in (report_to or [])]
        if not to:
            raise ComplaintError(say("choose who it is reported to"))
    return a, answers, risk, to


def assess(conn, user: dict, cid: int, password: str, *, answers: dict, reportable, reason: str,
           deadline_id: int | None = None, report_to: list | None = None) -> dict:
    """Someone other than the owner answers the three questions and decides, signed. When a question is answered
    yes, the deadline the assessor chooses (company configuration) is counted from the day the company knew."""
    c = get(conn, cid)
    if c["status"] != "investigation":
        raise ComplaintError(say("assess a complaint under investigation"))
    if user["email"] == c["owner"]:
        raise PermissionError(say("someone other than the owner assesses it"))
    a, answers, risk, to = _decision(conn, c, answers or {}, reportable=reportable, reason=reason,
                                       report_to=report_to)
    if c["investigate"] and not c["investigation"].strip():
        raise ComplaintError(say("record the investigation's conclusion first (or have not investigating approved)"))
    dl = None
    if a["any_yes"] or reportable:
        live = [x for x in deadlines(conn) if x["active"]]
        if deadline_id is None and len(live) == 1:
            deadline_id = live[0]["id"]
        dl = next((x for x in live if x["id"] == deadline_id), None)
        if dl is None:
            raise ComplaintError(say("choose the reporting deadline that applies"))
    Q.check_signer(conn, user, password)
    with conn.transaction():
        row = conn.execute(
            "update complaints set status = 'assessed', q_harm = %s, q_malfunction = %s, q_recall = %s, "
            "reportable = %s, reportable_reason = %s, exception = %s, deadline_label = %s, deadline_days = %s, "
            "deadline_on = %s, q_device = %s, risk_level = %s, risk_rule = %s, report_to = %s, "
            "assessed_by = %s, assessed_at = now(), updated_at = now() where id = %s and "
            "status = 'investigation' and owner is distinct from assessed_by returning *",
            (answers.get("q_harm"), answers.get("q_malfunction"), answers.get("q_recall"), reportable,
             reason.strip()[:2000], a["exception"], dl["label"] if dl else None, dl["days"] if dl else None,
             c["aware_on"] + dt.timedelta(days=dl["days"]) if dl else None,
             answers["q_device"], risk["level"] if risk else None,
             risk["rule"] if risk else None, Jsonb(to), user["email"], cid)).fetchone()
        if row is None:
            raise ComplaintError(say("the complaint changed meanwhile: open it again"))
        Q._sign(conn, user, say("Reportable") if reportable else say("Not reportable"), "complaint", cid, c["name"])
        if a["exception"]:
            note = say("not reportable (a question was answered yes): {reason}", reason=reason.strip())
        elif reportable:
            note = say("reportable: {reason}", reason=reason.strip())
        else:
            note = say("not reportable: {reason}", reason=reason.strip())
        log(conn, cid, user["email"], say("assessed"), note)
    return row


def _with_capa(conn, c: dict) -> dict:
    r = conn.execute("select status from capas where id = %s", (c["capa_id"],)).fetchone() if c["capa_id"] else None
    return {**c, "capa_status": r["status"] if r else None}


def close(conn, user: dict, cid: int, password: str) -> dict:
    c = _with_capa(conn, get(conn, cid))
    missing = CR.to_close(c)
    if missing:
        raise ComplaintError(say("still needed: {list}", list=_join(missing)))
    if user["email"] == c["owner"]:
        raise PermissionError(say("someone other than the owner closes it"))
    Q.check_signer(conn, user, password)
    with conn.transaction():
        row = conn.execute("update complaints set status = 'closed', closed_by = %s, closed_at = now(), updated_at = "
                           "now() where id = %s and status = 'assessed' returning *", (user["email"], cid)).fetchone()
        if row is None:
            raise ComplaintError(say("the complaint changed meanwhile: open it again"))
        Q._sign(conn, user, say("Complaint closed"), "complaint", cid, c["name"])
        log(conn, cid, user["email"], say("closed"))
    return row


def cancel(conn, email: str, cid: int, reason: str) -> dict:
    if not reason.strip():
        raise ComplaintError(say("give the reason (a duplicate, or not a complaint)"))
    with conn.transaction():
        row = conn.execute("update complaints set status = 'cancelled', cancel_reason = %s, updated_at = now() where "
                           "id = %s and status in ('new', 'investigation') returning *",
                           (reason.strip()[:1000], cid)).fetchone()
        if row is None:
            raise ComplaintError(say("a {status} complaint cannot be cancelled (once the reporting decision is made, "
                                     "the complaint is closed)",
                                     status=get(conn, cid)['status']))
        log(conn, cid, email, say("cancelled"), reason.strip())
    return row


def open_ncr(conn, email: str, cid: int) -> dict:
    c = get(conn, cid)
    if c["ncr_id"]:
        raise ComplaintError(say("it already has a nonconformance report"))
    if c["status"] in ("closed", "cancelled"):
        raise ComplaintError(say("the complaint is {status}", status=c['status']))
    with conn.transaction():
        n = Q.create_ncr(conn, email, title=say("Complaint {name}: {customer}", name=c["name"], customer=c["customer"]),
                         description=say("From complaint {name} received {day}: {description}", name=c["name"],
                                         day=c["received_on"], description=c["description"]),
                         item_code=c["item_code"], quantity=float(c["quantity"]) if c["quantity"] else None,
                         severity="major" if c["injury"] == "yes" else "minor")
        if conn.execute("update complaints set ncr_id = %s, updated_at = now() where id = %s and ncr_id is null "
                        "returning id", (n["id"], cid)).fetchone() is None:
            raise ComplaintError(say("it already has a nonconformance report"))
        log(conn, cid, email, say("nonconformance opened"), n["name"])
    return n


def open_capa(conn, email: str, cid: int) -> dict:
    c = get(conn, cid)
    if c["capa_id"]:
        raise ComplaintError(say("it already has a corrective action"))
    if c["status"] in ("closed", "cancelled"):
        raise ComplaintError(say("the complaint is {status}", status=c['status']))
    with conn.transaction():
        cp = Q.create_capa(conn, email, kind="corrective",
                           title=say("Complaint {name}: {customer}", name=c["name"], customer=c["customer"]),
                           description=c["description"], ncr_ids=[c["ncr_id"]] if c["ncr_id"] else None)
        if conn.execute("update complaints set capa_id = %s, updated_at = now() where id = %s and capa_id is null "
                        "returning id", (cp["id"], cid)).fetchone() is None:
            raise ComplaintError(say("it already has a corrective action"))
        log(conn, cid, email, say("corrective action opened"), cp["name"])
    return cp


def listing(conn, status: str = "open", today: dt.date | None = None) -> list[dict]:
    where = {"open": "status in ('new', 'investigation', 'assessed')", "closed": "status = 'closed'",
             "reportable": "reportable", "cancelled": "status = 'cancelled'", "all": "true"}.get(status, "true")
    rows = conn.execute(f"select * from complaints where {where} order by "  # noqa: S608
                        f"{'item_code nulls last, ' if status == 'reportable' else ''}id desc limit 500").fetchall()
    out = []
    for r in rows:
        late = bool(r["deadline_on"] and r["reportable"] and not r["reported_on"] and today
                    and r["deadline_on"] < today)
        out.append({**_iso(r), "report_late": late})
    return out


def view(conn, cid: int, today: dt.date) -> dict:
    c = _with_capa(conn, get(conn, cid))
    st = settings(conn)
    ncr = conn.execute("select id, name, status from ncr_records where id = %s", (c["ncr_id"],)).fetchone() \
        if c["ncr_id"] else None
    capa = conn.execute("select id, name, status from capas where id = %s", (c["capa_id"],)).fetchone() \
        if c["capa_id"] else None
    return {**_iso(c), "history": history(conn, cid), "signatures": Q.signatures(conn, "complaint", cid),
            "questions": CR.questions(), "device_question": say(CR.DEVICE), "settings": st,
            "to_investigate": CR.to_investigate(c), "to_close": CR.to_close(c),
            "deadlines": deadlines(conn), "ncr": ncr, "capa": capa,
            "report_late": bool(c["deadline_on"] and c["reportable"] and not c["reported_on"]
                                and c["deadline_on"] < today)}


def register_view(conn) -> list[dict]:
    """The complaints as the ISO checks read the complaints register (wqops/hub/system/rules.py): each one an entry
    with the register's fields, so the checks need no change."""
    out = []
    for c in conn.execute("select * from complaints where status <> 'cancelled' order by id").fetchall():
        v = {"received_on": c["received_on"].isoformat(), "customer": c["customer"], "kind": "complaint",
             "description": c["description"], "response": c["response"] or None,
             "answered_on": c["responded_on"].isoformat() if c["responded_on"] and c["response"] else None,
             "investigation": c["investigation"] or c["no_investigation_reason"] or None,
             "reportable": c["reportable"], "reportable_reason": c["reportable_reason"] or None,
             "reportable_by": c["assessed_by"], "reported_on": c["reported_on"].isoformat() if c["reported_on"]
             else None, "report_ref": c["report_ref"] or None}
        out.append({"id": f"c{c['id']}", "complaint": c["name"], "values": {k: x for k, x in v.items()
                                                                            if x is not None},
                    "signed": c["status"] == "closed", "imported": False})
    return out
