"""Incoming inspection in layers, defects by severity (ADR-0058). Fictional data; the sampling table is made up."""

import datetime as dt
import json

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_iqc import DANA, JORDAN, PW, SAM, u, world  # noqa: F401
from tests.test_metrics import DEMO
from wqops.hub.app import create_app
from wqops.hub.quality import iqc as I
from wqops.hub.quality import layer_rules as LR
from wqops.hub.quality import sampling as S
from wqops.hub.quality import tools as TL

TODAY = dt.date(2026, 12, 1)
LAYERS = [{"name": "Carton", "how": "ask"}, {"name": "Pouch", "how": "table"},
          {"name": "Taken apart", "how": "fixed", "n": 3}]
CHARS = [
    {"name": "Carton condition", "kind": "attribute", "layer": "Carton", "severity": "minor"},
    {"name": "Seal", "kind": "attribute", "layer": "Pouch", "severity": "major",
     "defects": [{"name": "Open seal", "severity": "critical"}, {"name": "Dirt inside", "severity": "major"}]},
    {"name": "Print", "kind": "attribute", "layer": "Pouch", "severity": "minor"},
    {"name": "Length", "kind": "measured", "lsl": 9.8, "usl": 10.2, "unit": "mm", "layer": "Taken apart",
     "severity": "major"}]


def plan(conn, accept=None, item="BOLT-B", chars=CHARS):
    for lo, hi, n, ac in ((2, 50, 5, 0), (51, 500, 20, 1)):
        I.add_row(conn, DANA, {"aql": 1.0, "lot_min": lo, "lot_max": hi, "n": n, "ac": ac})
    p = I.new_plan(conn, JORDAN, item, 1.0, [])
    I.update_plan(conn, JORDAN, p["id"], characteristics=chars, layers=LAYERS, accept=accept)
    return I.enable_plan(conn, u(conn, DANA), p["id"], PW)


def begin(conn, **k):
    return I.start(conn, JORDAN, "BOLT-B", 100, supplier="Gulf Fasteners", lot_no="L-1", today=TODAY, **k)["id"]


def step(conn, i, what, **d):
    I.layer_step(conn, JORDAN, i, what, d)


def measure(conn, i, values=(10, 10, 10)):
    I.enter(conn, JORDAN, i, [{"sample": n, "characteristic": "Length", "value": v}
                              for n, v in enumerate(values, 1)])


def all_checked(conn, i, cartons=2):
    step(conn, i, "n", layer=1, n=cartons)
    for no in (1, 2, 3):
        step(conn, i, "checked", layer=no, checked=True)


def test_rules_are_plain_and_strict():
    assert LR.units("1-3, 7，9", 10) == [1, 2, 3, 7, 9]
    for bad in ("", "x", "3-1", "0", "9-11"):
        with pytest.raises(S.SamplingError):
            LR.units(bad, 10)
    y = {"n": 20, "planned_n": 20, "table_ac": 1}
    acc = {"critical": 0, "major": 0, "minor": "table"}
    assert LR.allowed(acc, y) == {"critical": 0, "major": 0, "minor": 1}
    assert LR.allowed(acc, {**y, "n": 25})["minor"] == 1            # more than asked: the table's number still holds
    assert LR.allowed(acc, {**y, "n": 10})["minor"] == 0            # fewer: the table's number is not for this sample
    assert LR.check_layers([], LR.ACCEPT) and LR.check_layers(LAYERS, {"critical": 0})
    assert LR.check_layers(LAYERS, {**LR.ACCEPT, "major": "table"})
    assert "layer" in " ".join(LR.check_chars(CHARS[:3], LAYERS))   # a layer with nothing to check


def test_a_plan_in_layers_is_frozen_whole(world):  # noqa: F811
    p = I.new_plan(world, JORDAN, "BOLT-B", 1.0, [])
    I.update_plan(world, JORDAN, p["id"], characteristics=[{**CHARS[0], "layer": "Nowhere"}, CHARS[3]], layers=LAYERS)
    I.add_row(world, DANA, {"aql": 1.0, "lot_min": 2, "lot_max": 500, "n": 5, "ac": 0})
    with pytest.raises(I.IqcError, match="on which layer"):
        I.enable_plan(world, u(world, DANA), p["id"], PW)
    with pytest.raises(S.SamplingError, match="twice"):
        I.update_plan(world, JORDAN, p["id"], layers=[LAYERS[0], LAYERS[0]])
    I.update_plan(world, JORDAN, p["id"], characteristics=CHARS, layers=LAYERS)
    p = I.enable_plan(world, u(world, DANA), p["id"], PW)
    assert p["accept"] == {"critical": 0, "major": 0, "minor": 0}
    with pytest.raises(psycopg.errors.RaiseException), world.transaction():
        world.execute("update iqc_plans set accept = '{\"critical\": 9}' where id = %s", (p["id"],))
    v2 = I.new_version(world, JORDAN, p["id"])
    assert (v2["layers"], v2["accept"], v2["version"]) == (p["layers"], p["accept"], 2)
    a, b = I.copy_plan(world, JORDAN, p["id"], ["BOLT-S", "BOLT-L", "BOLT-S"])
    assert (a["item_code"], b["item_code"], a["status"], a["layers"]) == ("BOLT-S", "BOLT-L", "draft", p["layers"])


