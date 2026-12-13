"""Control plans, ADR-0042 step 42d: the skeleton from the inspection spec and from the flow chart with its PFMEA, what
a row must say before approval, a signature by someone uninvolved, versions, and what the plan asks of a lot checked by
hand against the work reports. Fictional data only.

Hand check, housing lot P-7 at operation 20 (work reports: 40 good + 2 scrap in 60 min on shift A, 38 good in 57 min
on shift B, so 80 pieces, 117 min = 1.95 h, 2 shifts):

    bore Ø12 H7      5 pieces every 50 pieces   ceil(80 / 50) = 2 checks   -> 10 pieces
    flatness         1 piece once a shift       2 shifts      = 2 checks   ->  2 pieces
    tool wear        3 pieces every 2 h         ceil(1.95 / 2) = 1 check   ->  3 pieces
    thread at 30     every piece                no work reported at 30     -> unknown
"""

import pytest
from test_first_article import PW, _released

from tests.test_demo import DEMO, TODAY, loaded  # noqa: F401 - the fixture
from tests.test_demo_quality import demo  # noqa: F401 - the fixture
from wqops.demo import quality as DQ
from wqops.hub import accounts as Acc
from wqops.hub.quality import control_plan_rules as R
from wqops.hub.quality import control_plans as CP
from wqops.hub.quality import records as Q
from wqops.hub.quality import work_reports as WR

DANA, JORDAN, LEE = "dana@demo.example", "jordan@demo.example", "lee@demo.example"


def test_due_by_hand():
    bore = {"freq_kind": "pieces", "freq_n": 50, "sample_size": 5}
    assert R.due(bore, pieces=80) == {"checks": 2, "samples": 10, "why": ""}
    assert R.due(bore, pieces=100)["checks"] == 2 and R.due(bore, pieces=101)["checks"] == 3
    assert R.due({"freq_kind": "shift", "sample_size": 1}, shifts=2)["samples"] == 2
    assert R.due({"freq_kind": "hours", "freq_n": 2, "sample_size": 3}, hours=1.95)["samples"] == 3
    assert R.due({"freq_kind": "lot", "sample_size": 13})["samples"] == 13
    assert R.due({"freq_kind": "all", "sample_size": 5}, pieces=80)["samples"] == 80     # every piece, one each
    unknown = R.due(bore)
    assert unknown["checks"] is None and unknown["samples"] is None and unknown["why"] == "pieces made unknown"
    assert R.due({"freq_kind": "setup", "sample_size": 1})["why"] == "setups unknown"


def test_frequency_changes_between_versions():
    old = [{"op_code": "20", "characteristic": "Bore", "sample_size": 5, "freq_kind": "pieces", "freq_n": 50}]
    same = [dict(old[0], freq_n=50.0)]
    assert R.frequency_changes(old, same) == []
    tighter = [dict(old[0], freq_n=25)]
    assert R.frequency_changes(old, tighter) == [{"op_code": "20", "characteristic": "Bore",
                                                  "was": "5 / every 50 pieces", "now": "5 / every 25 pieces"}]


def _work(conn):
    for good, scrap, minutes, shift in ((40, 2, 60, "A"), (38, 0, 57, "B")):
        WR.record(conn, LEE, {"item_code": "HSG-LS-U", "lot_no": "P-7", "operation": "20", "qty_good": good,
                              "qty_scrap": scrap, "minutes": minutes, "shift": shift})


