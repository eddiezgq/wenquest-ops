"""Controlled CAM programs, ADR-0043 43a, on a fictional program for the housing HSG-LS-U (operation 30, O1001).

Checked by hand:
- the identity is the SHA-256 of the canonical text (freecad-ai-parts ADR-0163 §5): CRLF and spaces at line ends do
  not change it; changing F250 to F260 on line 5 does;
- the check at the machine: the approved text → pass; the hand-edited F → fail at line 5; no approved version → unknown;
- a lot's work report keeps the approved program's hash; an unapproved number or hash is refused.
"""

import hashlib

import pytest
from fastapi.testclient import TestClient

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub import integration as IG
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import cam_programs as CP
from wqops.hub.quality import cam_rules as R
from wqops.hub.quality import records as Q
from wqops.hub.quality import work_reports as WR

PW = "Owner pass 2026"
DANA = "dana@demo.example"
PROGRAM = ("%\nO1001 (HSG-LS-U OP30 BORE)\nG90 G54 G17\nT5 M6\nG0 X0 Y0 S1800 M3\nG1 Z-12. F250\nG0 Z50.\n"
           "M30\n%\n")
EDITED = PROGRAM.replace("F250", "F260")
DOC = {"format": "wqo-cam-program/1", "item_code": "HSG-LS-U", "program_no": "O1001", "operation": "30",
       "drawing_no": "WQ-LS-U", "drawing_rev": "G5", "cam_version": "929fd1e2", "post": "fanuc-0i",
       "text": PROGRAM}


def _owner(conn):
    Acc.sync(conn, C.load(C.DEMO_FILE))
    Acc.set_password(conn, DANA, PW)
    return Acc.get(conn, DANA)


def test_identity_is_the_canonical_text():
    h = hashlib.sha256(PROGRAM.encode()).hexdigest()               # PROGRAM is already canonical
    assert R.sha256(PROGRAM) == h
    assert R.sha256(PROGRAM.replace("\n", "\r\n")) == h            # saved on Windows
    assert R.sha256(PROGRAM.replace("M6\n", "M6   \n") + "\n\n") == h
    assert R.sha256(EDITED) != h
    assert R.check(None, h) == ("unknown", "no_approved")
    assert R.check(h, None) == ("unknown", "nothing_read")
    assert R.check(h, h) == ("pass", "same")
    assert R.check(h, R.sha256(EDITED)) == ("fail", "differs")


def test_approve_check_and_report(conn):
    owner = _owner(conn)
    with pytest.raises(CP.ProgramError, match="program text"):
        CP.add(conn, DANA, DANA, {**DOC, "text": " "}, strict_format=True)
    with pytest.raises(CP.ProgramError, match="does not give the hash"):
        CP.add(conn, DANA, DANA, {**DOC, "program_sha256": R.sha256(EDITED)}, strict_format=True)
    with pytest.raises(CP.ProgramError, match="format"):
        CP.add(conn, DANA, DANA, {**DOC, "format": "x"}, strict_format=True)
    p = CP.add(conn, DANA, DANA, {**DOC, "program_sha256": R.sha256(PROGRAM)}, strict_format=True)
    assert (p["status"], p["lines"], p["duplicate"]) == ("pending", 9, False)
    assert CP.add(conn, DANA, DANA, {**DOC, "text": PROGRAM.replace("\n", "\r\n")}, strict_format=True)["id"] \
        == p["id"]                                                    # the same program again is not added twice

    # not approved yet: the check is unknown, never pass, and a work report cannot name it
    c0 = CP.check(conn, DANA, {"item_code": "HSG-LS-U", "program_no": "O1001", "text": PROGRAM})
    assert c0["result"] == "unknown" and c0["approved"] is None
    with pytest.raises(WR.WorkError, match="not an approved program"):
        WR.record(conn, "lee@demo.example", {"item_code": "HSG-LS-U", "lot_no": "P-8", "operation": "30",
                                             "qty_good": 10, "program": "O1001"})

    with pytest.raises(Q.SignatureError, match="password is wrong"):
        CP.approve(conn, owner, p["id"], "nope")
    a = CP.approve(conn, owner, p["id"], PW, "first article passed")
    assert a["status"] == "approved" and a["decided_by"] == DANA
    with pytest.raises(CP.ProgramError, match="approved"):
        CP.approve(conn, owner, p["id"], PW)

    ok = CP.check(conn, "lee@demo.example", {"item_code": "HSG-LS-U", "program_no": "O1001",
                                             "text": PROGRAM.replace("\n", "\r\n"), "machine": "CNC-2",
                                             "lot_no": "P-8"})
    assert ok["result"] == "pass" and ok["approved"]["program_sha256"] == R.sha256(PROGRAM)
    bad = CP.check(conn, "lee@demo.example", {"item_code": "HSG-LS-U", "program_no": "O1001", "text": EDITED})
    assert bad["result"] == "fail" and "do not run" in bad["reason"]
    assert bad["differences"] == [{"line": 6, "approved": "G1 Z-12. F250", "read": "G1 Z-12. F260"}]
    assert CP.check(conn, DANA, {"item_code": "HSG-LS-U", "program_no": "O1001",
                                 "read_sha256": R.sha256(PROGRAM)})["result"] == "pass"
    assert CP.check(conn, DANA, {"item_code": "HSG-LS-U", "program_no": "O1001"})["result"] == "unknown"
    assert CP.check(conn, DANA, {"item_code": "HSG-LS-U", "program_no": "O9999", "text": PROGRAM})["result"] \
        == "unknown"
    with pytest.raises(CP.ProgramError, match="64 hexadecimal"):
        CP.check(conn, DANA, {"item_code": "HSG-LS-U", "program_no": "O1001", "read_sha256": "abc"})
    assert [x["result"] for x in CP.checks(conn)][:3] == ["unknown", "unknown", "pass"]
    with pytest.raises(Exception, match="append"):
        conn.execute("update cam_program_checks set result = 'pass'")
    with pytest.raises(Exception, match="cannot be changed"):
        conn.execute("update cam_programs set text = 'x'")

    # the lot keeps the program's hash
    WR.record(conn, "lee@demo.example", {"item_code": "HSG-LS-U", "lot_no": "P-8", "operation": "30",
                                         "qty_good": 10, "program": "O1001"})
    WR.record(conn, "lee@demo.example", {"item_code": "HSG-LS-U", "lot_no": "P-8", "operation": "30",
                                         "qty_good": 5, "program": R.sha256(PROGRAM)})
    WR.record(conn, "lee@demo.example", {"item_code": "HSG-LS-U", "lot_no": "P-8", "operation": "40",
                                         "qty_good": 15})
    with pytest.raises(WR.WorkError, match="not an approved program"):
        WR.record(conn, "lee@demo.example", {"item_code": "HSG-LS-U", "lot_no": "P-8", "operation": "30",
                                             "qty_good": 1, "program": R.sha256(EDITED)})
    assert CP.of_lot(conn, "HSG-LS-U", "p-8") == [
        {"operation": "30", "program_sha256": R.sha256(PROGRAM), "reports": 2, "program_no": "O1001"},
        {"operation": "40", "program_sha256": None, "reports": 1, "program_no": None}]

    # a new version replaces the approved one; the old hash is no longer taken
    p2 = CP.add(conn, DANA, DANA, {**DOC, "text": EDITED, "note": "feed raised after trial"}, strict_format=True)
    with pytest.raises(CP.ProgramError, match="say why"):
        CP.reject(conn, DANA, p2["id"], "")
    CP.approve(conn, owner, p2["id"], PW)
    assert CP.get(conn, p["id"])["status"] == "superseded"
    assert [s["meaning"] for s in CP.get(conn, p2["id"])["signatures"]] == ["CAM program approved"]
    assert CP.check(conn, DANA, {"item_code": "HSG-LS-U", "program_no": "O1001", "text": EDITED})["result"] == "pass"
    with pytest.raises(WR.WorkError, match="not an approved program"):
        WR.record(conn, "lee@demo.example", {"item_code": "HSG-LS-U", "lot_no": "P-9", "operation": "30",
                                             "qty_good": 1, "program": R.sha256(PROGRAM)})


