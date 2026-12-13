"""Characteristic lists and inspection specifications, step 38a (ADR-0038).

Hand check: the WQ-LS sewing machine housing (WenQuest round 186, a demo part): its 38 characteristics imported from
Excel give exactly the limits on its drawing; the H7 / h7 limits are worked out here from ISO 286-1 and agree with
the deviations the drawing prints.
"""

import csv
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import char_import as IM
from wqops.hub.quality import char_lists as CL
from wqops.hub.quality import char_rules as R
from wqops.hub.quality import records as Q

DATA = Path(__file__).parent / "data" / "wq_ls_housing_characteristics.csv"
PARTS = {"HSG-LS-U": "上件", "HSG-LS-L": "下件", "HSG-LS-P": "合件"}


def _wq_ls() -> list[dict]:
    with DATA.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _xlsx(rows: list[dict], part: dict | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Characteristics"
    ws.append(["编号", "类型", "说明", "名义值", "公差", "单位"])
    for r in rows:
        ws.append([r["no"], r["kind"], r["description"], float(r["nominal"]) if r["nominal"] else None,
                   r["tolerance"], r["unit"]])
    if part:
        p = wb.create_sheet("Part")
        for k, v in part.items():
            p.append([k, v])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---- the limits, worked out

def test_iso_286_by_hand():
    # IT7: 6-10 mm 15 um, 10-18 mm 18 um, 30-50 mm 25 um, 50-80 mm 30 um (ISO 286-1 table 1)
    assert R.fit_limits(12, "H7") == pytest.approx((12.0, 12.018))
    assert R.fit_limits(10, "H7") == pytest.approx((10.0, 10.015))
    assert R.fit_limits(40, "H7") == pytest.approx((40.0, 40.025))
    assert R.fit_limits(52, "h7") == pytest.approx((51.970, 52.0))
    assert R.fit_limits(10, "H6") == pytest.approx((10.0, 10.009))
    assert R.fit_limits(6, "H7") == pytest.approx((6.0, 6.012))                   # 6 is in 3-6
    assert R.fit_limits(18, "H8") == pytest.approx((18.0, 18.027))
    assert R.fit_limits(12, "g6") is None                                         # not worked out here
    assert R.fit_limits(600, "H7") is None and R.fit_limits(12, "H12") is None


def test_iso_2768_by_hand():
    assert R.general_deviation(25, "ISO 2768-m") == 0.2                           # 6-30 mm, m
    assert R.general_deviation(200, "ISO 2768-mK") == 0.5                         # 120-400, the K is form
    assert R.general_deviation(4, "ISO 2768-f") == 0.05
    assert R.general_deviation(2, "ISO 2768-v") is None                           # not given for v
    assert R.general_deviation(0.3, "ISO 2768-m") is None                         # below 0.5 mm
    assert R.general_deviation(25, "GB/T 1804-m") is None                         # only ISO 2768 is read


def test_limits_each_way_and_unknown_with_the_reason():
    lim = lambda c, g=None: R.limits(c, g)                                         # noqa: E731
    assert lim({"kind": "distance", "nominal": 62, "upper_dev": 0.05, "lower_dev": -0.05}) == \
        {"lsl": 61.95, "usl": 62.05, "basis": "deviations"}
    assert lim({"kind": "diameter", "nominal": 12, "fit": "H7"})["basis"] == "ISO 286 H7"
    assert lim({"kind": "flatness", "tolerance": 0.02}) == {"lsl": 0.0, "usl": 0.02, "basis": "zone"}
    assert lim({"kind": "length", "nominal": 25}, "ISO 2768-m") == \
        {"lsl": 24.8, "usl": 25.2, "basis": "general ISO 2768-m"}
    u = lim({"kind": "length", "nominal": 25})
    assert u["basis"] == "unknown" and "general tolerance" in u["reason"]          # no title block tolerance
    assert lim({"kind": "diameter", "nominal": 12, "fit": "g6"})["basis"] == "unknown"
    assert lim({"kind": "flatness"})["basis"] == "unknown"
    assert lim({"kind": "thread", "description": "M8x1.25-6H"})["basis"] == "attribute"
    assert lim({"kind": "angle", "nominal": 30}, "ISO 2768-m")["basis"] == "unknown"   # angles: not linear


def test_judge_needs_a_value_and_a_limit():
    c = {"limits": {"lsl": 12.0, "usl": 12.018, "basis": "ISO 286 H7"}}
    assert R.judge(c, 12.010) == "pass" and R.judge(c, 12.018) == "pass"
    assert R.judge(c, 12.0181) == "fail" and R.judge(c, 11.999) == "fail"
    assert R.judge(c, None) == "unknown" and R.judge(c, "") == "unknown"
    assert R.judge({"limits": {"lsl": None, "usl": None, "basis": "unknown"}}, 1) == "unknown"
    assert R.judge({"limits": {"lsl": None, "usl": None, "basis": "attribute"}}, 1) == "unknown"


# ---- the hand check: WQ-LS housing

def test_wq_ls_housing_from_excel_gives_the_drawing_limits():
    rows = _wq_ls()
    assert len(rows) == 38
    total = 0
    for item in PARTS:
        mine = [r for r in rows if r["item"] == item]
        doc, errs = R.check(IM.from_excel(_xlsx(mine, {"零件号": item, "图号": f"WQ-LS-{item}", "版次": "G5"})))
        assert errs == [], errs
        assert doc["part"] == {"code": item, "name": "", "drawing_no": f"WQ-LS-{item}", "drawing_rev": "G5",
                               "general_tolerance": "", "material": ""}
        assert R.unknown(doc) == []
        for r, c in zip(mine, doc["characteristics"], strict=True):
            assert c["no"] == r["no"]
            assert (c["limits"]["lsl"], c["limits"]["usl"]) == pytest.approx(
                (float(r["expected_lo"]), float(r["expected_hi"]))), (r["no"], c["limits"], r["spec"])
        total += len(doc["characteristics"])
    assert total == 38
    by = {r["no"]: r for r in rows}
    assert "Ø12 H7（+0.018/0）" in by["u_c2"]["spec"] and "Ø52 h7（0/−0.030）" in by["p_p14"]["spec"]


def test_excel_headings_tolerance_text_and_the_template():
    doc = IM.from_excel(IM.template(), {"code": "X-1"})
    out, errs = R.check(doc)
    assert errs == []                               # the template's own example rows are valid, Chinese row skipped
    assert [c["no"] for c in out["characteristics"]] == ["1", "2", "3", "4"]
    assert out["part"]["general_tolerance"] == "ISO 2768-m"
    assert out["characteristics"][0]["limits"]["usl"] == pytest.approx(12.018)
    assert out["characteristics"][3]["unit"] == "um"
    assert IM.tolerance_text("+0.018/0") == {"upper_dev": 0.018, "lower_dev": 0.0}
    assert IM.tolerance_text("0/-0.03") == {"upper_dev": 0.0, "lower_dev": -0.03}
    assert IM.tolerance_text("±0.1") == {"upper_dev": 0.1, "lower_dev": -0.1}
    with pytest.raises(IM.ImportError_, match="tolerance"):
        IM.tolerance_text("about right")
    with pytest.raises(IM.ImportError_, match="headings"):
        wb = Workbook()
        wb.active.append(["a", "b"])
        buf = io.BytesIO()
        wb.save(buf)
        IM.from_excel(buf.getvalue())
    with pytest.raises(IM.ImportError_, match="Excel"):
        IM.from_excel(b"not a workbook")


def test_list_checks():
    _, errs = R.check({"part": {"code": "P"}, "characteristics": [
        {"no": "1", "kind": "diameter", "nominal": 10, "fit": "H7"}, {"no": "1", "kind": "wobble"},
        {"kind": "flatness", "tolerance": 0.1}, {"no": "4", "kind": "length", "lsl": 5, "usl": 4},
        {"no": "5", "kind": "length", "nominal": "abc"}, {"no": "6", "kind": "flatness", "tolerance": 0.1,
                                                         "criticality": "huge"}]})
    text = "\n".join(errs)
    for want in ("characteristic 1 twice", "kind wobble", "characteristic 3 needs a number",
                 "4: the lower limit is above", "5: nominal is not a number", "6: criticality"):
        assert want in text, want
    assert R.check({"characteristics": []})[1][0] == "which part is it for (part code)?"
    assert "ISO 2768" in R.check({"part": {"code": "P", "general_tolerance": "GB/T 1804-m"},
                                  "characteristics": [{"no": "1", "kind": "note"}]})[1][0]


# ---- QIF 3.0 (a file written to the QIF 3.0 schema by hand for the test; element names as in the schema)

QIF = b"""<?xml version="1.0" encoding="UTF-8"?>
<QIFDocument xmlns="http://qifstandards.org/xsd/qif3" versionQIF="3.0.0" idMax="40">
  <Header><Version>C</Version></Header>
  <Characteristics>
    <CharacteristicDefinitions n="4">
      <DiameterCharacteristicDefinition id="1">
        <Tolerance><MaxValue>0.018</MaxValue><MinValue>0</MinValue><DefinedAsLimit>false</DefinedAsLimit></Tolerance>
      </DiameterCharacteristicDefinition>
      <FlatnessCharacteristicDefinition id="2"><ToleranceValue>0.02</ToleranceValue></FlatnessCharacteristicDefinition>
      <DistanceBetweenCharacteristicDefinition id="3">
        <Tolerance><MaxValue>62.05</MaxValue><MinValue>61.95</MinValue><DefinedAsLimit>true</DefinedAsLimit></Tolerance>
      </DistanceBetweenCharacteristicDefinition>
      <SurfaceTextureCharacteristicDefinition id="4"><RoughnessAverage>1.6</RoughnessAverage>
      </SurfaceTextureCharacteristicDefinition>
    </CharacteristicDefinitions>
    <CharacteristicNominals n="4">
      <DiameterCharacteristicNominal id="11"><CharacteristicDefinitionId>1</CharacteristicDefinitionId>
        <TargetValue>12</TargetValue></DiameterCharacteristicNominal>
      <FlatnessCharacteristicNominal id="12"><CharacteristicDefinitionId>2</CharacteristicDefinitionId>
      </FlatnessCharacteristicNominal>
      <DistanceBetweenCharacteristicNominal id="13"><CharacteristicDefinitionId>3</CharacteristicDefinitionId>
        <TargetValue>62</TargetValue></DistanceBetweenCharacteristicNominal>
      <SurfaceTextureCharacteristicNominal id="14"><CharacteristicDefinitionId>4</CharacteristicDefinitionId>
      </SurfaceTextureCharacteristicNominal>
    </CharacteristicNominals>
    <CharacteristicItems n="4">
      <DiameterCharacteristicItem id="21"><Name>Needle bar bore</Name>
        <CharacteristicDesignator><Designator>1</Designator>
          <Criticality><LevelEnum>MAJOR</LevelEnum></Criticality></CharacteristicDesignator>
        <CharacteristicNominalId>11</CharacteristicNominalId></DiameterCharacteristicItem>
      <FlatnessCharacteristicItem id="22"><CharacteristicDesignator><Designator>2</Designator>
        </CharacteristicDesignator><CharacteristicNominalId>12</CharacteristicNominalId></FlatnessCharacteristicItem>
      <DistanceBetweenCharacteristicItem id="23"><CharacteristicDesignator><Designator>3</Designator>
        </CharacteristicDesignator><CharacteristicNominalId>13</CharacteristicNominalId>
      </DistanceBetweenCharacteristicItem>
      <SurfaceTextureCharacteristicItem id="24"><CharacteristicDesignator><Designator>4</Designator>
        </CharacteristicDesignator><CharacteristicNominalId>14</CharacteristicNominalId>
      </SurfaceTextureCharacteristicItem>
    </CharacteristicItems>
  </Characteristics>
</QIFDocument>"""


def test_qif_import():
    doc, errs = R.check(IM.from_qif(QIF, {"code": "HSG-LS-U"}))
    assert errs == []
    c = {x["no"]: x for x in doc["characteristics"]}
    assert c["1"]["kind"] == "diameter" and c["1"]["criticality"] == "major"
    assert (c["1"]["limits"]["lsl"], c["1"]["limits"]["usl"]) == pytest.approx((12.0, 12.018))
    assert c["2"]["kind"] == "flatness" and c["2"]["limits"]["usl"] == 0.02
    assert (c["3"]["limits"]["lsl"], c["3"]["limits"]["usl"]) == (61.95, 62.05)      # given as limits
    assert c["4"]["kind"] == "roughness" and c["4"]["limits"]["usl"] == 1.6
    assert doc["part"]["drawing_rev"] == "C"
    with pytest.raises(IM.ImportError_, match="DOCTYPE"):
        IM.from_qif(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><QIFDocument/>')
    with pytest.raises(IM.ImportError_, match="not a QIF document"):
        IM.from_qif(b"<Other/>")
    with pytest.raises(IM.ImportError_, match="no Characteristics"):
        IM.from_qif(b'<QIFDocument xmlns="http://qifstandards.org/xsd/qif3"/>')


# ---- kept in the hub: accept, specification, release

def _owner(conn) -> dict:
    Acc.sync(conn, C.load(C.DEMO_FILE))
    Acc.set_password(conn, "dana@demo.example", "Owner pass 2026")
    return Acc.get(conn, "dana@demo.example")


def _filled(rows: list[dict]) -> list[dict]:
    return [dict(r, method=r["method"] or "CMM", gauge="CMM Contura", sampling="first 5, then 1 in 50",
                 frequency="each lot", record="CMM report") for r in rows]


def test_list_accept_spec_release_and_new_version(conn):
    owner = _owner(conn)
    rows = [r for r in _wq_ls() if r["item"] == "HSG-LS-U"]
    part = {"零件号": "HSG-LS-U", "图号": "WQ-LS-U", "版次": "G5"}
    lst = CL.create(conn, owner["email"], "excel", _xlsx(rows, part), file_name="u.xlsx")
    assert lst["status"] == "draft" and len(lst["doc"]["characteristics"]) == 7
    with pytest.raises(CL.CharListError, match="accept the characteristic list first"):
        CL.new_spec(conn, owner["email"], lst["id"])
    CL.accept(conn, owner["email"], lst["id"])
    with pytest.raises(Exception, match="cannot change"):                         # frozen in the database
        conn.execute("update char_lists set doc = '{}' where id = %s", (lst["id"],))
    conn.rollback() if conn.info.transaction_status else None
    again = CL.create(conn, owner["email"], "excel", _xlsx(rows, part))
    with pytest.raises(CL.CharListError, match="already has an accepted list"):
        CL.accept(conn, owner["email"], again["id"])
    CL.discard(conn, owner["email"], again["id"])

    s = CL.new_spec(conn, owner["email"], lst["id"])
    assert [r["no"] for r in s["rows"]] == [r["no"] for r in rows] and s["rows"][0]["method"] == ""
    probs = CL.problems(conn, CL.spec(conn, s["id"]))
    assert any("u_c1" in p and "missing" in p for p in probs)
    with pytest.raises(CL.CharListError, match="missing"):
        CL.release(conn, owner, s["id"], "Owner pass 2026")
    with pytest.raises(CL.CharListError, match="special characteristic"):
        CL.update_spec(conn, owner["email"], s["id"], [dict(s["rows"][0], special="XX")])
    with pytest.raises(CL.CharListError, match="not in the list"):
        CL.update_spec(conn, owner["email"], s["id"], [{"no": "zz"}])
    full = _filled(s["rows"])
    full[1]["special"] = "CC"                                                       # a person marks it
    CL.update_spec(conn, owner["email"], s["id"], full)
    with pytest.raises(Q.SignatureError):
        CL.release(conn, owner, s["id"], "wrong")
    r = CL.release(conn, owner, s["id"], "Owner pass 2026")
    assert r["status"] == "released" and len(r["fingerprint"]) == 64
    v = CL.spec_view(conn, s["id"])
    assert v["signatures"][0]["meaning"] and v["lines"][1]["special"] == "CC"
    assert v["lines"][1]["characteristic"]["limits"]["usl"] == pytest.approx(12.018)
    with pytest.raises(Exception, match="cannot change"):
        conn.execute("update inspection_specs set rows = '[]' where id = %s", (s["id"],))
    conn.rollback() if conn.info.transaction_status else None
    # version 2 retires version 1 when released
    s2 = CL.new_version(conn, owner["email"], s["id"])
    assert s2["version"] == 2 and s2["rows"][1]["special"] == "CC"
    CL.release(conn, owner, s2["id"], "Owner pass 2026")
    assert CL.spec(conn, s["id"])["status"] == "retired"
    assert [x["action"] for x in CL.history(conn, "spec", s["id"])] == ["drafted", "changed", "released", "retired"]


def test_ai_read_items_need_a_person_and_unknown_limits_block_release(conn):
    owner = _owner(conn)
    doc = {"part": {"code": "BRK-1"}, "characteristics": [
        {"no": "1", "kind": "diameter", "nominal": 8, "fit": "H7", "source": "ai_unchecked"},
        {"no": "2", "kind": "length", "nominal": 40}]}                              # no tolerance, no title block
    lst = CL.create(conn, owner["email"], "json", doc)
    assert CL.view(conn, lst["id"])["unchecked"] == ["1"]
    with pytest.raises(CL.CharListError, match="AI read these"):
        CL.accept(conn, owner["email"], lst["id"])
    doc["characteristics"][0]["source"] = "drawing"                                 # a person checked it
    CL.update(conn, owner["email"], lst["id"], doc)
    CL.accept(conn, owner["email"], lst["id"])
    s = CL.new_spec(conn, owner["email"], lst["id"])
    CL.update_spec(conn, owner["email"], s["id"], _filled(s["rows"]))
    with pytest.raises(CL.CharListError, match="2: limits unknown"):
        CL.release(conn, owner, s["id"], "Owner pass 2026")


def test_the_api(db_url, monkeypatch):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.set_password(conn, "dana@demo.example", "Owner pass 2026")
    assert c.post("/api/login", json={"email": "dana@demo.example", "password": "Owner pass 2026"}).status_code == 200
    t = c.get("/api/chars/template.xlsx")
    assert t.status_code == 200 and t.content[:2] == b"PK"
    rows = [r for r in _wq_ls() if r["item"] == "HSG-LS-L"]
    r = c.post("/api/chars/import", files={"file": ("lower.xlsx", _xlsx(rows), "application/octet-stream")},
               data={"code": "HSG-LS-L", "drawing_no": "WQ-LS-L", "drawing_rev": "G5"})
    assert r.status_code == 201, r.text
    lid = r.json()["id"]
    q = c.post("/api/chars/import", files={"file": ("u.qif", QIF, "application/xml")}, data={"code": "Q-1"})
    assert q.status_code == 201 and q.json()["source"] == "qif"
    assert c.post("/api/chars/import", files={"file": ("bad.xlsx", b"nope", "application/octet-stream")},
                  data={"code": "X"}).status_code == 409
    v = c.get(f"/api/chars/lists/{lid}").json()
    assert v["unknown"] == [] and len(v["doc"]["characteristics"]) == 6
    assert c.post(f"/api/chars/lists/{lid}/accept", json={"seen": v["updated_at"]}).status_code == 200
    s = c.post(f"/api/chars/lists/{lid}/spec").json()
    assert c.put(f"/api/chars/specs/{s['id']}", json={"rows": _filled(s["rows"])}).status_code == 200
    sv = c.get(f"/api/chars/specs/{s['id']}").json()
    assert sv["problems"] == []
    rel = c.post(f"/api/chars/specs/{s['id']}/release", json={"password": "Owner pass 2026", "seen": sv["updated_at"]})
    assert rel.status_code == 200 and rel.json()["status"] == "released"
    home = c.get("/api/chars?part=HSG-LS-L").json()
    assert home["lists"][0]["n"] == 6 and home["specs"][0]["status"] == "released" and home["can_edit"]
    assert c.get("/api/chars/lists/999999").status_code == 404
