"""Curves, process parameters and real-time signals, ADR-0042 step 42e, checked by hand. Fictional data.

Tightening curve, angle (deg) against torque (N·m): (0,0) (10,2) (20,5) (30,9) (40,14) (45,16) (50,18)

    W1 through 15..35 deg, 3..12 N·m, in left, out right:
       comes in on (10,2)-(20,5) at x = 15, y = 3.5 (inside 3..12): left
       goes out on (30,9)-(40,14) at x = 35, y = 11.5: right                                -> pass
    W2 end 45..55 deg, 15..20 N·m: the last point (50,18) is inside                           -> pass
    W3 avoid 0..8 deg, 6..20 N·m: no point inside; (0,0)-(10,2) stays below y = 6              -> pass

A stiff joint (0,0) (10,6) (20,13) (25,17): no point inside W1, but (10,6)-(20,13) cuts it, coming in at x = 15,
y = 9.5 (left) and going out at y = 12, x = 18.57 (top, not right)                           -> fail
and it ends at (25,17), outside W2                                                             -> fail

Spindle temperature series: baseline from the first 25 values 60.0, 60.2, 60.0, ... (13 x 60.0, 12 x 60.2, every
moving range 0.2), so the centre is (13 x 60.0 + 12 x 60.2) / 25 = 60.096 and sigma = 0.2 / 1.128 = 0.1773.
60.3 is 1.15 sigma above: no rule. 60.7 is (60.7 - 60.096) / 0.1773 = 3.41 sigma above: rule 1, a signal.
"""

import pytest
from fastapi.testclient import TestClient

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub import webhooks as WH
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import curve_rules as CR

GOOD = [[0, 0], [10, 2], [20, 5], [30, 9], [40, 14], [45, 16], [50, 18]]
STIFF = [[0, 0], [10, 6], [20, 13], [25, 17]]
WINDOWS = [{"name": "W1", "mode": "through", "x_min": 15, "x_max": 35, "y_min": 3, "y_max": 12, "enter": "left",
            "exit": "right"},
           {"name": "W2", "mode": "end", "x_min": 45, "x_max": 55, "y_min": 15, "y_max": 20},
           {"name": "W3", "mode": "avoid", "x_min": 0, "x_max": 8, "y_min": 6, "y_max": 20}]
DANA = "dana@demo.example"


def test_windows_by_hand():
    ws = CR.check_windows(WINDOWS)
    assert CR.judge(GOOD, ws) == {"result": "pass", "windows": [{"window": n, "ok": True, "why": ""}
                                                                for n in ("W1", "W2", "W3")], "why": []}
    bad = CR.judge(STIFF, ws)
    assert bad["result"] == "fail"
    assert bad["why"] == ["W1: goes out across top, not right", "W2: the curve ends at (25, 17), outside the window"]
    assert CR.judge([[0, 0], [5, 10], [12, 2]], ws)["why"][-1] == \
        "W3: the curve goes into a window it must avoid near point 2"
    assert CR.judge(GOOD, None)["result"] == "unknown"
    assert CR.judge([[1, 1]], ws)["result"] == "unknown"
    with pytest.raises(CR.CurveError, match="comes in and the other"):
        CR.check_windows([{**WINDOWS[0], "exit": "left"}])
    with pytest.raises(CR.CurveError, match="below the maximum"):
        CR.check_windows([{**WINDOWS[1], "x_min": 60}])


def _temps():
    return [60.2 if i % 2 else 60.0 for i in range(25)]


