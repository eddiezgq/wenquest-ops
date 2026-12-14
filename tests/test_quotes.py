"""Estimates and quotes, ADR-0037. Costing by hand for three quantities; a missing rate is unknown, not zero; the AI
(recorded reply) drafts lines from the shop's own work reports, a line whose basis is not among those given is marked
and blocks confirming until a person changes it; a confirmed estimate is frozen and becomes ERPNext drafts a person
confirms. The shop, its customers and parts are fictional.
"""

import datetime as dt

import psycopg
import pytest

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import drafts as D
from wqops.hub import quote_ai as QA
from wqops.hub import quote_rules as R
from wqops.hub import quotes as QT

TODAY = dt.date(2026, 12, 14)
SAM, ALEX = "sam@demo.example", "alex@demo.example"
RATES = {"Lathe": 60, "Mill": 90}
SET = {"material_markup": 10, "outside_markup": 15, "price_markup": 25}
EST = {"quantities": [1, 10, 100],
       "operations": [{"name": "Turn", "work_center": "Lathe", "setup_min": 30, "run_min": 2},
                      {"name": "Mill flats", "work_center": "Mill", "setup_min": 45, "run_min": 1.5}],
       "materials": [{"name": "Steel bar 1045, 25 mm", "qty_per_piece": 0.3, "unit": "m", "unit_cost": 12}],
       "outside": [{"name": "Zinc plating", "cost_per_piece": 0.8}]}


def test_costing_by_hand():
    one, ten, hundred = (R.cost(EST, RATES, SET, q) for q in (1, 10, 100))
    # 1 piece: turn (30 + 2) / 60 x 60 = 32.00; mill (45 + 1.5) / 60 x 90 = 69.75; bar 0.3 x 12 x 1.10 = 3.96;
    # plating 0.8 x 1.15 = 0.92; cost 106.63; price x 1.25 = 133.29
    assert [x["cost"] for x in one["lines"]] == [32.0, 69.75, 3.96, 0.92]
    assert (one["cost"], one["price"], one["unit_price"]) == (106.63, 133.29, 133.29)
    # 10: 50.00 + 90.00 + 39.60 + 9.20 = 188.80; price 236.00; 23.60 each
    assert (ten["cost"], ten["price"], ten["unit_price"]) == (188.8, 236.0, 23.6)
    # 100: 230.00 + 292.50 + 396.00 + 92.00 = 1010.50; price 1263.13; 12.63 each
    assert (hundred["cost"], hundred["price"], hundred["unit_price"]) == (1010.5, 1263.13, 12.63)
    # no rate for the mill, no price markup: unknown, not zero
    gap = R.cost(EST, {"Lathe": 60}, {**SET, "price_markup": None}, 10)
    assert gap["cost"] is None and gap["price"] is None and gap["unknown"] == ["Mill flats", "price markup"]


def _shop(conn):
    Acc.sync(conn, C.load(C.DEMO_FILE))
    for wc, r in RATES.items():
        QT.set_rate(conn, SAM, wc, r)
    for k, v in SET.items():
        QT.set_setting(conn, SAM, k, v)
    for lot, good, minutes in (("L1", 50, 110), ("L2", 50, 90)):
        conn.execute("insert into work_reports (item_code, lot_no, operation, qty_good, minutes, scanned, email) "
                     "values ('SHAFT-12', %s, 'Turn', %s, %s, true, %s)", (lot, good, minutes, SAM))
    conn.execute("insert into work_reports (item_code, lot_no, operation, qty_good, scanned, email) "
                 "values ('SHAFT-12', 'L3', 'Mill', 40, true, %s)", (SAM,))           # no time reported: left out


class Recorded:
    model = "recorded"

    def __init__(self, reply):
        self.reply, self.asked = reply, []

    def configured(self):
        return True

    def create(self, system, messages, tools, max_tokens=2000, tool_choice=None):
        self.asked.append(messages[0]["content"])
        return self.reply


REPLY = {"stop_reason": "tool_use", "usage": {"input_tokens": 500, "output_tokens": 120}, "content": [{
    "type": "tool_use", "id": "t1", "name": "estimate_lines", "input": {
        "operations": [
            {"name": "Turn", "work_center": "Lathe", "setup_min": 30, "run_min": 2.0, "ref": "history:SHAFT-12/Turn"},
            {"name": "Mill flats", "work_center": "Mill", "setup_min": 45, "run_min": 1.5, "ref": "history:NOPE/Mill"},
            {"name": "Grind", "work_center": "Grinder", "setup_min": 20, "run_min": 1, "ref": ""}],
        "materials": [{"name": "Steel bar 1045, 25 mm", "qty_per_piece": 0.3, "unit": "m", "basis": "drawing length"}],
        "outside": []}}]}