def test_cam_sends_and_the_floor_checks(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        _owner(conn)
        _, cam = IG.new_token(conn, DANA, "问渠 CAM (shop PC)", ["cam:send"])
        _, other = IG.new_token(conn, DANA, "Press 3", ["process:send"])
    h = {"Authorization": f"Bearer {cam}"}
    assert c.post("/api/integration/v1/programs", json=DOC,
                  headers={"Authorization": f"Bearer {other}"}).status_code == 403
    r = c.post("/api/integration/v1/programs", json=DOC, headers=h)
    assert r.status_code == 201 and r.json()["status"] == "pending", r.text
    assert r.json()["program_sha256"] == R.sha256(PROGRAM)
    assert c.post("/api/integration/v1/programs", json={**DOC, "format": "x"}, headers=h).status_code == 422
    chk = c.post("/api/integration/v1/programs/check", json={"item_code": "HSG-LS-U", "program_no": "O1001",
                                                             "text": PROGRAM}, headers=h)
    assert chk.status_code == 200 and chk.json()["result"] == "unknown"

    assert c.post("/api/login", json={"email": DANA, "password": PW}).status_code == 200
    home = c.get("/api/quality/programs").json()
    assert home["can_edit"] and home["programs"][0]["source"] == "token 问渠 CAM (shop PC)"
    assert "text" not in home["programs"][0]
    pid = r.json()["program_id"]
    assert c.get(f"/api/quality/programs/{pid}").json()["text"] == PROGRAM
    assert c.post(f"/api/quality/programs/{pid}/approve", json={"password": "nope"}).status_code == 409
    assert c.post(f"/api/quality/programs/{pid}/approve", json={"password": PW}).status_code == 200
    bad = c.post("/api/quality/programs/check", json={"item_code": "HSG-LS-U", "program_no": "O1001",
                                                      "text": EDITED}).json()
    assert bad["result"] == "fail" and bad["differences"][0]["line"] == 6
    up = c.post("/api/quality/programs", json={"item_code": "HSG-LS-U", "program_no": "O1002", "text": "O1002\nM30\n"})
    assert up.status_code == 201 and up.json()["source"] == DANA
    assert c.post("/api/work", json={"item_code": "HSG-LS-U", "lot_no": "P-8", "operation": "30", "qty_good": 3,
                                     "program": "O1001"}).status_code == 201
    lot = c.get("/api/work", params={"item": "HSG-LS-U", "lot": "P-8"}).json()
    assert lot["programs"][0]["program_no"] == "O1001" and lot["reports"][0]["program_sha256"] == R.sha256(PROGRAM)
