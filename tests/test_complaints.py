"""Complaints, step 17e (ADR-0017; dee-qms PLAN-COMPLAINT): what each step needs, the reporting decision made and
signed by someone other than the owner (WenQuest Ops asks and shows the deadline, never decides), exceptions,
closing by someone else with everything in place, records kept, the ISO checks reading complaints, and the API.
Fictional data only."""

import datetime as dt

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_documents import AS_OF, DEMO, PW
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub.app import create_app
from wqops.hub.ont import api as OA
from wqops.hub.quality import complaint_rules as CR
from wqops.hub.quality import complaints as C
from wqops.hub.quality import records as Q
from wqops.hub.system import qms as QMS

DANA, SAM, JORDAN, LEE = "dana@demo.example", "sam@demo.example", "jordan@demo.example", "lee@demo.example"
T = AS_OF
NO = {"q_harm": "no", "q_malfunction": "no", "q_recall": "no"}


@pytest.fixture
def world(conn):
    Acc.sync(conn, DEMO)
    for e in (DANA, SAM, JORDAN, LEE):
        Acc.set_password(conn, e, PW)
    return conn


def u(conn, e):
    return Acc.get(conn, e)


def received(conn, **kw):
    return C.create(conn, LEE, {"received_on": str(T - dt.timedelta(days=3)), "customer": "Bay Vet Clinic (Demo)",
                                "description": "Infusion pump alarm did not sound", "item_code": "PUMP-1",
                                **kw}, today=T)


def test_rules():
    assert CR.to_investigate({"description": "x"}) == ["an owner", "the product", "whether anyone was hurt (yes or no)"]
    a = CR.assessment({"q_harm": "yes"}, None, "")
    assert len(a["errors"]) == 4 and a["suggest"] == "report"
    assert CR.assessment({**NO, "q_recall": "yes"}, False, "Recall already reported")["exception"] is True
    assert CR.assessment(NO, False, "Cosmetic")["errors"] == [] and CR.assessment(NO, False, "x")["exception"] is False
    assert CR.to_close({"status": "assessed", "investigate": True, "investigation": "", "reportable": True,
                        "report_ref": "", "response": ""}) == [
        "the investigation's conclusion (or the reason, approved, for not investigating)",
        "the report's reference and the day it was made", "the reply to the customer"]


def test_from_receipt_to_close(world):
    with pytest.raises(C.ComplaintError, match="cannot be after today"):
        received(world, aware_on=str(T + dt.timedelta(days=1)))
    with pytest.raises(C.ComplaintError, match="on or before the day it was received"):
        received(world, aware_on=str(T - dt.timedelta(days=1)))
    c = received(world, injury="unknown")
    assert c["name"] == "CMP-00001" and c["aware_on"] == c["received_on"]
    with pytest.raises(C.ComplaintError, match=r"an owner.*whether anyone was hurt"):
        C.start(world, LEE, c["id"])
    C.update(world, u(world, LEE), c["id"], {"owner": JORDAN, "injury": "yes"}, today=T)
    C.start(world, LEE, c["id"])
    # once investigating, only Quality changes the owner
    with pytest.raises(PermissionError, match="Quality changes the owner"):
        C.update(world, u(world, LEE), c["id"], {"owner": LEE}, today=T)
    with pytest.raises(PermissionError, match="someone other than the owner reassigns"):
        C.update(world, u(world, JORDAN), c["id"], {"owner": SAM}, today=T)
    with pytest.raises(C.ComplaintError, match="customer cannot be emptied"):
        C.update(world, u(world, LEE), c["id"], {"customer": ""}, today=T)
    with pytest.raises(C.ComplaintError, match="investigation's conclusion first"):
        C.assess(world, u(world, SAM), c["id"], PW, answers=NO, reportable=False, reason="x")
    C.update(world, u(world, JORDAN), c["id"], {"investigation": "Alarm speaker failed; lot 7 affected",
                                                 "root_cause": "Supplier speaker change"}, today=T)
    with pytest.raises(PermissionError, match="other than the owner"):
        C.assess(world, u(world, JORDAN), c["id"], PW, answers=NO, reportable=False, reason="x")
    with pytest.raises(C.ComplaintError, match="answer: Did the device malfunction"):
        C.assess(world, u(world, SAM), c["id"], PW, answers={"q_harm": "yes", "q_recall": "no"}, reportable=True,
                 reason="Patient harm possible")
    with pytest.raises(Q.SignatureError):
        C.assess(world, u(world, SAM), c["id"], "wrong", answers={**NO, "q_harm": "yes"}, reportable=True,
                 reason="Patient harm possible")
    a = C.assess(world, u(world, SAM), c["id"], PW, answers={**NO, "q_harm": "yes"}, reportable=True,
                 reason="Patient harm possible")
    assert (a["status"], a["deadline_days"], a["deadline_on"]) == ("assessed", 30, c["aware_on"] + dt.timedelta(30))
    # what the decision rests on is fixed now, in code and in the database
    with pytest.raises(C.ComplaintError, match="is assessed"):
        C.update(world, u(world, JORDAN), c["id"], {"investigation": "changed"}, today=T)
    with pytest.raises(C.ComplaintError, match="its owner"):
        C.update(world, u(world, DANA), c["id"], {"owner": SAM}, today=T)
    with pytest.raises(psycopg.errors.RaiseException, match="fixed"):
        world.execute("update complaints set owner = %s where id = %s", (SAM, c["id"]))
    with pytest.raises(C.ComplaintError, match="cannot be cancelled"):
        C.cancel(world, LEE, c["id"], "duplicate")
    with pytest.raises(psycopg.errors.RaiseException, match="fixed"):
        world.execute("update complaints set reportable = false where id = %s", (c["id"],))
    with pytest.raises(C.ComplaintError, match=r"report.s reference.*reply to the customer"):
        C.close(world, u(world, SAM), c["id"], PW)
    C.update(world, u(world, JORDAN), c["id"], {"report_ref": "MDR-2026-0042", "reported_on": str(T),
                                                 "response": "Pump replaced; speaker supplier corrected"}, today=T)
    with pytest.raises(PermissionError, match="other than the owner closes"):
        C.close(world, u(world, JORDAN), c["id"], PW)
    done = C.close(world, u(world, DANA), c["id"], PW)
    assert done["status"] == "closed"
    assert [s["meaning"] for s in Q.signatures(world, "complaint", c["id"])] == ["Reportable", "Complaint closed"]
    with pytest.raises(psycopg.errors.RaiseException, match="closed"):
        world.execute("update complaints set response = 'x' where id = %s", (c["id"],))
    with pytest.raises(psycopg.errors.RaiseException, match="kept"):
        world.execute("delete from complaints")


