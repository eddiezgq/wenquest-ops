"""Offset proposals and first pieces after a change, ADR-0043 43c, on the fictional WQ-LS housing (HSG-LS-U,
operation 1050, machine VMC-01, reamer T15 for the Ø12 H7 needle-bar bush bore).

Acceptance: a proposal that is not approved does not count — CAM cannot see it and cannot apply it; a failed check
cannot be approved, an unknown one needs a reason. Trigger rules: a change sent by CAM, or a work report with a
different approved program than the last one for the same item, operation and machine, opens a first piece; until a
passing first piece is recorded, good parts for that item and operation on that machine (or with no machine given)
are refused; a failing first piece is kept and leaves it open.
"""

import pytest
from fastapi.testclient import TestClient

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub import integration as IG
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import cam_offsets as CF
from wqops.hub.quality import cam_programs as CP
from wqops.hub.quality import first_piece as FP
from wqops.hub.quality import records as Q
from wqops.hub.quality import work_reports as WR

DANA, PW, LEE = "dana@demo.example", "Owner pass 2026", "lee@demo.example"
OK6 = [{"no": n, "result": "pass", "text": "ok"} for n in range(1, 7)]
PROP = {"format": "wqo-cam-offset/1", "item_code": "HSG-LS-U", "operation": "1050", "machine": "VMC-01",
        "tool": "T15", "register": "D15", "axis": "radius", "delta_mm": -0.004, "characteristic": "3",
        "basis": ["vmc01-000231", "vmc01-000232", "vmc01-000233"], "checks": OK6, "drafted_by": "rule",
        "reason": "bore trending to the upper limit over 3 lots"}


def _owner(conn):
    Acc.sync(conn, C.load(C.DEMO_FILE))
    Acc.set_password(conn, DANA, PW)
    return Acc.get(conn, DANA)


def test_checks_missing_are_unknown():
    got = CF.checks_of([{"no": 1, "result": "pass"}, {"no": 5, "result": "maybe"}, {"no": 9, "result": "pass"}])
    assert [c["result"] for c in got] == ["pass", "unknown", "unknown", "unknown", "unknown", "unknown"]
    assert got[1]["text"] == "not sent by CAM"


def test_an_offset_counts_only_once_approved(conn):
    owner = _owner(conn)
    with pytest.raises(CF.OffsetError, match="format"):
        CF.receive(conn, DANA, "t", {**PROP, "format": "x"})
    with pytest.raises(CF.OffsetError, match="not 0"):
        CF.receive(conn, DANA, "t", {**PROP, "delta_mm": 0})
    with pytest.raises(CF.OffsetError, match="who drafted"):
        CF.receive(conn, DANA, "t", {**PROP, "drafted_by": "robot"})

    p = CF.receive(conn, DANA, "token 问渠 CAM", PROP)
    assert p["status"] == "pending" and not p["failed"] and not p["unknown"]
    # pending: CAM does not see it and cannot apply it
    assert CF.approved_for(conn, "VMC-01") == []
    with pytest.raises(CF.OffsetError, match="only an approved"):
        CF.applied(conn, p["id"], "vmc01-000240")
    with pytest.raises(Q.SignatureError):
        CF.approve(conn, owner, p["id"], "wrong")
    a = CF.approve(conn, owner, p["id"], PW)
    assert a["status"] == "approved" and a["decided_by"] == DANA
    assert [x["id"] for x in CF.approved_for(conn, "VMC-01")] == [p["id"]]
    assert CF.approved_for(conn, "HMC-01") == []
    done = CF.applied(conn, p["id"], "vmc01-000240")
    assert done["status"] == "applied" and done["applied_record"] == "vmc01-000240"
    assert CF.approved_for(conn, "VMC-01") == []                       # applied once only
    with pytest.raises(CF.OffsetError, match="only an approved"):
        CF.applied(conn, p["id"], "vmc01-000241")
    assert CF.get(conn, p["id"])["signatures"][0]["meaning"] == "offset approved"
    with pytest.raises(Exception, match="cannot be changed"):
        conn.execute("update cam_offsets set delta_mm = 0.1 where id = %s", (p["id"],))
    with pytest.raises(Exception, match="cannot become"):
        conn.execute("update cam_offsets set status = 'pending' where id = %s", (p["id"],))

    # a failed check cannot be approved; an unknown one needs a reason
    bad = CF.receive(conn, DANA, "t", {**PROP, "checks": [*OK6[:4], {"no": 5, "result": "fail", "text": "step"},
                                                         OK6[5]]})
    with pytest.raises(CF.OffsetError, match="checks 5 failed"):
        CF.approve(conn, owner, bad["id"], PW)
    with pytest.raises(CF.OffsetError, match="say why"):
        CF.reject(conn, DANA, bad["id"], "")
    assert CF.reject(conn, DANA, bad["id"], "over the step limit: change the edge")["status"] == "rejected"
    unk = CF.receive(conn, DANA, "t", {**PROP, "checks": OK6[:4], "drafted_by": "ai"})
    assert unk["unknown"] == [5, 6]
    with pytest.raises(CF.OffsetError, match="checks 5, 6 are unknown"):
        CF.approve(conn, owner, unk["id"], PW)
    assert CF.approve(conn, owner, unk["id"], PW, "limits not configured yet; 4 µm is within the reamer's wear")[
        "status"] == "approved"


