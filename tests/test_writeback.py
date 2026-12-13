"""8D write-back, ADR-0042 step 42d (§4): an 8D completes only when D7 covers all six controlled documents, each
linked to an issued new version that passes its check or not changed for a reason someone else signed. Checked on the
demo company (fictional): its PFMEA-00001, a control plan for the M8 kit, and the procedure QP-05 in effect.
"""

import pytest

from tests.test_demo import DEMO, TODAY, loaded  # noqa: F401 - the fixture
from tests.test_demo_quality import demo  # noqa: F401 - the fixture
from tests.test_iqc import PW
from wqops.demo import quality as DQ
from wqops.hub import accounts as Acc
from wqops.hub.quality import control_plans as CP
from wqops.hub.quality import fmea as F
from wqops.hub.quality import records as Q
from wqops.hub.quality import writeback as WB

JORDAN, DANA, SAM = "jordan@demo.example", "dana@demo.example", "sam@demo.example"
ROW = {"op_code": "50", "characteristic": "Kit weight", "spec": "25 bolts", "method": "scale", "sample_size": 1,
       "freq_kind": "lot", "reaction": "Count again"}


def _plan(c) -> dict:
    p = CP.create(c, JORDAN, {"title": "Kitting M8", "item_code": "HX-BOLT-M8"})
    CP.add_row(c, JORDAN, p["id"], ROW)
    return CP.approve(c, Acc.get(c, DANA), p["id"], PW)


def test_write_back_checked_by_code(demo):  # noqa: F811
    c = demo
    DQ.load(c, DEMO, TODAY)
    for e in (JORDAN, DANA, SAM):
        Acc.set_password(c, e, PW)
    v1 = _plan(c)                                            # in effect before the problem
    n = Q.create_ncr(c, JORDAN, title="Kits 3 bolts short", description="Customer found 22 in a kit of 25",
                     item_code="HX-BOLT-M8", severity="major")
    Q.save_8d(c, n["id"], JORDAN, {k: "x" for k in Q.SECTIONS})
    with pytest.raises(Q.QualityError, match="D7 write-back is not done: PFMEA: not written, Control plan: not"):
        Q.complete_8d(c, n["id"], Acc.get(c, JORDAN), PW)

    # control plan: the first version, then a new one that checks nothing more often, then one that does
    WB.link(c, n["id"], JORDAN, kind="control_plan", ref_type="control_plan", ref=v1["name"], version=1)
    assert _why(c, n, "control_plan") == f"{v1['name']} v1 was issued before the nonconformance was raised"
    v2 = CP.revise(c, JORDAN, v1["id"])
    CP.update_row(c, JORDAN, v2["id"], 1, {"method": "scale, calibrated"})
    CP.approve(c, Acc.get(c, DANA), v2["id"], PW)
    WB.link(c, n["id"], JORDAN, kind="control_plan", ref_type="control_plan", ref=v1["name"], version="v2")
    assert _why(c, n, "control_plan") == f"{v1['name']} v2 checks nothing more or less often than the version before it"
    v3 = CP.revise(c, JORDAN, v2["id"])
    CP.update_row(c, JORDAN, v3["id"], 1, {"freq_kind": "all"})
    CP.approve(c, Acc.get(c, DANA), v3["id"], PW)
    for kind in ("control_plan", "inspection_frequency"):
        WB.link(c, n["id"], JORDAN, kind=kind, ref_type="control_plan", ref=v1["name"], version=3)
        assert _status(c, n, kind) == "ok"
    with pytest.raises(WB.WritebackError, match="links to: document"):
        WB.link(c, n["id"], JORDAN, kind="work_instruction", ref_type="control_plan", ref=v1["name"], version=3)
    with pytest.raises(WB.WritebackError, match="not found"):
        WB.link(c, n["id"], JORDAN, kind="pfmea", ref_type="pfmea", ref="PFMEA-00001", version=7)

    # PFMEA: a new version that re-rates nothing fails; re-rating detection on the kit row passes
    pf = c.execute("select id from fmea_files where name = 'PFMEA-00001'").fetchone()["id"]
    f2 = F.revise(c, JORDAN, pf)
    F.approve(c, Acc.get(c, DANA), f2["id"], PW)
    WB.link(c, n["id"], JORDAN, kind="pfmea", ref_type="pfmea", ref="PFMEA-00001", version=2)
    assert _why(c, n, "pfmea") == "PFMEA-00001 v2 re-rated no occurrence or detection"
    f3 = F.revise(c, JORDAN, f2["id"])
    kit = next(r for r in F.rows(c, f3["id"]) if r["seq"] == 2)
    F.update_row(c, JORDAN, f3["id"], kit["id"], {"detection": 2})
    F.approve(c, Acc.get(c, DANA), f3["id"], PW)
    WB.link(c, n["id"], JORDAN, kind="pfmea", ref_type="pfmea", ref="PFMEA-00001", version=3)
    assert _status(c, n, "pfmea") == "ok"

    # a procedure that took effect long before the problem is not a change
    qp = c.execute("select revision from documents where number = 'QP-05' and status = 'effective'").fetchone()
    WB.link(c, n["id"], JORDAN, kind="work_instruction", ref_type="document", ref="QP-05", version=qp["revision"])
    assert "took effect before the nonconformance was raised" in _why(c, n, "work_instruction")

    # not changed: a reason, signed by someone else
    for kind in ("work_instruction", "error_proofing", "cam_template"):
        WB.not_changed(c, n["id"], JORDAN, kind=kind, reason="kitting is by hand; the scale already stops short kits")
    assert _status(c, n, "cam_template") == "to_confirm"
    with pytest.raises(PermissionError):
        WB.confirm(c, n["id"], "cam_template", Acc.get(c, JORDAN), PW)
    with pytest.raises(Q.QualityError, match="Error proofing: the reason waits"):
        Q.complete_8d(c, n["id"], Acc.get(c, JORDAN), PW)
    for kind in ("work_instruction", "error_proofing", "cam_template"):
        WB.confirm(c, n["id"], kind, Acc.get(c, SAM), PW)
    assert WB.problems(c, n["id"]) == []
    assert Q.complete_8d(c, n["id"], Acc.get(c, JORDAN), PW)["complete"]
    with pytest.raises(WB.WritebackError, match="the 8D is complete"):
        WB.not_changed(c, n["id"], JORDAN, kind="pfmea", reason="x")
    with pytest.raises(Exception, match="write-back is fixed"):
        c.execute("delete from eightd_writebacks where ncr_id = %s", (n["id"],))


def _row(c, n, kind):
    return next(x for x in WB.view(c, n["id"]) if x["kind"] == kind)


def _why(c, n, kind):
    return _row(c, n, kind)["why"]


def _status(c, n, kind):
    return _row(c, n, kind)["status"]
