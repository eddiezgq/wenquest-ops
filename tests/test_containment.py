"""Structured containment and quantity balance, step 42c (ADR-0042 §3), checked by hand on a fictional case; the
floor's quick report with a photo, at phone width in the web page. Fictional data only.

Hand check, hold "QC cage 2" of 100 suspect housings:

    good 60 + sent to rework 20 + scrap 5 + returned 10 + still held (count) 5      = 100   balanced
    rework: rework good 18 + rework scrap 1 + still in rework (count) 1             = 20    balanced

A count of 4 still held leaves 1 housing unaccounted for: unbalanced, and the report cannot close. No count at all is
unknown, which does not close either.
"""

import pytest
from fastapi.testclient import TestClient

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import containment as CT
from wqops.hub.quality import records as Q

PW = "Owner pass 2026"
JORDAN, LEE = "jordan@demo.example", "lee@demo.example"
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x35\x81\x84\x00\x00\x00\x00IEND\xaeB`\x82")


def _e(i, kind, qty=None, voids=None):
    return {"id": i, "kind": kind, "qty": qty, "voids": voids}


HAND = [_e(1, "good", 60), _e(2, "rework", 20), _e(3, "scrap", 5), _e(4, "return", 10), _e(5, "rework_good", 18),
        _e(6, "rework_scrap", 1), _e(7, "count_rework", 1), _e(8, "count_held", 5)]


def test_balance_by_hand():
    b = CT.balance(100, HAND)
    assert b == {"held": 100, "good": 60, "rework": 20, "scrap": 5, "return": 10, "rework_good": 18,
                 "rework_scrap": 1, "still_held": 5, "in_rework": 1, "status": "balanced", "why": []}
    off = CT.balance(100, [*HAND, _e(9, "count_held", 4)])            # the latest count holds
    assert off["status"] == "unbalanced" and off["still_held"] == 4
    assert off["why"] == ["held 100 but good + rework + scrap + return + still held = 99"]
    rw = CT.balance(100, [*HAND, _e(9, "rework_good", 1)])            # one more back from rework than sent
    assert rw["status"] == "unbalanced"
    assert rw["why"] == ["sent to rework 20 but rework good + rework scrap + still in rework = 21"]
    # a voided entry does not count
    assert CT.balance(100, [*HAND, _e(9, "count_held", 4), _e(10, "void", voids=9)])["status"] == "balanced"


def test_missing_counts_are_unknown_not_balanced():
    u = CT.balance(10, [_e(1, "good", 10)])
    assert u["status"] == "unknown" and u["still_held"] is None
    assert "no count of what is still held" in u["why"][0]
    assert CT.balance(10, [_e(1, "good", 10), _e(2, "count_held", 0)])["status"] == "balanced"   # area empty
    r = CT.balance(10, [_e(1, "rework", 10), _e(2, "count_held", 0), _e(3, "rework_good", 6)])
    assert r["status"] == "unknown" and r["why"] == ["no count of what is still in rework"]
    # everything back from rework: no count of rework needed
    assert CT.balance(10, [_e(1, "rework", 10), _e(2, "count_held", 0), _e(3, "rework_good", 10)])["status"] == \
        "balanced"
    assert CT.balance(2.5, [_e(1, "good", 1.5), _e(2, "count_held", 1)])["status"] == "balanced"   # kg, not pieces


@pytest.fixture
def people(conn):
    Acc.sync(conn, C.load(C.DEMO_FILE))
    Acc.set_password(conn, JORDAN, PW)
    return conn


def _to_close(conn) -> dict:
    n = Q.create_ncr(conn, JORDAN, title="Bore oversize", description="12H7 bore at 12.03", quantity=100,
                     item_code="HSG-LS-U")
    Q.contain(conn, n["id"], JORDAN, "Lot P-7 moved to QC cage 2")
    Q.submit_disposition(conn, n["id"], JORDAN, "return_to_supplier", 10, "RMA 12")
    return n


def test_report_does_not_close_until_the_holds_balance(people):
    conn = people
    n = _to_close(conn)
    h = CT.add_hold(conn, n["id"], JORDAN, location="QC cage 2", qty=100, lot_no="P-7")
    entries = {}
    for kind, qty, route in (("good", 60, ""), ("rework", 20, "re-bore"), ("scrap", 5, ""), ("return", 10, ""),
                             ("rework_good", 18, ""), ("rework_scrap", 1, ""), ("count_rework", 1, "")):
        entries[kind] = CT.add_entry(conn, h["id"], JORDAN, kind=kind, qty=qty, route=route)
    with pytest.raises(Q.QualityError, match="say the rework route"):
        CT.add_entry(conn, h["id"], JORDAN, kind="rework", qty=1)
    with pytest.raises(Q.QualityError, match="no count of what is still held"):
        Q.close_ncr(conn, n["id"], Acc.get(conn, JORDAN), PW)          # unknown does not close
    wrong = CT.add_entry(conn, h["id"], JORDAN, kind="count_held", qty=4)
    with pytest.raises(Q.QualityError, match=r"do not balance.*QC cage 2: held 100 but .* = 99"):
        Q.close_ncr(conn, n["id"], Acc.get(conn, JORDAN), PW)
    assert Q.ncr(conn, n["id"])["status"] == "dispositioned"
    with pytest.raises(Q.QualityError, match="say why"):
        CT.void_entry(conn, wrong["id"], JORDAN, " ")
    CT.void_entry(conn, wrong["id"], JORDAN, "counted the wrong cage")
    with pytest.raises(Q.QualityError, match="already voided"):
        CT.void_entry(conn, wrong["id"], JORDAN, "again")
    CT.add_entry(conn, h["id"], JORDAN, kind="count_held", qty=5)
    v = CT.view(conn, n["id"])
    assert v["status"] == "balanced" and v["holds"][0]["books"]["still_held"] == 5
    assert [e["voided"] for e in v["holds"][0]["entries"]].count(True) == 1
    assert Q.close_ncr(conn, n["id"], Acc.get(conn, JORDAN), PW)["status"] == "closed"
    with pytest.raises(Q.QualityError, match="cannot change"):
        CT.add_entry(conn, h["id"], JORDAN, kind="good", qty=1)
    # nothing is edited in place
    with pytest.raises(Exception, match="append"):
        conn.execute("update ncr_hold_entries set qty = 0 where id = %s", (entries["good"]["id"],))


def test_reports_without_holds_close_as_before(people):
    n = _to_close(people)
    assert Q.close_ncr(people, n["id"], Acc.get(people, JORDAN), PW)["status"] == "closed"


def test_quick_report_from_the_floor(db_url, tmp_path, monkeypatch):
    monkeypatch.setenv("WQO_FILES_DIR", str(tmp_path))
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.set_password(conn, LEE, "Lee pass 2026x")
        Acc.set_password(conn, JORDAN, PW)
    assert c.post("/api/login", json={"email": LEE, "password": "Lee pass 2026x"}).status_code == 200
    bad = c.post("/api/quality/quick-report", data={"item_code": "HSG-LS-U", "qty": "8", "location": "Line 2"},
                 files={"photos": ("x.txt", b"hello", "text/plain")})
    assert bad.status_code == 409 and "photo" in bad.json()["detail"]
    with DB.connect(db_url) as conn:                                   # a bad photo leaves no half report
        assert conn.execute("select count(*) as n from ncr_records").fetchone()["n"] == 0
    r = c.post("/api/quality/quick-report", data={"item_code": "HSG-LS-U", "qty": "8", "location": "Line 2",
                                                 "lot_no": "P-9"},
               files={"photos": ("burr.png", PNG, "image/png")})
    assert r.status_code == 201, r.text
    nid = r.json()["id"]
    v = c.get(f"/api/quality/ncrs/{nid}/containment").json()
    assert v["holds"][0]["location"] == "Line 2" and v["holds"][0]["books"]["held"] == 8
    assert v["status"] == "unknown" and not v["can_edit"] and v["can_report"]
    p = c.get(f"/api/quality/ncrs/{nid}/photos/{v['photos'][0]['id']}")
    assert p.status_code == 200 and p.content == PNG and p.headers["content-type"] == "image/png"
    assert c.post(f"/api/quality/ncrs/{nid}/holds", json={"location": "x", "qty": 1}).status_code == 403
    n = c.get(f"/api/quality/ncrs/{nid}").json()
    assert n["title"] == "Reported on the floor: HSG-LS-U at Line 2" and n["reported_on_floor"]
    assert n["owner"] == LEE and n["quantity"] == 8
    # Quality counts it later
    c.post("/api/logout")
    assert c.post("/api/login", json={"email": JORDAN, "password": PW}).status_code == 200
    hid = v["holds"][0]["id"]
    assert c.post(f"/api/quality/holds/{hid}/entries", json={"kind": "scrap", "qty": 8}).status_code == 201
    done = c.post(f"/api/quality/holds/{hid}/entries", json={"kind": "count_held", "qty": 0}).json()
    assert done["status"] == "balanced"
