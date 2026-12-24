"""The plan of a corrective action approved before it is carried out, and requests to suppliers (ADR-0068): an
approval holds only for what was signed, whoever entered a supplier's answer does not decide on it, lateness counts
from the day first asked for, records are kept. Fictional data only."""

import datetime as dt
import io
from zoneinfo import ZoneInfo

import openpyxl
import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_documents import AS_OF, DEMO, PW
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub.app import create_app
from wqops.hub.quality import capa_plan as P
from wqops.hub.quality import records as Q
from wqops.hub.quality import scar_rules as R
from wqops.hub.quality import scars as S

DANA, SAM, JORDAN, LEE = "dana@demo.example", "sam@demo.example", "jordan@demo.example", "lee@demo.example"
T = AS_OF
DUE = str(T + dt.timedelta(days=30))
CHECK = {"collect": "Incoming inspection of the next lots", "analyse": "Share of failed units", "sample": "3 lots, "
         "the plan in use", "from": str(T), "to": DUE, "why": "Three lots arrive in a month", "owner": SAM,
         "criteria": "No lot rejected for this defect"}


@pytest.fixture
def world(conn):
    Acc.sync(conn, DEMO)
    for e in (DANA, SAM, JORDAN, LEE):
        Acc.set_password(conn, e, PW)
    return conn


def u(conn, e):
    return Acc.get(conn, e)


def started(conn):
    c = Q.create_capa(conn, SAM, kind="corrective", title="Thread out of tolerance", description="Bolts do not fit",
                      owner=SAM, risk="high")
    Q.submit_capa(conn, c["id"], SAM)
    Q.update_capa(conn, c["id"], SAM, containment="Lot held", root_cause="Worn die")
    a = Q.add_action(conn, c["id"], SAM, "Change the die every 20000 parts", today=T)
    return c["id"], a["id"]


def test_without_the_setting_nothing_changes(world):
    cid, _ = started(world)
    assert Q.plan_actions(world, cid, SAM)["status"] == "implementation"


def test_the_plan_is_approved_as_it_stands(world):
    P.set_settings(world, DANA, True, None)
    cid, aid = started(world)
    with pytest.raises(Q.QualityError, match="plan is not approved"):
        Q.plan_actions(world, cid, SAM)
    with pytest.raises(Q.QualityError, match=r"an owner, a date, the evidence there will be; the effect on"):
        P.approve(world, u(world, JORDAN), cid, "plan", PW)
    P.update_action(world, SAM, cid, aid, {"owner": LEE, "due": DUE, "planned": "Die change record"})
    P.update(world, SAM, cid, {"effect": "None: the drawing and the material stay as they are", "source": "supplier"})
    with pytest.raises(PermissionError, match="other than the owner"):
        P.approve(world, u(world, SAM), cid, "plan", PW)
    with pytest.raises(Q.SignatureError):
        P.approve(world, u(world, JORDAN), cid, "plan", "wrong")
    P.approve(world, u(world, JORDAN), cid, "plan", PW)
    # a change ends the approval; putting it back does not need another signature
    P.update_action(world, SAM, cid, aid, {"due": str(T + dt.timedelta(days=60))})
    with pytest.raises(Q.QualityError, match="changed since"):
        Q.plan_actions(world, cid, SAM)
    P.update_action(world, SAM, cid, aid, {"due": DUE})
    Q.plan_actions(world, cid, SAM)
    Q.action_done(world, aid, LEE, False, "Record 12 signed")          # done is progress, not another plan
    assert P.approval(world, Q.capa(world, cid), "plan")["holds"] is True
    with pytest.raises(Q.QualityError, match="done does not change"):
        P.update_action(world, SAM, cid, aid, {"owner": SAM})
    late = Q.add_action(world, cid, SAM, "Tell the other site", owner=LEE, due=DUE, kind="preventive", today=T)
    Q.action_done(world, late["id"], LEE, False, "Told")
    with pytest.raises(Q.QualityError, match="plan is not approved"):
        Q.to_effectiveness(world, cid, SAM)
    P.approve(world, u(world, JORDAN), cid, "plan", PW)
    Q.to_effectiveness(world, cid, SAM)
    with pytest.raises(psycopg.errors.RaiseException):
        world.execute("delete from capa_approvals")


