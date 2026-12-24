"""The first article of a delivery (ADR-0070): over the inspections of one purchase order, hinted from the records,
decided by someone who inspected none of it, never approved over a failed inspection. People of the review board who
join when needed. Fictional data; the sampling table is made up."""

from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_iqc import DANA, JORDAN, PW, SAM, u, world  # noqa: F401
from tests.test_iqc_layers import TODAY, all_checked, measure, plan
from tests.test_metrics import DEMO
from wqops.hub.app import create_app
from wqops.hub.quality import first_lot as F
from wqops.hub.quality import iqc as I
from wqops.hub.quality import logs as LOG
from wqops.hub.quality import ncr_lines as NL
from wqops.hub.quality import records as Q


def begin(conn, item="BOLT-B", po="PO-7"):
    return I.start(conn, JORDAN, item, 100, supplier="Gulf Fasteners", lot_no="L-1", today=TODAY, po_no=po)["id"]


def signed(conn, i, good=True):
    all_checked(conn, i)
    measure(conn, i, (10, 10, 10 if good else 11))
    I.sign(conn, u(conn, JORDAN), i, PW, today=TODAY)


def test_from_a_hint_to_the_verdict(world):  # noqa: F811
    plan(world)
    i = begin(world)
    assert "No earlier inspection of BOLT-B" in F.hint(world, I.get(world, i))
    with pytest.raises(F.FirstLotError, match="choose why"):
        F.create(world, JORDAN, i, {"reasons": ["because"]})
    with pytest.raises(F.FirstLotError, match="other reason"):
        F.create(world, JORDAN, i, {"reasons": ["other"]})
    f = F.create(world, JORDAN, i, {"reasons": ["supplier", "new_product"]})
    assert (f["name"], f["reasons"]) == ("IFA-00001", ["new_product", "supplier"])
    with pytest.raises(F.FirstLotError, match="already"):
        F.create(world, JORDAN, i, {"reasons": ["restart"]})
    d = u(world, DANA)
    with pytest.raises(F.FirstLotError, match="signature on IQC-00001; the number of the change request; where the"):
        F.decide(world, d, f["id"], PW, verdict="approved")
    signed(world, i)
    F.update(world, JORDAN, f["id"], {"refs": {"change": "ECR-12"}, "risk_in": ["change"]})
    with pytest.raises(PermissionError, match="inspected none of it"):
        F.decide(world, u(world, JORDAN), f["id"], PW, verdict="approved")
    with pytest.raises(F.FirstLotError, match="write the conditions"):
        F.decide(world, d, f["id"], PW, verdict="conditional")
    with pytest.raises(Q.SignatureError):
        F.decide(world, d, f["id"], "wrong", verdict="approved")
    F.decide(world, d, f["id"], PW, verdict="approved")
    assert I.get(world, i)["status"] == "judged"                       # the lot itself waits for its own decision
    v = F.view(world, f["id"])
    assert v["passed"] and v["signatures"][0]["meaning"] == "First article: Approved"
    assert F.pdf(world, f["id"], "Demo")[:5] == b"%PDF-"
    for sql in ("update first_lots set comments = 'x'", "delete from first_lots",
                "update iqc_inspections set first_lot_id = null"):
        with pytest.raises(psycopg.errors.RaiseException):
            world.execute(sql)


def test_a_failed_inspection_is_not_approved(world):  # noqa: F811
    plan(world)
    i = begin(world)
    f = F.create(world, JORDAN, i, {"reasons": ["restart"]})
    F.update(world, JORDAN, f["id"], {"risk_in": ["ncr"]})
    signed(world, i, good=False)
    with pytest.raises(F.FirstLotError, match="failed: IQC-00001"):
        F.decide(world, u(world, DANA), f["id"], PW, verdict="approved")
    F.decide(world, u(world, DANA), f["id"], PW, verdict="rejected", comments="Too long")
    assert LOG.inspections(world, TODAY, ZoneInfo("UTC"))[-1]["kind"] == "FAI"


