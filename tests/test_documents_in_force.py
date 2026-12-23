"""Documents already in force when a company starts (ADR-0046): one signature for the compared list, what stops a
document and what only needs a reason, a version waiting for its day, closing the way in, further controlled types.
Every file is written here; nothing is real."""

import datetime as dt

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_doc_control import DANA, JORDAN, LEE, SAM, files_dir, u, world  # noqa: F401 - fixtures
from tests.test_document_formats import FM
from tests.test_documents import AS_OF, DEMO, PW
from wqops.hub import db as DB
from wqops.hub.app import create_app
from wqops.hub.docs import adoption as AD
from wqops.hub.docs import ai_classify as AIC
from wqops.hub.docs import classify as K
from wqops.hub.docs import control as CTL
from wqops.hub.docs import formats as NF
from wqops.hub.docs import library as LIB

BASIS = "Signed PDF copies in the quality share, compared with master list 42"


def cover(number, version, title, date=None):
    head = f"Title: {title}\nDocument Number: {number}\nVersion Number: {version}\n"
    return (head + (f"Effective Date: {date}\n" if date else "") + f"Purpose of {title}\nPage 1 of 1 {number}").encode()


def drafts(conn, files, by=DANA):
    LIB.set_number_formats(conn, JORDAN, FM)
    imp = LIB.new_import(conn, by, "folder")
    docs = [LIB.add_file(conn, imp["id"], *f) for f in files]
    LIB.extract_import(conn, imp["id"])
    AIC.run(conn, {"email": by, "roles": ["owner"]}, imp["id"], None, today=AS_OF)
    got = LIB.confirm_batch(conn, by, [d["id"] for d in docs])
    for i in got["left"]:
        LIB.confirm(conn, by, i, {"process": "other"})
    return [d["id"] for d in docs], got


def take(conn, ids, who=JORDAN, **kw):
    return AD.adopt(conn, u(conn, who), ids, today=AS_OF, **({"basis": BASIS, "accepted": "", "password": PW} | kw))


A = ("0100.08 Document Control.txt", cover("0100", "08", "Document control", "Apr 3, 2025"))
B = ("0150.02 Good Records.txt", cover("0150", "02", "Good records", "May 5, 2025"))


def test_one_signature_brings_the_list_in_force(world):  # noqa: F811
    ids, got = drafts(world, [A, B])
    assert got["confirmed"] == ids                                  # number and version agree in both places
    with pytest.raises(PermissionError, match="did not upload"):
        take(world, ids, who=DANA)
    with pytest.raises(LIB.DocError, match="original approvals"):
        take(world, ids, basis=" ")
    a = take(world, ids)
    for i, date in zip(ids, ("2025-04-03", "2025-05-05"), strict=True):
        d = LIB.get(world, i)
        assert (d["status"], d["adoption"], d["approved_by"]) == ("effective", a["id"], None)
        assert d["effective_date"].isoformat() == date and d["fingerprint"] == d["sha256"]
        assert BASIS in LIB.history(world, i)[-1]["note"]
    assert world.execute("select count(*) as n from signatures where kind = 'doc_adoption'").fetchone()["n"] == 1
    assert world.execute("select count(*) as n from doc_training").fetchone()["n"] == 0       # read long ago
    assert CTL.next_review(world, LIB.get(world, ids[0])) == dt.date(2028, 4, 3)
    with pytest.raises(LIB.DocError, match="list changed"):
        take(world, ids)
    with pytest.raises(psycopg.Error):
        world.execute("update doc_adoptions set basis = 'x'")


