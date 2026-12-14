"""Incoming inspection, step 42f (ADR-0042 §6): certificates of analysis read by the AI (recorded replies), checked by
a person, and only then compared with the plan's limits and counted for the supplier; skip-lot for general
characteristics by the company's rule, suggested by code and confirmed by a person. Fictional data, as in test_iqc.
"""

import psycopg
import pytest

from tests.test_iqc import AS_OF, DANA, JORDAN, PW, SAM, approved, receipts, table, u
from tests.test_metrics import DEMO
from tests.test_quality_data import business
from wqops.erp import ErpClient
from wqops.hub import accounts as Acc
from wqops.hub import sync as Y
from wqops.hub.ont import project as OP
from wqops.hub.quality import coa as CO
from wqops.hub.quality import coa_ai as CAI
from wqops.hub.quality import iqc as I
from wqops.hub.quality import skiplot as SK


@pytest.fixture
def world(conn):
    """As in test_iqc: the demo people, twelve receipts of BOLT-B from Gulf Fasteners."""
    Acc.sync(conn, DEMO)
    for e in (JORDAN, SAM, DANA):
        Acc.set_password(conn, e, PW)
    Y.run(conn, ErpClient("http://erp", transport=receipts(business()).transport()))
    OP.project(conn, manifest=DEMO)
    return conn


CHARS = [{"name": "Length", "kind": "measured", "lsl": 9.8, "usl": 10.2, "unit": "mm"},
         {"name": "Finish", "kind": "attribute", "skip_lot": True}]


def _plan(conn):
    table(conn)
    approved(conn)
    I.set_setting(conn, DANA, "unverified_reason", False)
    p = I.new_plan(conn, JORDAN, "BOLT-B", 1.0, CHARS)
    return I.enable_plan(conn, u(conn, DANA), p["id"], PW)


def _lot(conn, receipt, finish=True, length=10.0):
    ins = I.start(conn, JORDAN, "BOLT-B", receipt=receipt)
    vals = [{"sample": i, "characteristic": "Length", "value": length} for i in range(1, ins["n"] + 1)]
    if "Finish" not in ins["skipped"]:
        vals += [{"sample": i, "characteristic": "Finish", "passed": finish} for i in range(1, ins["n"] + 1)]
    I.enter(conn, JORDAN, ins["id"], vals)
    I.sign(conn, u(conn, JORDAN), ins["id"], PW)
    I.decide(conn, u(conn, DANA), ins["id"], PW, "checked", today=AS_OF)
    return I.get(conn, ins["id"])


def test_skip_lot_rules_by_hand():
    assert SK.check_rule(1, 3) and SK.check_rule(3, 1) and SK.check_rule(3, 3) == []
    # one lot in 3: tested, skipped, skipped, tested ...
    assert [SK.due(3, n) for n in (0, 1, 2)] == [False, False, True] and SK.due(1, 0)
    ok = {"result": "accept", "skip_ok": True}
    assert SK.suggest(None, 1, [ok] * 9) is None                            # no rule set: never
    assert SK.suggest({"qualify": 3, "every": 3}, 1, [ok, ok]) is None
    assert SK.suggest({"qualify": 3, "every": 3}, 1, [ok, ok, ok])["to"] == 3
    assert SK.suggest({"qualify": 3, "every": 3}, 1, [ok, {"result": "accept", "skip_ok": None}, ok]) is None
    assert SK.suggest({"qualify": 3, "every": 3}, 3, [ok, {"result": "accept", "skip_ok": False}])["to"] == 1


def test_skip_lot_in_inspections(world):
    _plan(world)
    assert I.skip_suggestion(world, "Gulf Fasteners", "BOLT-B")["suggestion"] is None      # off until set
    with pytest.raises(I.IqcError, match="at least 2"):
        I.set_skip_rule(world, JORDAN, 1, 3)
    I.set_skip_rule(world, JORDAN, 3, 3)
    for pr in ("PR-7", "PR-8", "PR-9"):
        assert _lot(world, pr)["skipped"] == []
    s = I.skip_suggestion(world, "Gulf Fasteners", "BOLT-B")
    assert s["suggestion"]["to"] == 3 and [x["skip_ok"] for x in s["lots"]] == [True, True, True]
    I.skip_switch(world, DANA, "Gulf Fasteners", "BOLT-B", every=3, reason="Three clean lots")
    a, b, c = (_lot(world, pr, finish=False) for pr in ("PR-10", "PR-11", "PR-12"))
    # Finish is skipped on two lots and tested on the third, where it fails: the lot is rejected
    assert (a["skipped"], b["skipped"], c["skipped"]) == (["Finish"], ["Finish"], [])
    assert (a["result"], b["result"], c["result"]) == ("accept", "accept", "reject")
    assert world.execute("select count(*) as n from iqc_readings where inspection_id = %s and characteristic = "
                         "'Finish'", (a["id"],)).fetchone()["n"] == 0
    assert I.skip_suggestion(world, "Gulf Fasteners", "BOLT-B")["suggestion"]["to"] == 1
    with pytest.raises(psycopg.errors.RaiseException):
        world.execute("update iqc_inspections set skipped = '{}' where id = %s", (a["id"],))


class Recorded:
    model = "recorded"

    def __init__(self, reply):
        self.reply, self.asked = reply, []

    def configured(self):
        return True

    def create(self, system, messages, tools, max_tokens=2000, tool_choice=None):
        self.asked.append(messages[0]["content"])
        return self.reply