def test_one_purchase_order_and_the_hint_of_a_restart(world):  # noqa: F811
    plan(world)
    a = begin(world)
    f = F.create(world, JORDAN, a, {"reasons": ["new_product"]})
    b = begin(world)
    c = begin(world, po="PO-8")
    assert F.view(world, f["id"])["more"] == 1 and F.add(world, JORDAN, f["id"]) == 1
    assert [x["id"] for x in F.inspections(world, f["id"])] == [a, b]
    assert F.hint(world, I.get(world, c)) is None                      # inspected before, under another order
    world.execute("alter table iqc_inspections disable trigger user")
    world.execute("update iqc_inspections set created_at = created_at - interval '14 months', signed_at = null where "
                  "id in (%s, %s)", (a, b))
    world.execute("alter table iqc_inspections enable trigger user")
    assert F.hint(world, I.get(world, c)) is None                      # the company has not said how long is long
    F.set_restart_months(world, DANA, 12)
    assert "more than 12 months ago" in F.hint(world, I.get(world, c))
    F.void(world, DANA, f["id"], "Opened by mistake")
    assert I.get(world, a)["first_lot_id"] is None


def test_api(world, db_url):  # noqa: F811
    plan(world)
    i = begin(world)
    with TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url)) as c:
        c.post("/api/login", json={"email": JORDAN, "password": PW})
        v = c.get(f"/api/iqc/inspections/{i}").json()["first_article"]
        assert v["record"] is None and v["hint"] and "new_product" in v["reasons"]
        f = c.post("/api/first-lots", json={"inspection_id": i, "reasons": ["new_product"]}).json()["id"]
        assert c.get("/api/first-lots").json()["records"][0]["inspections"] == 1
        assert c.put("/api/first-lot-settings", json={"restart_months": 0}).status_code == 409
        assert c.post(f"/api/first-lots/{f}/decide", json={"verdict": "approved", "password": PW}).status_code == 409
        assert c.post(f"/api/first-lots/{f}/explode").status_code == 404
        assert c.get(f"/api/first-lots/{f}/report.pdf").content[:5] == b"%PDF-"


def report(conn, severity="minor"):
    n = Q.create_ncr(conn, JORDAN, title="Marks", description="Ink marks", quantity=5, severity="minor")["id"]
    Q.contain(conn, n, JORDAN, "Hold")
    NL.save(conn, JORDAN, n, None, {"description": "Ink marks", "severity": severity, "disposition": "use_as_is",
                                    "scope": "PO-7", "pieces": "Sorted out", "lot_reason": "Others are clean",
                                    "rates": [{"item_code": "BOLT-B", "failed": 1, "n": 5}]})
    NL.submit(conn, n, JORDAN, "")
    return n


def test_people_who_join_the_board_when_needed(world):  # noqa: F811
    with pytest.raises(Q.QualityError, match="always signs"):
        NL.set_settings(world, DANA, [{"email": SAM, "optional": True}, {"email": DANA, "optional": True}], None)
    NL.set_settings(world, DANA, [{"email": SAM}, {"email": DANA, "optional": True}], None)
    n = report(world)
    w = NL.waiting_for(world, Q.ncr(world, n))
    assert ([x["email"] for x in w["people"]], [x["email"] for x in w["may"]], w["more"]) == ([SAM], [DANA], 1)
    # who joins may sign first; the one who always signs still has to
    assert Q.approve_disposition(world, n, u(world, DANA), PW)["status"] == "pending_approval"
    assert Q.approve_disposition(world, n, u(world, SAM), PW)["status"] == "dispositioned"
    n = report(world)
    assert Q.approve_disposition(world, n, u(world, SAM), PW)["status"] == "dispositioned"     # nobody waits for DANA
    # a critical defect used as it is still needs two besides the one who submits
    n = report(world, "critical")
    assert Q.approve_disposition(world, n, u(world, SAM), PW)["status"] == "pending_approval"
    assert Q.approve_disposition(world, n, u(world, DANA), PW)["status"] == "dispositioned"