def test_plan_from_the_spec_approved_and_driving_checks(conn):
    owner, spec = _released(conn)
    Acc.set_password(conn, JORDAN, PW)
    p = CP.create(conn, JORDAN, {"title": "Upper housing", "spec_id": spec["id"], "owner": JORDAN})
    assert p["name"] == "CP-00001" and p["item_code"] == "HSG-LS-U"
    rows = CP.rows(conn, p["id"])
    assert [r["char_no"] for r in rows] == ["u_c1", "u_c2", "u_c3", "u_c4", "u_c6", "u_c9", "u_c10"]
    bore = next(r for r in rows if r["char_no"] == "u_c2")
    assert bore["spec"] == "12 – 12.018 mm" and bore["method"] == "CMM" and bore["gauge"] == "CMM Contura"
    assert all(r["origin"] == "spec" and r["op_code"] == "" for r in rows)
    v = CP.view(conn, p["id"])
    assert len(v["to_approve"]) == 7 and "operation number" in v["to_approve"][0]
    assert "reaction plan" in v["to_approve"][0] and "frequency" in v["to_approve"][0]
    with pytest.raises(CP.PlanError, match="every how many"):
        CP.update_row(conn, JORDAN, p["id"], bore["seq"], {"freq_kind": "pieces"})
    plan = {"u_c2": ("20", "pieces", 50, 5), "u_c1": ("20", "shift", None, 1)}
    for r in rows:
        op, kind, n, size = plan.get(r["char_no"], ("40", "lot", None, 3))
        CP.update_row(conn, JORDAN, p["id"], r["seq"], {"op_code": op, "freq_kind": kind, "freq_n": n,
                                                        "sample_size": size, "reaction": "Stop, hold the lot, NCR"})
    CP.add_row(conn, JORDAN, p["id"], {"op_code": "20", "char_kind": "process", "characteristic": "Tool wear",
                                       "spec": "insert edge intact", "method": "look", "sample_size": 3,
                                       "freq_kind": "hours", "freq_n": 2, "reaction": "Change the insert"})
    CP.add_row(conn, JORDAN, p["id"], {"op_code": "30", "characteristic": "Thread M4", "spec": "6H", "method": "gauge",
                                       "freq_kind": "all", "freq_n": 7, "reaction": "Re-tap"})
    assert CP.rows(conn, p["id"])[-1]["freq_n"] is None                  # every-N only for pieces and hours
    assert CP.view(conn, p["id"])["to_approve"] == []
    with pytest.raises(PermissionError):
        CP.approve(conn, Acc.get(conn, JORDAN), p["id"], PW)
    a = CP.approve(conn, owner, p["id"], PW)
    assert a["status"] == "approved" and CP.intact(conn, a) is True
    assert Q.signatures(conn, "control_plan", p["id"])[0]["meaning"] == "Control plan approved"
    with pytest.raises(CP.PlanError, match="start a new version"):
        CP.add_row(conn, JORDAN, p["id"], {"op_code": "1"})
    with pytest.raises(Exception, match="rows are fixed"):
        conn.execute("update control_plan_rows set spec = 'x' where plan_id = %s", (p["id"],))

    # the plan drives the checks of lot P-7 (hand check in the module docstring)
    _work(conn)
    s = {r["characteristic"]: r for r in CP.lot_status(conn, p["id"], "p-7")["rows"]}
    bore_row = next(r for r in s.values() if r["seq"] == bore["seq"])
    assert (bore_row["due_checks"], bore_row["due_samples"], bore_row["behind"]) == (2, 10, 10)
    assert s["接合面 C"]["due_samples"] == 2 and s["Tool wear"]["due_samples"] == 3
    assert s["Thread M4"]["due_samples"] is None and s["Thread M4"]["why"] == "no work reported at this operation"
    CP.record_check(conn, LEE, p["id"], {"row_seq": bore["seq"], "lot_no": "P-7", "result": "ok"})
    c = CP.record_check(conn, JORDAN, p["id"], {"row_seq": bore["seq"], "lot_no": "P-7", "result": "not_ok",
                                                "readings": "12.021", "open_ncr": True})
    n = Q.ncr(conn, c["ncr_id"])
    assert n["title"].startswith("Process check failed: HSG-LS-U 20") and "Stop, hold the lot, NCR" in n["description"]
    after = next(r for r in CP.lot_status(conn, p["id"], "P-7")["rows"] if r["seq"] == bore["seq"])
    assert (after["done_samples"], after["behind"], after["not_ok"]) == (10, 0, 1)

    # a new version: tighter frequency, shown against the approved one; approving it supersedes the first
    v2 = CP.revise(conn, JORDAN, p["id"])
    CP.update_row(conn, JORDAN, v2["id"], bore["seq"], {"freq_n": 25})
    ch = CP.view(conn, v2["id"])["frequency_changes"]
    assert ch == [{"op_code": "20", "characteristic": bore["characteristic"], "was": "5 / every 50 pieces",
                   "now": "5 / every 25 pieces"}]
    with pytest.raises(CP.PlanError, match="already being drafted"):
        CP.revise(conn, JORDAN, p["id"])
    CP.approve(conn, owner, v2["id"], PW)
    assert CP.get(conn, p["id"])["status"] == "superseded"
    assert CP.approved_for(conn, "HSG-LS-U")["id"] == v2["id"]
    other = CP.create(conn, JORDAN, {"title": "Second plan", "item_code": "HSG-LS-U"})
    CP.add_row(conn, JORDAN, other["id"], {"op_code": "10", "characteristic": "x", "spec": "y", "method": "z",
                                           "sample_size": 1, "freq_kind": "lot", "reaction": "r"})
    with pytest.raises(CP.PlanError, match="already the approved control plan"):
        CP.approve(conn, owner, other["id"], PW)


def test_skeleton_from_the_flow_chart_and_pfmea(demo):  # noqa: F811
    c = demo
    DQ.load(c, DEMO, TODAY)
    p = CP.create(c, JORDAN, {"title": "Kitting M8", "item_code": "HX-BOLT-M8", "flow_chart": "PF-00001"})
    assert p["fmea"] == "PFMEA-00001"
    got = [(r["op_code"], r["characteristic"], r["method"], r["fmea_seqs"], r["origin"]) for r in CP.rows(c, p["id"])]
    assert got == [
        ("20", "Lot with thread over the limit accepted", "Thread gauge on a sample of each lot", [1], "fmea"),
        ("40", "Bolts missing from a kit", "Weigh each kit", [2], "fmea"),
        ("50", "Bolts missing from a kit", "Weigh each kit", [2], "fmea"),
        ("60", "Box crushed", "Look at each box before sealing", [3], "fmea")]
    with pytest.raises(CP.PlanError, match="no approved version"):
        CP.create(c, JORDAN, {"title": "x", "item_code": "x", "flow_chart": "PF-09999"})
