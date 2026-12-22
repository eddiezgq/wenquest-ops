"""Documents only some people open (ADR-0055). A rule names a shape of document numbers ("*-C05") and the roles and
people who may open them; a document under several rules needs to pass each of them.

That the document exists stays visible: number, title, version and status. What it says does not: its text, file,
summary, quotes and search hits. The owner opens everything, and so does whoever was named to sign that document or
asked to read it. A file that has no number yet is judged by its name. Plain code: no AI, no network.
"""

from __future__ import annotations

import re

from wqops import company as C
from wqops.hub.docs import control as CTL
from wqops.hub.docs import formats as NF
from wqops.i18n import say

HIDDEN = {"summary": None, "snippet": None, "evidence": {}, "refs": []}


def rules(conn, every: bool = False) -> list[dict]:
    return conn.execute("select * from doc_access where %s or ended_at is null order by ended_at nulls first, id",
                        (every,)).fetchall()


def _under(rule: dict, doc: dict) -> bool:
    rx = NF._rx(rule["shape"])
    if doc.get("number"):
        return re.fullmatch(rx, NF.clean(doc["number"])) is not None
    return NF.read(doc["original_name"], [{"shape": rule["shape"], "version": "", "doc_type": ""}]) is not None or \
        re.match(rf"{rx}(?![A-Z0-9])", NF.clean(doc["original_name"])) is not None


def may_open(conn, user: dict, doc: dict, active: list[dict] | None = None) -> bool:
    if "owner" in user["roles"]:
        return True
    wrong = [r for r in (rules(conn) if active is None else active)
             if _under(r, doc) and not set(r["roles"]) & set(user["roles"]) and user["email"] not in r["people"]]
    return not wrong or conn.execute(
        "select 1 from doc_approvals where document_id = %(d)s and email = %(e)s union all "
        "select 1 from doc_training where document_id = %(d)s and email = %(e)s limit 1",
        {"d": doc["id"], "e": user["email"]}).fetchone() is not None


def shown(conn, user: dict, rows: list[dict], q: str = "") -> list[dict]:
    """A list for this person: what they may not open keeps its number and title only, and is no hit for words that
    stand only inside it."""
    active, out = rules(conn), []
    if not active or "owner" in user["roles"]:
        return rows
    words = re.findall(r"\w+", q.lower())
    for r in rows:
        if may_open(conn, user, r, active):
            out.append(r)
            continue
        said = f"{r['number'] or ''} {r['title'] or ''} {r['original_name']}".lower()
        if all(w in said for w in words):
            out.append({**r, **{k: v for k, v in HIDDEN.items() if k in r}, "closed": True})
    return out


def add(conn, email: str, d: dict) -> dict:
    shape = NF.clean(str(d.get("shape") or ""))
    if NF.problem(shape, ""):
        raise CTL.ControlError(NF.problem(shape, ""))
    roles, people = d.get("roles") or [], [str(p).strip().lower() for p in d.get("people") or []]
    known = {r["email"] for r in conn.execute("select email from users where active")}
    if not isinstance(roles, list) or any(r not in C.ROLES for r in roles) or any(p not in known for p in people):
        raise CTL.ControlError(say("choose roles and people of this company"))
    if not roles and not people:
        raise CTL.ControlError(say("say who may open them"))
    if not str(d.get("reason") or "").strip():
        raise CTL.ControlError(say("give the reason"))
    return conn.execute("insert into doc_access (shape, label, roles, people, reason, set_by) values (%s, %s, %s, %s, "
                        "%s, %s) returning *", (shape, str(d.get("label") or "").strip()[:120], sorted(set(roles)),
                                                sorted(set(people)), str(d["reason"]).strip()[:1000], email)).fetchone()


def end(conn, email: str, rid: int, reason: str) -> None:
    if not reason.strip():
        raise CTL.ControlError(say("give the reason"))
    if conn.execute("update doc_access set ended_by = %s, ended_at = now(), end_reason = %s where id = %s and "
                    "ended_at is null returning id", (email, reason.strip()[:1000], rid)).fetchone() is None:
        raise KeyError(rid)
