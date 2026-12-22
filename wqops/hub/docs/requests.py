"""Document change requests (ADR-0048): why controlled documents change, approved before anything is changed.

A request holds one or more documents in effect. For each it says what happens (a new title, a new revision, or
obsolete), why, what changes, whether people must read the new revision, and whether a process or system changes too;
then the approved change behind it is linked. Someone else approves it with a signature: the people who sign for
Quality where a company names them (ADR-0047), else anyone who configures the quality system. New revisions made under
the request carry its decision about reading. It closes when every document in it is done.

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import datetime as dt

from wqops.hub.docs import approvals as AP
from wqops.hub.docs import library as LIB
from wqops.hub.quality import records as Q
from wqops.i18n import say

KINDS = ("title", "revision", "obsolete")
MAX_ITEMS = 60


def set_rule(conn, email: str, required: bool, reason: str) -> None:
    if not reason.strip():
        raise LIB.DocError(say("give the reason"))
    if required == LIB.request_required(conn):
        raise LIB.DocError(say("it is set like that already"))
    conn.execute("insert into doc_request_rule (email, required, reason) values (%s, %s, %s)",
                 (email, required, reason.strip()[:1000]))


def get(conn, rid: int, lock: bool = False) -> dict:
    r = conn.execute("select * from doc_requests where id = %s for update" if lock else
                     "select * from doc_requests where id = %s", (rid,)).fetchone()
    if r is None:
        raise KeyError(rid)
    return r


def items(conn, rid: int) -> list[dict]:
    return conn.execute(
        "select i.*, d.number, d.title, d.revision, d.status as doc_status, d.doc_type, n.revision as new_revision, "
        "n.status as new_status from doc_request_items i join documents d on d.id = i.document_id left join "
        "documents n on n.id = i.revision_id where i.request_id = %s order by d.number, i.id", (rid,)).fetchall()


def _change(conn, change_id) -> dict | None:
    if change_id in (None, ""):
        return None
    c = conn.execute("select id, name, title, status from changes where id = %s", (change_id,)).fetchone() \
        if type(change_id) is int else None
    if c is None:
        raise LIB.DocError(say("no such change"))
    return c


def save(conn, email: str, rid: int | None, d: dict) -> dict:
    """Write a draft request with all its documents."""
    title = str(d.get("title") or "").strip()[:300]
    raw = d.get("items")
    if not title:
        raise LIB.DocError(say("give the request a title"))
    if not isinstance(raw, list) or not 0 < len(raw) <= MAX_ITEMS or not all(isinstance(x, dict) for x in raw):
        raise LIB.DocError(say("name 1 to {n} documents", n=MAX_ITEMS))
    change = _change(conn, d.get("change_id"))
    kinds, rows = LIB.controlled(conn), []
    for x in raw:
        doc = conn.execute("select id, number, title, original_name, revision, doc_type, status from documents where "
                           "id = %s", (x.get("document_id") if type(x.get("document_id")) is int else None,)).fetchone()
        if doc is None or doc["status"] != "effective" or doc["doc_type"] not in kinds:
            raise LIB.DocError(say("only controlled documents in effect can be changed"))
        if x.get("kind") not in KINDS or x.get("training") not in (None, "", "yes", "no") or \
                x.get("process_impact") not in (None, "", "yes", "no"):
            raise LIB.DocError(say("{name}: choose from the list", name=LIB.name_of(doc)))
        if doc["id"] in {r[0] for r in rows}:
            raise LIB.DocError(say("{name} is there twice", name=LIB.name_of(doc)))
        rows.append((doc["id"], x["kind"], str(x.get("reason") or "").strip()[:2000],
                     str(x.get("summary") or "").strip()[:4000],
                     None if x["kind"] == "obsolete" else x.get("training") or None, x.get("process_impact") or None))
    with conn.transaction():
        if rid is None:
            r = conn.execute("insert into doc_requests (name, title, requester, change_id) values (%s, %s, %s, %s) "
                             "returning *", (Q._next_name(conn, "doc_requests", "DCR"), title, email,
                                             change and change["id"])).fetchone()
        else:
            r = get(conn, rid, lock=True)
            if r["status"] != "draft":
                raise LIB.DocError(say("only a draft request can be changed"))
            if r["requester"] != email:
                raise PermissionError(say("only {name} changes this request", name=r["requester"]))
            r = conn.execute("update doc_requests set title = %s, change_id = %s where id = %s returning *",
                             (title, change and change["id"], rid)).fetchone()
            conn.execute("delete from doc_request_items where request_id = %s", (rid,))
        for x in rows:
            conn.execute("insert into doc_request_items (request_id, document_id, kind, reason, summary, training, "
                         "process_impact) values (%s, %s, %s, %s, %s, %s, %s)", (r["id"], *x))
    return r


def missing(conn, r: dict) -> list[str]:
    """What the request does not say yet."""
    out = []
    its = items(conn, r["id"])
    for i in its:
        name = i["number"] or i["title"]
        if not i["reason"] or not i["summary"]:
            out.append(say("{name}: why it changes and what changes", name=name))
        if i["kind"] != "obsolete" and not i["training"]:
            out.append(say("{name}: whether people must read the new revision", name=name))
        if not i["process_impact"]:
            out.append(say("{name}: whether a process or system changes too", name=name))
    if any(i["process_impact"] == "yes" for i in its) and not r["change_id"]:
        out.append(say("a process or system changes: link the change behind it"))
    return out


def submit(conn, email: str, rid: int) -> dict:
    with conn.transaction():
        r = get(conn, rid, lock=True)
        if r["status"] != "draft":
            raise LIB.DocError(say("only a draft request can be sent for approval"))
        if r["requester"] != email:
            raise PermissionError(say("only {name} changes this request", name=r["requester"]))
        left = missing(conn, r)
        if left:
            raise LIB.DocError(say("still open: {what}", what="; ".join(left)))
        return conn.execute("update doc_requests set status = 'submitted', submitted_at = now(), note = '' where "
                            "id = %s returning *", (rid,)).fetchone()


def approvers(conn, r: dict, configurers: list[str], today: dt.date) -> list[str]:
    """Who may approve this request: never the requester."""
    if not LIB.several(conn):
        return [e for e in configurers if e != r["requester"]]
    may = AP.signers(conn, today)
    pool = may["independent"] if r["requester"] in may["quality"] else [*may["quality"], *may["independent"]]
    return sorted({e for e in pool if e != r["requester"]})


def approve(conn, user: dict, rid: int, password: str, *, configurers: list[str], today: dt.date) -> dict:
    def allowed(r: dict) -> None:
        if r["status"] != "submitted":
            raise LIB.DocError(say("only a request waiting for approval can be approved"))
        if user["email"] not in approvers(conn, r, configurers, today):
            raise PermissionError(say("you may not approve this request: someone else from Quality does"))
        c = _change(conn, r["change_id"])
        if c and c["status"] not in ("approved", "implemented", "closed"):
            raise LIB.DocError(say("{name} is not approved yet: the change of the process comes first", name=c["name"]))

    allowed(get(conn, rid))
    Q.check_signer(conn, user, password)              # outside the transaction: a failed attempt stays recorded
    with conn.transaction():
        r = get(conn, rid, lock=True)
        allowed(r)
        Q._sign(conn, user, say("Document change request approved"), "doc_request", rid, f"{r['name']} {r['title']}")
        r = conn.execute("update doc_requests set status = 'approved', approved_by = %s, approved_at = now() where "
                         "id = %s returning *", (user["email"], rid)).fetchone()
        for i in items(conn, rid):
            LIB.log(conn, i["document_id"], user["email"], "change request approved", f"{r['name']}: {i['reason']}")
    return r


def send_back(conn, email: str, rid: int, note: str, *, configurers: list[str], today: dt.date) -> dict:
    if not note.strip():
        raise LIB.DocError(say("say what needs to change"))
    with conn.transaction():
        r = get(conn, rid, lock=True)
        if r["status"] != "submitted":
            raise LIB.DocError(say("only a request waiting for approval can be sent back"))
        if email != r["requester"] and email not in approvers(conn, r, configurers, today):
            raise PermissionError(say("you may not approve this request: someone else from Quality does"))
        return conn.execute("update doc_requests set status = 'draft', submitted_at = null, note = %s where id = %s "
                            "returning *", (note.strip()[:1000], rid)).fetchone()


def cancel(conn, email: str, rid: int, note: str, *, configurers: list[str]) -> dict:
    if not note.strip():
        raise LIB.DocError(say("give the reason"))
    with conn.transaction():
        r = get(conn, rid, lock=True)
        if r["status"] not in ("draft", "submitted", "approved"):
            raise LIB.DocError(say("this request is closed already"))
        if email != r["requester"] and email not in configurers:
            raise PermissionError(say("the requester or Quality cancels a request"))
        if any(i["revision_id"] or (i["kind"] == "obsolete" and is_done(i)) for i in items(conn, rid)):
            raise LIB.DocError(say("documents were changed under this request already: finish them and close it"))
        return conn.execute("update doc_requests set status = 'cancelled', note = %s where id = %s returning *",
                            (note.strip()[:1000], rid)).fetchone()


def is_done(i: dict) -> bool:
    if i["kind"] == "obsolete":
        return i["doc_status"] == "obsolete"
    return i["new_status"] in ("effective", "obsolete")


def close(conn, email: str, rid: int) -> dict:
    with conn.transaction():
        r = get(conn, rid, lock=True)
        if r["status"] != "approved":
            raise LIB.DocError(say("only an approved request can be closed"))
        left = [i["number"] or i["title"] for i in items(conn, rid) if not is_done(i)]
        if left:
            raise LIB.DocError(say("not done yet: {names}", names=", ".join(left)))
        return conn.execute("update doc_requests set status = 'closed', closed_by = %s, closed_at = now() where "
                            "id = %s returning *", (email, rid)).fetchone()


def waiting(conn, email: str, configurers: list[str], today: dt.date) -> list[dict]:
    """Requests this person can approve."""
    return [r for r in conn.execute("select * from doc_requests where status = 'submitted' order by id").fetchall()
            if email in approvers(conn, r, configurers, today)]


def listing(conn) -> list[dict]:
    return conn.execute(
        "select r.*, (select string_agg(d.number, ', ' order by d.number) from doc_request_items i join documents d on "
        "d.id = i.document_id where i.request_id = r.id) as numbers from doc_requests r "
        "order by r.status in ('closed', 'cancelled'), r.id desc limit 500").fetchall()


def of_revision(conn, doc_id: int) -> dict | None:
    """The request a revision was made under."""
    return conn.execute("select r.id, r.name, r.title from doc_request_items i join doc_requests r on "
                        "r.id = i.request_id where i.revision_id = %s", (doc_id,)).fetchone()


def of_document(conn, doc_id: int) -> list[dict]:
    """Open requests to change this document."""
    return conn.execute("select r.id, r.name, r.title, r.status, i.kind from doc_request_items i join doc_requests r "
                        "on r.id = i.request_id where i.document_id = %s and i.revision_id is null and r.status in "
                        "('draft', 'submitted', 'approved') order by r.id", (doc_id,)).fetchall()


def view(conn, rid: int, configurers: list[str], today: dt.date) -> dict:
    r = get(conn, rid)
    return {**r, "change": _change(conn, r["change_id"]), "items": [dict(i, done=is_done(i)) for i in items(conn, rid)],
            "missing": missing(conn, r) if r["status"] == "draft" else [],
            "approvers": approvers(conn, r, configurers, today) if r["status"] == "submitted" else [],
            "signatures": Q.signatures(conn, "doc_request", rid)}
