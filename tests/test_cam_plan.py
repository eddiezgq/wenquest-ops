"""ADR-0043 43e on the fictional WQ-LS housing HSG-LS-U, with 42d's control plans and 8D write-back.

- Control plan skeleton from 问渠 CAM's operations table: operation 1050 finishes characteristics 1–6 and 9–11 (the
  hand count of 43b), so its rows are the program row and those nine, with VMC-01 and its tools T01, T42, T15;
  characteristic 7 on the accepted list is not tied and comes last without an operation. Method, frequency and
  reaction are left empty, so the plan cannot be approved until a person fills them (42d's rule).
- 8D D7 for the CAM template links to a new approved version of the program: one approved before the problem, or a
  first version, does not pass; a revision approved after it does.
- The first article report carries the approved programs and their latest check at the machine, frozen when signed.
"""

import copy
import io
import json
from pathlib import Path

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from tests.test_cam_operations import LIST
from tests.test_first_article import GOOD, PW, TODAY, _released
from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub.quality import cam_ops as CO
from wqops.hub.quality import cam_programs as CPG
from wqops.hub.quality import char_lists as CL
from wqops.hub.quality import control_plan_rules as CPR
from wqops.hub.quality import control_plans as CP
from wqops.hub.quality import fai as F
from wqops.hub.quality import records as Q
from wqops.hub.quality import writeback as WB

DANA = "dana@demo.example"
DOC = json.loads((Path(__file__).parent / "data" / "wqls_hsg_u_cam_operations.json").read_text(encoding="utf-8"))


def _owner(conn):
    Acc.sync(conn, C.load(C.DEMO_FILE))
    Acc.set_password(conn, DANA, PW)
    return Acc.get(conn, DANA)


def _program(conn, owner, no: str, text: str) -> dict:
    p = CPG.add(conn, DANA, DANA, {"item_code": "HSG-LS-U", "program_no": no, "operation": "1050", "text": text,
                                   "fingerprint": "sim-" + no}, strict_format=False)
    return CPG.approve(conn, owner, p["id"], PW)


def test_control_plan_skeleton_from_cam(conn):
    _owner(conn)
    CL.accept(conn, DANA, CL.create(conn, DANA, "json", LIST)["id"])
    with pytest.raises(CP.PlanError, match="no operations table"):
        CP.create(conn, DANA, {"title": "HSG-LS-U", "item_code": "HSG-LS-U", "cam_operations": True})
    doc = copy.deepcopy(DOC)
    for o in doc["operations"]:
        if o["operation"] == "1050":
            o["program_no"] = "O1050"
    CO.add(conn, DANA, DANA, doc)
    p = CP.create(conn, DANA, {"title": "HSG-LS-U machining", "item_code": "HSG-LS-U", "cam_operations": True})
    rows = CP.rows(conn, p["id"])
    assert p["cam_table_id"] is not None
    got = [(r["op_code"], r["char_kind"], r["char_no"]) for r in rows]
    assert got == [("1050", "process", ""), *[("1050", "product", n) for n in ("1", "2", "3", "4", "5", "6", "9",
                                                                                  "10", "11")],
                   ("", "product", "7"), ("", "product", "14")]
    assert rows[0]["characteristic"] == "program O1050 same as the approved version"
    assert rows[0]["machine"] == "立式加工中心 VMC-01; T01, T42, T15"
    assert rows[3]["characteristic"] == "下导套孔" and rows[3]["spec"] == "12 – 12.018 mm"
    assert all(r["origin"] == "cam" for r in rows)
    assert not rows[1]["method"] and not rows[1]["reaction"]          # a person fills method, frequency, reaction
    assert CPR.to_approve(rows)                                       # so it cannot be approved yet


def test_8d_links_to_a_new_program_version(conn):
    owner = _owner(conn)
    v1 = _program(conn, owner, "O1050", "O1050\nG1 F250\nM30\n")
    n = Q.create_ncr(conn, DANA, title="Ø12 H7 bores oversize", description="3 lots near the upper limit",
                     item_code="HSG-LS-U", severity="major")
    with pytest.raises(WB.WritebackError, match="links to"):
        WB.link(conn, n["id"], DANA, kind="pfmea", ref_type="cam_program", ref="HSG-LS-U/O1050", version="0" * 8)
    with pytest.raises(WB.WritebackError, match="at least 8"):
        WB.link(conn, n["id"], DANA, kind="cam_template", ref_type="cam_program", ref="HSG-LS-U/O1050", version="ab")
    with pytest.raises(WB.WritebackError, match="not found"):
        WB.link(conn, n["id"], DANA, kind="cam_template", ref_type="cam_program", ref="HSG-LS-U/O1050",
                version="0" * 8)

    def why():
        return next(x for x in WB.view(conn, n["id"]) if x["kind"] == "cam_template")

    WB.link(conn, n["id"], DANA, kind="cam_template", ref_type="cam_program", ref="HSG-LS-U/O1050",
            version=v1["program_sha256"][:10])
    assert "approved before the nonconformance" in why()["why"]
    first = _program(conn, owner, "O1060", "O1060\nM30\n")
    WB.link(conn, n["id"], DANA, kind="cam_template", ref_type="cam_program", ref="HSG-LS-U/O1060",
            version=first["program_sha256"][:8])
    assert "a first version, not a revision" in why()["why"]
    v2 = _program(conn, owner, "O1050", "O1050\nG1 F240\nM30\n")
    WB.link(conn, n["id"], DANA, kind="cam_template", ref_type="cam_program", ref="HSG-LS-U/O1050",
            version=v2["program_sha256"][:12].upper())
    assert why()["status"] == "ok"


def test_first_article_carries_cam_evidence(conn):
    owner, spec = _released(conn)
    p = _program(conn, owner, "O1050", "O1050\nG1 F250\nM30\n")
    CPG.check(conn, "lee@demo.example", {"item_code": "HSG-LS-U", "program_no": "O1050", "machine": "VMC-01",
                                         "text": "O1050\r\nG1 F250\r\nM30\r\n"})
    r = F.create(conn, owner["email"], spec["id"], "process_change", serial="SN-3")
    F.enter(conn, owner["email"], r["id"], [{"no": k, "value": x} for k, x in GOOD.items()], today=TODAY)
    ev = F.view(conn, r["id"], TODAY)["cam_evidence"]
    assert [(e["program_no"], e["program_sha256"], e["fingerprint"], e["check"]["result"]) for e in ev] == [
        ("O1050", p["program_sha256"], "sim-O1050", "pass")]
    F.sign(conn, owner, r["id"], PW, today=TODAY)
    _program(conn, owner, "O1050", "O1050\nG1 F240\nM30\n")              # a later version does not change it
    v = F.view(conn, r["id"], TODAY)
    assert [e["program_sha256"] for e in v["cam_evidence"]] == [p["program_sha256"]]
    with pytest.raises(Exception, match="cannot change"):
        conn.execute("update fai_reports set cam_evidence = '[]' where id = %s", (r["id"],))
    conn.rollback() if conn.info.transaction_status else None
    rows = list(load_workbook(io.BytesIO(F.to_excel(v)))["Form 2 Product"].iter_rows(values_only=True))
    assert any(row[0] == "O1050" and row[2] == p["program_sha256"][:16] for row in rows)
    text = "".join(pg.extract_text() for pg in PdfReader(io.BytesIO(F.to_pdf(v))).pages)
    assert "O1050" in text and p["program_sha256"][:16] in text
