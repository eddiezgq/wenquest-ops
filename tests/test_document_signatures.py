"""Approval by several people (ADR-0047): the author, those who know the subject and Quality, who signs last; an
independent reviewer when the author is the one who signs for Quality; standing in, sending back, entries that end.
Fictional data only."""

import datetime as dt

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_doc_control import DANA, JORDAN, LEE, SAM, files_dir, u, world  # noqa: F401 - fixtures
from tests.test_documents import AS_OF, DEMO, PW
from tests.test_documents_in_force import A, B, cover, drafts
from wqops.hub import db as DB
from wqops.hub.app import create_app
from wqops.hub.docs import approvals as AP
from wqops.hub.docs import library as LIB
from wqops.hub.forms import center as FC
from wqops.hub.ont import overview as OV


def several(conn):
    """Jordan signs for Quality; Sam is qualified to review independently."""
    AP.add_signer(conn, DANA, JORDAN, "quality", "Appointment letter 7", valid_until=None, today=AS_OF)
    AP.add_signer(conn, DANA, SAM, "independent", "Qualification record 3", valid_until=AS_OF, today=AS_OF)
    AP.set_rule(conn, DANA, True, "Our document control procedure", AS_OF)


def plan(author=DANA, final=JORDAN, experts=(), stand_in=""):
    return {"author": author, "final": final, "stand_in": stand_in,
            "experts": [{"email": e, "what": w} for e, w in experts]}


def sign(conn, who, doc_id, **kw):
    return AP.sign(conn, u(conn, who), doc_id, PW, today=AS_OF, **kw)


def test_everyone_signs_and_quality_signs_last(world):  # noqa: F811
    (i,), _ = drafts(world, [A])
    several(world)
    with pytest.raises(LIB.DocError, match="name who signs"):
        LIB.submit(world, DANA, i)
    AP.submit(world, DANA, i, plan(experts=[(LEE, "Warehouse")]), AS_OF)
    with pytest.raises(LIB.DocError, match="people named"):
        LIB.approve(world, u(world, SAM), i, PW, AS_OF)
    with pytest.raises(LIB.DocError, match="signs last; still to sign"):
        sign(world, JORDAN, i)
    with pytest.raises(PermissionError, match="not asked"):
        sign(world, SAM, i)
    assert [x["id"] for x in AP.waiting(world, LEE)] == [i] and not AP.waiting(world, JORDAN)
    assert any(x["source"] == "signature" for x in FC.todo(world, LEE, AS_OF))
    assert any(x["kind"] == "signature" for x in OV.waiting(world, u(world, LEE), AS_OF))
    assert sign(world, LEE, i)["status"] == "in_review"
    with pytest.raises(LIB.DocError, match="signed it already"):
        sign(world, LEE, i)
    sign(world, DANA, i)
    assert [x["id"] for x in AP.waiting(world, JORDAN)] == [i]
    d = sign(world, JORDAN, i)
    assert (d["status"], d["approved_by"], d["author"], d["fingerprint"]) == ("effective", JORDAN, DANA, d["sha256"])
    meanings = [r["meaning"] for r in world.execute("select meaning from signatures where kind = 'document' "
                                                    "order by id")]
    assert meanings == ["Reviewed and approved", "Signed as author", "Approved for Quality"]
    with pytest.raises(psycopg.Error):
        world.execute("update doc_approvals set signed_at = now()")


def test_the_one_who_signs_for_quality_cannot_approve_their_own_document(world):  # noqa: F811
    (i,), _ = drafts(world, [A])
    several(world)
    for final in (LEE, JORDAN):
        with pytest.raises(LIB.DocError):
            AP.submit(world, DANA, i, plan(author=JORDAN, final=final), AS_OF)
    with pytest.raises(LIB.DocError, match="independent reviewer"):
        AP.submit(world, DANA, i, plan(author=JORDAN, final=DANA), AS_OF)
    assert LIB.get(world, i)["status"] == "draft"
    AP.submit(world, DANA, i, plan(author=JORDAN, final=SAM), AS_OF)
    assert [x["role"] for x in AP.slots(world, i)] == ["author", "independent"]
    sign(world, JORDAN, i)
    day = AS_OF + dt.timedelta(days=30)
    d = sign(world, SAM, i, effective_on=day)
    assert (d["status"], d["effective_date"]) == ("approved", day)
    assert LIB.take_effect_due(world, day) == [i]


def test_standing_in_for_quality_needs_a_reason_and_a_valid_qualification(world):  # noqa: F811
    (i,), _ = drafts(world, [A])
    several(world)
    with pytest.raises(LIB.DocError, match="in place of Quality"):
        AP.submit(world, DANA, i, plan(final=SAM), AS_OF)
    with pytest.raises(LIB.DocError, match="may not sign"):              # Sam's qualification ended yesterday
        AP.submit(world, DANA, i, plan(final=SAM, stand_in="on leave"), AS_OF + dt.timedelta(days=1))
    AP.submit(world, DANA, i, plan(final=SAM, stand_in="on leave"), AS_OF)
    assert AP.slots(world, i)[-1]["what"] == "on leave"
    sign(world, DANA, i)
    entry = world.execute("select id from doc_signers where email = %s", (SAM,)).fetchone()["id"]
    AP.end_signer(world, DANA, entry, AS_OF)
    with pytest.raises(PermissionError, match="has ended"):
        sign(world, SAM, i)


