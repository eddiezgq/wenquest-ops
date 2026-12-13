"""First article inspection reports, step 38b (ADR-0038 §1.4): the fields of each of the three forms, judging by code
(unknown never passes), equipment out of calibration, signing, freezing, voiding, and the PDF / Excel exports.

The part is the WQ-LS upper housing (HSG-LS-U, WenQuest round 186); its 7 characteristics and limits are checked by
hand in test_characteristics.py."""

import datetime as dt
import io

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader
from test_characteristics import _filled, _wq_ls, _xlsx

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import char_lists as CL
from wqops.hub.quality import fai as F
from wqops.hub.quality import records as Q

TODAY = dt.date(2026, 12, 13)
PW = "Owner pass 2026"
# a measured value inside each characteristic's limits (u_c1 flatness 0.02 ... u_c10 parallelism 0.03)
GOOD = {"u_c1": "0.012", "u_c2": "12.009", "u_c3": "0.011", "u_c4": "200.04", "u_c6": "9.006", "u_c9": "12.010",
        "u_c10": "0.018"}


def _released(conn) -> tuple[dict, dict]:
    Acc.sync(conn, C.load(C.DEMO_FILE))
    Acc.set_password(conn, "dana@demo.example", PW)
    owner = Acc.get(conn, "dana@demo.example")
    rows = [r for r in _wq_ls() if r["item"] == "HSG-LS-U"]
    lst = CL.create(conn, owner["email"], "excel", _xlsx(rows, {"零件号": "HSG-LS-U", "零件名称": "上壳体",
                                                              "图号": "WQ-LS-U", "版次": "G5"}))
    CL.accept(conn, owner["email"], lst["id"])
    s = CL.new_spec(conn, owner["email"], lst["id"])
    CL.update_spec(conn, owner["email"], s["id"], _filled(s["rows"]))
    return owner, CL.release(conn, owner, s["id"], PW)


