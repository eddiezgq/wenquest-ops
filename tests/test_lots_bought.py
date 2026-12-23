"""Lots sold as they were bought (ADR-0064), the quality page and the company's menu (ADR-0063). Fictional data only."""

import datetime as dt

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_iqc_layers import DANA, DEMO, JORDAN, PW, SAM, u, world  # noqa: F401 - the fixture
from tests.test_ncr_lines import delivery
from wqops.hub.app import create_app
from wqops.hub.ont import overview as OV
from wqops.hub.ont import quality_home as QH
from wqops.hub.quality import complaints as CMP
from wqops.hub.quality import lots_bought as LB
from wqops.hub.quality import recall as RC
from wqops.hub.quality import trace as TRC
from wqops.hub.system import registers as RG

TODAY = dt.date(2026, 10, 20)


def book(conn, name, *rows):
    for r in rows:
        RG.create(conn, JORDAN, name, r)


def sent(item, customer, on, lot="", qty=10, doc=""):
    return {"item": item, "customer": customer, "sent_on": on, "lot": lot, "qty": qty, "document": doc}


@pytest.fixture
def trade(world):  # noqa: F811
    book(world, "past_inspections",
         {"item": "T-1", "lot": "A77", "supplier": "Far Tubes", "inspected_on": "2026-03-02", "sample": "125",
          "defective": "3", "received_on": "2026-02-27"},
         {"item": "T-2", "lot": "a77 ", "supplier": "Far Tubes", "inspected_on": "2026-03-02", "sample": "80",
          "defective": "0"},
         {"item": "T-1", "lot": "B10", "supplier": "Near Tubes", "inspected_on": "2025-05-02", "defective": "0"})
    book(world, "retained_samples", {"item": "T-1", "lot": "A77", "qty": 2, "put_on": "2026-03-03"})
    book(world, "shipments", sent("T-1", "Harbor Clinic", "2026-03-10", "A77", 40, "S-1"),
         sent("t-1", "Bay Vets", "2026-03-11", " a77", 5, "S-2"), sent("T-1", "Hill Vets", "2026-03-12", "", 6, "S-3"),
         sent("T-1", "Early Vets", "2026-01-05", "", 6, "S-0"),
         sent("T-1", "Other Vets", "2026-03-10", "B10", 6, "S-4"),
         sent("T-1", "Harbor Clinic", "2026-03-20", "A77", -3, "R-1"))                       # came back: not a delivery
    return world


def complain(conn, item="T-1", lot="A77"):
    return CMP.create(conn, JORDAN, {"received_on": "2026-04-01", "customer": "Bay Vets", "item_code": item,
                                     "lot_no": lot, "description": "Cuff leaks"}, today=TODAY)


def test_a_complaint_leads_to_the_whole_lot(trade):
    c = complain(trade)
    s = TRC.from_complaint(trade, c["id"])
    assert s["start"]["kind"] == "complaint" and s["suppliers"] == ["Far Tubes"]
    assert [(x["delivery_note"], x["customer_name"], x["batch_match"]) for x in s["shipments"]] == [
        ("S-1", "Harbor Clinic", "batch"), ("S-2", "Bay Vets", "batch"), ("S-3", "Hill Vets", "item only")]
    assert s["customers"] == ["Bay Vets", "Harbor Clinic", "Hill Vets"] and s["item_only"] == 1
    assert [e["kind"] for e in s["events"]] == ["inspected", "retained", "sent", "sent", "sent", "complaint"]
    none = TRC.from_complaint(trade, complain(trade, lot="ZZ")["id"])
    assert none["found"] and not none["inspections"]                          # the complaint itself is a record of it


def test_a_lot_number_covers_every_item_that_carries_it(trade):
    s = LB.story(trade, "a77")
    assert s["items"] == ["T-1", "T-2"] and len(s["inspections"]) == 2
    assert LB.story(trade, "A77", "T-2")["items"] == ["T-2"] and not LB.story(trade, "nope")["found"]
    assert [(x["lot_no"], x["exact"]) for x in LB.find(trade, "A77")] == [("A77", True), ("a77", True)]
    assert {x["lot_no"] for x in LB.find(trade, "t-1")} == {"A77", "B10"} and LB.find(trade, "a") == []


def test_an_inspection_made_here_is_part_of_the_story(world):  # noqa: F811
    n = delivery(world)
    s = LB.story(world, "L")
    assert {"BOLT-B", "BOLT-S"} <= set(s["items"]) and [x["id"] for x in s["ncrs"]] == [n]
    first = next(i for i in s["inspections"] if i["item"] == "BOLT-B")
    assert first["result"] == "rejected" and TRC.from_incoming(world, first["id"])["ncrs"][0]["id"] == n


