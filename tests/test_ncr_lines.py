"""Several nonconformities in one report, risk scores and a review board (ADR-0059). Fictional data; the risk bands
are made up for the tests."""

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_iqc import DANA, JORDAN, PW, SAM, u, world  # noqa: F401
from tests.test_iqc_layers import TODAY, all_checked, measure, plan, step
from tests.test_metrics import DEMO
from wqops.hub.app import create_app
from wqops.hub.quality import iqc as I
from wqops.hub.quality import ncr_lines as NL
from wqops.hub.quality import records as Q

SCALE = {"max": 5, "bands": [{"to": 20, "text": "Fine with a reason"}, {"to": 50, "text": "Two look at it"},
                             {"to": 80, "text": "The head agrees", "capa": True},
                             {"to": 125, "text": "Not permitted", "block": True}]}


def reject(conn, item, *found, qty=100, po="PO-9"):
    i = I.start(conn, JORDAN, item, qty, supplier="Gulf Fasteners", lot_no="L", po_no=po, today=TODAY)["id"]
    measure(conn, i)
    all_checked(conn, i)
    for d in found:
        step(conn, i, "defects", layer=2, **d)
    I.sign(conn, u(conn, JORDAN), i, PW, today=TODAY)
    return I.decide(conn, u(conn, SAM), i, PW, "Row compared by hand", today=TODAY)


def delivery(conn):
    p = plan(conn)
    for code in ("BOLT-S", "BOLT-L"):
        I.enable_plan(conn, u(conn, DANA), I.copy_plan(conn, JORDAN, p["id"], [code])[0]["id"], PW)
    dirt = {"characteristic": "Seal", "defect": "Dirt inside"}
    a = reject(conn, "BOLT-B", {**dirt, "units": "1-4"},
               {"characteristic": "Seal", "defect": "Open seal", "units": "4"})
    b = reject(conn, "BOLT-S", {**dirt, "units": "2"})
    c = reject(conn, "BOLT-L")
    assert a["ncr_id"] == b["ncr_id"] and c["ncr_id"] is None and c["status"] == "released"
    return a["ncr_id"]


def test_one_delivery_is_one_report(world):  # noqa: F811
    n = delivery(world)
    row = Q.ncr(world, n)
    assert (row["severity"], row["quantity"], row["item_code"], row["po_no"]) == ("major", 200, None, "PO-9")
    v = NL.view(world, row)["lines"]
    assert [(x["no"], x["description"], x["severity"]) for x in v] == [
        (1, "Pouch: Open seal", "critical"), (2, "Pouch: Dirt inside", "major")]
    assert [(r["item_code"], r["failed"], r["n"]) for r in v[1]["rates"]] == [
        ("BOLT-B", 4, 20), ("BOLT-L", 0, 20), ("BOLT-S", 1, 20)]       # the released item counts, with 0
    with pytest.raises(Q.QualityError, match="the inspection says"):
        NL.save(world, JORDAN, n, v[0]["id"], {"severity": "minor"})
    NL.save(world, JORDAN, n, v[0]["id"], {"rates": [{"item_code": "X", "failed": 0, "n": 1}]})
    assert NL.view(world, row)["lines"][0]["rates"][0]["failed"] == 1   # what was counted is not typed over
    assert reject(world, "BOLT-B", {"characteristic": "Print", "units": "1"}, po="PO-10")["ncr_id"] != n
    Q.contain(world, n, JORDAN, "Moved to the hold area")
    late = reject(world, "BOLT-B", {"characteristic": "Print", "units": "1"})
    assert late["ncr_id"] != n                                          # that report is being worked on already


def test_nothing_is_submitted_with_gaps(world):  # noqa: F811
    n = delivery(world)
    Q.contain(world, n, JORDAN, "Moved to the hold area")
    a, b = (x["id"] for x in NL.of(world, n))
    with pytest.raises(Q.QualityError, match="1: a disposition; 2: a disposition"):
        NL.submit(world, n, JORDAN, "")
    NL.save(world, JORDAN, n, a, {"disposition": "use_as_is", "scope": "PO-9"})
    NL.save(world, JORDAN, n, b, {"disposition": "rework", "scope": "PO-9"})
    with pytest.raises(Q.QualityError) as e:
        NL.submit(world, n, JORDAN, "")
    assert "each nonconforming piece" in str(e.value) and "why the rest of the lot" in str(e.value)
    assert "2: the work instructions" in str(e.value) and "risk" not in str(e.value)     # no scale: none asked
    with pytest.raises(Q.QualityError, match="up, each once"):
        NL.set_settings(world, DANA, [], {**SCALE, "bands": SCALE["bands"][::-1]})
    with pytest.raises(Q.QualityError, match="last band goes to 125"):
        NL.set_settings(world, DANA, [], {**SCALE, "bands": SCALE["bands"][:2]})
    NL.set_settings(world, DANA, [], SCALE)
    NL.save(world, JORDAN, n, a, {"pieces": "Swapped for good ones and destroyed", "lot_reason": "One in 20 pouches",
                                  "sev": 5, "occ": 5, "det": 4, "risk": "Not sterile", "rationale": "Seen by eye"})
    NL.save(world, JORDAN, n, b, {"instructions": "Clean and seal again", "sev": 3, "occ": 2, "det": 2,
                                  "risk": "Dirt", "rationale": "Easy to see"})
    with pytest.raises(Q.QualityError, match="with RPN 100 a deviation is not permitted"):
        NL.submit(world, n, JORDAN, "")
    with pytest.raises(Q.QualityError, match="1 to 5"):
        NL.save(world, JORDAN, n, a, {"sev": 6})
    NL.save(world, JORDAN, n, a, {"disposition": "scrap"})
    r = NL.submit(world, n, JORDAN, "")
    assert (r["status"], r["disposition"]) == ("dispositioned", "several") and "Scrap" in r["disposition_reason"]
    with pytest.raises(Q.QualityError, match="needs it to be"):
        NL.save(world, JORDAN, n, a, {"risk": "x"})
    with pytest.raises(psycopg.errors.RaiseException), world.transaction():
        world.execute("update ncr_lines set risk = 'x' where id = %s", (a,))


