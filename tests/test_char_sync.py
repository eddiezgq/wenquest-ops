"""问渠 CAD and the characteristic lists, ADR-0038 38c: CAD sends a drawing's list with a token (chars:send) and gets a
draft list a person accepts; it reads back how each balloon number was judged in the latest first article report.
Fictional demo data (the WQ-LS sewing machine housing of test_first_article)."""

from fastapi.testclient import TestClient
from test_first_article import GOOD, TODAY, _released

from wqops import company as C
from wqops.hub import db as DB
from wqops.hub import integration as IG
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import fai as F

DOC = {"format": "wqo-characteristics/1",
       "part": {"code": "PIN-8", "name": "Locating pin", "drawing_no": "WQ-PIN-8", "drawing_rev": "A",
                "general_tolerance": "ISO 2768-m", "material": "C45"},
       "characteristics": [
           {"no": "1", "kind": "diameter", "nominal": 8, "fit": "h7", "unit": "mm", "source": "drawing"},
           {"no": "2", "kind": "length", "nominal": 40, "upper_dev": 0.1, "lower_dev": -0.1},
           {"no": "3", "kind": "roughness", "tolerance": 0.8, "unit": "um"}]}


def test_cad_sends_a_list_and_reads_results(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        owner, spec = _released(conn)
        _, cad = IG.new_token(conn, owner["email"], "问渠 CAD (Eddie's PC)", ["chars:send"])
        _, other = IG.new_token(conn, owner["email"], "Press 3", ["process:send"])
        r = F.create(conn, owner["email"], spec["id"], "new_part", serial="SN-0001")
        F.enter(conn, owner["email"], r["id"], [{"no": k, "value": x, "gauge": "CMM Contura"}
                                                for k, x in GOOD.items()], today=TODAY)
        F.enter(conn, owner["email"], r["id"], [{"no": "u_c2", "value": "12.5", "gauge": "CMM Contura"}],
                today=TODAY)
    h = {"Authorization": f"Bearer {cad}"}
    assert c.post("/api/integration/v1/characteristics", json={"doc": DOC},
                  headers={"Authorization": f"Bearer {other}"}).status_code == 403
    r = c.post("/api/integration/v1/characteristics", json={"doc": DOC}, headers=h)
    assert r.status_code == 201 and r.json()["status"] == "draft" and r.json()["characteristics"] == 3
    assert c.post("/api/integration/v1/characteristics", json={"format": "x"}, headers=h).status_code == 422
    with DB.connect(db_url) as conn:
        lst = conn.execute("select * from char_lists where id = %s", (r.json()["list_id"],)).fetchone()
        assert (lst["drawing_no"], lst["created_by"], lst["file_name"]) == \
            ("WQ-PIN-8", "dana@demo.example", "from 问渠 CAD (Eddie's PC)")
    res = c.get("/api/integration/v1/characteristics/results",
                params={"drawing_no": "WQ-LS-U", "drawing_rev": "G5"}, headers=h).json()
    assert res["report"] == "FAI-00001" and res["status"] == "draft"
    assert res["results"]["u_c1"] == "pass" and res["results"]["u_c2"] == "fail"
    assert c.get("/api/integration/v1/characteristics/results", params={"drawing_no": "WQ-PIN-8", "drawing_rev": "A"},
                 headers=h).json() == {"report": None, "results": {}}