def test_three_forms_judged_by_code_and_signed(conn):
    owner, spec = _released(conn)
    with pytest.raises(F.FaiError, match="say why"):
        F.create(conn, owner["email"], spec["id"], "other")
    r = F.create(conn, owner["email"], spec["id"], "new_part", serial="SN-0001", supplier="台州机壳厂（演示）")
    assert r["name"] == "FAI-00001" and r["status"] == "draft"
    # form 1: the part, from the list and the report
    v = F.view(conn, r["id"], TODAY)
    assert v["form1"] == {"code": "HSG-LS-U", "name": "上壳体", "drawing_no": "WQ-LS-U", "drawing_rev": "G5",
                          "general_tolerance": "", "material": "", "serial": "SN-0001",
                          "supplier": "台州机壳厂（演示）", "reason": "new_part", "reason_note": "",
                          "spec_version": 1, "spec_fingerprint": spec["fingerprint"]}
    # form 3: one line per characteristic of the specification, all unknown before results
    assert [x["no"] for x in v["form3"]] == ["u_c1", "u_c2", "u_c3", "u_c4", "u_c6", "u_c9", "u_c10"]
    assert v["counts"] == {"pass": 0, "fail": 0, "unknown": 7}
    assert v["form3"][1]["method"] == "CMM" and v["form3"][1]["planned_gauge"] == "CMM Contura"
    # form 2: materials, special processes, functional tests
    F.update(conn, owner["email"], r["id"], {"form2": {
        "materials": [{"name": "HT250 casting", "spec": "ISO 185", "cert": "MTC-2026-118", "supplier": "Demo foundry",
                       "lot": "H-0412"}],
        "processes": [{"name": "Stress relief", "spec": "550 °C 4 h", "cert": "HT-77", "supplier": "Demo heat"}],
        "tests": [{"name": "Leak test", "procedure": "0.5 bar 60 s", "result": "no leak", "report": "LT-9"}, {}]}})
    form2 = F.get(conn, r["id"])["form2"]
    assert len(form2["tests"]) == 1 and form2["materials"][0]["cert"] == "MTC-2026-118"
    # results: judged at once; out of limits fails, a non-number and a missing value stay unknown
    v = F.enter(conn, owner["email"], r["id"], [{"no": k, "value": x, "gauge": "CMM Contura"} for k, x in GOOD.items()],
                today=TODAY)
    v = F.view(conn, r["id"], TODAY)
    assert v["counts"] == {"pass": 7, "fail": 0, "unknown": 0}
    F.enter(conn, owner["email"], r["id"], [{"no": "u_c2", "value": "12.0185"}, {"no": "u_c4", "value": "abc"}],
            today=TODAY)
    v = F.view(conn, r["id"], TODAY)
    by = {x["no"]: x for x in v["form3"]}
    assert by["u_c2"]["judged"] == "fail" and by["u_c4"]["judged"] == "unknown"
    with pytest.raises(F.FaiError, match="not judged yet: u_c4"):
        F.sign(conn, owner, r["id"], PW, today=TODAY)
    with pytest.raises(F.FaiError, match="not in the specification"):
        F.enter(conn, owner["email"], r["id"], [{"no": "zz", "value": "1"}], today=TODAY)
    F.enter(conn, owner["email"], r["id"], [{"no": "u_c4", "value": "200.04"}], today=TODAY)
    with pytest.raises(Q.SignatureError):
        F.sign(conn, owner, r["id"], "wrong", today=TODAY)
    s = F.sign(conn, owner, r["id"], PW, today=TODAY)
    assert s["status"] == "signed" and s["outcome"] == "fail" and len(s["fingerprint"]) == 64     # u_c2 failed
    with pytest.raises(F.FaiError, match="signed"):
        F.enter(conn, owner["email"], r["id"], [{"no": "u_c2", "value": "12.01"}], today=TODAY)
    with pytest.raises(Exception, match="cannot change"):
        conn.execute("update fai_reports set results = '{}' where id = %s", (r["id"],))
    conn.rollback() if conn.info.transaction_status else None
    with pytest.raises(F.FaiError, match="say why"):
        F.void(conn, owner["email"], r["id"], " ")
    assert F.void(conn, owner["email"], r["id"], "wrong part measured")["status"] == "voided"
    acts = [h["action"] for h in CL.history(conn, "fai", r["id"])]
    assert acts[0] == "drafted" and "signed" in acts and acts[-1] == "voided"
    assert Q.signatures(conn, "fai", r["id"])[0]["email"] == "dana@demo.example"


def test_equipment_out_of_calibration_is_unknown(conn, monkeypatch):
    owner, spec = _released(conn)
    # the equipment register's own rules (calibration.py) set the due date; here only its answer matters
    gauge = {"id": 7, "code": "CMM-1", "status": "in_service", "next_due": TODAY - dt.timedelta(days=1)}
    monkeypatch.setattr(F.CAL, "get", lambda _c, gid: gauge if gid == 7 else (_ for _ in ()).throw(KeyError(gid)))
    r = F.create(conn, owner["email"], spec["id"], "design_change")
    F.enter(conn, owner["email"], r["id"], [{"no": "u_c2", "value": "12.009", "gauge_id": 7},
                                            {"no": "u_c4", "value": "200", "gauge_id": 8}], today=TODAY)
    by = {x["no"]: x for x in F.view(conn, r["id"], TODAY)["form3"]}
    assert by["u_c2"]["judged"] == "unknown" and "due for calibration" in by["u_c2"]["why"]
    assert by["u_c2"]["gauge"] == "CMM-1"
    assert by["u_c4"]["judged"] == "unknown" and "not registered" in by["u_c4"]["why"]
    gauge["next_due"] = TODAY + dt.timedelta(days=30)
    assert {x["no"]: x for x in F.view(conn, r["id"], TODAY)["form3"]}["u_c2"]["judged"] == "pass"   # judged again