def test_remarks_need_a_reason_and_stay_in_the_history(world):  # noqa: F811
    ids, got = drafts(world, [("0550.03 Workplace Safety.txt", cover("0550", "04", "Workplace safety", "Apr 3, 2025")),
                              ("0600.05 Illness.txt", cover("0600", "05", "Illness"))])
    assert got["left"] == [ids[0]]                                  # two versions: a person looks at it
    rows = {r["id"]: r for r in AD.state(world, JORDAN, AS_OF)["rows"]}
    assert rows[ids[0]]["remarks"] == ["the title block says version 04"] and rows[ids[1]]["remarks"]
    with pytest.raises(LIB.DocError, match="remark"):
        take(world, ids)
    take(world, ids, accepted="Misprint; corrected at the next revision")
    assert "version 04: Misprint" in LIB.history(world, ids[0])[-1]["note"]
    blind = LIB.get(world, ids[1])
    assert blind["effective_date"] is None and CTL.next_review(world, blind) is None        # not made up
    assert [i["docs"] for i in LIB.check(world)["issues"] if i["kind"] == "no_review_date"] == [[ids[1]]]
    r = CTL.record_review(world, JORDAN, ids[1], "no_change", "", today=AS_OF)
    CTL.decide_review(world, u(world, SAM), r["id"], True, password=PW)
    assert CTL.next_review(world, blind) == CTL.add_months(AS_OF, 36)
    assert not [i for i in LIB.check(world)["issues"] if i["kind"] == "no_review_date"]
    assert any(x["id"] == ids[1] and x["effective_date"] is None for x in CTL.review_list(world, AS_OF))


def test_what_stops_a_document(world):  # noqa: F811
    old = ("0100.07 Document Control.txt", cover("0100", "07", "Document control", "Apr 3, 2023"))
    ids, _ = drafts(world, [A, old, ("0200 Licences.txt", b"Title: Licences\nDocument Number: 0200")])
    rows = {r["id"]: r for r in AD.state(world, JORDAN, AS_OF)["rows"]}
    assert all(rows[i]["stops"] for i in ids)
    with pytest.raises(LIB.DocError, match="Keep the others"):
        take(world, ids[:2])
    assert (rows[ids[0]]["obsolete"], rows[ids[1]]["obsolete"]) == (None, "replaced by revision 08")
    LIB.archive(world, DANA, ids[1], rows[ids[1]]["obsolete"])
    take(world, ids[:1])
    (again,), _ = drafts(world, [("0100.09 Document Control.txt", cover("0100", "09", "Document control",
                                                                      "Apr 3, 2026"))])
    with pytest.raises(LIB.DocError, match="as its new revision"):
        take(world, [again])


def test_a_version_approved_for_a_later_day_waits(world):  # noqa: F811
    day = AS_OF + dt.timedelta(days=20)
    nxt = ("0100.09 Document Control.txt", cover("0100", "09", "Document control", day.isoformat()))
    (now, later), _ = drafts(world, [A, nxt])
    with pytest.raises(LIB.DocError, match="take both"):
        take(world, [later])
    take(world, [now, later])
    assert [LIB.get(world, i)["status"] for i in (now, later)] == ["effective", "approved"]
    assert LIB.take_effect_due(world, day) == [later]
    assert [LIB.get(world, i)["status"] for i in (now, later)] == ["obsolete", "effective"]


def test_closed_means_approval_only(world):  # noqa: F811
    ids, _ = drafts(world, [A, B])
    with pytest.raises(LIB.DocError, match="reason"):
        AD.set_door(world, JORDAN, False, "")
    AD.set_door(world, JORDAN, False, "Library complete")
    with pytest.raises(LIB.DocError, match="closed"):
        take(world, ids)
    AD.set_door(world, JORDAN, True, "Forgotten appendix")
    take(world, ids)
    assert [d["is_open"] for d in AD.state(world, JORDAN, AS_OF)["door"]] == [True, False]