def test_exceptions_no_investigation_and_cancel(world):
    c = received(world, injury="no", owner=JORDAN)
    C.start(world, LEE, c["id"])
    with pytest.raises(C.ComplaintError, match="give the reason"):
        C.no_investigation(world, SAM, c["id"], " ")
    C.no_investigation(world, SAM, c["id"], "Same event as CMP-00007, already investigated")
    a = C.assess(world, u(world, SAM), c["id"], PW, answers={**NO, "q_recall": "yes"}, reportable=False,
                 reason="The recall it belongs to was reported already")
    assert a["exception"] is True and a["deadline_on"] is not None
    n = C.open_ncr(world, JORDAN, c["id"])
    assert n["item_code"] == "PUMP-1" and C.get(world, c["id"])["ncr_id"] == n["id"]
    cp = C.open_capa(world, JORDAN, c["id"])
    assert [x["id"] for x in Q.capa_ncrs(world, cp["id"])] == [n["id"]]
    dup = received(world)
    with pytest.raises(C.ComplaintError, match="duplicate"):
        C.cancel(world, LEE, dup["id"], "")
    assert C.cancel(world, LEE, dup["id"], "duplicate of CMP-00001")["status"] == "cancelled"
    assert [x["name"] for x in C.listing(world, "open", T)] == ["CMP-00001"]


def test_iso_checks_read_complaints(world):
    QMS.enable(world, u(world, JORDAN), "iso13485", "2016", PW, T)
    c = received(world, injury="no", owner=JORDAN, aware_on=str(T - dt.timedelta(days=40)))
    C.start(world, LEE, c["id"])
    QMS.evaluate(world, "iso13485", T, "manual", JORDAN)
    r = QMS.latest(world, "iso13485")["results"]["complaints_assessed"]
    # received 3 days ago: still within the days to decide, nothing decided yet
    assert r["status"] == "unknown"
    C.update(world, u(world, JORDAN), c["id"], {"investigation": "User error", "response": "Shown how to use it"},
             today=T)
    a = C.assess(world, u(world, SAM), c["id"], PW, answers=NO, reportable=True, reason="Customer's regulator "
                                                                                       "asked for a report")
    assert a["deadline_on"] is not None                 # reportable with every answer no still has a deadline
    QMS.evaluate(world, "iso13485", T, "manual", JORDAN)
    # to be reported, not reported yet, still within the days: nothing decided to judge
    assert QMS.latest(world, "iso13485")["results"]["complaints_assessed"]["status"] == "unknown"
    C.update(world, u(world, JORDAN), c["id"], {"report_ref": "R-1", "reported_on": str(T)}, today=T)
    QMS.evaluate(world, "iso13485", T, "manual", JORDAN)
    res = QMS.latest(world, "iso13485")["results"]
    assert res["complaints_assessed"]["status"] == "met" and res["complaints_assessed"]["evidence"][0]["id"] == \
        f"c{c['id']}"
    assert res["complaints_handled"]["status"] == "met"         # the reply was recorded, though not closed yet


