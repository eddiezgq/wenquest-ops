"""Retained samples (ADR-0069): how long and how many, unknown stays unknown, pieces leave the shelf only when Quality
approves it, nothing is disposed of early or while the lot is under investigation. Fictional data only."""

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
from wqops.hub.quality import complaints as C
from wqops.hub.quality import lots_bought as L
from wqops.hub.quality import records as Q
from wqops.hub.quality import sample_rules as R
from wqops.hub.quality import samples as S

DANA, SAM, JORDAN, LEE = "dana@demo.example", "sam@demo.example", "jordan@demo.example", "lee@demo.example"
T = AS_OF
D = dt.date


@pytest.fixture
def world(conn):
    Acc.sync(conn, DEMO)
    for e in (DANA, SAM, JORDAN, LEE):
        Acc.set_password(conn, e, PW)
    S.set_settings(conn, DANA, {"min_years": 2, "after_expiry": 1, "check_months": 6,
                                "quantities": [{"name": "Tubes", "items": "T-*, X9", "qty": 4}]})
    return conn


def u(conn, e):
    return Acc.get(conn, e)


def put(conn, **kw):
    return S.create(conn, LEE, {"item_code": "T-50", "lot_no": "L1", "qty": 4, "place": "Shelf A2", **kw}, T)


def test_rules():
    p = {"min_years": 3, "after_expiry": 1}
    assert R.keep_until(D(2026, 1, 10), D(2027, 6, 1), False, **p) == D(2029, 1, 10)       # three years are longer
    assert R.keep_until(D(2026, 1, 10), D(2030, 6, 1), False, **p) == D(2031, 6, 1)        # expiry and a year are
    assert R.keep_until(D(2026, 1, 10), None, True, **p) == D(2029, 1, 10)
    assert R.keep_until(D(2026, 1, 10), None, False, **p) is None                          # unknown, not three years
    assert R.keep_until(D(2026, 1, 10), None, True, min_years=None, after_expiry=None) is None
    assert R.keep_until(D(2024, 2, 29), None, True, **p) == D(2027, 2, 28)
    assert R.add_months(D(2026, 1, 31), 1) == D(2026, 2, 28) and R.add_months(D(2026, 11, 15), 3) == D(2027, 2, 15)
    q = [{"name": "Tubes", "items": "T-*, X9", "qty": 4}, {"name": "All", "items": "*", "qty": 1}]
    assert R.required(q, "t-50")["qty"] == 4 and R.required(q, "Z")["qty"] == 1 and R.required(q[:1], "Z") is None
    out = {"kind": "use", "qty": 2, "decision": "approved", "back": None, "done_on": None}
    assert (R.left(4, [out]), R.state(4, [out])) == (2, "in use")
    assert R.state(4, [{**out, "qty": 4, "back": 0, "done_on": T}]) == "depleted"
    assert R.state(4, [{**out, "decision": "refused"}]) == "retained"


def test_put_away(world):
    with pytest.raises(S.SampleError, match="say why there are fewer"):
        put(world, qty=2)
    with pytest.raises(S.SampleError, match="the lot number, where they are"):
        S.create(world, LEE, {"item_code": "T-50", "qty": 4}, T)
    s = put(world, qty=2, few_reason="Small lot of 20")
    assert (s["name"], s["keep_until"]) == ("SMP-00001", None)
    s = S.update(world, LEE, s["id"], {"no_expiry": True, "place": "Shelf B1"}, T)
    assert s["keep_until"] == R.add_months(T, 24)
    with pytest.raises(S.SampleError, match="are fixed"):
        S.update(world, LEE, s["id"], {"qty": 9}, T)
    with pytest.raises(psycopg.errors.RaiseException, match="keeps its number"):
        world.execute("update samples set qty = 9")
    with pytest.raises(psycopg.errors.RaiseException):
        world.execute("delete from samples")
    # the lot's story shows it like the old register did
    assert L.story(world, "l1")["retained"][0]["place"] == "Shelf B1"