def test_a_company_can_put_specifications_under_control(world):  # noqa: F811
    spec = ("RS-TU-C04.01 Tubes.txt", cover("RS-TU-C04", "01", "Tubes", "Apr 3, 2025"))
    (kept,), _ = drafts(world, [spec])
    assert LIB.get(world, kept)["status"] == "confirmed" and not AD.state(world, JORDAN, AS_OF)["rows"]
    for bad in (("procedure", False), ("record", True)):
        with pytest.raises(CTL.ControlError, match="fixed"):
            CTL.set_type(world, JORDAN, bad[0], None, 30, bad[1])
    CTL.set_type(world, JORDAN, "spec", None, 30, True)
    CTL.set_type(world, JORDAN, "spec", None, 20)                    # other settings leave it on
    assert LIB.controlled(world) == K.CONTROLLED | {"spec"}
    take(world, [kept])                                               # what was only kept can follow
    new = LIB.new_revision(world, DANA, kept, name="RS-TU-C04.02 Tubes.txt", revision="02",
                           data=cover("RS-TU-C04", "02", "Tubes"))
    LIB.submit(world, DANA, new["id"])
    LIB.approve(world, u(world, JORDAN), new["id"], PW, AS_OF)
    assert LIB.get(world, kept)["status"] == "obsolete"
    with pytest.raises(CTL.ControlError, match="under approval already"):
        CTL.set_type(world, JORDAN, "spec", None, 30, False)


def test_a_wrong_version_stops_approval(world):  # noqa: F811
    seen = NF.marks("0550.03 Safety.pdf", "Document Number: 0550\nVersion Number: 04", FM)
    assert seen["versions"] == {"file": "03", "cover": "04"}
    assert NF.clashes("0550", seen, "04") == ["the file name says version 03"]
    assert "versions" not in NF.marks("0550.04 Safety.pdf", "Document Number: 0550\nVersion Number: 4", FM)
    (i,), _ = drafts(world, [("0550.03 Safety.txt", cover("0550", "04", "Safety"))])
    with pytest.raises(LIB.DocError, match="title block says version 04"):
        LIB.submit(world, DANA, i)


def test_the_api(world, db_url):  # noqa: F811
    ids, _ = drafts(world, [A, B])
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))

    def login(e):
        assert c.post("/api/login", json={"email": e, "password": PW}).status_code == 200

    body = {"ids": ids, "basis": BASIS, "password": PW}
    login(LEE)
    assert c.post("/api/docs-in-force", json=body).status_code == 403
    login(JORDAN)
    v = c.get("/api/docs-in-force").json()
    assert v["open"] and v["can_sign"] and [r["number"] for r in v["rows"]] == ["0100", "0150"]
    assert c.post("/api/docs-in-force", json=body | {"ids": ["1"]}).status_code == 400
    assert c.post("/api/docs-in-force", json=body | {"password": "wrong"}).status_code in (400, 401, 403, 409)
    v = c.post("/api/docs-in-force", json=body).json()
    assert not v["rows"] and v["past"][0]["documents"] == 2
    assert c.get(f"/api/docs/{ids[0]}").json()["adoption"]["signed_by"] == JORDAN
    assert c.post("/api/docs-in-force/door", json={"open": "no"}).status_code == 400
    assert not c.post("/api/docs-in-force/door", json={"open": False, "reason": "complete"}).json()["open"]
    assert c.post("/api/doc-types/spec", json={"training_days": 30, "controlled": True}).status_code == 200
    assert "spec" in c.get("/api/docs/meta").json()["controlled"]
    with DB.connect(db_url) as conn:
        assert LIB.controlled(conn) >= {"spec"}


def test_one_person_may_sign_and_says_why(world):  # noqa: F811
    ids, _got = drafts(world, [A, B])
    a = take(world, ids, who=DANA, alone="approved and in use already")
    assert (a["signed_by"], a["alone"]) == (DANA, "approved and in use already")
    d = LIB.get(world, ids[0])
    assert d["status"] == "effective" and "the same person: approved and in use already" in \
        LIB.history(world, ids[0])[-1]["note"]
    # nothing is said where it was not needed, and a new revision still needs somebody else
    more, _g = drafts(world, [("0200.01 Licences.txt", cover("0200", "01", "Licences", "May 5, 2025"))])
    assert take(world, more, alone="x")["alone"] == ""
    new = LIB.new_revision(world, DANA, ids[0], name="0100.09.txt", data=b"new", revision="09")
    LIB.submit(world, DANA, new["id"])
    with pytest.raises(PermissionError):
        LIB.approve(world, u(world, DANA), new["id"], PW, AS_OF)
