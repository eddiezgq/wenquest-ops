"""Documents already in force when a company starts with the library (ADR-0046).

They were approved before, on paper or in another system, and are not approved again. Someone in Quality who neither
uploaded nor confirmed them compares the list with the company's master list and signs once for all of them; the
signature names where the original approvals are. Each file is frozen as it is, with its own date. What the checks
find in a file (another number printed on it, no date) does not stop it - it is in force like that - but is written
into its history together with the signer's reason. When the library is complete Quality closes this way in; from
then on a document comes in by approval only.

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import datetime as dt

from wqops.hub.docs import checks as CK
from wqops.hub.docs import formats as NF
from wqops.hub.docs import library as LIB
from wqops.hub.quality import records as Q
from wqops.i18n import say

LATER = ("approved", "effective")


def is_open(conn) -> bool:
    r = conn.execute("select is_open from doc_adoption_door order by id desc limit 1").fetchone()
    return r is None or r["is_open"]


def set_door(conn, email: str, is_open_: bool, reason: str) -> None:
    if not reason.strip():
        raise LIB.DocError(say("give the reason"))
    if is_open(conn) == is_open_:
        raise LIB.DocError(say("it is already open") if is_open_ else say("it is already closed"))
    conn.execute("insert into doc_adoption_door (email, is_open, reason) values (%s, %s, %s)",
                 (email, is_open_, reason.strip()[:1000]))


def _waiting(conn, ids: list[int] | None = None, lock: bool = False) -> list[dict]:
    """Confirmed drafts that are no revision of something in the library and were not written here; also kept files of
    a type the company has since put under control."""
    return conn.execute(
        "select * from documents where supersedes is null and not ai_drafted and generated_from is null and "  # noqa: S608
        "copy_for is null and (status = 'draft' or status = 'confirmed') and doc_type = any(%s) and "
        "(%s::bigint[] is null or id = any(%s)) "
        "order by number nulls last, revision, id" + (" for update" if lock else ""),
        (sorted(LIB.controlled(conn)), ids, ids)).fetchall()


def _judge(conn, docs: list[dict], today: dt.date) -> dict[int, dict]:  # noqa: PLR0912
    """For each document: what stops it, what only needs a remark, the revision it will replace on a later day, and
    why it could be kept as obsolete instead."""
    out = {d["id"]: {"stops": [], "remarks": [], "replaces": None, "obsolete": None} for d in docs}
    by_no: dict[str, list[dict]] = {}
    for d in docs:
        if d["number"]:
            by_no.setdefault(d["number"], []).append(d)
    everything = _waiting(conn)
    held: dict[str, list[dict]] = {}
    for r in conn.execute("select id, number, revision, status from documents where number = any(%s) and status in "
                          "('in_review', 'approved', 'effective', 'obsolete')", (list(by_no),)):
        held.setdefault(r["number"], []).append(r)
    for d in docs:
        o = out[d["id"]]
        if not d["number"] or not d["revision"]:
            o["stops"].append(say("no number or revision"))
            continue
        for h in held.get(d["number"], []):
            if h["revision"] == d["revision"]:
                o["stops"].append(say("{number} rev {revision} already exists (document {id})", number=d["number"],
                                      revision=d["revision"], id=h["id"]))
        later = bool(d["effective_date"] and d["effective_date"] > today)
        twins = [x for x in by_no[d["number"]] if x["id"] != d["id"]
                 and bool(x["effective_date"] and x["effective_date"] > today) == later]
        if twins:
            top = CK.newest([d, *twins])["revision"]
            o["stops"].append(say("in the list {n} times: rev {revs}. Keep the others as obsolete", n=len(twins) + 1,
                                  revs=", ".join(sorted({x["revision"] for x in (d, *twins)}))))
            if CK.norm_rev(d["revision"]) != CK.norm_rev(top):
                o["obsolete"] = say("replaced by revision {revision}", revision=top)
            elif any(CK.norm_rev(x["revision"]) == CK.norm_rev(top) for x in twins):
                o["obsolete"] = say("another file of revision {revision}", revision=top)
        now = [h for h in held.get(d["number"], []) if h["status"] in LATER]
        if later:                                       # approved, waiting for its day: it replaces the one in force
            before = [x for x in by_no[d["number"]] if x["id"] != d["id"] and x not in twins] + \
                     [h for h in now if h["status"] == "effective"]
            o["replaces"] = before[0]["id"] if before else None
            now = [h for h in now if h["status"] != "effective"]
            if not before and any(x["number"] == d["number"] and x["id"] not in out for x in everything):
                o["stops"].append(say("the revision it replaces is in the list too: take both"))
        for h in now:
            if h["revision"] != d["revision"]:
                o["stops"].append(say("rev {revision} is in the library already: bring this one in as its new revision",
                                      revision=h["revision"]))
        if not d["effective_date"]:
            o["remarks"].append(say("the file shows no effective date"))
        o["remarks"] += NF.clashes(d["number"], d["number_marks"], d["revision"])
    return out


def state(conn, email: str, today: dt.date) -> dict:
    """The list to compare with the company's master list."""
    docs = _waiting(conn)
    j = _judge(conn, docs, today)
    rows = [{"id": d["id"], "number": d["number"], "title": d["title"], "revision": d["revision"],
             "doc_type": d["doc_type"], "effective_date": d["effective_date"], "file": d["original_name"],
             "later": bool(d["effective_date"] and d["effective_date"] > today),
             "mine": email in LIB.involved(conn, d), **j[d["id"]]} for d in docs]
    past = conn.execute("select * from doc_adoptions order by id desc limit 50").fetchall()
    door = conn.execute("select at, email, is_open, reason from doc_adoption_door order by id desc limit 20").fetchall()
    return {"open": is_open(conn), "rows": rows, "past": past, "door": door}


