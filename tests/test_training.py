"""Reading before a revision takes effect, refreshers and the training matrix (ADR-0052). Fictional data only."""

import io

import openpyxl
import pytest
from fastapi.testclient import TestClient

from tests.test_doc_control import DANA, JORDAN, LEE, PW, SAM, D, T, files_dir, in_review, u, world  # noqa: F401
from tests.test_documents import DEMO, file
from wqops.hub import db as DB
from wqops.hub.app import create_app
from wqops.hub.docs import control as CTL
from wqops.hub.docs import library as LIB
from wqops.hub.docs import training as TM
from wqops.hub.quality import records as Q


def first(conn):
    CTL.set_type(conn, JORDAN, "procedure", 36, 30, read_first=True)
    return in_review(conn)


def ack(conn, doc, who):
    r = conn.execute("select id from doc_training where document_id = %s and email = %s and status = 'pending'",
                     (doc["id"], who)).fetchone()
    return CTL.acknowledge(conn, u(conn, who), r["id"], PW)


def test_a_revision_waits_until_it_is_read(world):  # noqa: F811
    doc = first(world)
    with pytest.raises(LIB.DocError, match="choose a later day"):
        LIB.approve(world, u(world, SAM), doc["id"], PW, T)
    assert LIB.get(world, doc["id"])["status"] == "in_review"                 # nothing was signed
    LIB.approve(world, u(world, SAM), doc["id"], PW, T, T + D(days=7))
    recs = CTL.training(world, document_id=doc["id"], today=T)
    assert {r["email"] for r in recs} == {DANA, LEE} and recs[0]["due"] == (T + D(days=6)).isoformat()
    ack(world, doc, LEE)
    assert LIB.take_effect_due(world, T + D(days=7)) == [] and LIB.take_effect_due(world, T + D(days=8)) == []
    held = LIB.get(world, doc["id"])
    assert (held["status"], held["held_since"]) == ("approved", T + D(days=7))
    told = world.execute("select email from notices where kind = 'alert'").fetchall()
    assert [r["email"] for r in told] == [JORDAN]                             # quality, once
    ack(world, doc, DANA)
    assert LIB.take_effect_due(world, T + D(days=9)) == [doc["id"]]
    now = LIB.get(world, doc["id"])
    assert (now["status"], now["effective_date"], now["held_since"]) == ("effective", T + D(days=9), None)
    assert len(CTL.training(world, document_id=doc["id"], today=T)) == 2      # nobody is asked twice


def test_quality_postpones_or_signs_it_into_effect(world):  # noqa: F811
    doc = first(world)
    LIB.approve(world, u(world, SAM), doc["id"], PW, T, T + D(days=7))
    late = T + D(days=7)
    LIB.take_effect_due(world, late)
    j = u(world, JORDAN)
    with pytest.raises(LIB.DocError, match="reason"):
        LIB.release(world, j, doc["id"], reason=" ", today=late, password=PW)
    with pytest.raises(LIB.DocError, match="after today"):
        LIB.release(world, j, doc["id"], reason="x", today=late, effective_on=late)
    p = LIB.release(world, j, doc["id"], reason="Lee is away", today=late, effective_on=late + D(days=5))
    assert (p["status"], p["effective_date"], p["held_since"]) == ("approved", late + D(days=5), None)
    with pytest.raises(Q.SignatureError):
        LIB.release(world, j, doc["id"], reason="needed on the floor", today=late, password="wrong")
    r = LIB.release(world, j, doc["id"], reason="needed on the floor", today=late, password=PW)
    assert (r["status"], r["effective_date"]) == ("effective", late)
    assert set(CTL.open_readers(world, doc["id"])) == {DANA, LEE}             # still asked for
    assert any("needed on the floor" in h["note"] and LEE in h["note"] for h in LIB.history(world, doc["id"]))
    with pytest.raises(LIB.DocError, match="waits for its readers"):
        LIB.release(world, j, doc["id"], reason="again", today=late, password=PW)


def test_refreshers_count_from_the_last_reading(world):  # noqa: F811
    doc = in_review(world)
    LIB.approve(world, u(world, SAM), doc["id"], PW, T)
    assert TM.refresh_due(world, T + D(days=4000)) == 0                       # no interval: never asked again
    ack(world, doc, LEE)
    world.execute("update documents set refresh_months = 12 where id = %s", (doc["id"],))
    last = world.execute("select done_at::date as d from doc_training where status = 'acknowledged'").fetchone()["d"]
    due = CTL.add_months(last, 12)
    assert TM.refresh_due(world, due - D(days=31)) == 0                       # Dana's first one is open: not twice
    assert TM.refresh_due(world, due - D(days=30)) == 1 and TM.refresh_due(world, due) == 0
    r = [x for x in CTL.training(world, email=LEE, today=due) if x["status"] == "pending"]
    assert [(x["round"], x["due"]) for x in r] == [(2, due.isoformat())]
    ack(world, doc, LEE)
    # a new revision that needs no reading keeps the interval running from the reading of the old one
    rev = LIB.new_revision(world, JORDAN, doc["id"], name="QP-08 Rev D.pdf",
                           data=file("QP-08 Control of Nonconforming Product Rev B")[1], revision="D")
    assert rev["refresh_months"] == 12
    LIB.submit(world, JORDAN, rev["id"])
    LIB.approve(world, u(world, SAM), rev["id"], PW, T)
    c = next(d for d in TM.matrix(world, last)["docs"] if d["id"] == rev["id"])["cells"]
    assert (c[LEE]["state"], c[LEE]["revision"], c[LEE]["next"]) == ("current", "C", due.isoformat())
    assert c[DANA]["state"] == "never" and c[SAM]["need"] == "no"
    assert TM.refresh_due(world, last) == 1                                   # Dana never read it: asked now