def test_complaints_api(db_url):
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.sync(conn, DEMO)
        for e in (DANA, SAM, JORDAN, LEE):
            Acc.set_password(conn, e, PW)

    def login(e):
        assert c.post("/api/login", json={"email": e, "password": PW}).status_code == 200

    day = str(OA.today(DEMO))
    login(LEE)
    assert c.post("/api/complaints", json={"received_on": day, "customer": "Clinic", "description": "x"}).status_code \
        == 403                                    # the warehouse sees quality, does not record it
    login(JORDAN)
    r = c.post("/api/complaints", json={"received_on": day, "customer": "Clinic", "description": "Leak",
                                        "item_code": "PUMP-1", "injury": "no", "owner": LEE})
    cid = r.json()["id"]
    assert c.post(f"/api/complaints/{cid}/start").json()["status"] == "investigation"
    assert c.put(f"/api/complaints/{cid}", json={"colour": "red"}).status_code == 409
    c.put(f"/api/complaints/{cid}", json={"investigation": "Seal damaged in transit"})
    v = c.post(f"/api/complaints/{cid}/assess", json={"answers": NO, "reportable": False, "reason": "No harm",
                                                      "password": PW}).json()
    assert v["status"] == "assessed" and v["deadline_on"] is None
    assert c.post(f"/api/complaints/{cid}/explode").status_code == 404
    assert c.get("/api/complaints?status=all").json()["complaints"][0]["name"] == "CMP-00001"
    c.__exit__(None, None, None)


# ---------------------------------------------------------------- the company's risk table and recipients (ADR-0067)

TABLE = {"severity": [{"name": "Slight"}, {"name": "Grave"}], "likelihood": [{"name": "Rare"}, {"name": "Often"}],
         "levels": [{"name": "Green", "rule": "none"}, {"name": "Yellow", "rule": "reason"},
                    {"name": "Red", "rule": "capa"}], "cells": [[1, 2], [2, 3]]}


def test_risk_table_rules():
    assert CR.check_risk(TABLE) == []
    assert "every cell" in CR.check_risk({**TABLE, "cells": [[1, 2], [2, None]]})[0]
    assert "every cell" in CR.check_risk({**TABLE, "cells": [[1, 2], [2, 4]]})[0]
    assert "each with a name" in CR.check_risk({**TABLE, "severity": [{"name": "Slight"}]})[0]
    assert "twice" in CR.check_risk({**TABLE, "likelihood": [{"name": "Rare"}, {"name": "rare "}]})[0]
    assert CR.risk(TABLE, 2, 2) == {"level": "Red", "rule": "capa"} and CR.risk(TABLE, 1, 1)["rule"] == "none"
    assert CR.risk(TABLE, 2, None) is None and CR.risk(TABLE, 3, 1) is None and CR.risk(None, 1, 1) is None


def ready(world, severity=None, likelihood=None, **kw):
    c = received(world, injury="no", owner=JORDAN, **kw)
    C.start(world, LEE, c["id"])
    return C.update(world, u(world, JORDAN), c["id"], {"investigation": "Speaker failed", "response": "Replaced",
                                                       "risk_severity": severity, "risk_likelihood": likelihood},
                    today=T)


def test_risk_decides_what_a_complaint_needs(world):
    C.set_settings(world, SAM, TABLE, False, [])
    with pytest.raises(C.ComplaintError, match="no field"):
        C.update(world, u(world, JORDAN), received(world)["id"], {"risk_level": "Green"}, today=T)   # looked up only
    c = ready(world)
    with pytest.raises(C.ComplaintError, match="choose the severity"):
        C.assess(world, u(world, SAM), c["id"], PW, answers=NO, reportable=False, reason="No harm")
    c = C.update(world, u(world, JORDAN), c["id"], {"risk_severity": 2, "risk_likelihood": 2}, today=T)
    assert (c["risk_level"], c["risk_rule"]) == ("Red", "capa")
    C.assess(world, u(world, SAM), c["id"], PW, answers=NO, reportable=False, reason="No harm")
    # a later change of the table leaves this complaint as it was decided
    C.set_settings(world, SAM, {**TABLE, "cells": [[1, 1], [1, 1]]}, False, [])
    C.update(world, u(world, JORDAN), c["id"], {"no_capa_reason": "Not needed"}, today=T)
    with pytest.raises(C.ComplaintError, match=r"a corrective action \(the risk is Red\)"):
        C.close(world, u(world, SAM), c["id"], PW)
    with pytest.raises(psycopg.errors.RaiseException, match="fixed"):
        world.execute("update complaints set risk_rule = 'none' where id = %s", (c["id"],))
    cp = C.open_capa(world, JORDAN, c["id"])
    world.execute("update capas set status = 'cancelled', cancel_reason = 'x' where id = %s", (cp["id"],))
    assert C.view(world, c["id"], T)["to_close"] == ["a corrective action (the risk is Red)"]
    # the middle level: a corrective action or the reason for none
    C.set_settings(world, SAM, TABLE, False, [])
    c = ready(world, 1, 2)
    C.assess(world, u(world, SAM), c["id"], PW, answers=NO, reportable=False, reason="No harm")
    with pytest.raises(C.ComplaintError, match="or the reason for none"):
        C.close(world, u(world, SAM), c["id"], PW)
    C.update(world, u(world, JORDAN), c["id"], {"no_capa_reason": "One case in 900, watched in the trend"}, today=T)
    assert C.close(world, u(world, SAM), c["id"], PW)["status"] == "closed"


