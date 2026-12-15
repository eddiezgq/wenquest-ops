"""Characteristics tied to the operation and tool that make them, ADR-0043 43b, on the fictional WQ-LS housing
(upper part HSG-LS-U, WenQuest round 186 data as carried by freecad-ai-parts e5db0326;
tests/data/wqls_hsg_u_cam_operations.json).

Counted by hand from the process plan (workpiece u, machining operations 1010, 1020, 1050; steps and the features they
machine) and the characteristics' features:

| no | features | steps that machine it | finished in | tools |
| --- | --- | --- | --- | --- |
| 1, 2 | joint | 1010 W1 T01, W2 T01; 1050 W1 T01 | 1050 | T01 |
| 3 | needle_lo | 1020 W6 T06; 1050 W3 T15 | 1050 | T15 |
| 4 | needle_up | 1020 W6 T06; 1050 W2 T42 | 1050 | T42 |
| 5, 6 | needle_lo, needle_up | 1020 W6 T06; 1050 W2 T42, W3 T15 | 1050 | T42, T15 |
| 9, 10, 11 | presser | 1020 W8 T06; 1050 W4 T15, W5 T15 | 1050 | T15 |
| 7, 8, 12, 13 | none (notes, general and casting tolerances) | — | not tied | — |

9 tied, 4 not tied. Features machined that no characteristic is on: proc9 (process holes), m10 (the M10 holes:
characteristic 7 is a note without features, so it stays not tied rather than guessed).
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub import integration as IG
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import cam_ops as CO
from wqops.hub.quality import cam_rules as R
from wqops.hub.quality import char_lists as CL

DOC = json.loads((Path(__file__).parent / "data" / "wqls_hsg_u_cam_operations.json").read_text(encoding="utf-8"))
DANA, PW = "dana@demo.example", "Owner pass 2026"
EXPECTED = {"1": ("1050", ["T01"]), "2": ("1050", ["T01"]), "3": ("1050", ["T15"]), "4": ("1050", ["T42"]),
            "5": ("1050", ["T42", "T15"]), "6": ("1050", ["T42", "T15"]), "9": ("1050", ["T15"]),
            "10": ("1050", ["T15"]), "11": ("1050", ["T15"])}
LIST = {"format": "wqo-characteristics/1",
        "part": {"code": "HSG-LS-U", "name": "机壳上件", "drawing_no": "WQLS-HSG-U", "drawing_rev": "G5"},
        "characteristics": [
            {"no": "1", "kind": "flatness", "description": "接合面 C", "tolerance": 0.02},
            {"no": "2", "kind": "roughness", "description": "接合面 C Ra", "tolerance": 1.6, "unit": "um"},
            {"no": "3", "kind": "diameter", "description": "下导套孔", "nominal": 12, "fit": "H7"},
            {"no": "4", "kind": "diameter", "description": "上导套孔", "nominal": 10, "fit": "H7"},
            {"no": "5", "kind": "roughness", "description": "针杆孔 Ra", "tolerance": 1.6, "unit": "um"},
            {"no": "6", "kind": "perpendicularity", "description": "针杆孔对 C 垂直度", "tolerance": 0.02},
            {"no": "7", "kind": "thread", "description": "4 × M10-6H"},
            {"no": "9", "kind": "diameter", "description": "压脚杆孔", "nominal": 12, "fit": "H7"},
            {"no": "10", "kind": "roughness", "description": "压脚杆孔 Ra", "tolerance": 1.6, "unit": "um"},
            {"no": "11", "kind": "parallelism", "description": "压脚杆孔对针杆孔平行度", "tolerance": 0.03},
            {"no": "14", "kind": "note", "description": "去毛刺"}]}


def test_housing_table_matches_the_hand_count():
    rows = {m["no"]: m for m in R.map_chars(DOC["operations"], DOC["characteristics"])}
    tied = {n: (m["finish"]["operation"], m["finish"]["tools"]) for n, m in rows.items() if m["status"] == "mapped"}
    assert tied == EXPECTED
    assert {n for n, m in rows.items() if m["status"] == "no_features"} == {"7", "8", "12", "13"}
    assert [(t["operation"], t["step"], t["tool"]) for t in rows["3"]["touches"]] == [
        ("1020", "S1/W6", "T06"), ("1050", "S1/W3", "T15")]
    assert R.unused_features(DOC["operations"], DOC["characteristics"]) == ["proc9", "m10"]
    # a feature no step machines is "no_step", not a guess; operations are ordered by number, not by how they came
    shuffled = list(reversed(DOC["operations"]))
    assert R.map_chars(shuffled, [{"no": "x", "features": ["joint"]}])[0]["finish"]["operation"] == "1050"
    assert R.map_chars(shuffled, [{"no": "y", "features": ["nowhere"]}])[0]["status"] == "no_step"


def test_tables_are_checked_kept_and_used(conn):
    Acc.sync(conn, C.load(C.DEMO_FILE))
    with pytest.raises(CO.OpsError, match="format"):
        CO.add(conn, DANA, DANA, {**DOC, "format": "x"})
    with pytest.raises(CO.OpsError, match="twice"):
        CO.add(conn, DANA, DANA, {**DOC, "operations": DOC["operations"] + DOC["operations"][:1]})
    with pytest.raises(CO.OpsError, match="twice"):
        CO.add(conn, DANA, DANA, {**DOC, "characteristics": DOC["characteristics"] + DOC["characteristics"][:1]})

    first = CO.add(conn, DANA, "token 问渠 CAM", DOC)
    assert first["counts"] == {"mapped": 9, "no_features": 4, "no_step": 0} and first["list_check"] is None
    assert CO.add(conn, DANA, "token 问渠 CAM", DOC)["duplicate"]

    lst = CL.create(conn, DANA, "json", LIST)
    CL.accept(conn, DANA, lst["id"])
    cur = CO.current(conn, "HSG-LS-U")
    assert cur["list_check"]["not_in_list"] == ["8", "12", "13"]
    assert cur["list_check"]["not_covered"] == ["14"]
    assert CL.view(conn, lst["id"])["made_by"]["9"]["finish"] == {"operation": "1050", "tools": ["T15"]}

    # SPC points at the finishing operation and tools, by number or by the description on the accepted list
    assert CO.made_by(conn, "HSG-LS-U", "3") == {
        "no": "3", "operation": "1050", "operation_name": "铣结合面 Face milling", "machine": "立式加工中心 VMC-01",
        "tools": ["T15"], "table_id": first["table_id"]}
    assert CO.made_by(conn, "HSG-LS-U", "压脚杆孔对针杆孔平行度")["tools"] == ["T15"]
    assert CO.made_by(conn, "HSG-LS-U", "7") is None          # not tied: nothing to point at
    assert CO.made_by(conn, "HSG-LS-U", "unknown name") is None
    assert CO.made_by(conn, "OTHER", "1") is None

    # a new table replaces the old one for use; both are kept
    moved = json.loads(json.dumps(DOC))
    for o in moved["operations"]:
        for s in o["steps"]:
            if s["tool"] == "T15":
                s["tool"] = "T16"
    second = CO.add(conn, DANA, DANA, moved)
    assert CO.made_by(conn, "HSG-LS-U", "3")["tools"] == ["T16"]
    assert CO.current(conn, "HSG-LS-U")["earlier"] == [first["table_id"]]
    assert second["table_id"] != first["table_id"]
    with pytest.raises(Exception, match="append"):
        conn.execute("update cam_operation_tables set item_code = 'X'")


def test_cam_sends_the_table(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.sync(conn, C.load(C.DEMO_FILE))
        Acc.set_password(conn, DANA, PW)
        _, cam = IG.new_token(conn, DANA, "问渠 CAM", ["cam:send"])
        _, other = IG.new_token(conn, DANA, "Press 3", ["process:send"])
    assert c.post("/api/integration/v1/operations", json=DOC,
                  headers={"Authorization": f"Bearer {other}"}).status_code == 403
    r = c.post("/api/integration/v1/operations", json=DOC, headers={"Authorization": f"Bearer {cam}"})
    assert r.status_code == 201 and r.json()["counts"]["mapped"] == 9, r.text
    assert c.post("/api/integration/v1/operations", json={**DOC, "operations": []},
                  headers={"Authorization": f"Bearer {cam}"}).status_code == 422

    assert c.post("/api/login", json={"email": DANA, "password": PW}).status_code == 200
    assert c.get("/api/quality/cam-operations").json()["items"][0]["item_code"] == "HSG-LS-U"
    cur = c.get("/api/quality/cam-operations", params={"item": "HSG-LS-U"}).json()
    assert cur["source"] == "token 问渠 CAM" and [o["operation"] for o in cur["operations"]] == ["1010", "1020", "1050"]
    assert cur["operations"][2]["tools"] == ["T01", "T42", "T15"]
    assert c.get("/api/quality/cam-operations", params={"item": "NONE"}).status_code == 404
    assert c.post("/api/quality/cam-operations", json={**DOC, "item_code": "HSG-LS-U2"}).status_code == 201
