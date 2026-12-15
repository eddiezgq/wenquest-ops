"""On-machine probe results, ADR-0043 43d, on the fictional WQ-LS housing HSG-LS-U (needle-bar bush bores Ø12 H7
and Ø10 H7, characteristics 3 and 4).

Checked by hand (ISO 286: Ø12 H7 = 12.000…12.018, Ø10 H7 = 10.000…10.015; probe U = 0.002 mm):
- 12.009 → inside by more than U → pass; 12.017 → within U of 12.018 → unknown; 12.021 → outside by more than U → fail;
- 10.004 without U → judged on the limits, pass (said so);
- characteristic 99 is not on the accepted list → unknown.
The results wait as "to confirm" and only confirmed ones reach SPC and the values CAM reads.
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
from wqops.hub.quality import cam_rules as R
from wqops.hub.quality import char_lists as CL
from wqops.hub.quality import measurements as ME
from wqops.hub.quality import probe as PB

DANA, PW = "dana@demo.example", "Owner pass 2026"
LIST = {"format": "wqo-characteristics/1",
        "part": {"code": "HSG-LS-U", "drawing_no": "WQLS-HSG-U", "drawing_rev": "G5"},
        "characteristics": [{"no": "3", "kind": "diameter", "description": "下导套孔", "nominal": 12, "fit": "H7"},
                            {"no": "4", "kind": "diameter", "description": "上导套孔", "nominal": 10, "fit": "H7"},
                            {"no": "7", "kind": "thread", "description": "4 × M10-6H"}]}
DOC = {"format": "wqo-probe-results/1", "item_code": "HSG-LS-U", "operation": "1050", "machine": "VMC-01",
       "lot_no": "P-8", "measured_at": "2026-12-14T10:00:00+00:00",
       "raw": "#100=12.0090\n#101=12.0170\n#102=12.0210\n#103=10.0040\n",
       "results": [{"characteristic": "3", "value": 12.009, "U_mm": 0.002},
                   {"characteristic": "3", "value": 12.017, "U_mm": 0.002},
                   {"characteristic": "3", "value": 12.021, "U_mm": 0.002},
                   {"characteristic": "4", "value": 10.004},
                   {"characteristic": "99", "value": 1.0}]}


def test_judging_by_hand():
    assert R.judge_probe(12.009, 12.0, 12.018, 0.002) == ("pass", "inside_by_u")
    assert R.judge_probe(12.017, 12.0, 12.018, 0.002) == ("unknown", "within_u_of_limit")
    assert R.judge_probe(12.021, 12.0, 12.018, 0.002) == ("fail", "outside_by_u")
    assert R.judge_probe(10.004, 10.0, 10.015, None) == ("pass", "no_uncertainty")
    assert R.judge_probe(1.0, None, 2.0, 0.001) == ("unknown", "no_limits")


def test_results_wait_to_be_confirmed(conn):
    Acc.sync(conn, C.load(C.DEMO_FILE))
    CL.accept(conn, DANA, CL.create(conn, DANA, "json", LIST)["id"])
    with pytest.raises(PB.ProbeError, match="format"):
        PB.receive(conn, DANA, "t", {**DOC, "format": "x"})
    with pytest.raises(PB.ProbeError, match="in mm"):
        PB.receive(conn, DANA, "t", {**DOC, "results": [{"characteristic": "3", "value": 0.47, "unit": "in"}]})
    with pytest.raises(PB.ProbeError, match="is a number"):
        PB.receive(conn, DANA, "t", {**DOC, "results": [{"characteristic": "3", "value": "abc"}]})

    r = PB.receive(conn, DANA, "token 问渠 CAM", DOC)
    assert r["status"] == "pending" and r["raw"] == DOC["raw"]
    assert [(x["characteristic"], x["verdict"], x["why"]) for x in r["results"]] == [
        ("3", "pass", "inside_by_u"), ("3", "unknown", "within_u_of_limit"), ("3", "fail", "outside_by_u"),
        ("4", "pass", "no_uncertainty"), ("99", "unknown", "not_on_list")]
    assert r["results"][0]["lsl"] == 12.0 and r["results"][0]["usl"] == pytest.approx(12.018)
    assert r["counts"] == {"pass": 2, "fail": 1, "unknown": 2}

    # waiting: not on SPC, not in what CAM reads
    assert [p for p in ME.parameters(conn) if p["source"] == "machine"] == []
    assert CF.measured(conn, "HSG-LS-U", "3")["values"] == []
    with pytest.raises(PB.ProbeError, match="say why"):
        PB.decide(conn, DANA, r["id"], False)
    PB.decide(conn, DANA, r["id"], True)
    with pytest.raises(PB.ProbeError, match="already decided"):
        PB.decide(conn, DANA, r["id"], False, "x")
    with pytest.raises(Exception, match="cannot be changed"):
        conn.execute("update probe_results set raw = 'x'")

    assert {(p["parameter"], p["inspections"]) for p in ME.parameters(conn) if p["source"] == "machine"} == {
        ("3", 1), ("4", 1), ("99", 1)}
    g = ME.subgroups(conn, "machine", "HSG-LS-U", "3")
    assert g[0]["values"] == [12.009, 12.017, 12.021] and g[0]["max"] == pytest.approx(12.018)
    assert [v["value"] for v in CF.measured(conn, "HSG-LS-U", "3")["values"]] == [12.009, 12.017, 12.021]

    rej = PB.receive(conn, DANA, "t", {**DOC, "results": DOC["results"][:1]})
    PB.decide(conn, DANA, rej["id"], False, "probe not calibrated after the crash")
    assert len(ME.subgroups(conn, "machine", "HSG-LS-U", "3")) == 1     # rejected results never count


def test_probe_endpoint(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.sync(conn, C.load(C.DEMO_FILE))
        Acc.set_password(conn, DANA, PW)
        _, cam = IG.new_token(conn, DANA, "VMC-01 probe", ["cam:send"])
    r = c.post("/api/integration/v1/probe-results", json=DOC, headers={"Authorization": f"Bearer {cam}"})
    assert r.status_code == 201 and r.json()["counts"]["unknown"] == 5, r.text     # no accepted list: all unknown
    assert c.post("/api/login", json={"email": DANA, "password": PW}).status_code == 200
    waiting = c.get("/api/quality/probe").json()["results"]
    assert waiting[0]["source"] == "token VMC-01 probe" and waiting[0]["raw"] == ""
    assert c.get(f"/api/quality/probe/{waiting[0]['id']}").json()["raw"] == DOC["raw"]
    assert c.post(f"/api/quality/probe/{waiting[0]['id']}/decide", json={"confirm": True}).status_code == 200
    assert c.get("/api/quality/probe").json()["results"] == []
    spc = c.get("/api/quality/measurements/spc", params={"source": "machine", "item_code": "HSG-LS-U",
                                                          "parameter": "3"}).json()
    assert spc["values"] == 3