def test_not_a_medical_device_and_two_recipients(world):
    C.set_settings(world, SAM, None, True, ["Regulator", "Manufacturer"])
    c = ready(world)
    with pytest.raises(C.ComplaintError, match="legally a medical device"):
        C.assess(world, u(world, SAM), c["id"], PW, answers=NO, reportable=False, reason="x")
    with pytest.raises(C.ComplaintError, match="not reported as one"):
        C.assess(world, u(world, SAM), c["id"], PW, answers={"q_device": "no"}, reportable=True, reason="x")
    a = C.assess(world, u(world, SAM), c["id"], PW, answers={"q_device": "no", "q_harm": "yes"}, reportable=False,
                 reason="A storage rack")
    assert (a["q_device"], a["q_harm"], a["exception"], a["deadline_on"]) == ("no", None, False, None)
    assert C.close(world, u(world, SAM), c["id"], PW)["status"] == "closed"
    c = ready(world)
    yes = {**NO, "q_device": "yes", "q_harm": "yes"}
    with pytest.raises(C.ComplaintError, match="choose who it is reported to"):
        C.assess(world, u(world, SAM), c["id"], PW, answers=yes, reportable=True, reason="Harm", report_to=["Press"])
    C.assess(world, u(world, SAM), c["id"], PW, answers=yes, reportable=True, reason="Harm",
             report_to=["Manufacturer", "Regulator"])
    j = u(world, JORDAN)
    with pytest.raises(C.ComplaintError, match="under each recipient"):
        C.update(world, j, c["id"], {"report_ref": "R-1"}, today=T)
    with pytest.raises(C.ComplaintError, match="not reported to Press"):
        C.update(world, j, c["id"], {"reports": {"Press": {"ref": "x"}}}, today=T)
    with pytest.raises(C.ComplaintError, match="after today"):
        C.update(world, j, c["id"], {"reports": {"Regulator": {"ref": "x", "on": str(T + dt.timedelta(1))}}}, today=T)
    one = C.update(world, j, c["id"], {"reports": {"Regulator": {"ref": "R-1", "on": str(T)}}}, today=T)
    assert one["reported_on"] is None                   # one of two is not reported yet
    late = C.view(world, c["id"], one["deadline_on"] + dt.timedelta(1))
    assert late["report_late"] is True and late["to_close"] == [
        "the report to Manufacturer: its reference and the day it was made"]
    both = C.update(world, j, c["id"], {"reports": {"Manufacturer": {"ref": "M-7",
                                                                     "on": str(T - dt.timedelta(1))}}}, today=T)
    assert (both["report_ref"], both["reported_on"]) == ("Regulator: R-1; Manufacturer: M-7", T)
    assert [x["id"] for x in C.listing(world, "reportable", T)] == [c["id"]]
    assert C.close(world, u(world, SAM), c["id"], PW)["status"] == "closed"


def test_complaint_settings_api(db_url):
    with TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url)) as c, DB.connect(db_url) as conn:
        Acc.sync(conn, DEMO)
        for e in (LEE, JORDAN):
            Acc.set_password(conn, e, PW)
        c.post("/api/login", json={"email": LEE, "password": PW})
        assert c.put("/api/complaint-settings", json={"risk": None}).status_code == 403
        c.post("/api/login", json={"email": JORDAN, "password": PW})
        assert c.put("/api/complaint-settings", json={"risk": {**TABLE, "cells": []}}).status_code == 409
        assert c.put("/api/complaint-settings", json={"risk": TABLE, "ask_device": True,
                                                      "recipients": ["A", "a "]}).status_code == 409
        r = c.put("/api/complaint-settings", json={"risk": TABLE, "ask_device": True, "recipients": ["Regulator", ""]})
        assert r.json()["recipients"] == ["Regulator"] and r.json()["risk"]["levels"][2]["rule"] == "capa"
        assert c.get("/api/complaints").json()["settings"]["ask_device"] is True
