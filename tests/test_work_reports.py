"""Work reports from the floor (ADR-0042 §2), checked by hand on fictional reports of housing lot P-7:

    turn    40 good, 2 scrap, 60 min  +  38 good, 0 scrap, 57 min  -> 78 good, 2 scrap, 117 min, 1.5 min per good,
                                                                      scrap share 2 / 80 = 0.025
    bore    30 good, 1 scrap, no time                               -> minutes and minutes per good unknown
    a wrong report of 99 good at "bore", voided                     -> not counted
"""

import pytest
from fastapi.testclient import TestClient

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import work_reports as WR

LEE = "lee@demo.example"


def _r(conn, op, good, scrap=0, minutes=None, **kw):
    return WR.record(conn, LEE, {"item_code": "HSG-LS-U", "lot_no": "P-7", "operation": op, "qty_good": good,
                                 "qty_scrap": scrap, "minutes": minutes, **kw})


def test_summary_by_hand(conn):
    _r(conn, "turn", 40, 2, 60, machine="CNC-2", shift="A")
    _r(conn, "turn", 38, 0, 57, machine="CNC-2", shift="B")
    _r(conn, "bore", 30, 1)
    wrong = _r(conn, "bore", 99, 0, 10)
    with pytest.raises(WR.WorkError, match="say why"):
        WR.void(conn, wrong["id"], LEE, "")
    WR.void(conn, wrong["id"], LEE, "typed 99 for 9")
    with pytest.raises(WR.WorkError, match="already voided"):
        WR.void(conn, wrong["id"], LEE, "again")
    s = WR.summary(conn, "HSG-LS-U", "p-7")                        # lots are found whatever their case
    assert s["operations"] == [
        {"operation": "turn", "good": 78, "scrap": 2, "scrap_share": 0.025, "minutes": 117, "minutes_per_good": 1.5,
         "no_time": 0, "reports": 2, "typed": 0},
        {"operation": "bore", "good": 30, "scrap": 1, "scrap_share": round(1 / 31, 4), "minutes": None,
         "minutes_per_good": None, "no_time": 1, "reports": 1, "typed": 0}]
    rows = WR.recent(conn, "HSG-LS-U", "P-7")
    assert [r["voided"] for r in rows if r["id"] == wrong["id"]] == [True]
    assert [r["voided"] for r in WR.recent(conn) if r["id"] == wrong["id"]] == [True]


def test_what_a_report_needs(conn):
    with pytest.raises(WR.WorkError, match="give the operation"):
        WR.record(conn, LEE, {"item_code": "X", "lot_no": "1", "qty_good": 1})
    with pytest.raises(WR.WorkError, match="at least one piece"):
        _r(conn, "turn", 0, 0)
    with pytest.raises(WR.WorkError, match="below 0"):
        _r(conn, "turn", -1)
    with pytest.raises(WR.WorkError, match="minutes are above 0"):
        _r(conn, "turn", 1, 0, 0)
    assert _r(conn, "turn", 0, 3)["qty_scrap"] == 3                  # all scrap is a report too
    with pytest.raises(Exception, match="append"):
        conn.execute("update work_reports set qty_good = 1")


def test_the_api(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.set_password(conn, LEE, "Lee pass 2026x")
        Acc.set_password(conn, "alex@demo.example", "Alex pass 2026x")
    assert c.post("/api/login", json={"email": LEE, "password": "Lee pass 2026x"}).status_code == 200
    r = c.post("/api/work", json={"item_code": "HSG-LS-U", "lot_no": "P-7", "operation": "turn", "qty_good": 5,
                                  "minutes": 7.5, "scanned": False})
    assert r.status_code == 201
    v = c.get("/api/work?item=HSG-LS-U&lot=P-7").json()
    assert v["can_report"] and v["summary"]["operations"][0]["typed"] == 1
    assert v["summary"]["operations"][0]["minutes_per_good"] == 1.5
    assert c.post("/api/work", json={"item_code": "HSG-LS-U"}).status_code == 409
    c.post("/api/logout")
    assert c.post("/api/login", json={"email": "alex@demo.example", "password": "Alex pass 2026x"}).status_code == 200
    assert c.post("/api/work", json={}).status_code == 403            # sales does not report work