def test_the_check_is_approved_before_its_result(world):
    P.set_settings(world, DANA, True, None)
    cid, aid = started(world)
    P.update_action(world, SAM, cid, aid, {"owner": LEE, "due": DUE, "planned": "Record"})
    P.update(world, SAM, cid, {"effect": "None"})
    P.approve(world, u(world, JORDAN), cid, "plan", PW)
    Q.plan_actions(world, cid, SAM)
    Q.action_done(world, aid, LEE, False, "Record 12")
    Q.to_effectiveness(world, cid, SAM)
    j = u(world, JORDAN)
    with pytest.raises(Q.QualityError, match="effectiveness check is not approved"):
        Q.effectiveness(world, cid, j, PW, "effective", "3 lots good")
    P.update(world, SAM, cid, {"check_plan": {**CHECK, "criteria": ""}})
    with pytest.raises(Q.QualityError, match="what counts as effective"):
        P.approve(world, j, cid, "check", PW)
    with pytest.raises(Q.QualityError, match="before its first"):
        P.update(world, SAM, cid, {"check_plan": {"to": str(T - dt.timedelta(days=1))}})
    P.update(world, SAM, cid, {"check_plan": CHECK})
    P.approve(world, j, cid, "check", PW)
    # not effective: another round needs its check approved again
    Q.effectiveness(world, cid, j, PW, "ineffective", "Lot 2 failed")
    Q.to_effectiveness(world, cid, SAM)
    with pytest.raises(Q.QualityError, match="effectiveness check is not approved"):
        Q.effectiveness(world, cid, j, PW, "effective", "3 lots good")
    P.approve(world, j, cid, "check", PW)
    assert Q.effectiveness(world, cid, j, PW, "effective", "3 lots good")["status"] == "closed"
    with pytest.raises(Q.QualityError, match="cannot change"):
        P.update(world, SAM, cid, {"effect": "x"})
    ws = openpyxl.load_workbook(io.BytesIO(P.book(world, "Demo", T, ZoneInfo("UTC")))).worksheets[0]
    assert any("Thread out of tolerance" in [c.value for c in row] for row in ws.iter_rows())


def test_working_days():
    friday = dt.date(2026, 10, 30)
    assert R.working_days(friday, 1) == dt.date(2026, 11, 2) and R.working_days(friday, 5) == dt.date(2026, 11, 6)


def test_a_request_from_sent_to_closed(world):
    P.set_settings(world, DANA, False, 5)
    n = Q.create_ncr(world, JORDAN, title="Cuffs leak", description="Cuffs lose air", item_code="PUMP-1",
                     quantity=10, severity="minor", supplier="Harbor Parts (Demo)")
    s = S.create(world, LEE, {"ncr_id": n["id"]})
    assert (s["name"], s["supplier"], s["issue"]) == ("SCAR-00001", "Harbor Parts (Demo)", "Cuffs lose air")
    with pytest.raises(S.ScarError, match="already has an open request"):
        S.create(world, LEE, {"ncr_id": n["id"]})
    with pytest.raises(S.ScarError, match="the day the answer is due"):
        S.send(world, LEE, s["id"], T)
    S.update(world, LEE, s["id"], {"due": DUE})
    s = S.send(world, LEE, s["id"], T)
    assert s["contain_due"] == R.working_days(T, 5) and s["first_due"] == s["due"]
    with pytest.raises(S.ScarError, match="fixed"):
        S.update(world, LEE, s["id"], {"issue": "Something else"})
    with pytest.raises(psycopg.errors.RaiseException, match="fixed"):
        world.execute("update scars set issue = 'x' where id = %s", (s["id"],))
    assert S.view(world, s["id"], T + dt.timedelta(days=9))["late"] == {"answer": False, "containment": True}
    S.contained(world, LEE, s["id"], str(T), T)
    with pytest.raises(S.ScarError, match="Root cause, Permanent corrective action"):
        S.answer(world, JORDAN, s["id"], {"problem": "Leak"}, on=None, today=T)
    good = {"root_cause": "Glue cured too short", "corrective": "Timer on the oven"}
    S.answer(world, JORDAN, s["id"], good, on=str(T), today=T)
    with pytest.raises(PermissionError, match="did not enter"):
        S.decide(world, u(world, JORDAN), s["id"], PW, accept=True, today=T)
    with pytest.raises(S.ScarError, match="what is missing"):
        S.decide(world, u(world, DANA), s["id"], PW, accept=False, due=DUE, today=T)
    later = T + dt.timedelta(days=40)
    S.decide(world, u(world, DANA), s["id"], PW, accept=False, note="No evidence", due=str(later), today=T)
    S.answer(world, LEE, s["id"], {**good, "corrective_done": "Timer in use"}, on=str(T), today=T)
    S.decide(world, u(world, DANA), s["id"], PW, accept=True, today=T)
    with pytest.raises(PermissionError, match="did not enter"):       # also the one whose answer was returned
        S.close(world, u(world, JORDAN), s["id"], PW, "3 lots good")
    with pytest.raises(S.ScarError, match="shown to work"):
        S.close(world, u(world, DANA), s["id"], PW, " ")
    assert S.close(world, u(world, DANA), s["id"], PW, "3 lots good")["status"] == "closed"
    v = S.view(world, s["id"], T)
    assert [a["decision"] for a in v["answers"]] == ["returned", "accepted"] and len(v["signatures"]) == 3
    assert S.pdf(world, s["id"], "Demo Company")[:5] == b"%PDF-"
    for sql in ("delete from scars", "update scar_answers set data = '{}'", "update scars set verification = 'x'"):
        with pytest.raises(psycopg.errors.RaiseException):
            world.execute(sql)