def book(docs, reads):
    wb = openpyxl.Workbook()
    wb.active.title = "Documents"
    wb.active.append(TM.DOC_COLS)
    ws = wb.create_sheet("Reading")
    ws.append(TM.READ_COLS)
    for r in docs:
        wb["Documents"].append(r)
    for r in reads:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_earlier_readings_come_in_as_recorded(world):  # noqa: F811
    doc = in_review(world)
    LIB.approve(world, u(world, SAM), doc["id"], PW, T)
    world.execute("update doc_training set status = 'waived', done_at = now() - interval '9 years', done_by = %s, "
                  "note = 'start clean'", (JORDAN,))
    name = world.execute("select name from users where email = %s", (LEE,)).fetchone()["name"]
    data = book(
        [["QP-08", "QUA", "8.0", "High (2 yr)", 24], ["QP-99", "", "", "", None], ["QP-08", "", "", "", 500]],
        [[name.upper(), "QP-08", "Yes", "C", T - D(days=100)], [SAM, "qp-08", "AS", "", None],
         [JORDAN, "QP-08", "yes", "B", (T - D(days=900)).isoformat()], ["Nobody", "QP-08", "yes", "C", T],
         [DANA, "QP-08", "maybe", "C", T], [DANA, "QP-08", "yes", "C", T + D(days=1)], [DANA, "QP-08", "yes", "", T]])
    p = TM.plan(world, TM.read_workbook(data), T)
    s = TM.summary(p)
    assert (s["documents"], s["readings"]) == (1, 2)
    assert [x["row"] for x in s["problems"]] == [3, 4, 5, 6, 7, 8] and s["rows_left"] == 6
    assert [(x["person"], x["read"], x["current"]) for x in s["other_revision"]] == [(JORDAN, "B", "C")]
    out = TM.apply(world, JORDAN, p, "matrix.xlsx", T)
    assert out["recorded"] == 2
    r = world.execute("select * from doc_training where email = %s and status = 'recorded'", (LEE,)).fetchone()
    assert r["done_by"] == JORDAN and "matrix.xlsx" in r["note"]
    assert Q.signatures(world, "doc_training", r["id"]) == []                 # not signed by Lee
    m = TM.matrix(world, T)
    d = next(x for x in m["docs"] if x["id"] == doc["id"])
    assert (d["department"], d["old_number"], d["refresh_months"]) == ("QUA", "8.0", 24)
    assert (d["cells"][LEE]["state"], d["cells"][LEE]["last"]) == ("current", (T - D(days=100)).isoformat())
    assert d["cells"][SAM]["state"] == "as_needed" and d["cells"][JORDAN]["state"] == "overdue"
    assert TM.apply(world, JORDAN, p, "matrix.xlsx", T) == {"recorded": 0, "opened": 0}      # again: nothing twice
    back = TM.read_workbook(TM.workbook(m))                                    # what is downloaded can be read again
    again = TM.summary(TM.plan(world, back, T))
    assert again["problems"] == [] and again["required"] == sum(p["required"] for p in m["people"])
    with pytest.raises(CTL.ControlError, match="not an Excel"):
        TM.read_workbook(b"no")


def test_matrix_and_release_through_the_web(db_url, world):  # noqa: F811
    doc = first(world)
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))
    with DB.connect(db_url) as conn:
        LIB.approve(conn, u(conn, SAM), doc["id"], PW, T, T + D(days=7))

    def login(e):
        assert c.post("/api/login", json={"email": e, "password": PW}).status_code == 200

    login(LEE)
    up = {"files": {"file": ("m.xlsx", book([], []))}}
    assert c.post("/api/training-matrix/import", **up).status_code == 403
    assert c.post(f"/api/docs/{doc['id']}/release", json={"reason": "x", "password": PW}).status_code == 403
    login(JORDAN)
    assert c.post("/api/training-matrix/import", **up).status_code == 409      # neither sheet has a row
    good = {"files": {"file": ("m.xlsx", book([], [[LEE, "QP-05", "yes", "", None]]))}}
    r = c.post("/api/training-matrix/import", **good).json()
    assert "recorded" not in r
    assert c.get("/api/training-matrix").status_code == 200
    assert c.get("/api/training-matrix.xlsx").content[:2] == b"PK"
    v = c.get("/api/doc-control").json()
    assert v["types"]["procedure"]["read_first"] is True