def test_only_what_is_wrong_is_entered_and_nothing_unchecked_passes(world):  # noqa: F811
    plan(world)
    i = begin(world, po_no="PO-9", mfg_date="2026-06-17", exp_date="2029-06-16")
    v = I.view(world, i)
    assert [(y["name"], y["planned_n"], y["n"]) for y in v["layers"]] == [
        ("Carton", None, None), ("Pouch", 20, 20), ("Taken apart", 3, 3)]
    assert len(v["readings"]) == 3 and v["po_no"] == "PO-9" and v["unverified"]    # measured ones only
    with pytest.raises(S.SamplingError, match="how many were sampled"):
        step(world, i, "checked", layer=1, checked=True)
    step(world, i, "n", layer=1, n=2)
    with pytest.raises(I.IqcError, match=r"readings not entered|nobody has said"):
        I.sign(world, u(world, JORDAN), i, PW, today=TODAY)
    measure(world, i)
    step(world, i, "checked", layer=1, checked=True)
    with pytest.raises(I.IqcError, match="Pouch: nobody has said yet that all 20"):
        I.sign(world, u(world, JORDAN), i, PW, today=TODAY)
    for no in (2, 3):
        step(world, i, "checked", layer=no, checked=True)
    r = I.sign(world, u(world, JORDAN), i, PW, today=TODAY)
    assert (r["result"], r["defectives"], r["n"]) == ("accept", 0, 20)
    for what, d in (("checked", {"layer": 1, "checked": False}),
                    ("defects", {"layer": 2, "characteristic": "Print", "units": "1"})):
        with pytest.raises(S.SamplingError, match="cannot change"):
            step(world, i, what, **d)
    with pytest.raises(psycopg.errors.RaiseException), world.transaction():
        world.execute("update iqc_layers set n = 1 where inspection_id = %s and no = 2", (i,))


def test_defects_are_judged_by_severity(world):  # noqa: F811
    plan(world, accept={"minor": "table"})
    i = begin(world)
    measure(world, i)
    all_checked(world, i)
    step(world, i, "defects", layer=2, characteristic="Print", units="4")
    with pytest.raises(S.SamplingError, match="which defect"):
        step(world, i, "defects", layer=2, characteristic="Seal", units="1")
    with pytest.raises(S.SamplingError, match="not less"):
        step(world, i, "defects", layer=2, characteristic="Seal", defect="Something new", severity="minor", units="1")
    with pytest.raises(S.SamplingError, match="is measured"):
        step(world, i, "defects", layer=3, characteristic="Length", units="1")
    with pytest.raises(S.SamplingError, match="units 1 to 20"):
        step(world, i, "defects", layer=2, characteristic="Print", units="19-21")
    step(world, i, "defects", layer=2, characteristic="Seal", defect="Dirt inside", units="1-3, 4", note="black specks")
    v = I.view(world, i)
    assert [(r["defect"] or r["characteristic"], r["severity"], r["failed"], r["n"], r["percent"])
            for r in v["rates"]] == [("Dirt inside", "major", 4, 20, 20.0), ("Print", "minor", 1, 20, 5.0)]
    ids = [d["id"] for d in v["defects"] if d["defect"] == "Dirt inside"]
    step(world, i, "strike", ids=ids)                               # entered by mistake
    assert [r["failed"] for r in I.view(world, i)["rates"]] == [1]
    assert sum(d["struck_by"] == JORDAN for d in I.view(world, i)["defects"]) == 4      # kept, struck out
    j = I.sign(world, u(world, JORDAN), i, PW, today=TODAY)
    assert (j["result"], j["defectives"]) == ("accept", 1)          # one minor: the table allows one

    k = begin(world)
    measure(world, k)
    all_checked(world, k)
    step(world, k, "defects", layer=2, characteristic="Seal", defect="Open seal", units="7")
    assert I.sign(world, u(world, JORDAN), k, PW, today=TODAY)["result"] == "reject"    # one critical is one too many
    got = I.decide(world, u(world, SAM), k, PW, today=TODAY)
    ncr = world.execute("select * from ncr_records where id = %s", (got["ncr_id"],)).fetchone()
    assert "Pouch: Open seal (critical), 1 of 20 (5%)" in ncr["description"] and ncr["severity"] == "major"
    par = json.dumps(TL.pareto_for(world, "incoming", "characteristic"), default=str)
    assert "Open seal" in par and "Dirt inside" not in par


