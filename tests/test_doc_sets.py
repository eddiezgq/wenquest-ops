"""Specifications by product (ADR-0053): chapters of one product together, items read from the cover, copies made for
customers kept beside the original. Fictional data only."""

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tests.test_doc_control import DANA, JORDAN, LEE, PW, files_dir, world  # noqa: F401
from tests.test_documents import DEMO
from wqops.hub.app import create_app
from wqops.hub.docs import control as CTL
from wqops.hub.docs import library as LIB
from wqops.hub.docs import sets as S
from wqops.hub.quality import iqc as I


def cover(no, chapter, items="SKUs: 1210, 1220", rev="01"):
    return (f"Page 1 of 3 {no}\nTitle: PRODUCT SPECIFICATIONS:\nTEST CLAMPS\nChapter {chapter}\n{items}\n"
            "Product Family: Test Clamps\nBranding / Customer(s) House brand\n"
            "Manufacturer / Supplier Harbor Tools Inc.\n(a fictional company)\n"
            f"Document Number: {no} Version Number: {rev}\nEffective Date Mar 3, 2026\n"
            "Table of Contents\n1. Item 9999\nSupplier: someone in the text\n")


def test_what_a_cover_says():
    c = S.cover(cover("SP-CL-C05", "05: Materials and Approved\nSupplier List"))
    assert c == {"items": ["1210", "1220"], "family": "Test Clamps", "customer": "House brand",
                 "supplier": "Harbor Tools Inc. (a fictional company)",
                 "chapter": "Materials and Approved Supplier List"}
    assert S.cover("SKUs\n DEE: AB-1001, AB-1002;\n Other: 6001-X\nProduct Family X\n")["items"] == \
        ["6001-X", "AB-1001", "AB-1002"]
    assert S.cover("no labels, 1234") == {"items": [], "family": "", "supplier": "", "customer": "", "chapter": ""}


def test_number_and_copy():
    assert S.split("SP-CL-C05", "*-C##") == ("SP-CL", "05") and S.split("sp- cl -c05", "*-C##") == ("SP-CL", "05")
    assert S.split("SP-0001", "*-C##") is None and S.split("SPEC-12.03", "*.##") == ("SPEC-12", "03")
    assert S.copy_for("SP-CL-C01.01 Clamps_redacted for ACME.pdf") == "ACME"
    assert S.copy_for("SP-CL-C01.01 Clamps (Redacted).pdf") == "" and S.copy_for("unredacted.pdf") is None


def add(conn, number, chapter, *, name="", rev="01", status="effective", **k):
    imp = LIB.new_import(conn, JORDAN, "specs")
    doc = LIB.add_file(conn, imp["id"], name or f"{number}.{rev} Clamps.txt",
                       cover(number, chapter, rev=rev, **k).encode())
    LIB.extract_import(conn, imp["id"])
    conn.execute("update documents set number = %s, revision = %s, doc_type = 'spec', status = %s, title = 'Clamps', "
                 "effective_date = %s where id = %s",
                 (number, rev, "confirmed" if doc["copy_for"] is not None else status, dt.date(2026, 3, 3), doc["id"]))
    return doc


