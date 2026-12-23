"""An inspection plan drafted from the product specification (ADR-0060). Fictional specification and numbers."""

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tests.test_doc_access import RULE
from tests.test_doc_control import DANA, JORDAN, LEE, PW, files_dir, u, world  # noqa: F401
from tests.test_doc_sets import cover
from tests.test_documents import DEMO
from wqops.hub.app import create_app
from wqops.hub.docs import access as ACC
from wqops.hub.docs import library as LIB
from wqops.hub.quality import iqc as I
from wqops.hub.quality import iqc_spec as SP
from wqops.hub.quality import iqc_spec_ai as SAI

TODAY = dt.date(2026, 12, 1)
DIMS = """
Table 1. Dimensions by SKU
SKUS          WIDTH [mm ± 0.2 mm]     LENGTH [mm]     GAP [mm]
1210   6210        4.5                 230             4.5
1220   6220        5.0                 260             5.0
1230   N/A         6.0                 290             6.0
"""
TESTS = """
Incoming inspection by the buyer
Carton condition: no crushed areas or moisture. Sampling per procedure 39, as applicable.
Clamp seal: no open seals or dirt. Sampling per procedure 39, as applicable.
Length is 5 mm more or less at most.
Force to open: 12 to 18 N. Five pieces are taken apart.
Critical: open seal
Major: dirt inside the pack
"""
SAID = {"layers": [
    {"name": "Carton", "how": "ask"}, {"name": "Pack", "how": "table"},
    {"name": "Taken apart", "how": "fixed", "n": 5, "quote": "5 mm more or less at most"},
    {"name": "Extra", "how": "fixed", "n": 80, "quote": "Five pieces are taken apart."}],
    "characteristics": [
        {"name": "Carton condition", "kind": "attribute", "layer": "Carton", "quote": "no crushed areas or moisture"},
        {"name": "Seal", "kind": "attribute", "layer": "pack", "severity": "major", "quote": "no open seals or dirt",
         "defects": [{"name": "open seal", "severity": "critical"},
                     {"name": "dirt inside the pack", "severity": "major"},
                     {"name": "wrong colour", "severity": "minor"}]},
        {"name": "Width", "kind": "measured", "layer": "Taken apart", "unit": "mm", "nominal": 4.5, "minus": 0.2,
         "plus": 0.2, "quote": "1210 6210 4.5 230 4.5", "tolerance_quote": "WIDTH [mm ± 0.2 mm]"},
        {"name": "Length", "kind": "measured", "layer": "Taken apart", "unit": "mm", "nominal": 230, "minus": 5,
         "plus": 5, "quote": "1210 6210 4.5 230 4.5", "tolerance_quote": "Length is 5 mm more or less at most."},
        {"name": "Gap", "kind": "measured", "layer": "Taken apart", "unit": "mm", "nominal": 4.5,
         "quote": "1210 6210 4.5 230 4.5"},
        {"name": "Force", "kind": "measured", "layer": "Taken apart", "unit": "N", "lsl": 12, "usl": 18,
         "quote": "Force to open: 12 to 18 N."},
        {"name": "Weight", "kind": "measured", "layer": "Taken apart", "unit": "g", "usl": 90,
         "quote": "Weight: at most 90 g"}]}


class Model:
    model = "test-model"
    seen = ""

    def __init__(self, said=SAID):
        self.said = said

    def configured(self):
        return True

    def create(self, _system, messages, _tools, *_a, **_k):
        self.seen = messages[0]["content"]
        return {"content": [{"type": "tool_use", "input": self.said}], "usage": {}}


def spec(conn, no, chapter, text, rev="01", status="effective"):
    imp = LIB.new_import(conn, JORDAN, "specs")
    doc = LIB.add_file(conn, imp["id"], f"{no}.{rev} Clamps.txt",
                       (cover(no, chapter, items="SKUs: 1210, 1220, 1230, 6210, 6220", rev=rev) + text).encode())
    LIB.extract_import(conn, imp["id"])
    conn.execute("update documents set number = %s, revision = %s, doc_type = 'spec', status = %s, title = 'Clamps', "
                 "effective_date = '2026-03-03' where id = %s", (no, rev, status, doc["id"]))
    return doc["id"]


@pytest.fixture
def clamps(world):  # noqa: F811
    return {"dims": spec(world, "SP-CL-C02", "02: Dimensions", DIMS), "tests": spec(world, "SP-CL-C08", "08: Product "
                                                                                                        "Test", TESTS),
            "terms": spec(world, "SP-CL-C05", "05: Suppliers", "Secret supplier terms")}