def test_a_recall_of_bought_lots(trade):
    with pytest.raises(RC.RecallError, match="nothing is recorded"):
        RC.create(trade, JORDAN, {"title": "x", "lots": [{"item_code": "T-9", "lot_no": "A77"}]})
    with pytest.raises(RC.RecallError, match="an item and a lot"):
        RC.create(trade, JORDAN, {"title": "x", "lots": [{"item_code": "T-1"}]})
    r = RC.create(trade, JORDAN, {"title": "Cuffs", "reason": "Leaks", "owner": DANA,
                                  "lots": [{"item_code": "t-1", "lot_no": "a77"}] * 2})
    v = RC.view(trade, r["id"])
    assert v["bought"] == [{"item_code": "T-1", "lot_no": "A77"}] and len(v["preview"]) == 3 and not v["to_open"]
    RC.open_recall(trade, u(trade, DANA), r["id"], today=TODAY)
    assert [c["customer_name"] for c in RC.consignees(trade, r["id"])] == ["Harbor Clinic", "Bay Vets", "Hill Vets"]
    book(trade, "shipments", sent("T-1", "Late Vets", "2026-10-21", "A77", 1, "S-9"))
    assert [x["customer_name"] for x in RC.view(trade, r["id"])["after_opening"]] == ["Late Vets"]
    with pytest.raises(psycopg.errors.RaiseException, match="its lots are fixed"):
        trade.execute("update recalls set lots = '[]' where id = %s", (r["id"],))
    assert LB.story(trade, "A77", "T-1")["recalls"][0]["id"] == r["id"]


def test_the_quality_page_counts_and_says_what_it_left_out():
    def row(on, bad, item="T-1", sup="Far", lot=""):
        return {"inspected_on": on, "defective": bad, "item": item, "supplier": sup, "lot": lot}

    got = QH.lots([row("2026-10-01", "0"), row("2026-10-02", "3"), row("2026-01-05", 0, "T-2", "far"),
                   row("2025-05-05", "1"), row(None, "1"), row("2028-01-01", "1"), row("2026-02-02", "many"),
                   row("2026-02-03", ""),
                   row("2026-03-01", "0", "T-1", "Far", "L1"), row("2026-05-01", "2/80", "t-1", "Far Ltd", "l1")],
                  TODAY)
    assert (got["lots"], got["bad"], got["share"], got["share_before"]) == (4, 2, 50.0, 0.0)
    assert (got["undated"], got["unread"]) == (2, 2) and len(got["months"]) == 12
    assert [(s["name"], s["lots"], s["bad"]) for s in got["suppliers"]] == [("Far", 4, 2)]
    assert [i["name"] for i in got["items"]] == ["T-1"]
    assert QH.lots([], TODAY)["share"] is None
    read = [QH.defects(v) for v in (0, "00:00:00", "72/72", " 4 ", "N/A", None, "about 3")]
    assert read == [0, 0, 72, 4, None, None, None]


def test_the_api_the_menu_and_the_first_page(trade, db_url):
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))

    def login(e):
        assert c.post("/api/login", json={"email": e, "password": PW}).status_code == 200

    login(DANA)
    assert c.get("/api/trace/lot?lot=A77").json()["items"] == ["T-1", "T-2"]
    assert c.get("/api/trace/lot?lot=nope").status_code == 404 and c.get("/api/trace/find?q=A77").json()
    v = c.get("/api/quality-home").json()
    assert v["open"]["ncrs"] == 0 and v["lots"]["total"] == 3 and v["docs"]["in_force"] == 0
    put = "/api/overview/settings"
    assert c.post(put, json={"key": "home", "value": "quality"}).status_code == 200
    assert c.post(put, json={"key": "home", "value": "x"}).status_code >= 400
    assert c.post(put, json={"key": "hidden", "value": ["/quotes", "/", "/people"]}).status_code == 200
    assert c.post(put, json={"key": "hidden", "value": ["javascript:x"]}).status_code >= 400
    w = c.get("/api/workspace").json()
    assert w["home"] == "quality" and w["hidden"] == ["/quotes"] and w["can_configure"]      # the way back stays
    login(JORDAN)
    assert c.post(put, json={"key": "hidden", "value": []}).status_code == 403
    assert OV.home(trade, ["employee"]) == "business"


def test_the_first_page_by_itself(world):  # noqa: F811
    before = OV.home(world, ["owner"])
    world.execute("update ont_objects set deleted = true where type in ('PurchaseOrder', 'SalesOrder', "
                  "'DeliveryNote', 'PurchaseReceipt')")
    assert before == "business" and OV.home(world, ["owner"]) == "quality" and SAM