def test_sending_back_starts_again_without_signatures(world):  # noqa: F811
    (i,), _ = drafts(world, [A])
    several(world)
    AP.submit(world, DANA, i, plan(experts=[(LEE, "Warehouse")]), AS_OF)
    sign(world, DANA, i)
    with pytest.raises(PermissionError, match="not asked"):
        AP.send_back(world, SAM, i, "no")
    AP.send_back(world, LEE, i, "Step 4 is not how we do it")
    assert LIB.get(world, i)["status"] == "draft" and not AP.waiting(world, LEE)
    AP.submit(world, DANA, i, plan(experts=[(LEE, "Warehouse")]), AS_OF)
    assert [x["signed_at"] for x in AP.slots(world, i)] == [None] * 3
    assert world.execute("select count(*) as n from doc_approvals where signed_at is not null").fetchone()["n"] == 1


def test_who_may_be_named(world):  # noqa: F811
    (i,), _ = drafts(world, [A])
    with pytest.raises(LIB.DocError, match="first name"):
        AP.set_rule(world, DANA, True, "procedure", AS_OF)
    with pytest.raises(PermissionError, match="someone else"):
        AP.add_signer(world, DANA, DANA, "quality", "me", valid_until=None, today=AS_OF)
    with pytest.raises(LIB.DocError, match="recorded"):
        AP.add_signer(world, DANA, SAM, "independent", " ", valid_until=None, today=AS_OF)
    several(world)
    for bad, why in ((plan(author=""), "name the author"), (plan(experts=[(DANA, "x")]), "signs once"),
                     (plan(experts=[(LEE, "")]), "responsible"), (plan(author="nobody@x.example"), "not a person"),
                     (plan(final=LEE), "may not sign")):
        with pytest.raises(LIB.DocError, match=why):
            AP.submit(world, DANA, i, bad, AS_OF)
    only = world.execute("select id from doc_signers where email = %s", (JORDAN,)).fetchone()["id"]
    with pytest.raises(LIB.DocError, match="another person first"):
        AP.end_signer(world, DANA, only, AS_OF)
    assert AP.signers(world, AS_OF)["quality"] == [JORDAN]


def test_a_number_already_in_force_is_still_refused_at_the_last_signature(world):  # noqa: F811
    (i, _j), _ = drafts(world, [A, B])
    several(world)
    AP.submit(world, DANA, i, plan(), AS_OF)
    sign(world, DANA, i)
    sign(world, JORDAN, i)
    (k,), _ = drafts(world, [("0100.09 Document Control.txt", cover("0100", "09", "Document control"))])
    with pytest.raises(LIB.DocError, match="new revision"):
        AP.submit(world, DANA, k, plan(), AS_OF)
    assert not AP.slots(world, k) and LIB.get(world, k)["status"] == "draft"


def test_the_api(world, db_url):  # noqa: F811
    (i,), _ = drafts(world, [A])
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))

    def login(e):
        assert c.post("/api/login", json={"email": e, "password": PW}).status_code == 200

    login(DANA)
    v = c.post("/api/doc-signing/signers", json={"email": JORDAN, "role": "quality", "evidence": "letter"})
    assert v.status_code == 201 and v.json()["signers"]["quality"] == [JORDAN]
    assert c.post("/api/doc-signing/signers", json={"email": SAM, "role": "independent", "evidence": "x",
                                                    "valid_until": "soon"}).status_code == 400
    assert c.post("/api/doc-signing/rule", json={"several": "yes"}).status_code == 400
    assert c.post("/api/doc-signing/rule", json={"several": True, "reason": "procedure"}).json()["several"]
    assert c.post(f"/api/docs/{i}/submit").status_code == 409
    v = c.post(f"/api/docs/{i}/submit", json=plan(experts=[(LEE, "Warehouse")])).json()
    assert [s["role"] for s in v["approval"]["slots"]] == ["author", "expert", "quality"]
    assert c.post(f"/api/docs/{i}/sign", json={"password": PW}).status_code == 200
    login(LEE)                                                     # no right to edit documents, but asked to sign
    assert c.post("/api/doc-signing/rule", json={"several": False, "reason": "x"}).status_code == 403
    assert c.post(f"/api/docs/{i}/sign", json={"password": PW}).status_code == 200
    login(JORDAN)
    assert c.post(f"/api/docs/{i}/sign", json={"password": PW}).json()["status"] == "effective"
    assert c.post(f"/api/docs/{i}/sign", json={"password": PW}).status_code == 409
    entry = c.get("/api/doc-signing").json()["entries"][0]["id"]
    assert c.post(f"/api/doc-signing/signers/{entry}/end").status_code == 409
    with DB.connect(db_url) as conn:
        assert LIB.several(conn)
