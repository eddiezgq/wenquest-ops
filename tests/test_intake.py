"""Our own other systems into the inbox, ADR-0041 step 41d: a course completion from the learning platform and a
purchased part from the parts library wait for a person; accepted with a password they become a training record, an
item and a supplier (drafts when ERPNext keeps items). Recorded payloads, fictional (tests/data/intake).
"""

import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub import intake as IN
from wqops.hub import modules as MOD
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.system import registers as RG

DATA = pathlib.Path(__file__).parent / "data" / "intake"
DANA, PW = "dana@demo.example", "Dana pass 2026x"
PART = json.loads((DATA / "part_fictional_reducer.json").read_text())
TRAINING = json.loads((DATA / "training_completion.json").read_text())


def test_part_description_keeps_what_the_library_says():
    _, p = IN.check_part(PART)
    assert [x["name"] for x in p["params"]] == ["ratio", "rated_torque_nm", "mass_kg"]     # a curve is not a value
    d = IN.describe_part(p)
    assert d.splitlines() == ["Demo Gear Co. (fictional) DG-17-100 (reducer)",
                              "ratio: 100 [src-demo-gear-catalog, p. 12]",
                              "rated torque: 21 nm (at 2000 rpm input) [src-demo-gear-catalog, p. 12]",
                              "mass: 0.68 kg [src-demo-gear-catalog, p. 30]",
                              "From the parts library (reducer.demo-gear-co.dg-17-100)"]
    with pytest.raises(IN.IntakeError, match="vendor is needed"):
        IN.check_part({**PART, "vendor": ""})
    with pytest.raises(IN.IntakeError, match="before completed_on"):
        IN.check_training({**TRAINING, "valid_until": "2026-01-01"})


def _client(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.set_password(conn, DANA, PW)
    assert c.post("/api/login", json={"email": DANA, "password": PW}).status_code == 200
    tok = c.post("/api/integrations/tokens", json={"name": "WenQuest Learn and parts library",
                                                   "scopes": ["training:send", "parts:send"]}).json()["token"]
    return c, {"Authorization": f"Bearer {tok}"}


def _accept(c, iid, **choices):
    item = c.get(f"/api/integrations/inbox/{iid}").json()
    return c.post(f"/api/integrations/inbox/{iid}/accept",
                  json={"password": PW, "seen": item["print"], "choices": choices})


def test_training_and_part_accepted_by_a_person(db_url, monkeypatch):
    monkeypatch.setattr(MOD, "installed", lambda: frozenset({"quality", "plm"}))      # no ERPNext: the hub keeps items
    c, h = _client(db_url)
    assert c.post("/api/integration/v1/training", headers=h, json={**TRAINING, "completed_on": "10/12/2026"}
                  ).status_code == 422
    t = c.post("/api/integration/v1/training", headers=h, json=TRAINING)
    assert t.status_code == 202
    p = c.post("/api/integration/v1/parts", headers=h, json=PART)
    assert p.status_code == 202
    with DB.connect(db_url) as conn:                       # nothing written yet
        assert not RG.entries(conn, "training")
        assert not conn.execute("select 1 from erp_docs where doctype = 'Item' and name = 'RD-0017'").fetchone()

    view = c.get(f"/api/integrations/inbox/{t.json()['id']}").json()
    assert view["blocks"] == [] and "Receiving inspection basics" in view["will"]
    assert _accept(c, t.json()["id"]).json()["status"] == "accepted"
    with DB.connect(db_url) as conn:
        e = RG.entries(conn, "training")[0]
        assert e["values"] == {"person": "Lee Warehouse", "topic": "Receiving inspection basics (fictional course)",
                               "trained_on": "2026-12-10", "result": "competent",
                               "trainer": "Learning platform (WQ-QA-101)", "valid_until": "2028-12-10"}

    pv = c.get(f"/api/integrations/inbox/{p.json()['id']}").json()
    assert not pv["supplier_known"] and not pv["erp"]
    assert _accept(c, p.json()["id"], item_code="RD-0017").json()["result"] == \
        "item RD-0017, supplier Demo Gear Co. (fictional)"
    with DB.connect(db_url) as conn:
        doc = conn.execute("select data from erp_docs where doctype = 'Item' and name = 'RD-0017'").fetchone()["data"]
        assert doc["item_name"] == "Demo Gear Co. (fictional) DG-17-100" and "rated torque: 21 nm" in doc["description"]
        assert conn.execute("select 1 from erp_docs where doctype = 'Supplier' and name = %s",
                            ("Demo Gear Co. (fictional)",)).fetchone()
    # the same part again is stopped: the item is already there
    again = c.post("/api/integration/v1/parts", headers=h, json=PART).json()
    assert "already" in c.get(f"/api/integrations/inbox/{again['id']}").json()["blocks"][0]


def test_with_erpnext_the_part_becomes_drafts(db_url, monkeypatch):
    monkeypatch.setattr(MOD, "installed", lambda: frozenset({"quality", "erp", "plm"}))
    c, h = _client(db_url)
    p = c.post("/api/integration/v1/parts", headers=h, json=PART).json()
    out = _accept(c, p["id"], item_code="RD-0017", uom="Nos").json()
    assert out["status"] == "accepted"
    assert out["result"].startswith("item draft ") and "supplier draft" in out["result"]
    with DB.connect(db_url) as conn:
        kinds = [(r["doctype"], r["status"])
                 for r in conn.execute("select doctype, status from erp_drafts order by id")]
        assert kinds == [("Item", "pending"), ("Supplier", "pending")]       # a buyer confirms them
        assert not conn.execute("select 1 from erp_docs where doctype = 'Item' and name = 'RD-0017'").fetchone()
