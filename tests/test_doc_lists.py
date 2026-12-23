"""The master list and the review log as workbooks, and why a document was reviewed (ADR-0057). Fictional data only."""

import datetime as dt
import io

import openpyxl
import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_doc_control import DANA, JORDAN, LEE, PW, SAM, D, T, files_dir, in_review, u, world  # noqa: F401
from tests.test_doc_sets import add
from tests.test_documents import DEMO, file
from wqops.hub.app import create_app
from wqops.hub.docs import control as CTL
from wqops.hub.docs import library as LIB
from wqops.hub.docs import lists as DL


def sheet(data: bytes, n: int = 0) -> list[dict]:
    ws = openpyxl.load_workbook(io.BytesIO(data)).worksheets[n]
    head, *rows = ws.iter_rows(values_only=True)
    return [dict(zip(head, r, strict=True)) for r in rows]


def test_the_review_log(world):  # noqa: F811
    doc = in_review(world)
    LIB.approve(world, u(world, SAM), doc["id"], PW, T)
    world.execute("update documents set owning_dept = 'QUA', old_number = '8.0' where id = %s", (doc["id"],))
    (r,) = sheet(DL.review_book(world, "Harbor", T))
    first = CTL.next_review(world, LIB.get(world, doc["id"]))
    assert list(r) == ["Previous Doc. ID", "Doc. ID", "Document title", "Version No.", "Effective date",
                       "Owning function", "Review type", "Review date", "Outcome", "Changes required (Y/N)",
                       "Reference (ECR/CAPA/Audit)", "Reviewer", "Approval (QA)", "Next review due", "Comments"]
    assert [r[k] for k in ("Doc. ID", "Previous Doc. ID", "Owning function", "Review date")] == \
        ["QP-08", "8.0", "QUA", None]
    assert r["Next review due"].date() == first
    with pytest.raises(CTL.ControlError, match="record behind it"):
        CTL.record_review(world, JORDAN, doc["id"], "no_change", "", today=T, why="audit")
    with pytest.raises(CTL.ControlError, match="why it is reviewed"):
        CTL.record_review(world, JORDAN, doc["id"], "no_change", "", today=T, why="mood")
    with pytest.raises(CTL.ControlError, match="only a periodic"):
        CTL.record_review(world, JORDAN, doc["id"], "postponed", "later", today=T, why="audit", reference="A-1",
                          next_due=(T + D(days=9)).isoformat())
    a = CTL.record_review(world, JORDAN, doc["id"], "no_change", "=1+1", today=T + D(days=40), why="audit",
                          reference="AUD-07")
    assert sheet(DL.review_book(world, "Harbor", T))[0]["Comments"] == "=1+1; waiting for approval"
    CTL.decide_review(world, u(world, DANA), a["id"], True, password=PW)
    assert CTL.next_review(world, LIB.get(world, doc["id"])) == first             # an audit does not move the interval
    b = CTL.record_review(world, JORDAN, doc["id"], "no_change", "", today=T + D(days=50))
    CTL.decide_review(world, u(world, DANA), b["id"], True, password=PW)
    x, y = sheet(DL.review_book(world, "Harbor", T))
    names = {e: u(world, e)["name"] for e in (JORDAN, DANA)}
    assert (x["Review type"], x["Reference (ECR/CAPA/Audit)"], x["Outcome"], x["Changes required (Y/N)"]) == \
        ("Trigger-based (audit)", "AUD-07", "Suitable, adequate, effective", "N")
    assert (x["Reviewer"], x["Approval (QA)"], x["Next review due"]) == (names[JORDAN], names[DANA], None)
    assert y["Review type"] == "Periodic review" and y["Next review due"].date() == CTL.add_months(T + D(days=50), 36)
    with pytest.raises(psycopg.errors.RaiseException):
        world.execute("update doc_reviews set reference = 'other' where id = %s", (a["id"],))


def test_the_master_list(world, db_url):  # noqa: F811
    doc = in_review(world)
    LIB.approve(world, u(world, SAM), doc["id"], PW, T)
    CTL.set_type(world, JORDAN, "spec", None, 30, True)
    add(world, "SP-CL-C02", "02: Drawings")
    rev = LIB.new_revision(world, JORDAN, doc["id"], name="QP-08 Rev D.pdf",
                           data=file("QP-08 Control of Nonconforming Product Rev B")[1], revision="D")
    LIB.submit(world, JORDAN, rev["id"])
    LIB.approve(world, u(world, SAM), rev["id"], PW, T)
    world.execute("update documents set title = '=cmd()' where id = %s", (rev["id"],))
    data = DL.master_book(world, "Harbor & Sons", T)
    now, old, products = (sheet(data, i) for i in range(3))
    assert [(r["Doc. ID"], r["Version No."], r["Status"]) for r in now] == [
        ("QP-08", "D", "in effect"), ("SP-CL-C02", "01", "in effect")]
    assert now[0]["Approved by"] == u(world, SAM)["name"] and now[0]["Document title"] == "=cmd()"
    assert openpyxl.load_workbook(io.BytesIO(data)).worksheets[0]["B2"].data_type == "s"          # text, not a formula
    assert [(r["Doc. ID"], r["Version No."]) for r in old] == [("QP-08", "C")] and "D" in old[0]["Why it is obsolete"]
    assert (products[0]["Items"], products[0]["Chapters and versions"]) == ("1210, 1220", "02.01")
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))
    c.post("/api/login", json={"email": LEE, "password": PW})
    r = c.get("/api/doc-lists/master-list.xlsx")
    assert r.status_code == 200 and "master-list-" in r.headers["content-disposition"] and sheet(r.content)
    assert c.get("/api/doc-lists/review-log.xlsx").status_code == 200
    assert c.get("/api/doc-lists/other.xlsx").status_code == 404
    assert dt.date.fromisoformat(r.headers["content-disposition"].split("master-list-")[1][:10])