def test_taking_pieces_out(world):
    s = put(world, no_expiry=True)
    with pytest.raises(S.SampleError, match="4 are left"):
        S.ask(world, LEE, s["id"], {"kind": "use", "qty": 5, "reason": "Test"}, T)
    S.ask(world, JORDAN, s["id"], {"kind": "use", "qty": 3, "reason": "Complaint about cuffs", "ref": "CMP-1"}, T)
    assert S.view(world, s["id"], T)["left"] == 4                                  # asked is not taken
    with pytest.raises(PermissionError, match="other than the one who asked"):
        S.decide(world, u(world, JORDAN), s["id"], PW, True, "", T)
    with pytest.raises(Q.SignatureError):
        S.decide(world, u(world, DANA), s["id"], "wrong", True, "", T)
    S.decide(world, u(world, DANA), s["id"], PW, True, "", T)
    v = S.view(world, s["id"], T)
    assert (v["left"], v["state"]) == (1, "in use")
    with pytest.raises(S.SampleError, match="0 if none"):
        S.result(world, JORDAN, s["id"], None, finding="Leak found", today=T)
    S.result(world, JORDAN, s["id"], 1, finding="Leak found in 2 of 3", today=T)
    v = S.view(world, s["id"], T)
    assert (v["left"], v["state"], len(v["signatures"])) == (2, "retained", 1)
    with pytest.raises(psycopg.errors.RaiseException, match="kept as it was"):
        world.execute("update sample_moves set finding = 'nothing'")
    S.ask(world, JORDAN, s["id"], {"kind": "use", "qty": 1, "reason": "Curiosity"}, T)
    with pytest.raises(S.SampleError, match="give the reason"):
        S.decide(world, u(world, DANA), s["id"], PW, False, "", T)
    S.decide(world, u(world, DANA), s["id"], PW, False, "Not needed", T)
    assert S.view(world, s["id"], T)["left"] == 2


def test_disposal_waits_for_its_time_and_for_open_matters(world):
    s = put(world)
    gone = {"kind": "dispose", "qty": 4, "reason": "Time is over"}
    with pytest.raises(S.SampleError, match="not known how long"):
        S.ask(world, LEE, s["id"], gone, T)
    S.update(world, LEE, s["id"], {"no_expiry": True}, T)
    with pytest.raises(S.SampleError, match="is kept until"):
        S.ask(world, LEE, s["id"], gone, T)
    S.extend(world, DANA, s["id"], str(R.add_months(T, 30)), reason="Customer's contract", today=T)
    after = R.add_months(T, 25)
    with pytest.raises(S.SampleError, match="is kept until"):                      # two years are over, the rest not
        S.ask(world, LEE, s["id"], gone, after)
    after = R.add_months(T, 31)
    assert S.listing(world, "over", "", after)["found"] == 1
    S.ask(world, LEE, s["id"], gone, after)
    c = C.create(world, LEE, {"received_on": str(after), "customer": "Clinic", "description": "Leak",
                              "item_code": "T-50", "lot_no": "L1"}, today=after)
    with pytest.raises(S.SampleError, match="CMP-00001"):                          # came in after it was asked
        S.decide(world, u(world, DANA), s["id"], PW, True, "", after)
    C.cancel(world, LEE, c["id"], "duplicate")
    S.decide(world, u(world, DANA), s["id"], PW, True, "", after)
    assert S.view(world, s["id"], after)["state"] == "disposed"
    assert S.listing(world, "over", "", after)["found"] == 0
    ws = openpyxl.load_workbook(io.BytesIO(S.book(world, "Demo", after, ZoneInfo("UTC")))).worksheets[0]
    assert ws.max_row == 2 and "Time is over" in [c.value for c in ws[2]]


def test_looked_at_from_time_to_time(world):
    s = put(world, no_expiry=True)
    later = R.add_months(T, 7)
    assert S.listing(world, "check", "", later)["counts"]["check"] == 1
    with pytest.raises(S.SampleError, match="what is not in order"):
        S.check(world, LEE, s["id"], {"place_ok": True, "label_ok": False, "pack_ok": True}, later)
    with pytest.raises(S.SampleError, match="yes or no for the place"):
        S.check(world, LEE, s["id"], {"place_ok": True}, later)
    S.check(world, LEE, s["id"], {"place_ok": True, "label_ok": False, "pack_ok": True, "note": "Label renewed"}, later)
    assert S.listing(world, "check", "", later)["found"] == 0


def test_api(db_url):
    with TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url)) as c, DB.connect(db_url) as conn:
        Acc.sync(conn, DEMO)
        for e in (LEE, JORDAN):
            Acc.set_password(conn, e, PW)
        c.post("/api/login", json={"email": LEE, "password": PW})
        assert c.post("/api/samples", json={}).status_code == 403
        c.post("/api/login", json={"email": JORDAN, "password": PW})
        assert c.put("/api/sample-settings", json={"min_years": 3}).status_code == 409
        assert c.put("/api/sample-settings", json={"min_years": 3, "after_expiry": 1}).status_code == 200
        r = c.post("/api/samples", json={"item_code": "A", "lot_no": "1", "qty": 2, "place": "Shelf",
                                           "no_expiry": True})
        sid = r.json()["id"]
        assert c.get("/api/samples?q=shelf").json()["counts"]["live"] == 1
        v = c.post(f"/api/samples/{sid}/ask", json={"kind": "use", "qty": 1, "reason": "Test"}).json()
        assert v["waits"] is True
        assert c.post(f"/api/samples/{sid}/decide", json={"approve": True, "password": PW}).status_code == 403
        assert c.post(f"/api/samples/{sid}/explode").status_code == 404
        assert c.get("/api/samples/99").status_code == 404
        assert c.get("/api/quality-logs/retained-samples.xlsx").status_code == 200
