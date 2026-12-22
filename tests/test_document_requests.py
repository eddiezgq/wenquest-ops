"""Document change requests (ADR-0048): what a request must say, who approves it, nothing changed outside it where a
company needs one, several documents under one request, the change behind it, closing. Fictional data only."""

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_doc_control import DANA, JORDAN, LEE, SAM, files_dir, u, world  # noqa: F401 - fixtures
from tests.test_document_signatures import several
from tests.test_documents import AS_OF, DEMO, PW
from tests.test_documents_in_force import A, B, cover, drafts, take
from wqops.hub.app import create_app
from wqops.hub.docs import control as CTL
from wqops.hub.docs import library as LIB
from wqops.hub.docs import requests as RQ
from wqops.hub.forms import center as FC

WHO = [DANA, JORDAN]


def item(doc_id, kind="revision", **kw):
    return {"document_id": doc_id, "kind": kind, "reason": "Audit finding 2", "summary": "Step 4 rewritten",
            "training": "yes", "process_impact": "no"} | kw


def in_force(conn):
    ids, _ = drafts(conn, [A, B])
    take(conn, ids)
    RQ.set_rule(conn, JORDAN, True, "Our document control procedure")
    return ids


def approved(conn, its, by=DANA, **kw):
    r = RQ.save(conn, by, None, {"title": "Yearly update", "items": its} | kw)
    RQ.submit(conn, by, r["id"])
    return RQ.approve(conn, u(conn, JORDAN), r["id"], PW, configurers=WHO, today=AS_OF)


def revise(conn, doc_id, number, rev):
    return LIB.new_revision(conn, DANA, doc_id, name=f"{number}.{rev} New.txt", revision=rev,
                            data=cover(number, rev, "Changed"))


def test_nothing_changes_outside_a_request(world):  # noqa: F811
    a, b = in_force(world)
    with pytest.raises(LIB.DocError, match="only under an approved"):
        revise(world, a, "0100", "09")
    with pytest.raises(LIB.DocError, match="only under an approved"):
        LIB.obsolete(world, JORDAN, b, "not used")
    r = RQ.save(world, DANA, None, {"title": "Update", "items": [item(a), item(b, "obsolete")]})
    RQ.submit(world, DANA, r["id"])
    with pytest.raises(LIB.DocError, match="only under an approved"):              # sent, not yet approved
        revise(world, a, "0100", "09")
    RQ.approve(world, u(world, JORDAN), r["id"], PW, configurers=WHO, today=AS_OF)
    new = revise(world, a, "0100", "09")
    assert new["needs_training"] and RQ.of_revision(world, new["id"])["name"] == r["name"]
    with pytest.raises(CTL.ControlError, match="decided in"):
        CTL.set_training(world, DANA, new["id"], {"roles": [], "people": [LEE]}, False)
    with pytest.raises(LIB.DocError, match="not done yet: 0100, 0150"):
        RQ.close(world, JORDAN, r["id"])
    with pytest.raises(LIB.DocError, match="changed under this request"):
        RQ.cancel(world, DANA, r["id"], "no", configurers=WHO)
    LIB.submit(world, DANA, new["id"])
    LIB.approve(world, u(world, JORDAN), new["id"], PW, AS_OF)
    LIB.obsolete(world, JORDAN, b, "not used")
    assert RQ.close(world, JORDAN, r["id"])["status"] == "closed"
    with pytest.raises(LIB.DocError, match="only under an approved"):              # one request, one revision
        revise(world, new["id"], "0100", "10")
    with pytest.raises(psycopg.Error):
        world.execute("update doc_requests set title = 'x'")


def test_what_a_request_must_say(world):  # noqa: F811
    a, b = in_force(world)
    r = RQ.save(world, DANA, None, {"title": "Update", "items": [item(a, summary="", training=None),
                                                                 item(b, process_impact="yes")]})
    with pytest.raises(LIB.DocError, match=r"0100: why it changes.*0100: whether people.*link the change"):
        RQ.submit(world, DANA, r["id"])
    for bad, why in (([], "1 to"), ([item(a), item(a)], "twice"), ([item(a, "rewrite")], "from the list"),
                     ([item(10 ** 6)], "in effect"), ([item("1")], "in effect")):
        with pytest.raises(LIB.DocError, match=why):
            RQ.save(world, DANA, r["id"], {"title": "Update", "items": bad})
    with pytest.raises(PermissionError, match="only dana"):
        RQ.save(world, JORDAN, r["id"], {"title": "Update", "items": [item(a)]})
    with pytest.raises(LIB.DocError, match="no such change"):
        RQ.save(world, DANA, r["id"], {"title": "Update", "items": [item(a)], "change_id": 77})
    assert len(RQ.items(world, r["id"])) == 2                                       # a refused save changes nothing