def test_one_product_with_its_chapters(world):  # noqa: F811
    one = add(world, "SP-CL-C01", "01: Purpose")
    add(world, "SP-CL-C02", "02: Drawings", items="SKUs: 1210")
    new = add(world, "SP-CL-C01", "01: Purpose", rev="02", status="draft")
    copy = add(world, "SP-CL-C01", "01: Purpose", name="SP-CL-C01.01 Clamps_redacted for ACME.txt",
               items="SKUs: 1210, 1220 ")
    add(world, "SP-0001", "none")
    assert copy["copy_for"] == "ACME" and one["copy_for"] is None
    (s,) = S.sets(world)
    assert (s["key"], s["family"], s["items"]) == ("SP-CL", "Test Clamps", ["1210", "1220"])
    a, b = s["chapters"]
    assert (a["id"], a["cover_chapter"], [x["id"] for x in a["coming"]]) == (one["id"], "Purpose", [new["id"]])
    assert a["copies"] == [{"id": copy["id"], "for": "ACME", "revision": "01", "outdated": False}]
    assert (a["items_differ"], b["items_differ"], s["differ"]) == (False, True, 1)
    # the copy is not a second document of that number, and falls behind when the original changes
    assert not [i for i in LIB.check(world)["issues"] if i["kind"] in ("same_revision", "number_conflict") and
                copy["id"] in i["docs"]]
    world.execute("update documents set status = 'obsolete' where id = %s", (one["id"],))
    world.execute("update documents set status = 'effective' where id = %s", (new["id"],))
    (s,) = S.sets(world)
    assert s["outdated"] == 1 and s["chapters"][0]["copies"][0]["outdated"]
    assert S.of_item([s], "1220") == [s] and S.of_item([s], "harbor tools") == [s] and S.of_item([s], "7777") == []


def test_a_copy_is_kept_and_not_sent_for_approval(world):  # noqa: F811
    CTL.set_type(world, JORDAN, "spec", None, 30, True)
    ids = {}
    for name in ("SP-CL-C01.01 Clamps.txt", "SP-CL-C01.01 Clamps_redacted for ACME.txt"):
        imp = LIB.new_import(world, JORDAN, "x")
        d = LIB.add_file(world, imp["id"], name, cover("SP-CL-C01", "01: " + name).encode())
        LIB.extract_import(world, imp["id"])
        world.execute("update documents set status = 'to_review' where id = %s", (d["id"],))
        ids[name] = LIB.confirm(world, JORDAN, d["id"], {"doc_type": "spec", "number": "SP-CL-C01", "revision": "01",
                                                          "title": "Clamps", "process": "receiving"})["status"]
    assert list(ids.values()) == ["draft", "confirmed"]


def test_by_product_through_the_web(db_url, world):  # noqa: F811
    add(world, "SP-CL-C01", "01: Purpose")
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))
    c.post("/api/login", json={"email": JORDAN, "password": PW})
    v = c.get("/api/doc-sets?q=1210").json()
    assert [s["key"] for s in v["sets"]] == ["SP-CL"] and v["shape"] == "*-C##"
    assert c.get("/api/doc-sets?q=nothing").json()["sets"] == []
    assert c.post("/api/doc-sets/shape", json={"shape": "RS"}).status_code == 409
    assert c.post("/api/doc-sets/shape", json={"shape": "*.##"}).json()["shape"] == "*.##"
    assert c.get("/api/doc-sets").json()["sets"] == []
    c.post("/api/login", json={"email": LEE, "password": PW})
    assert c.post("/api/doc-sets/shape", json={"shape": "*-C##"}).status_code == 403


@pytest.mark.parametrize("bad", ["*", "C##", "*##", "", "*-C"])
def test_shapes_that_cannot_work(world, bad):  # noqa: F811
    with pytest.raises(CTL.ControlError):
        S.set_shape(world, DANA, bad)


def test_items_to_inspect_without_erpnext(world):  # noqa: F811
    """ADR-0058: a company without ERPNext inspects the items its specifications name, from their suppliers."""
    world.execute("delete from ont_links")
    world.execute("update ont_objects set deleted = true")
    assert I.items(world) == [] and I.suppliers(world) == []
    add(world, "SP-CL-C01", "01: Purpose", status="draft")
    assert I.items(world) == []                                     # not in effect yet
    add(world, "SP-CL-C02", "02: Drawings")
    assert [(x["item_code"], x["name"]) for x in I.items(world)] == [("1210", "Test Clamps"), ("1220", "Test Clamps")]
    assert I.suppliers(world) == [{"key": "Harbor Tools Inc. (a fictional company)",
                                   "name": "Harbor Tools Inc. (a fictional company)"}]
