"""The plan of a corrective action, approved before it is carried out (ADR-0068): what a plan and an effectiveness
check need, an approval that holds only for the plan as it was signed, the team, and the log as a workbook.

The company turns the approvals on; without them corrective actions move as before. Plain code: no AI, no network
(tests/test_isolation.py)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from wqops.hub import accounts as A
from wqops.hub.docs import lists as DL
from wqops.hub.quality import records as Q
from wqops.i18n import say

SOURCES = {"complaint": "Customer complaint", "nonconformance": "Nonconforming product", "audit": "Audit finding",
           "inspection": "Regulatory inspection", "review": "Management review", "trend": "Trend in quality data",
           "improvement": "Process improvement", "supplier": "Supplier issue", "other": "source::Other"}
CHECK = {"collect": "how the data are collected", "analyse": "how they are analysed",
         "sample": "the sample and why it is enough", "from": "the first day", "to": "the last day",
         "why": "why this period", "owner": "who does the check", "criteria": "what counts as effective"}
OPEN = ("draft", "investigation", "implementation", "effectiveness")


def settings(conn) -> dict:
    r = conn.execute("select approve_plan, contain_days, set_by, set_at from capa_settings").fetchone()
    return {**r, "set_at": r["set_at"].isoformat()} if r else {"approve_plan": False, "contain_days": None,
                                                              "set_by": None, "set_at": None}


def set_settings(conn, email: str, approve_plan, contain_days) -> dict:
    if type(approve_plan) is not bool:
        raise Q.QualityError(say("say whether plans are approved"))
    if contain_days is not None and (type(contain_days) is not int or not 1 <= contain_days <= 60):
        raise Q.QualityError(say("a supplier gets 1 to 60 working days for containment"))
    with conn.transaction():
        conn.execute("insert into capa_settings (approve_plan, contain_days, set_by) values (%s, %s, %s) on conflict "
                     "(only_one) do update set approve_plan = excluded.approve_plan, contain_days = "
                     "excluded.contain_days, set_by = excluded.set_by, set_at = now()",
                     (approve_plan, contain_days, email))
        A.event(conn, email, "capa_settings_saved", f"plans approved: {approve_plan}, containment {contain_days}")
    return settings(conn)


def _date(v) -> dt.date | None:
    if v in (None, ""):
        return None
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError as exc:
        raise Q.QualityError(say("a date looks like 2026-10-31")) from exc


def update(conn, email: str, cid: int, d: dict) -> dict:
    """Where it came from, when the company knew, the last day for all of it, the team, the effect on requirements,
    and the effectiveness check as planned."""
    c = Q.capa(conn, cid)
    if c["status"] not in OPEN:
        raise Q.QualityError(say("{name} is {status}; its fields cannot change", name=c["name"],
                                 status=Q.word(c["status"])))
    cols = {}
    if "source" in d:
        if d["source"] not in ("", *SOURCES):
            raise Q.QualityError(say("choose where it came from"))
        cols["source"] = d["source"]
    for k in ("aware_on", "due"):
        if k in d:
            cols[k] = _date(d[k])
    if "effect" in d:
        cols["effect"] = str(d["effect"] or "").strip()[:4000]
    if "team" in d:
        if not isinstance(d["team"], list) or len(d["team"]) > 30 or not all(isinstance(x, dict) for x in d["team"]):
            raise Q.QualityError(say("the team is a list of people"))
        cols["team"] = [{k: str(x.get(k) or "").strip()[:120] for k in ("name", "title", "function")}
                        for x in d["team"] if str(x.get("name") or "").strip()]
    if "check_plan" in d:
        if not isinstance(d["check_plan"], dict) or set(d["check_plan"]) - set(CHECK):
            raise Q.QualityError(say("the effectiveness check has no such field"))
        p = {k: str(v or "").strip()[:4000] for k, v in {**c["check_plan"], **d["check_plan"]}.items()}
        first, last = _date(p.get("from")), _date(p.get("to"))
        if first and last and last < first:
            raise Q.QualityError(say("the last day of the check is before its first"))
        cols["check_plan"] = p
    cols = {k: v for k, v in cols.items() if v != c[k]}
    if not cols:
        return c
    with conn.transaction():
        out = Q._set(conn, "capas", cid, **{k: Jsonb(v) if k in ("team", "check_plan") else v
                                            for k, v in cols.items()})
        Q.log(conn, "capa", cid, email, "updated", ", ".join(sorted(cols)))
    return out


def update_action(conn, email: str, cid: int, action_id, d: dict) -> dict:
    """Owner, date and planned evidence of an action that is not done yet; the change is on the history."""
    c = Q.capa(conn, cid)
    a = conn.execute("select * from capa_actions where id = %s and capa_id = %s", (action_id, cid)).fetchone()
    if a is None:
        raise KeyError(action_id)
    if a["done"] or c["status"] not in ("draft", "investigation", "implementation"):
        raise Q.QualityError(say("an action that is done does not change"))
    cols = {}
    if "owner" in d:
        cols["owner"] = str(d["owner"] or "").strip().lower() or None
    if "due" in d:
        cols["due"] = _date(d["due"])
    if "planned" in d:
        cols["planned"] = str(d["planned"] or "").strip()[:2000]
    cols = {k: v for k, v in cols.items() if v != a[k]}
    if cols:
        with conn.transaction():
            conn.execute("update capa_actions set " + ", ".join(f"{k} = %s" for k in cols)  # noqa: S608
                         + " where id = %s", (*cols.values(), action_id))
            Q.log(conn, "capa", cid, email, "action changed", f"{a['text']}: " + "; ".join(
                f"{k} {a[k] or '-'} -> {v or '-'}" for k, v in cols.items()))
    return c


def missing(conn, c: dict, what: str) -> list[str]:
    """What the plan, or the effectiveness check, still needs before it can be approved."""
    if what == "check":
        return [say(v) for k, v in CHECK.items() if not c["check_plan"].get(k)]
    acts = Q.actions(conn, c["id"])
    out = [] if (c["root_cause"] or "").strip() else [say("the root cause")]
    if not acts:
        out.append(say("at least one action"))
    for a in acts:
        lacks = [say(w) for k, w in (("owner", "an owner"), ("due", "a date"),
                                     ("planned", "the evidence there will be"))
                 if not a["done"] and not a[k]]
        if lacks:
            out.append(f"{a['text'][:80]}: {Q.join(lacks)}")
    if not c["effect"].strip():
        out.append(say("the effect on requirements, safety and performance"))
    return out


def fingerprint(conn, c: dict, what: str) -> str:
    """What was approved. An action being done, or its real evidence, is progress, not a change of the plan. A check
    that found the action not effective ends the approval of that check."""
    if what == "check":
        body = {"plan": c["check_plan"], "after": c["verified_at"].isoformat() if c["verified_at"] else None}
    else:
        body = {"cause": c["root_cause"], "effect": c["effect"], "actions": [
            [a["id"], a["kind"], a["text"], a["owner"], a["due"].isoformat() if a["due"] else None, a["planned"]]
            for a in Q.actions(conn, c["id"])]}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def approval(conn, c: dict, what: str) -> dict:
    """The last approval, and whether it still holds for the plan as it is now."""
    r = conn.execute("select fingerprint, email, at from capa_approvals where capa_id = %s and what = %s "
                     "order by id desc limit 1", (c["id"], what)).fetchone()
    return {"by": r["email"] if r else None, "at": r["at"].isoformat() if r else None,
            "holds": bool(r and r["fingerprint"] == fingerprint(conn, c, what))}


def approve(conn, user: dict, cid: int, what: str, password: str) -> dict:
    """Quality, and not the owner, signs the plan or the effectiveness check as it stands."""
    if what not in ("plan", "check"):
        raise KeyError(what)
    c = Q.capa(conn, cid)
    states = ("investigation", "implementation") if what == "plan" else ("implementation", "effectiveness")
    if c["status"] not in states:
        raise Q.QualityError(say("{name} is {status}: nothing to approve now", name=c["name"],
                                 status=Q.word(c["status"])))
    if user["email"] == c["owner"]:
        raise PermissionError(say("someone other than the owner approves it"))
    lacks = missing(conn, c, what)
    if lacks:
        raise Q.QualityError(say("still needed: {list}", list=Q.join(lacks, "; ")))
    if approval(conn, c, what)["holds"]:
        raise Q.QualityError(say("it is approved already"))
    Q.check_signer(conn, user, password)
    with conn.transaction():
        conn.execute("insert into capa_approvals (capa_id, what, fingerprint, email) values (%s, %s, %s, %s)",
                     (cid, what, fingerprint(conn, c, what), user["email"]))
        Q._sign(conn, user, say("Plan approved") if what == "plan" else say("Effectiveness check approved"), "capa",
                cid, c["name"])
        Q.log(conn, "capa", cid, user["email"], "plan approved" if what == "plan" else "check approved")
    return c


def gate(conn, c: dict, step: str) -> None:
    """Before implementation, before the check, and before its result: is what it rests on approved as it is now?"""
    if not settings(conn)["approve_plan"]:
        return
    what = "check" if step == "result" else "plan"
    if approval(conn, c, what)["holds"]:
        return
    if what == "check":
        raise Q.QualityError(say("the effectiveness check is not approved yet, or changed since"))
    raise Q.QualityError(say("the plan is not approved yet, or changed since"))


def view(conn, c: dict) -> dict:
    s = settings(conn)
    out = {"approve_plan": s["approve_plan"], "sources": {k: say(v) for k, v in SOURCES.items()},
           "check_fields": {k: say(v) for k, v in CHECK.items()},
           "scars": conn.execute("select id, name, supplier, status from scars where capa_id = %s order by id",
                                 (c["id"],)).fetchall()}
    for what in ("plan", "check"):
        out[what] = {**approval(conn, c, what), "missing": missing(conn, c, what)}
    return out


def book(conn, company: str, today: dt.date, tz: ZoneInfo) -> bytes:
    """The corrective action log, made from the records."""
    cols = {"name": say("Number"), "on": say("Entered on"), "aware_on": say("Known since"), "source": say("Source"),
            "scars": say("Supplier requests"), "ncrs": say("Nonconformance number"), "title": say("Title"),
            "description": say("Description"), "containment": say("Containment"), "owner": say("Owner"),
            "corrective": say("Corrective actions due"), "preventive": say("Preventive actions due"),
            "check": say("Effectiveness check due"), "due": say("Due"), "status": say("Status"),
            "closed": say("Closed on")}
    rows = []
    for c in conn.execute("select c.*, (select string_agg(s.name, ', ' order by s.id) from scars s where s.capa_id = "
                          "c.id) as scars, (select string_agg(coalesce(nullif(n.external_no, ''), n.name), ', ' order "
                          "by n.id) from capa_ncrs l join ncr_records n on n.id = l.ncr_id where l.capa_id = c.id) as "
                          "ncrs, (select max(due) from capa_actions a where a.capa_id = c.id and a.kind <> "
                          "'preventive') as corrective, (select max(due) from capa_actions a where a.capa_id = c.id "
                          "and a.kind = 'preventive') as preventive from capas c where status <> 'cancelled' "
                          "order by c.id").fetchall():
        r = {**c, "on": c["reported_on"] or c["created_at"].astimezone(tz).date(), "status": Q.word(c["status"]),
             "source": say(SOURCES[c["source"]]) if c["source"] else None, "check": _date(c["check_plan"].get("to")),
             "name": c["external_no"] or c["name"],
             "closed": c["closed_at"].astimezone(tz).date() if c["closed_at"] else None}
        rows.append([r[k] for k in cols])
    return DL.book([(say("Corrective action log"), list(cols.values()), rows)], company, today)