def fill(conn, n, sev=3):
    for x in NL.of(conn, n):
        NL.save(conn, JORDAN, n, x["id"], {"disposition": "use_as_is", "scope": "PO-9", "pieces": "Destroyed",
                                           "lot_reason": "Checked again", "sev": sev, "occ": 4, "det": 5,
                                           "risk": "r", "rationale": "w"})


def test_a_critical_one_used_as_it_is_takes_two_people(world):  # noqa: F811
    n = delivery(world)
    Q.contain(world, n, JORDAN, "Hold")
    fill(world, n)
    assert NL.submit(world, n, JORDAN, "")["status"] == "pending_approval"
    with pytest.raises(Q.QualityError):                                 # not the one who submitted
        Q.approve_disposition(world, n, u(world, JORDAN), PW)
    assert Q.approve_disposition(world, n, u(world, SAM), PW)["status"] == "pending_approval"
    with pytest.raises(Q.QualityError, match="signed this already"):
        Q.approve_disposition(world, n, u(world, SAM), PW)
    Q.reject_disposition(world, n, DANA, "Which pieces?")
    NL.submit(world, n, JORDAN, "")
    assert NL.signed(world, n) == []                                    # signed again after a change
    Q.approve_disposition(world, n, u(world, SAM), PW)
    assert Q.approve_disposition(world, n, u(world, DANA), PW)["status"] == "dispositioned"


def test_the_board_signs(world, db_url):  # noqa: F811
    with pytest.raises(Q.QualityError, match="at least two people"):
        NL.set_settings(world, DANA, [{"email": SAM}], None)
    with pytest.raises(Q.QualityError, match="account in use"):
        NL.set_settings(world, DANA, [{"email": SAM}, {"email": "x@y"}], None)
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))

    def login(e):
        c.post("/api/login", json={"email": e, "password": PW})

    login(DANA)
    board = [{"email": e, "function": f} for e, f in ((JORDAN, "Quality"), (SAM, "Operations"), (DANA, "President"))]
    assert c.put("/api/quality/review-board", json={"board": board, "scale": SCALE}).status_code == 200
    n = delivery(world)
    at = f"/api/quality/ncrs/{n}"
    login(SAM)
    assert c.put("/api/quality/review-board", json={"board": [], "scale": None}).status_code == 403
    login(JORDAN)
    c.post(f"{at}/contain", json={"containment": "Hold"})
    added = c.post(f"{at}/lines", json={"description": "Wrong label", "severity": "minor", "disposition": "scrap",
                                        "rates": [{"item_code": "BOLT-B", "failed": 1, "n": 5}]}).json()["lines"]
    assert added[2]["description"] == "Wrong label" and added[2]["missing"] == []
    out = c.post(f"{at}/withdraw-line", json={"id": added[2]["id"], "reason": "Same as 1"}).json()["lines"]
    assert out[2]["withdrawn"] == "Same as 1"
    fill(world, n, sev=4)
    v = c.post(f"{at}/disposition-lines", json={"reason": "Low risk"}).json()
    assert v["lines"][0]["rpn"] == 80 and v["lines"][0]["band"]["text"] == "The head agrees"
    assert [b["email"] for b in v["nc"]["waiting_for"]["people"]] == [SAM, DANA] and v["nc"]["waiting_for"]["more"] == 2
    login(SAM)
    r = c.post(f"{at}/approve", json={"password": PW})
    assert r.status_code == 409 and "corrective action is linked first" in r.json()["detail"]
    Q.create_capa(world, JORDAN, kind="corrective", title="Seals", description="d", ncr_ids=[n])
    r = c.post(f"{at}/approve", json={"password": PW, "note": "Agreed at the meeting"}).json()
    assert r["status"] == "pending_approval" and r["nc"]["signed"][0]["function"] == "Operations"
    login(DANA)
    r = c.post(f"{at}/approve", json={"password": PW}).json()
    assert r["status"] == "dispositioned" and len(r["signatures"]) == 2


def test_a_report_without_lines_works_as_before(world):  # noqa: F811
    n = Q.create_ncr(world, JORDAN, title="Burrs", description="On the edge", quantity=5)["id"]
    Q.contain(world, n, JORDAN, "Hold")
    with pytest.raises(Q.QualityError, match="no separate nonconformities"):
        NL.submit(world, n, JORDAN, "")
    Q.submit_disposition(world, n, JORDAN, "use_as_is", 5, "Harmless")
    assert Q.approve_disposition(world, n, u(world, SAM), PW)["status"] == "dispositioned"