def adopt(conn, user: dict, ids: list[int], *, basis: str, accepted: str, password: str,
          today: dt.date, alone: str = "") -> dict:
    """Take the listed documents in as they are in force, under one signature. ``alone``: why the person who uploaded
    or confirmed them signs too; they were approved before, so this is a check of a list, not an approval."""
    ids = sorted(set(ids))
    basis, accepted, alone = basis.strip()[:2000], accepted.strip()[:2000], alone.strip()[:1000]

    def allowed(lock: bool = False) -> tuple[list[dict], dict[int, dict], list[int]]:
        if not is_open(conn):
            raise LIB.DocError(say("taking in documents already in force is closed; new documents go for approval"))
        docs = _waiting(conn, ids, lock)
        if not ids or {d["id"] for d in docs} != set(ids):
            raise LIB.DocError(say("the list changed: open it again"))
        own = [d["id"] for d in docs if user["email"] in LIB.involved(conn, d)]
        if own and not alone:
            raise PermissionError(say("the signature must come from someone who did not upload or confirm them"))
        j = _judge(conn, docs, today)
        stopped = next((d for d in docs if j[d["id"]]["stops"]), None)
        if stopped:
            raise LIB.DocError(f"{LIB.name_of(stopped)}: {j[stopped['id']]['stops'][0]}")
        if any(x["remarks"] for x in j.values()) and not accepted:
            raise LIB.DocError(say("some documents have a remark: say why they are taken as they are"))
        return docs, j, own

    if not basis:
        raise LIB.DocError(say("say where the original approvals are and which list you compared this one with"))
    allowed()
    Q.check_signer(conn, user, password)             # outside the transaction: a failed attempt stays recorded
    with conn.transaction():
        docs, j, own = allowed(lock=True)
        a = conn.execute("insert into doc_adoptions (signed_by, basis, accepted, documents, alone) values (%s, %s, %s, "
                         "%s, %s) returning *",
                         (user["email"], basis, accepted, len(docs), alone if own else "")).fetchone()
        Q._sign(conn, user, say("Documents already in force confirmed"), "doc_adoption", a["id"],
                say("{n} documents; {basis}", n=len(docs), basis=basis)[:300])
        for d in docs:
            later = bool(d["effective_date"] and d["effective_date"] > today)
            conn.execute("update documents set status = %s, fingerprint = sha256, adoption = %s, supersedes = %s, "
                         "updated_at = now() where id = %s",
                         ("approved" if later else "effective", a["id"], j[d["id"]]["replaces"], d["id"]))
            note = say("fingerprint {fingerprint}", fingerprint=d["sha256"][:12]) + f"; {basis}"
            if j[d["id"]]["remarks"]:
                note += "; " + "; ".join(j[d["id"]]["remarks"]) + f": {accepted}"
            if d["id"] in own:
                note += "; " + say("confirmed and signed by the same person: {reason}", reason=alone)
            LIB.log(conn, d["id"], user["email"], "taken in as already in force", note)
    return a


def of(conn, adoption_id: int | None) -> dict | None:
    return conn.execute("select * from doc_adoptions where id = %s", (adoption_id,)).fetchone() if adoption_id else None