def test_estimate_ai_confirm_and_drafts(conn):
    _shop(conn)
    h = QT.history(conn, "SHAFT-12", "Shaft 12 mm")
    assert [(x["ref"], x["min_per_piece"], x["lots"]) for x in h] == [("history:SHAFT-12/Turn", 2.0, 2)]
    e = QT.create(conn, ALEX, {"customer": "Bayside Hardware", "item_code": "SHAFT-12", "part": "Shaft 12 mm",
                               "quantities": [100, 1, 10]})
    assert e["quantities"] == [1, 10, 100]
    model = Recorded(REPLY)
    v = QA.draft(conn, Acc.get(conn, ALEX), e["id"], model, today=TODAY)
    assert "history:SHAFT-12/Turn: SHAFT-12  Turn: 2.0 min per piece over 2 lots" in model.asked[0]
    # a made-up reference, a work centre not ours, a material with nothing to rest on
    assert v["unbacked"] == ["Mill flats", "Grind", "Steel bar 1045, 25 mm"]
    assert [o["basis_ok"] for o in v["operations"]] == [True, False, False]
    with pytest.raises(QT.QuoteError, match="no basis"):
        QT.confirm(conn, Acc.get(conn, ALEX), e["id"])
    # the person changes the mill line (theirs now), drops the grinding and prices the bar
    ops = v["operations"]
    ops[1] = {**ops[1], "basis": "Sam's estimate from similar parts"}
    mats = [{**v["materials"][0], "unit_cost": 12}]
    v = QT.update(conn, ALEX, e["id"], {"operations": ops[:2], "materials": mats,
                                        "outside": [{"name": "Zinc plating", "cost_per_piece": 0.8,
                                                     "basis": "supplier price list"}]})
    assert [(o["source"], o["basis_ok"]) for o in v["operations"]] == [("ai", True), ("person", True)]
    done = QT.confirm(conn, Acc.get(conn, ALEX), e["id"])
    assert [p["unit_price"] for p in done["priced"]] == [133.29, 23.6, 12.63]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("update quote_estimates set operations = '[]' where id = %s", (e["id"],))
    # the rates change later: the confirmed prices stay as confirmed
    QT.set_rate(conn, SAM, "Mill", 120)
    assert [p["unit_price"] for p in QT.view(conn, e["id"])["prices"]] == [133.29, 23.6, 12.63]
    d = QT.draft_quotation(conn, Acc.get(conn, ALEX), e["id"], 10)
    assert d["status"] == "pending" and d["payload"]["items"] == [{"item_code": "SHAFT-12", "qty": 10, "rate": 23.6}]
    with pytest.raises(QT.QuoteError, match="won first"):
        QT.draft_work_order(conn, Acc.get(conn, SAM), e["id"], 10)
    QT.mark(conn, ALEX, e["id"], "won")
    with pytest.raises(D.NotAllowed):
        QT.draft_work_order(conn, Acc.get(conn, ALEX), e["id"], 10)          # sales may not draft work orders
    wo = QT.draft_work_order(conn, Acc.get(conn, SAM), e["id"], 10)
    assert wo["payload"] == {"production_item": "SHAFT-12", "qty": 10}
    run = conn.execute("select kind, verified, unverified from ai_runs").fetchone()
    assert (run["kind"], run["verified"]) == ("quote", False) and run["unverified"][0] == "Mill flats"


def test_quotes_endpoints(db_url):
    from fastapi.testclient import TestClient

    from wqops.hub import db as DB
    from wqops.hub.ai import llm as L
    from wqops.hub.app import create_app

    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    alex, lee = TestClient(app), TestClient(app)
    alex.__enter__()
    lee.__enter__()
    with DB.connect(db_url) as conn:
        for e in (ALEX, "lee@demo.example"):
            Acc.set_password(conn, e, "Pass word 2026x")
    assert alex.post("/api/login", json={"email": ALEX, "password": "Pass word 2026x"}).status_code == 200
    assert lee.post("/api/login", json={"email": "lee@demo.example", "password": "Pass word 2026x"}).status_code == 200
    assert lee.get("/api/quotes").status_code == 403
    alex.post("/api/quotes/rates", json={"work_center": "Lathe", "rate": 60})
    assert alex.post("/api/quotes/settings", json={"price_markup": 25, "material_markup": 10,
                                                   "outside_markup": 15}).json()["settings"]["price_markup"] == 25
    eid = alex.post("/api/quotes", json={"part": "Pin", "quantities": [5]}).json()["id"]
    page = alex.patch(f"/api/quotes/{eid}", json={"operations": [{"name": "Turn", "work_center": "Lathe",
                                                                  "setup_min": 12, "run_min": 3}]}).json()
    assert page["prices"][0]["price"] == 33.75                           # (12 + 3 x 5) / 60 x 60 = 27.00; x 1.25
    assert alex.post(f"/api/quotes/{eid}/ai").json()["detail"] == "there is no model key; enter the lines yourself"
    assert alex.post(f"/api/quotes/{eid}/confirm").json()["status"] == "confirmed"