def test_what_the_words_do_not_hold_is_left_open(world, clamps):  # noqa: F811
    m = Model()
    r = SAI.draft(world, u(world, JORDAN), "1210", 1.5, m, today=TODAY)
    assert "Secret supplier" not in m.seen and "1210 6210 4.5 230 4.5" in m.seen
    p = I.plan(world, r["plans"][0]["id"])
    assert (p["status"], p["item_code"]) == ("draft", "1210")
    assert [(x["name"], x["how"], x["n"]) for x in p["layers"]] == [
        ("Carton", "ask", None), ("Pack", "table", None), ("Taken apart", "fixed", 5), ("Extra", "ask", None)]
    c = {x["name"]: x for x in p["characteristics"]}
    assert (c["Width"]["lsl"], c["Width"]["usl"]) == (4.3, 4.7)
    assert (c["Length"]["lsl"], c["Length"]["usl"]) == (225, 235)
    assert (c["Force"]["lsl"], c["Force"]["usl"]) == (12, 18)
    assert c["Seal"]["defects"] == [{"name": "open seal", "severity": "critical"},
                                    {"name": "dirt inside the pack", "severity": "major"}]   # the third is not written
    assert c["Carton condition"]["severity"] is None                    # the specification does not say
    s = p["sources"]["chars"]
    assert "no tolerance" in s["Gap"]["problem"] and c["Gap"]["lsl"] is None
    assert "not in the specification" in s["Weight"]["problem"] and c["Weight"]["usl"] is None
    assert s["Width"]["number"] == "SP-CL-C02" and not s["Width"]["problem"] and r["plans"][0]["to_check"] == 2
    run = world.execute("select kind, verified, unverified from ai_runs order by id desc limit 1").fetchone()
    assert run["kind"] == "plan_draft" and not run["verified"] and set(run["unverified"]) == {"Gap", "Weight"}
    I.add_row(world, DANA, {"aql": 1.5, "lot_min": 2, "lot_max": 500, "n": 5, "ac": 0})
    with pytest.raises(I.IqcError, match="Gap: a measured characteristic needs"):
        I.enable_plan(world, u(world, DANA), p["id"], PW)
    chars = [{**x, "usl": 9} if x["name"] == "Gap" else x for x in p["characteristics"]]
    q = I.update_plan(world, JORDAN, p["id"], characteristics=chars)
    assert q["sources"]["chars"]["Gap"]["typed_by"] == JORDAN and q["sources"]["chars"]["Gap"]["problem"] is None
    with pytest.raises(SP.SpecError, match="a draft plan already"):
        SAI.draft(world, u(world, JORDAN), "1210", 1.5, m, today=TODAY)


def test_other_items_take_their_own_row(world, clamps):  # noqa: F811
    r = SAI.draft(world, u(world, JORDAN), "1210", 1.5, Model(), also=["1220", "1230"], today=TODAY)
    got = {x["item_code"]: {c["name"]: c for c in I.plan(world, x["id"])["characteristics"]} for x in r["plans"]}
    assert (got["1220"]["Length"]["lsl"], got["1220"]["Length"]["usl"]) == (255, 265)
    assert (got["1230"]["Length"]["lsl"], got["1230"]["Length"]["usl"]) == (285, 295)     # a missing name on the left
    assert (got["1220"]["Width"]["lsl"], got["1220"]["Width"]["usl"]) == (4.8, 5.2)
    two = I.plan(world, r["plans"][1]["id"])["sources"]["chars"]
    assert "no tolerance" in two["Gap"]["problem"] and two["Length"]["quote"] == "1220 6220 5.0 260 5.0"
    assert got["1220"]["Force"]["lsl"] == 12                                               # the same for every item
    with pytest.raises(SP.SpecError, match="9999: not an item"):
        SAI.draft(world, u(world, JORDAN), "6210", 1.5, Model(), also=["9999"], today=TODAY)


def test_two_equal_numbers_are_not_guessed_between():
    doc = {"id": 1, "text": "A-1 4.5 230 4.5\nA-2 5.0 260 5.5"}
    both = ["A-1", "A-2"]
    assert SP.same_column(doc, "A-1", "A-2", 4.5, both) is None and SP.same_column(doc, "A-1", "A-2", 230, both) == 260
    got = SP.limits([doc], "A-1", both, {"nominal": 260, "minus": 5, "plus": 5, "quote": "A-2 5.0 260 5.5"})
    assert "not in the row of A-1" in got["problem"] and got["lsl"] is None


def test_who_and_what_may_be_read(world, clamps, db_url):  # noqa: F811
    ACC.add(world, DANA, RULE | {"shape": "*-C02", "roles": ["owner"], "people": []})
    open_to = SP.chapters(world, u(world, JORDAN), "1210")["chapters"]
    assert [c["number"] for c in open_to] == ["SP-CL-C05", "SP-CL-C08"]
    with pytest.raises(SP.SpecError, match="names item 7777"):
        SP.chapters(world, u(world, JORDAN), "7777")
    m = Model()
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url, ai=m))
    c.post("/api/login", json={"email": LEE, "password": PW})
    assert c.get("/api/iqc/specification?item=1210").status_code == 403
    c.post("/api/login", json={"email": DANA, "password": PW})
    s = c.get("/api/iqc/specification?item=1210").json()
    assert s["can_ai"] and [x["usual"] for x in s["chapters"]] == [True, False, True]
    r = c.post("/api/iqc/plans-from-specification", json={"item_code": "1210", "aql": 1.5, "chapters":
                                                          [clamps["tests"], clamps["dims"]], "also": ["6210"]})
    assert r.status_code == 201 and len(r.json()["plans"]) == 2
    at = f"/api/iqc/plans/{r.json()['plans'][0]['id']}"
    assert c.get(at).json()["outdated"] == []
    world.execute("update documents set status = 'obsolete' where id = %s", (clamps["dims"],))
    new = spec(world, "SP-CL-C02", "02: Dimensions", DIMS, rev="02")
    assert c.get(at).json()["outdated"] == [{"number": "SP-CL-C02", "from": "01", "to": "02", "id": new}]
    assert c.post("/api/iqc/plans-from-specification", json={"item_code": "7777", "aql": 1}).status_code == 409
    none = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))
    none.post("/api/login", json={"email": DANA, "password": PW})
    r = none.post("/api/iqc/plans-from-specification", json={"item_code": "1220", "aql": 1.5})
    assert r.status_code == 409 and "write the plan yourself" in r.json()["detail"]
