"""Inspection follows the drawing revision, step 42a (ADR-0042 §1): an implemented change puts the inspection of the
parts it changes on hold; new first articles and incoming inspections are refused, saying why; the hold clears when a
new version made after the change is released; lots record the revision; concessions and trial lots run out by date
and quantity. Fictional data only."""

import datetime as dt

import pytest

from tests.test_plm import CASEY, JORDAN, PW, erp, fake, files_dir, released, u, world  # noqa: F401
from tests.test_plm_ecn import draft_change
from wqops.hub.plm import ecn as E
from wqops.hub.plm import parts as PT
from wqops.hub.quality import change_control as CC
from wqops.hub.quality import char_lists as CL
from wqops.hub.quality import fai as F
from wqops.hub.quality import iqc as I
from wqops.hub.quality import records as Q
from wqops.hub.quality import revision_gate as RG

TODAY = dt.date(2026, 12, 13)


def _spec(c, code: str, rev: str, tol: str) -> dict:
    doc = {"part": {"code": code, "drawing_no": "LNK-DWG", "drawing_rev": rev}, "characteristics": [
        {"no": "1", "kind": "length", "nominal": 32, "upper_dev": float(tol), "lower_dev": -float(tol)},
        {"no": "2", "kind": "thickness", "nominal": 8 if rev == "A" else 10, "upper_dev": 0.1, "lower_dev": -0.1}]}
    lst = CL.create(c, CASEY, "json", doc)
    CL.accept(c, CASEY, lst["id"])
    old = c.execute("select id from inspection_specs where part_code = %s and status = 'released'", (code,)).fetchone()
    s = CL.new_version(c, CASEY, old["id"], lst["id"]) if old else CL.new_spec(c, CASEY, lst["id"])
    CL.update_spec(c, CASEY, s["id"], [dict(r, method="caliper", gauge="CAL-1", sampling="5", frequency="lot",
                                           record="form") for r in s["rows"]])
    return CL.release(c, u(c, CASEY), s["id"], PW)


def test_an_implemented_change_holds_inspection_until_the_new_revision(world, erp):  # noqa: F811
    c = world
    crank = released(c, erp, "Crank", "link", L=32)
    code = crank["item_code"]
    spec_a = _spec(c, code, "A", "0.2")
    assert RG.current_revision(c, code) == ("A", spec_a["id"])
    F.create(c, CASEY, spec_a["id"], "new_part")                                 # nothing held yet
    # the change: crank 8 -> 10 mm, implemented
    cid = draft_change(c)
    E.add_item(c, u(c, CASEY), cid, {"code": code, "scope": "part"})
    E.set_effect(c, u(c, CASEY), cid, {"mode": "now"})
    E.analyse(c, u(c, CASEY), cid, erp)
    CC.submit(c, CASEY, cid)
    CC.approve(c, u(c, JORDAN), cid, PW)
    c.execute("update changes set implementation = 'new revisions released' where id = %s", (cid,))
    PT.new_revision(c, u(c, CASEY), crank["id"], cid)
    PT.update(c, u(c, CASEY), crank["id"], {"params": {"L": 32, "t": 10}})
    PT.release(c, u(c, CASEY), crank["id"], PW)
    ch = CC.implement(c, u(c, CASEY), cid)
    holds = RG.open_holds(c, code)
    assert len(holds) == 1 and holds[0]["spec_open"] and not holds[0]["plan_open"]
    assert holds[0]["change_name"] == ch["name"] and holds[0]["spec_version"] == 1
    assert any(h["action"] == "inspection on hold" for h in CC.view(c, cid, TODAY)["history"])
    # a new first article to the old specification is refused, saying why
    with pytest.raises(F.FaiError, match=f"changed under {ch['name']}; the inspection specification is still "
                                         "version 1"):
        F.create(c, CASEY, spec_a["id"], "design_change")
    # the new revision released: the hold clears, and the delta first article covers what changed
    spec_b = _spec(c, code, "B", "0.2")
    assert RG.open_holds(c, code) == []
    h = c.execute("select * from inspection_holds where part_code = %s", (code,)).fetchone()
    assert h["spec_cleared_by"] == spec_b["id"] and h["cleared_at"] is not None
    lists = CL.lists(c, code)
    r = F.create(c, CASEY, spec_b["id"], "design_change", delta_from=lists[-1]["id"])
    assert r["only_nos"] == ["2"]
    assert RG.current_revision(c, code) == ("B", spec_b["id"])


def test_incoming_inspection_refused_while_its_plan_is_held(world):  # noqa: F811
    c = world
    # a hold made by an implemented change is the only way in; here the row stands for one (plan side only)
    cid = draft_change(c, "Bracket hole moved")
    c.execute("insert into inspection_holds (part_code, change_id, change_name, spec_open, plan_open) "
              "values ('BRK-1', %s, 'CHG-T1', false, true)", (cid,))
    with pytest.raises(I.IqcError, match="the incoming inspection plan is still version None"):
        I.start(c, CASEY, "BRK-1", 10, supplier="X")


def test_concessions_and_trial_lots_run_out(world):  # noqa: F811
    c = world
    with pytest.raises(Q.SignatureError):
        RG.register(c, u(c, JORDAN), {"kind": "concession", "part_code": "BRK-1", "reason": "hole 0.05 over",
                                      "qty_limit": 50, "valid_until": "2026-12-31"}, "wrong", today=TODAY)
    with pytest.raises(RG.HoldError, match="in the past"):
        RG.register(c, u(c, JORDAN), {"kind": "trial", "part_code": "BRK-1", "reason": "new die",
                                      "qty_limit": 20, "valid_until": "2026-12-01"}, PW, today=TODAY)
    con = RG.register(c, u(c, JORDAN), {"kind": "concession", "part_code": "BRK-1", "reason": "hole 0.05 over",
                                        "qty_limit": 50, "valid_until": "2026-12-31", "lots": "L-7, L-8"}, PW,
                      today=TODAY)
    assert con["name"] == "CON-00001" and Q.signatures(c, "concession", con["id"])[0]["email"] == JORDAN
    assert RG.use(c, CASEY, con["id"], "L-7", 30, today=TODAY)["qty_used"] == 30
    with pytest.raises(RG.HoldError, match="has 20 left"):
        RG.use(c, CASEY, con["id"], "L-8", 25, today=TODAY)
    assert RG.use(c, CASEY, con["id"], "L-8", 20, today=TODAY)["status"] == "used_up"
    with pytest.raises(RG.HoldError, match="used up"):
        RG.use(c, CASEY, con["id"], "L-9", 1, today=TODAY)
    trial = RG.register(c, u(c, JORDAN), {"kind": "trial", "part_code": "BRK-1", "reason": "new die",
                                          "qty_limit": 20, "valid_until": "2026-12-20"}, PW, today=TODAY)
    assert [x["status"] for x in RG.concessions(c, dt.date(2026, 12, 21), "BRK-1")] == ["expired", "used_up"]
    with pytest.raises(RG.HoldError, match="expired"):
        RG.use(c, CASEY, trial["id"], "T-1", 1, today=dt.date(2026, 12, 21))
    with pytest.raises(Exception, match="cannot change"):
        c.execute("update concessions set qty_limit = 500 where id = %s", (con["id"],))
    c.rollback() if c.info.transaction_status else None
    assert [x["lot_no"] for x in RG.uses(c, con["id"])] == ["L-7", "L-8"]