def test_a_returned_answer_stays_late(world):
    s = S.create(world, LEE, {"supplier": "Harbor Parts (Demo)", "issue": "Leak", "due": str(T)})
    S.send(world, LEE, s["id"], T)
    after = T + dt.timedelta(days=3)
    S.answer(world, JORDAN, s["id"], {"root_cause": "a", "corrective": "b"}, on=str(after), today=after)
    S.decide(world, u(world, DANA), s["id"], PW, accept=False, note="More", due=str(after), today=after)
    assert S.view(world, s["id"], after)["late"]["answer"] is True
    assert S.cancel(world, LEE, s["id"], "Supplier stopped trading")["status"] == "cancelled"


def test_api(db_url):
    with TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url)) as c, DB.connect(db_url) as conn:
        Acc.sync(conn, DEMO)
        for e in (LEE, JORDAN, SAM):
            Acc.set_password(conn, e, PW)
        c.post("/api/login", json={"email": LEE, "password": PW})
        assert c.post("/api/scars", json={"supplier": "X"}).status_code == 403
        assert c.put("/api/quality-capa-settings", json={"approve_plan": True}).status_code == 403
        c.post("/api/login", json={"email": JORDAN, "password": PW})
        assert c.put("/api/quality-capa-settings", json={"approve_plan": True, "contain_days": 5}).json()[
            "approve_plan"] is True
        cp = c.post("/api/quality/capas", json={"title": "Leak", "description": "Leak", "owner": SAM}).json()
        assert cp["planning"]["approve_plan"] is True and "the root cause" in cp["planning"]["plan"]["missing"]
        assert c.put(f"/api/quality-capa-plan/{cp['id']}", json={"team": [{"name": "Ann"}, {}]}).status_code == 200
        assert c.get(f"/api/quality/capas/{cp['id']}").json()["team"] == [{"name": "Ann", "title": "", "function": ""}]
        assert c.post(f"/api/quality-capa-plan/{cp['id']}/approve/plan", json={"password": PW}).status_code == 409
        s = c.post("/api/scars", json={"supplier": "Harbor", "capa_id": cp["id"]}).json()
        assert s["issue"] == "Leak" and c.get("/api/scars").json()[0]["name"] == s["name"]
        assert c.get(f"/api/scars/{s['id']}/request.pdf").content[:5] == b"%PDF-"
        assert c.post(f"/api/scars/{s['id']}/send").status_code == 409
        assert c.post(f"/api/scars/{s['id']}/explode").status_code == 404
        assert c.get("/api/quality-logs/corrective-action-log.xlsx").status_code == 200