def test_machine_data_signals_and_decisions(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.set_password(conn, DANA, "Dana pass 2026x")
    assert c.post("/api/login", json={"email": DANA, "password": "Dana pass 2026x"}).status_code == 200
    tok = c.post("/api/integrations/tokens", json={"name": "Press 3", "scopes": ["process:send"]}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    head = {"item_code": "HSG-LS-U", "lot_no": "P-7", "operation": "40", "machine": "Press 3", "tool": "Nut runner 2"}

    # no windows yet: the curve is kept, unknown
    r = c.post("/api/integration/v1/process-data", headers=h,
               json={**head, "serial": "S1", "curves": [{"kind": "tightening", "points": GOOD}]})
    assert r.status_code == 201 and r.json()["curves"][0]["result"] == "unknown"
    assert c.post("/api/process/windows", json={"item_code": "HSG-LS-U", "operation": "40", "kind": "tightening",
                                                "x_name": "angle_deg", "y_name": "torque_nm",
                                                "windows": WINDOWS}).status_code == 201
    out = c.post("/api/integration/v1/process-data", headers=h, json={**head, "serial": "S2", "curves": [
        {"kind": "tightening", "points": GOOD}, {"kind": "tightening", "points": STIFF}]}).json()
    assert [x["result"] for x in out["curves"]] == ["pass", "fail"]
    one = c.get(f"/api/process/curves/{out['curves'][1]['id']}").json()
    assert one["points"] == STIFF and one["windows"][0]["name"] == "W1" and one["x_name"] == "angle_deg"
    assert c.post("/api/integration/v1/process-data", headers=h, json={**head, "curves": [
        {"kind": "tightening", "points": [[0, "x"]]}]}).status_code == 422

    # parameters: no signal before the baseline; the baseline is the first 25; then 60.6 is a rule-1 signal
    with DB.connect(db_url) as conn:
        WH.register(conn, DANA, name="Line board", url="https://board.local/hook", kinds=["spc."])
    temps = _temps()
    for i, v in enumerate(temps):
        o = c.post("/api/integration/v1/process-data", headers=h, json={
            **head, "measured_at": f"2026-12-14T08:{i:02d}:00Z",
            "params": [{"name": "spindle_temp", "value": v, "unit": "°C"}]}).json()
        assert o["signals"] == []
    s = c.get("/api/process/series", params={"item": "HSG-LS-U", "operation": "40", "name": "spindle_temp"}).json()
    assert s["baseline"]["center"] == pytest.approx(60.096) and s["baseline"]["sigma"] == pytest.approx(0.2 / 1.128)
    ok = c.post("/api/integration/v1/process-data", headers=h, json={
        **head, "measured_at": "2026-12-14T08:30:00Z", "params": [{"name": "spindle_temp", "value": 60.3}]}).json()
    assert ok["signals"] == []                                       # 1.15 sigma: no rule
    hot = c.post("/api/integration/v1/process-data", headers=h, json={
        **head, "measured_at": "2026-12-14T08:31:00Z", "params": [{"name": "spindle_temp", "value": 60.7}]}).json()
    assert [x["rule"] for x in hot["signals"]] == [1]
    home = c.get("/api/process").json()
    sig = home["signals"][0]
    assert (sig["machine"], sig["tool"], sig["decision"]) == ("Press 3", "Nut runner 2", None)

    # the signal goes out as an event to the registered receiver
    with DB.connect(db_url) as conn:
        WH.enqueue(conn)
        got = []
        WH.deliver_due(conn, lambda url, body, headers: got.append(body) or 200)
    assert len(got) == 1 and b'"spc.signal"' in got[0] and b"Nut runner 2" in got[0]

    # a person decides; going on needs a reason; decided once
    assert c.post(f"/api/process/signals/{sig['id']}/decide", json={"decision": "continued"}).status_code == 409
    d = c.post(f"/api/process/signals/{sig['id']}/decide", json={"decision": "stopped", "note": "coolant low"})
    assert d.status_code == 200 and d.json()["signals"][0]["decision"] == "stopped"
    assert c.post(f"/api/process/signals/{sig['id']}/decide", json={"decision": "stopped"}).status_code == 409
    with DB.connect(db_url) as conn, pytest.raises(Exception, match="append"):
        conn.execute("update process_params set value = 0")
    with DB.connect(db_url) as conn:
        assert conn.execute("select text from spc_signals").fetchone()["text"] == \
            "point 27 is beyond the 3-sigma limits"                 # 25 baseline values, 60.3, then 60.7