def test_first_piece_rules(conn):
    owner = _owner(conn)
    rep = {"item_code": "HSG-LS-U", "lot_no": "P-8", "operation": "1050", "machine": "VMC-01", "qty_good": 10}
    WR.record(conn, LEE, rep)

    # a change sent by CAM opens a first piece; the same change again is not opened twice
    t = FP.raise_trigger(conn, "token 问渠 CAM", {"item_code": "HSG-LS-U", "operation": "1050", "machine": "VMC-01",
                                                  "kind": "tool_change", "detail": "T15 new edge"})
    assert not t["duplicate"]
    assert FP.raise_trigger(conn, "x", {"item_code": "HSG-LS-U", "operation": "1050", "machine": "VMC-01",
                                        "kind": "tool_change"})["duplicate"]
    with pytest.raises(FP.FirstPieceError, match="one of"):
        FP.raise_trigger(conn, "x", {"item_code": "HSG-LS-U", "kind": "coffee_break"})
    with pytest.raises(WR.WorkError, match="first piece to check"):
        WR.record(conn, LEE, rep)
    with pytest.raises(WR.WorkError, match="first piece to check"):
        WR.record(conn, LEE, {**rep, "machine": ""})                   # machine not given: cannot tell
    WR.record(conn, LEE, {**rep, "machine": "VMC-02"})                 # another machine goes on
    WR.record(conn, LEE, {**rep, "operation": "1010"})                 # another operation goes on
    WR.record(conn, LEE, {**rep, "qty_good": 0, "qty_scrap": 1})       # scrap can be reported

    with pytest.raises(FP.FirstPieceError, match="say what was wrong"):
        FP.record(conn, DANA, t["id"], "fail")
    assert FP.record(conn, DANA, t["id"], "fail", "bore 12.021: over H7")["status"] == "open"
    with pytest.raises(WR.WorkError, match="first piece to check"):
        WR.record(conn, LEE, rep)
    done = FP.record(conn, DANA, t["id"], "pass", "bore 12.009")
    assert done["status"] == "released" and [c["result"] for c in done["checks"]] == ["fail", "pass"]
    WR.record(conn, LEE, rep)
    with pytest.raises(FP.FirstPieceError, match="already released"):
        FP.record(conn, DANA, t["id"], "pass")
    with pytest.raises(Exception, match="append"):
        conn.execute("update first_piece_checks set result = 'pass'")

    # a work report with a different approved program than last time opens a program change
    def approve(text):
        p = CP.add(conn, DANA, DANA, {"item_code": "HSG-LS-U", "program_no": "O1050", "text": text},
                   strict_format=False)
        CP.approve(conn, owner, p["id"], PW)
        return p["program_sha256"]
    h1 = approve("O1050\nG1 F250\nM30\n")
    WR.record(conn, LEE, {**rep, "program": "O1050"})
    WR.record(conn, LEE, {**rep, "program": "O1050"})                  # same program: nothing opens
    assert FP.listing(conn) == []
    h2 = approve("O1050\nG1 F260\nM30\n")
    WR.record(conn, LEE, {**rep, "program": "O1050"})                  # the first piece with the new program
    opened = FP.listing(conn)
    assert [(x["kind"], x["detail"]) for x in opened] == [("program_change", f"{h1[:12]} → {h2[:12]}")]
    with pytest.raises(WR.WorkError, match="first piece to check"):
        WR.record(conn, LEE, {**rep, "program": "O1050"})
    FP.record(conn, DANA, opened[0]["id"], "pass")
    WR.record(conn, LEE, {**rep, "program": "O1050"})


def test_cam_side_endpoints(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        _owner(conn)
        _, cam = IG.new_token(conn, DANA, "问渠 CAM", ["cam:send"])
    h = {"Authorization": f"Bearer {cam}"}
    r = c.post("/api/integration/v1/offsets", json=PROP, headers=h)
    assert r.status_code == 201, r.text
    oid = r.json()["id"]
    assert c.get("/api/integration/v1/offsets", params={"machine_id": "VMC-01"}, headers=h).json()["offsets"] == []
    assert c.post(f"/api/integration/v1/offsets/{oid}/applied", json={"record_id": "r1"}, headers=h).status_code == 409
    assert c.get("/api/integration/v1/measurements", params={"item": "HSG-LS-U", "characteristic": "3"},
                 headers=h).json()["values"] == []
    assert c.post("/api/integration/v1/first-piece", json={"item_code": "HSG-LS-U", "operation": "1050",
                                                           "machine": "VMC-01", "kind": "fixture_change"},
                  headers=h).status_code == 201

    assert c.post("/api/login", json={"email": DANA, "password": PW}).status_code == 200
    assert c.get("/api/quality/offsets").json()["offsets"][0]["status"] == "pending"
    assert c.post(f"/api/quality/offsets/{oid}/approve", json={"password": PW}).status_code == 200
    assert len(c.get("/api/integration/v1/offsets", params={"machine_id": "VMC-01"}, headers=h).json()["offsets"]) == 1
    assert c.post(f"/api/integration/v1/offsets/{oid}/applied", json={"record_id": "r1"}, headers=h).status_code == 200
    fp = c.get("/api/quality/first-piece").json()["first_pieces"]
    assert fp[0]["kind"] == "fixture_change"
    assert c.post(f"/api/quality/first-piece/{fp[0]['id']}/result", json={"result": "pass"}).status_code == 200
    assert c.get("/api/quality/first-piece").json()["first_pieces"] == []