def test_a_draft_specification_is_not_used(conn):
    owner, spec = _released(conn)
    v2 = CL.new_version(conn, owner["email"], spec["id"])
    with pytest.raises(F.FaiError, match="released inspection specification"):
        F.create(conn, owner["email"], v2["id"], "new_part")


def test_exports(conn):
    owner, spec = _released(conn)
    r = F.create(conn, owner["email"], spec["id"], "new_supplier", serial="SN-2")
    F.enter(conn, owner["email"], r["id"], [{"no": k, "value": x} for k, x in GOOD.items()], today=TODAY)
    F.sign(conn, owner, r["id"], PW, today=TODAY)
    v = F.view(conn, r["id"], TODAY)
    wb = load_workbook(io.BytesIO(F.to_excel(v)))
    assert wb.sheetnames == ["Form 1 Part", "Form 2 Product", "Form 3 Characteristics"]
    f1 = {a: b for a, b in wb["Form 1 Part"].iter_rows(values_only=True)}
    assert f1["Part number / 零件号"] == "HSG-LS-U" and f1["Outcome / 结论"] == "Pass / 合格"
    assert f1["Reason / 首件原因"] == "New supplier / 更换供方"
    f3 = list(wb["Form 3 Characteristics"].iter_rows(values_only=True))
    assert len(f3) == 8 and f3[2][0] == "u_c2" and "[12 … 12.018]" in f3[2][1] and f3[2][5] == "pass"
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(F.to_pdf(v))).pages)
    for want in ("FAI-00001", "HSG-LS-U", "表 1", "表 2", "表 3", "u_c10", "Pass", "AS9102"):
        assert want in text, want


def test_materials_from_incoming_inspection(conn):
    rows = F.bring_in_materials(conn, ["HT250-BLANK"])
    assert rows == [{"name": "HT250-BLANK", "spec": "", "cert": "", "supplier": "", "lot": "",
                     "from": "no released incoming inspection"}]