def test_the_change_of_the_process_is_approved_first(world):  # noqa: F811
    a, _b = in_force(world)
    change = world.execute("insert into changes (name, title, kind, created_by) values ('CHG-1', 'New scale', "
                           "'process', %s) returning id", (DANA,)).fetchone()["id"]
    with pytest.raises(LIB.DocError, match="CHG-1 is not approved yet"):
        approved(world, [item(a, process_impact="yes")], change_id=change)


def test_who_approves(world):  # noqa: F811
    a, b = in_force(world)
    r = RQ.save(world, JORDAN, None, {"title": "Update", "items": [item(a)]})
    RQ.submit(world, JORDAN, r["id"])
    kw = {"configurers": WHO, "today": AS_OF}
    for e in (JORDAN, LEE):
        with pytest.raises(PermissionError, match="may not approve"):
            RQ.approve(world, u(world, e), r["id"], PW, **kw)
    several(world)                               # Jordan signs for Quality and wrote it: Sam, the independent reviewer
    assert RQ.approvers(world, r, WHO, AS_OF) == [SAM]
    assert [x["id"] for x in RQ.waiting(world, SAM, WHO, AS_OF)] == [r["id"]]
    assert any(x["source"] == "doc_request" for x in FC.todo(world, SAM, AS_OF))
    assert RQ.send_back(world, SAM, r["id"], "Say which step", **kw)["note"] == "Say which step"
    RQ.submit(world, JORDAN, r["id"])
    assert RQ.approve(world, u(world, SAM), r["id"], PW, **kw)["approved_by"] == SAM
    r2 = RQ.save(world, DANA, None, {"title": "Other", "items": [item(b)]})
    assert RQ.approvers(world, r2, WHO, AS_OF) == sorted([JORDAN, SAM])
    assert RQ.cancel(world, DANA, r2["id"], "not needed", configurers=WHO)["status"] == "cancelled"


def test_without_the_rule_a_request_is_optional(world):  # noqa: F811
    ids, _ = drafts(world, [A, B])
    take(world, ids)
    assert revise(world, ids[0], "0100", "09")["supersedes"] == ids[0]
    r = approved(world, [item(ids[1], "title", training="no")])
    new = revise(world, ids[1], "0150", "03")
    assert not new["needs_training"] and RQ.of_revision(world, new["id"])["id"] == r["id"]


def test_the_api(world, db_url):  # noqa: F811
    a, _b = in_force(world)
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))

    def login(e):
        assert c.post("/api/login", json={"email": e, "password": PW}).status_code == 200

    login(LEE)
    body = {"title": "Update", "items": [item(a)]}
    assert c.post("/api/doc-requests", json=body).status_code == 403
    assert c.get("/api/doc-requests").json()["required"] is True
    login(DANA)
    r = c.post("/api/doc-requests", json=body).json()
    assert r["name"].startswith("DCR-") and r["items"][0]["number"] == "0100"
    url = f"/api/doc-requests/{r['id']}"
    assert c.put(url, json=body | {"title": "Better"}).json()["title"] == "Better"
    assert c.post(f"{url}/submit").json()["approvers"] == [JORDAN]
    assert c.post(f"{url}/approve", json={"password": PW}).status_code == 403
    login(JORDAN)
    assert c.post(f"{url}/approve", json={"password": PW}).json()["status"] == "approved"
    assert c.get(f"/api/docs/{a}").json()["requests"][0]["name"] == r["name"]
    assert c.post(f"{url}/close").status_code == 409 and c.post(f"{url}/nope").status_code == 404
    assert c.post("/api/doc-requests/rule", json={"required": 1}).status_code == 400
    assert c.post("/api/doc-requests/rule", json={"required": False, "reason": "x"}).json() == {"required": False}
