"""The inspection and nonconformance logs, and the old spreadsheets behind them (ADR-0061). Fictional data."""

import datetime as dt
import io

import openpyxl
from fastapi.testclient import TestClient

from tests.test_doc_control import files_dir  # noqa: F401
from tests.test_doc_lists import sheet
from tests.test_iqc import DANA, JORDAN, PW, SAM, u, world  # noqa: F401
from tests.test_iqc_layers import TODAY
from tests.test_metrics import DEMO
from tests.test_ncr_lines import delivery, reject
from wqops.hub.app import create_app
from wqops.hub.docs import ledger as LG
from wqops.hub.docs import ledgers as LS
from wqops.hub.docs import library as LIB
from wqops.hub.quality import logs as LOG
from wqops.hub.quality import records as Q
from wqops.hub.system import registers as RG

OLD = [["P.O.", "Lot No.", "Item No.", "Product Name", "Supplier Name", "Mfg. Date", "Exp. Date", "Inspector", "Date",
        "Sample Size", "Qty of Defective", "Note"],
       [7, "A1", 1210, "Clamp", "Harbor Tools", "2025-01-02", "2024-01-02", "Eddie", "2025-02-03", "3; 24; 200; 5", 0,
        "N/A"],
       [7, "A1", 1220, "Clamp", "Harbor Tools", "N/A", "/", "Eddie", "2025-02-03", 80, 90, ""],
       [7, "A1", None, "Clamp", "Harbor Tools", "", "", "Eddie", "2025-02-03", 80, 0, ""]]


def book(rows) -> bytes:
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def bring(conn, target, rows, name="Old log.xlsx"):
    imp = LIB.new_import(conn, JORDAN, "logs")
    doc = LIB.get(conn, LIB.add_file(conn, imp["id"], name, book(rows))["id"])
    t = LS.table_of(conn, doc)
    prop = LG.rules_mapping(target, t, LS.flds(conn, target))
    li = LS.create(conn, JORDAN, doc, target, t, prop, "rules")
    return LS.run_import(conn, u(conn, JORDAN), li["id"], PW)["result"], li["id"]


def test_the_old_log_comes_in_as_it_is(world, files_dir):  # noqa: F811
    got, lid = bring(world, "reg_past_inspections", OLD)
    assert (got["imported"], got["skipped"]) == (2, 1)
    assert "Item" in next(r["note"] for r in LS.outcomes(world, lid) if r["outcome"] == "skipped")
    a, b = LOG.inspections(world, TODAY, dt.UTC)
    assert (a["item"], a["po"], a["sample"], a["defective"], a["from"]) == ("1210", "7", "3; 24; 200; 5", "0",
                                                                             "old log, row 2")
    assert a["check"] == ["expires before it was made"] and "made_on" not in b
    assert b["check"] == ["more defective than sampled", "defective, but no nonconformance number"]
    got, _ = bring(world, "reg_retained_samples", [["P.O #", "Lot #", "Item #", "Qty", "Location", "Inspector", "Date"],
                                                   [7, "A1", 1210, 3, "Shelf 2", "Eddie", "2025-02-05"]], "Kept.xlsx")
    assert got["imported"] == 1
    assert RG.entries(world, "retained_samples")[0]["values"]["put_on"] == "2025-02-05"
    got, _ = bring(world, "reg_scrap", [["Scrap Log"], ["P.O #", "Item #", "Qty", "Date Scrapped", "ADJUSTED OUT"],
                                        [7, 1210, 2, "2025-02-05", "X"], [7, 1220, None, "2025-02-05", ""]], "S.xlsx")
    assert (got["imported"], got["skipped"]) == (1, 1)
    assert RG.entries(world, "scrap")[0]["values"]["adjusted"] is True


def test_what_looks_wrong_is_only_said():
    today = dt.date(2026, 12, 1)
    ok = {"made_on": "2026-01-02", "expires_on": "2029-01-01", "inspected_on": "2026-02-03", "sample": "80",
          "defective": "0"}
    assert LOG.doubts(ok, today) == [] and LOG.doubts({}, today) == []
    assert LOG.doubts({**ok, "inspected_on": "2025-02-03"}, today) == ["inspected before it was made"]
    assert LOG.doubts({**ok, "inspected_on": "2027-02-03"}, today) == ["a date still to come"]
    assert LOG.doubts({**ok, "defective": "2", "ncr": "N/A"}, today) == ["defective, but no nonconformance number"]
    assert LOG.doubts({**ok, "defective": "2", "ncr": "NC-7"}, today) == []


def test_the_logs_are_made_from_the_records(world, db_url, files_dir):  # noqa: F811
    bring(world, "reg_past_inspections", OLD)
    n = delivery(world)
    reject(world, "BOLT-B", {"characteristic": "Print", "units": "1"}, po="PO-10")
    Q.create_ncr(world, JORDAN, title="Burrs", description="On the edge", quantity=5)
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))
    c.post("/api/login", json={"email": SAM, "password": PW})
    r = c.get("/api/quality-logs/inspection-log.xlsx")
    rows = sheet(r.content)
    assert len(rows) == 6 and "inspection-log-" in r.headers["content-disposition"]
    new = next(x for x in rows if x["Item"] == "BOLT-B" and x["Purchase order"] == "PO-9")
    assert (new["Sample size"], new["Number defective"], new["Verified by"]) == ("2; 20; 3", 4, SAM)
    assert new["Nonconformance number"] == Q.ncr(world, n)["name"] and new["Please check"] is None
    lines = sheet(c.get("/api/quality-logs/nonconformance-log.xlsx").content)
    assert len(lines) == 4                     # two of the delivery, one of the other order, one without lines
    first = next(x for x in lines if x["Description"] == "Pouch: Dirt inside")
    assert first["Failed of checked"] == "BOLT-B 4/20\nBOLT-S 1/20" and first["Severity"] == "major"
    assert next(x for x in lines if x["Description"] == "On the edge")["Nonconformity"] is None
    assert c.get("/api/quality-logs/other.xlsx").status_code == 404