def test_the_api(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        _owner, spec = _released(conn)
    assert c.post("/api/login", json={"email": "dana@demo.example", "password": PW}).status_code == 200
    r = c.post(f"/api/chars/specs/{spec['id']}/fai", json={"reason": "new_part", "serial": "SN-9"})
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    v = c.post(f"/api/fai/{fid}/results", json={"results": [{"no": k, "value": x} for k, x in GOOD.items()]}).json()
    assert v["counts"]["pass"] == 7
    assert c.put(f"/api/fai/{fid}", json={"form2": {"materials": [{"name": "HT250"}]}}).status_code == 200
    s = c.post(f"/api/fai/{fid}/sign", json={"password": PW})
    assert s.status_code == 200 and s.json()["outcome"] == "pass"
    x = c.get(f"/api/fai/{fid}/export.xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    p = c.get(f"/api/fai/{fid}/export.pdf")
    assert p.status_code == 200 and p.content[:4] == b"%PDF"
    assert c.get(f"/api/fai/{fid}/export.doc").status_code == 404
    assert c.get("/api/chars").json()["reports"][0]["outcome"] == "pass"
    assert c.post("/api/fai/materials", json={"items": ["X"]}).json()["rows"][0]["name"] == "X"


# ---- a failed first article opens a nonconformance report; a drawing revision is compared (ADR-0038 §1.7, §1.9)

def test_failed_first_article_proposes_an_ncr_a_person_opens(conn):
    owner, spec = _released(conn)
    r = F.create(conn, owner["email"], spec["id"], "new_part", serial="SN-7", supplier="Demo foundry")
    vals = dict(GOOD, u_c2="12.0185")
    F.enter(conn, owner["email"], r["id"], [{"no": k, "value": x, "gauge": "CMM Contura"} for k, x in vals.items()],
            today=TODAY)
    assert F.view(conn, r["id"], TODAY)["ncr_proposal"] is None                  # a draft proposes nothing
    with pytest.raises(F.FaiError, match="only a signed first article that failed"):
        F.open_ncr(conn, owner, r["id"], today=TODAY)
    F.sign(conn, owner, r["id"], PW, today=TODAY)
    p = F.view(conn, r["id"], TODAY)["ncr_proposal"]
    assert p["title"] == "First article FAI-00001 failed: u_c2"
    assert "drawing WQ-LS-U revision G5" in p["description"] and "serial or lot SN-7" in p["description"]
    assert "u_c2" in p["description"] and "12.0185" in p["description"] and "12.018" in p["description"]
    assert p["severity"] == "minor"                                    # major only when a CC / SC item failed
    ncr = F.open_ncr(conn, owner, r["id"], today=TODAY)
    assert ncr["inspection"] == "FAI-00001" and ncr["item_code"] == "HSG-LS-U" and ncr["supplier"] == "Demo foundry"
    v = F.view(conn, r["id"], TODAY)
    assert v["ncr"]["name"] == ncr["name"] and v["ncr_proposal"] is None
    with pytest.raises(F.FaiError, match="already has"):
        F.open_ncr(conn, owner, r["id"], today=TODAY)


def test_drawing_revision_compared_and_a_delta_first_article(conn):
    owner, spec = _released(conn)
    old_list = CL.spec(conn, spec["id"])["char_list_id"]
    rows = [dict(r) for r in _wq_ls() if r["item"] == "HSG-LS-U"]
    rows = [r for r in rows if r["no"] != "u_c10"]                                # removed
    for r in rows:
        if r["no"] == "u_c4":
            r["tolerance"] = "±0.05"                                              # tightened
        if r["no"] == "u_c1":
            r["description"] = "Joint face C (machined)"                          # reworded only
    rows.append({"item": "HSG-LS-U", "no": "u_c11", "kind": "diameter", "description": "Oil hole", "nominal": "4",
                 "tolerance": "H11", "unit": "mm"})                               # added
    new = CL.create(conn, owner["email"], "excel", _xlsx(rows, {"零件号": "HSG-LS-U", "图号": "WQ-LS-U",
                                                                "版次": "G6"}))
    CL.accept(conn, owner["email"], new["id"])
    d = CL.compare(conn, old_list, new["id"])
    assert d["added"] == ["u_c11"] and d["removed"] == ["u_c10"] and d["reworded"] == ["u_c1"]
    assert [c["no"] for c in d["changed"]] == ["u_c4"] and set(d["changed"][0]["fields"]) == {"lsl", "usl"}
    assert d["changed"][0]["after"]["lsl"] == pytest.approx(199.95) and d["same"] == 4
    assert d["inspect_again"] == ["u_c11", "u_c4"]
    assert d["spec"] == {"id": spec["id"], "version": 1, "drop": ["u_c10"], "add": ["u_c11"], "review": ["u_c4"]}
    # the specification moves to the new list as version 2; the delta first article covers only u_c11 and u_c4
    s2 = CL.new_version(conn, owner["email"], spec["id"], new["id"])
    assert [r["no"] for r in s2["rows"]][-1] == "u_c11" and "u_c10" not in [r["no"] for r in s2["rows"]]
    CL.update_spec(conn, owner["email"], s2["id"], _filled(s2["rows"]))
    s2 = CL.release(conn, owner, s2["id"], PW)
    with pytest.raises(F.FaiError, match="earlier accepted list"):
        F.create(conn, owner["email"], s2["id"], "design_change", delta_from=new["id"])
    r = F.create(conn, owner["email"], s2["id"], "design_change", delta_from=old_list)
    v = F.view(conn, r["id"], TODAY)
    assert [x["no"] for x in v["form3"]] == ["u_c4", "u_c11"] and v["delta"]["nos"] == ["u_c11", "u_c4"]
    # IT11 for 3-6 mm is 75 um (ISO 286-1)
    assert v["form3"][1]["characteristic"]["limits"]["usl"] == pytest.approx(4.075)
    with pytest.raises(Exception, match="set when it is made"):
        conn.execute("update fai_reports set only_nos = '[]' where id = %s", (r["id"],))
    conn.rollback() if conn.info.transaction_status else None
