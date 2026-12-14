"""QIF 3.0, ADR-0041 step 41c: the official QIF Community samples read; our own characteristics, plans and results
written and read back unchanged; a CMM's results file entered into a first article report, judged by WenQuest Ops,
with values the file lacks left unknown. Fictional parts only.
"""

import datetime as dt
import pathlib

import pytest
from fastapi.testclient import TestClient
from test_first_article import PW, _released

from wqops import company as C
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import char_import as CI
from wqops.hub.quality import char_lists as CL
from wqops.hub.quality import char_rules as R
from wqops.hub.quality import fai as F
from wqops.hub.quality import qif as X

DATA = pathlib.Path(__file__).parent / "data" / "qif"
T = dt.datetime(2026, 12, 13, 12, 0, tzinfo=dt.UTC)


def test_official_samples():
    res = (DATA / "QIF_Results_Sample.QIF").read_bytes()
    chars = CI.from_qif(res)["characteristics"]
    six = next(c for c in chars if c["no"] == "6")
    assert (six["kind"], six["nominal"], six["upper_dev"], six["lower_dev"]) == ("diameter", 10.0, 0.4, -0.4)
    got = X.read_results(res)
    assert got["inspection_status"] == "fail"
    d6 = next(x for x in got["results"] if x["no"] == "6")
    assert (d6["value"], d6["status"], d6["kind"]) == (9.499476, "fail", "diameter")      # 10 - 0.4 = 9.6 > 9.4995
    assert next(x for x in got["results"] if x["no"] == "7")["status"] == "pass"
    plan = X.read_plan((DATA / "orderedPlan.QIF").read_bytes())
    assert not plan["all"] and len(plan["steps"]) == 7 and plan["steps"][3] == ["8", "6", "-NONE-"]
    serial = X.read_results((DATA / "mitutoyo_results_serialized_pass_fail_sample.QIF").read_bytes())
    assert serial == {"inspection_status": "pass", "serials": ["SN#1234-56789"], "results": []}
    with pytest.raises(X.QifError, match="no Plan"):
        X.read_plan(res)                                   # a results file, no plan
    with pytest.raises(X.QifError, match="DOCTYPE"):
        X.read_results(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><QIFDocument/>')


DOC = {"format": R.FORMAT,
       "part": {"code": "HSG-LS-U", "name": "Upper housing", "drawing_no": "WQ-LS-U", "drawing_rev": "G5",
                "general_tolerance": "ISO 2768-m"},
       "characteristics": [
           {"no": "1", "kind": "diameter", "description": "Needle bar bush bore", "nominal": 12, "fit": "H7",
            "criticality": "key", "zone": "C4", "method": "CMM"},
           {"no": "2", "kind": "length", "description": "Overall length", "nominal": 86.5, "upper_dev": 0.1,
            "lower_dev": -0.05},
           {"no": "3", "kind": "thickness", "description": "Wall", "nominal": 2.0, "lsl": 1.9, "usl": 2.2},
           {"no": "4", "kind": "position", "description": "Bore position", "tolerance": 0.05, "datums": ["A", "B"]},
           {"no": "5", "kind": "roughness", "description": "Bore Ra", "tolerance": 1.6, "unit": "um"},
           {"no": "6", "kind": "chamfer", "description": "Edge chamfer", "nominal": 0.5},
           {"no": "7", "kind": "angle", "description": "Datum face angle", "nominal": 0, "upper_dev": 0.5,
            "lower_dev": -0.5, "criticality": "critical"},
           {"no": "8", "kind": "thread", "description": "M4x0.7-6H", "note": "4 places", "source": "manual"}]}


def test_our_characteristics_come_back_whole():
    assert X.roundtrip_check(DOC) == []
    back, errs = R.check(CI.from_qif(X.export_characteristics(DOC, made=T), DOC["part"]))
    assert errs == []
    assert back["characteristics"][0]["limits"] == R.check(DOC)[0]["characteristics"][0]["limits"]   # H7 kept
    assert b'versionQIF="3.0.0"' in X.export_characteristics(DOC, made=T)


def test_plans_and_results_round_trip():
    doc, _ = R.check(DOC)
    plan = X.read_plan(X.export_plan(doc, ["4", "1", "3"], made=T))
    assert plan == {"all": False, "steps": [["4"], ["1"], ["3"]]}
    results = {"1": {"value": "12.012", "judged": "pass"}, "2": {"value": "86.62", "judged": "fail"},
               "3": {"value": "", "judged": "unknown"}}
    back = X.read_results(X.export_results(doc, results, serial="SN-7", report="FAI-00001", made=T))
    assert back["inspection_status"] == "fail"
    assert [(x["no"], x["value"], x["status"]) for x in back["results"]] == [
        ("1", 12.012, "pass"), ("2", 86.62, "fail"), ("3", None, "unknown")]


def test_cmm_results_into_a_first_article(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    from wqops.hub import db as DB

    with DB.connect(db_url) as conn:
        owner, spec = _released(conn)
        r = F.create(conn, owner["email"], spec["id"], "new_part", serial="SN-0001")
        doc, _ = R.check(CL.get(conn, spec["char_list_id"])["doc"])
    assert c.post("/api/login", json={"email": owner["email"], "password": PW}).status_code == 200
    bore = next(x for x in doc["characteristics"] if x["kind"] == "diameter")
    lim = bore["limits"]
    other = next(x for x in doc["characteristics"] if x["no"] != bore["no"])
    cmm = X.export_results({**doc, "characteristics": [bore, other, {**other, "no": "99"}]},
                           {bore["no"]: {"value": str(lim["usl"] + 0.003), "judged": "pass"},   # CMM says pass
                            other["no"]: {"value": "", "judged": "unknown"},
                            "99": {"value": "1", "judged": "pass"}})
    out = c.post(f"/api/fai/{r['id']}/import.qif", content=cmm, headers={"Content-Type": "application/xml"}).json()
    assert out["entered"] == [bore["no"]] and out["not_in_report"] == ["99"] and out["without_value"] == [other["no"]]
    line = next(x for x in out["report"]["form3"] if x["no"] == bore["no"])
    assert line["judged"] == "fail"                    # judged by WenQuest Ops against the limits, not by the CMM
    assert next(x for x in out["report"]["form3"] if x["no"] == other["no"])["judged"] == "unknown"
    back = X.read_results(c.get(f"/api/fai/{r['id']}/export.qif").content)
    assert [(x["no"], x["status"]) for x in back["results"] if x["no"] == bore["no"]] == [(bore["no"], "fail")]
    plan = X.read_plan(c.get(f"/api/chars/specs/{spec['id']}/export.qif").content)
    assert [s[0] for s in plan["steps"]] == [row["no"] for row in spec["rows"]]
    assert c.get(f"/api/chars/lists/{spec['char_list_id']}/export.qif").status_code == 200
    bad = c.post(f"/api/fai/{r['id']}/import.qif", content=b"not xml")
    assert bad.status_code == 409