def test_a_measurement_outside_fails_with_its_severity(world):  # noqa: F811
    plan(world)
    i = begin(world)
    measure(world, i, (10, 10.3, 10))
    all_checked(world, i)
    assert I.view(world, i)["rates"][0] | {"units": 0} == {
        "layer_no": 3, "layer": "Taken apart", "characteristic": "Length", "defect": "", "severity": "major",
        "failed": 1, "n": 3, "percent": 33.3, "units": 0}
    assert I.sign(world, u(world, JORDAN), i, PW, today=TODAY)["result"] == "reject"


def test_another_sample_than_planned_says_why(world):  # noqa: F811
    plan(world, accept={"minor": "table"})
    i = begin(world)
    with pytest.raises(S.SamplingError, match="give the reason for 10"):
        step(world, i, "n", layer=2, n=10)
    with pytest.raises(S.SamplingError, match="cannot be larger"):
        step(world, i, "n", layer=2, n=101, reason="all")
    step(world, i, "defects", layer=2, characteristic="Print", units="12")
    with pytest.raises(S.SamplingError, match="unit 12 already"):
        step(world, i, "n", layer=2, n=10, reason="Limited by the samples sent")
    step(world, i, "strike", ids=[I.view(world, i)["defects"][0]["id"]])
    step(world, i, "n", layer=2, n=10, reason="Limited by the samples sent")
    step(world, i, "n", layer=3, n=2, reason="One was damaged")
    step(world, i, "defects", layer=2, characteristic="Print", units="2")
    measure(world, i, (10, 10))
    assert len(I.view(world, i)["readings"]) == 2
    all_checked(world, i)
    assert I.sign(world, u(world, JORDAN), i, PW, today=TODAY)["result"] == "reject"    # Ac 1 was for 20, not for 10


def test_a_delivery_of_several_items_and_wrong_dates(world, db_url):  # noqa: F811
    p = plan(world)
    I.enable_plan(world, u(world, DANA), I.copy_plan(world, JORDAN, p["id"], ["BOLT-S"])[0]["id"], PW)
    lot = {"supplier": "Gulf Fasteners", "lot_no": "L-7", "today": TODAY}
    with pytest.raises(I.IqcError, match="still to come"):
        begin(world, mfg_date="2027-06-17")
    with pytest.raises(I.IqcError, match="not after it was made"):
        begin(world, mfg_date="2026-06-17", exp_date="2026-06-17")
    n = "select count(*) as n from iqc_inspections"
    with pytest.raises(I.IqcError, match=r"NOPE: .*no inspection plan"):
        I.start_many(world, JORDAN, [{"item_code": "BOLT-B", "lot_qty": 100}, {"item_code": "NOPE", "lot_qty": 5}],
                     **lot)
    assert world.execute(n).fetchone()["n"] == 0                    # all or none
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))
    c.post("/api/login", json={"email": JORDAN, "password": PW})
    r = c.post("/api/iqc/deliveries", json={"supplier": "Gulf Fasteners", "lot_no": "L-7", "po_no": "PO-1",
                                            "lines": [{"item_code": "BOLT-B", "lot_qty": 100},
                                                      {"item_code": "BOLT-S", "lot_qty": 30}]})
    assert r.status_code == 201 and len(r.json()) == 2
    at = f"/api/iqc/inspections/{r.json()[1]['id']}"
    assert [y["n"] for y in c.get(at).json()["layers"]] == [None, 5, 3]
    assert c.post(f"{at}/layers/n", json={"layer": 1, "n": 1}).json()["layers"][0]["n"] == 1
    assert c.post(f"{at}/layers/other", json={}).status_code == 404
    assert c.put(f"{at}/lot", json={"mfg_date": "2020-01-31"}).json()["mfg_date"] == "2020-01-31"
    assert c.put(f"{at}/lot", json={"mfg_date": "31/01/2020"}).status_code == 409
    done = c.post(f"/api/iqc/plans/{p['id']}/copy", json={"items": ["BOLT-L"]}).json()["copied"]
    assert [x["item_code"] for x in done] == ["BOLT-L"]