def _reply(rows):
    return {"stop_reason": "tool_use", "usage": {"input_tokens": 400, "output_tokens": 60},
            "content": [{"type": "tool_use", "id": "t1", "name": "coa_values", "input": {"rows": rows}}]}


TEXT = b"CERTIFICATE OF ANALYSIS (fictional)\nLot G-1042\nLength 10.05 mm\nHardness 32 HRC\nFinish: pass\n"


def test_coa_read_checked_then_compared(world, tmp_path, monkeypatch):
    monkeypatch.setenv("WQO_FILES_DIR", str(tmp_path))
    _plan(world)
    ins = I.start(world, JORDAN, "BOLT-B", receipt="PR-7")
    c = CO.add(world, JORDAN, ins["id"], "coa-g1042.txt", TEXT)
    model = Recorded(_reply([{"printed_name": "Length", "characteristic": "Length", "value": 10.05, "unit": "mm"},
                             {"printed_name": "Hardness", "value": 32, "unit": "HRC"},
                             {"printed_name": "Finish", "characteristic": "Finish", "passed": True},
                             {"printed_name": "Remarks"}]))
    v = CAI.read(world, u(world, JORDAN), c["id"], model, today=AS_OF)
    assert "Length 10.05 mm" in model.asked[0] and "- Length (measured, mm)" in model.asked[0]
    assert v["status"] == "read" and v["dropped"] == 1 and len(v["values"]) == 3
    assert v["comparison"] is None                                     # read, not checked: not compared (unknown)
    assert CO.supplier_facts(world) == {}
    v = CO.check(world, u(world, DANA), c["id"])
    assert [(x["printed_name"], x["conforms"]) for x in v["comparison"]] == \
        [("Length", True), ("Hardness", None), ("Finish", True)]      # Hardness is not in the plan: not judged
    with pytest.raises(psycopg.errors.RaiseException):
        world.execute("update iqc_coa_values set value = 9 where coa_id = %s", (c["id"],))
    with pytest.raises(CO.CoaError, match="kept as it is"):
        CO.set_values(world, JORDAN, c["id"], [])
    # a second certificate, typed by a person, out of limits; a third never checked
    c2 = CO.add(world, JORDAN, ins["id"], "coa-2.txt", b"Length 10.4 mm")
    CO.check(world, u(world, DANA), c2["id"], [{"printed_name": "Length", "characteristic": "Length", "value": 10.4}])
    c3 = CO.add(world, JORDAN, ins["id"], "coa-3.txt", b"Length 12 mm")
    CO.set_values(world, JORDAN, c3["id"], [{"printed_name": "Length", "characteristic": "Length", "value": 12}])
    assert CO.supplier_facts(world) == {"Gulf Fasteners": {"coas": 2, "coas_out": 1}}
    CO.void(world, DANA, c2["id"], "wrong lot's certificate")
    assert CO.supplier_facts(world) == {"Gulf Fasteners": {"coas": 1, "coas_out": 0}}
    run = world.execute("select kind, verified from ai_runs where id = %s", (v["read_by_ai_run"],)).fetchone()
    assert run == {"kind": "coa", "verified": False}


def test_coa_and_skip_lot_endpoints(db_url, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from wqops.hub import db as DB
    from wqops.hub.app import create_app

    monkeypatch.setenv("WQO_FILES_DIR", str(tmp_path))
    f = receipts(business())
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url,
                              erp=ErpClient("http://erp", transport=f.transport())))
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.sync(conn, DEMO)
        for e in (JORDAN, DANA, SAM, "lee@demo.example"):
            Acc.set_password(conn, e, PW)
        Y.run(conn, ErpClient("http://erp", transport=f.transport()))
        OP.project(conn, manifest=DEMO)
        _plan(conn)
        ins = I.start(conn, JORDAN, "BOLT-B", receipt="PR-7")

    def login(e):
        assert c.post("/api/login", json={"email": e, "password": PW}).status_code == 200

    login("lee@demo.example")
    assert c.get(f"/api/iqc/inspections/{ins['id']}/coas").status_code == 200
    assert c.post("/api/iqc/skip-lot", json={"qualify": 3, "every": 3}).status_code == 403
    login(JORDAN)
    assert c.post("/api/iqc/skip-lot", json={"qualify": 3, "every": 3}).json()["rule"] == {"qualify": 3, "every": 3}
    page = c.post(f"/api/iqc/inspections/{ins['id']}/coas", files={"file": ("coa.txt", b"Length 10.1 mm")}).json()
    cid = page["coas"][0]["id"]
    assert page["can_ai"] is False                                # no model key here: values are typed
    assert c.post(f"/api/iqc/coas/{cid}/read").json()["detail"] == "there is no model key; enter the values yourself"
    page = c.post(f"/api/iqc/coas/{cid}/check", json={"values": [
        {"printed_name": "Length", "characteristic": "Length", "value": "10.1"}]}).json()
    assert page["coas"][0]["comparison"][0]["conforms"] is True
    assert c.get(f"/api/iqc/coas/{cid}/file").content == b"Length 10.1 mm"
    assert c.get("/api/iqc/skip-lot").json()["coa_facts"] == {"Gulf Fasteners": {"coas": 1, "coas_out": 0}}
