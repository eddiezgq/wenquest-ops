"""Approval of a document by several people (ADR-0047), for companies whose procedure asks for it.

Sending a document for approval names its author, the people who know the subject and who signs for Quality. Each
signs with their own password; Quality signs last. When the author is someone who signs for Quality, a person
qualified for independent quality review signs instead, never the author. That person may also stand in for Quality
when Quality is away, with the reason written down. Anyone who is asked to sign can send the document back with a
reason; the next round starts without signatures. The last signature brings the document into force.

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import datetime as dt

from wqops.hub.docs import library as LIB
from wqops.hub.quality import records as Q
from wqops.i18n import say

ROLES = {"author": "Author", "expert": "Knows the subject", "quality": "Quality",
         "independent": "Independent quality review"}
MEANING = {"author": "Signed as author", "expert": "Reviewed and approved", "quality": "Approved for Quality",
           "independent": "Independent quality review: approved"}
LAST = ("quality", "independent")
MAX_EXPERTS = 8


# ---------------------------------------------------------------- the company's rule and its signers

def signers(conn, today: dt.date) -> dict[str, list[str]]:
    """Who may sign today, by role."""
    out: dict[str, list[str]] = {"quality": [], "independent": []}
    for r in conn.execute("select s.role, s.email from doc_signers s join users u on u.email = s.email and u.active "
                          "where s.ended_at is null and (s.valid_until is null or s.valid_until >= %s) "
                          "order by s.email", (today,)):
        out[r["role"]].append(r["email"])
    return out


def settings(conn, today: dt.date) -> dict:
    return {"several": LIB.several(conn), "signers": signers(conn, today),
            "entries": conn.execute("select * from doc_signers order by ended_at is not null, role, email, id "
                                    "limit 200").fetchall(),
            "changes": conn.execute("select at, email, several, reason from doc_approval_rule order by id desc "
                                    "limit 20").fetchall()}


def set_rule(conn, email: str, several: bool, reason: str, today: dt.date) -> None:
    if not reason.strip():
        raise LIB.DocError(say("give the reason"))
    if several == LIB.several(conn):
        raise LIB.DocError(say("it is set like that already"))
    if several and not signers(conn, today)["quality"]:
        raise LIB.DocError(say("first name who signs for Quality"))
    conn.execute("insert into doc_approval_rule (email, several, reason) values (%s, %s, %s)",
                 (email, several, reason.strip()[:1000]))


def add_signer(conn, by: str, email: str, role: str, evidence: str, *, valid_until: dt.date | None,
               today: dt.date) -> None:
    email = email.strip().lower()
    if role not in LAST:
        raise LIB.DocError(say("the role is quality or independent"))
    if not evidence.strip():
        raise LIB.DocError(say("say where the appointment or the qualification is recorded"))
    if email == by:
        raise PermissionError(say("someone else names you as a signer"))
    if valid_until is not None and valid_until < today:
        raise LIB.DocError(say("the last day is in the past"))
    if not conn.execute("select 1 from users where email = %s and active", (email,)).fetchone():
        raise LIB.DocError(say("not a person in the company: {bad}", bad=email))
    if conn.execute("select 1 from doc_signers where email = %s and role = %s and ended_at is null",
                    (email, role)).fetchone():
        raise LIB.DocError(say("this person has that role already: end it first to change it"))
    conn.execute("insert into doc_signers (email, role, evidence, valid_until, added_by) values (%s, %s, %s, %s, %s)",
                 (email, role, evidence.strip()[:1000], valid_until, by))


def end_signer(conn, by: str, signer_id: int, today: dt.date) -> None:
    with conn.transaction():
        r = conn.execute("update doc_signers set ended_by = %s, ended_at = now() where id = %s and ended_at is null "
                         "returning role", (by, signer_id)).fetchone()
        if r is None:
            raise KeyError(signer_id)
        if r["role"] == "quality" and LIB.several(conn) and not signers(conn, today)["quality"]:
            raise LIB.DocError(say("someone must sign for Quality: name another person first"))


# ---------------------------------------------------------------- one document

def slots(conn, doc_id: int) -> list[dict]:
    """The signatures of the current round: the author, the others, and Quality last."""
    return conn.execute(
        "select a.*, u.name from doc_approvals a left join users u on u.email = a.email where a.document_id = %s and "
        "a.round = (select max(round) from doc_approvals where document_id = %s) "
        "order by a.role = any(%s), a.role <> 'author', a.id", (doc_id, doc_id, list(LAST))).fetchall()


def _final_role(author: str, final: str, why: str, may: dict[str, list[str]]) -> str:
    """As what the last person signs; refuses one who may not."""
    if author in may["quality"]:                       # whoever approves for Quality wrote it: someone independent
        if final not in may["independent"]:
            raise LIB.DocError(say("the author is the one who signs for Quality: a qualified independent reviewer "
                                   "signs last"))
        return "independent"
    if final in may["quality"]:
        return "quality"
    if final not in may["independent"]:
        raise LIB.DocError(say("{name} may not sign for Quality today", name=final))
    if not why:
        raise LIB.DocError(say("say why the independent reviewer signs in place of Quality"))
    return "independent"


def submit(conn, email: str, doc_id: int, plan: dict, today: dt.date) -> dict:
    """Send a draft for approval, naming who signs: ``{"author", "experts": [{"email", "what"}], "final",
    "stand_in"}``. ``final`` signs last, for Quality or as the independent reviewer; ``stand_in`` is why Quality does
    not sign."""
    raw = plan.get("experts") or []
    if not isinstance(raw, list) or len(raw) > MAX_EXPERTS or not all(isinstance(x, dict) for x in raw):
        raise LIB.DocError(say("name at most {n} people who know the subject", n=MAX_EXPERTS))
    author, final = (str(plan.get(k) or "").strip().lower() for k in ("author", "final"))
    why = str(plan.get("stand_in") or "").strip()[:500]
    experts = [(str(x.get("email") or "").strip().lower(), str(x.get("what") or "").strip()[:200]) for x in raw]
    if not author or not final:
        raise LIB.DocError(say("name the author and who signs last for Quality"))
    named = [author, *(e for e, _w in experts), final]
    people = {r["email"] for r in conn.execute("select email from users where active")}
    bad = [p or "-" for p in named if p not in people]
    if bad:
        raise LIB.DocError(say("not a person in the company: {bad}", bad=", ".join(bad)))
    if len(set(named)) < len(named):
        raise LIB.DocError(say("each person signs once: the author, the others and Quality are different people"))
    if not all(w for _e, w in experts):
        raise LIB.DocError(say("say what each of them is responsible for"))
    may = signers(conn, today)
    role = _final_role(author, final, why, may)
    if author in may["quality"] or role == "quality":
        why = ""
    with conn.transaction():
        row = LIB.submit(conn, email, doc_id, named=True)
        n = conn.execute("select coalesce(max(round), 0) + 1 as n from doc_approvals where document_id = %s",
                         (doc_id,)).fetchone()["n"]
        for r, e, what in [("author", author, ""), *(("expert", e, w) for e, w in experts), (role, final, why)]:
            conn.execute("insert into doc_approvals (document_id, round, role, email, what) values "
                         "(%s, %s, %s, %s, %s)", (doc_id, n, r, e, what))
        row = conn.execute("update documents set author = %s where id = %s returning *", (author, doc_id)).fetchone()
        LIB.log(conn, doc_id, email, "signatures asked", ", ".join(named))
    return row


def _mine(rows: list[dict], email: str) -> dict:
    a = next((x for x in rows if x["email"] == email), None)
    if a is None:
        raise PermissionError(say("you are not asked to sign this document"))
    return a


def sign(conn, user: dict, doc_id: int, password: str, *, today: dt.date,
         effective_on: dt.date | None = None) -> dict:
    """One signature. The last one, for Quality, brings the document into force today or on a later day."""
    def allowed(doc: dict) -> dict:
        rows = slots(conn, doc_id)
        if doc["status"] != "in_review" or not rows:
            raise LIB.DocError(say("this document is not waiting for signatures"))
        a = _mine(rows, user["email"])
        if a["signed_at"]:
            raise LIB.DocError(say("you have signed it already"))
        if a["role"] in LAST:
            left = [x["name"] or x["email"] for x in rows if not x["signed_at"] and x["id"] != a["id"]]
            if left:
                raise LIB.DocError(say("Quality signs last; still to sign: {names}", names=", ".join(left)))
            if user["email"] not in signers(conn, today)[a["role"]]:
                raise PermissionError(say("your entry as a signer has ended"))
        return a

    if effective_on is not None and effective_on < today:
        raise LIB.DocError(say("it cannot take effect before the day it is approved"))
    allowed(LIB.get(conn, doc_id))
    Q.check_signer(conn, user, password)              # outside the transaction: a failed attempt stays recorded
    with conn.transaction():
        doc = LIB.locked(conn, doc_id)
        a = allowed(doc)
        conn.execute("update doc_approvals set signed_at = now(), sha256 = %s where id = %s", (doc["sha256"], a["id"]))
        Q._sign(conn, user, say(MEANING[a["role"]]), "document", doc_id, LIB.name_of(doc))
        if a["role"] in LAST:
            return LIB.bring_into_force(conn, user, doc, today, effective_on)
        LIB.log(conn, doc_id, user["email"], "signed", say(ROLES[a["role"]]) + (f": {a['what']}" if a["what"] else ""))
    return LIB.get(conn, doc_id)


def send_back(conn, email: str, doc_id: int, reason: str) -> dict:
    """Someone asked to sign does not agree: back to a draft, with the reason."""
    _mine(slots(conn, doc_id), email)
    return LIB.send_back(conn, email, doc_id, reason)


def waiting(conn, email: str) -> list[dict]:
    """The documents that wait for this person's signature now (Quality only once the others have signed)."""
    return conn.execute(
        "select d.id, d.number, d.title, d.revision, a.role from doc_approvals a join documents d on "
        "d.id = a.document_id where a.email = %s and a.signed_at is null and d.status = 'in_review' and a.round = "
        "(select max(round) from doc_approvals b where b.document_id = d.id) and (a.role <> all(%s) or not exists "
        "(select 1 from doc_approvals b where b.document_id = d.id and b.round = a.round and b.id <> a.id and "
        "b.signed_at is null)) order by d.id", (email, list(LAST))).fetchall()


def view(conn, doc: dict, today: dt.date) -> dict:
    return {"several": LIB.several(conn), "signers": signers(conn, today), "author": doc["author"],
            "slots": [dict(r, signed_at=r["signed_at"].isoformat() if r["signed_at"] else None,
                           role_name=say(ROLES[r["role"]])) for r in slots(conn, doc["id"])]}
