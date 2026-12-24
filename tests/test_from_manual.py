"""Evidence proposed from the quality manual in force (ADR-0066): its sections by the standard's numbers, the documents
they name, what they exclude, what they name that is not here; nothing is linked until ticked and signed. Fictional
data."""

import pytest
from fastapi.testclient import TestClient

from tests.test_documents import AS_OF, DEMO, PW
from wqops.hub import accounts as Acc
from wqops.hub.app import create_app
from wqops.hub.docs import library as LIB
from wqops.hub.system import from_manual as FM
from wqops.hub.system import qms as QMS
from wqops.hub.system import rules as R

JORDAN, SAM, STD = "jordan@demo.example", "sam@demo.example", "iso13485"
SAID = {
    "4.2.5": "Records follow the rules of the document 1200 Control of Records. Kept since 2000 in one place.",
    "7.3": "The company is excluded from section 7.3 of ISO 13485:2016 because it does not design products.",
    "7.5.6": "Office software used as sold is excluded from this procedure. The rest is validated per 0825 Validation.",
    "7.4.2": "Orders say what is bought (1300 Purchasing).\nRecords are maintained per 1200 Control of Records.",
    "8.3.4": "Rework follows 4200 Nonconformities and Deviations.",
}


def manual() -> str:
    cs = {x for c in QMS.controls(QMS.load(STD)).values() for x in c["clauses"]["2016"]}
    order = sorted(cs, key=lambda s: [int(p) for p in s.split(".")])
    toc = "\n".join(f"{x}. Section {x} ........ 3" for x in order)
    table = "7.3 Design and Development\nNot a manufacturer.\n"
    return f"2200 Quality Manual\n{toc}\n{table}" + "\n".join(
        f"{x}. Heading {x}\n{SAID.get(x, 'The company plans and controls this part of its work.')}" for x in order)


@pytest.fixture
def world(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("WQO_FILES_DIR", str(tmp_path / "files"))
    Acc.sync(conn, DEMO)
    for e in (JORDAN, SAM):
        Acc.set_password(conn, e, PW)
    QMS.enable(conn, Acc.get(conn, JORDAN), STD, "2016", PW, AS_OF)
    return conn


def add(conn, number, title, body):
    imp = LIB.new_import(conn, SAM, "x")
    d = LIB.add_file(conn, imp["id"], f"{number} {title}.txt", body.encode())
    LIB.extract_one(conn, LIB.get(conn, d["id"]))
    conn.execute("update documents set number = %s, title = %s, revision = '01', doc_type = 'procedure', status = "
                 "'effective' where id = %s", (number, title, d["id"]))
    return d["id"]


def library(conn):
    return {n: add(conn, n, t, b) for n, t, b in (
        ("1200", "Control of Records", "Keep records."), ("1300", "Purchasing", "Buy."), ("2000", "Recalls", "Recall."),
        ("0825", "Validation of Software", "Validate."), ("2200", "Quality Manual", manual()))}


def test_the_manual_is_read_by_the_numbers_of_the_standard(world):
    who = Acc.get(world, JORDAN)
    assert FM.suggest(world, who, STD) == {"manual": None, "links": [], "applies": []}
    ids = library(world)
    got = FM.suggest(world, who, STD)
    assert got["manual"]["id"] == ids["2200"]
    by = {x["control"]: x for x in got["links"]}
    docs = {k: {d["number"]: d["tick"] for d in x["documents"]} for k, x in by.items()}
    assert docs["records"] == {"2200": True, "1200": True}                 # "since 2000 in" is a year, not 2000 Recalls
    assert docs["purchasing_info"] == {"2200": True, "1300": True, "1200": False}      # "Records are maintained per"
    assert "1300 Purchasing" in {d["number"]: d["quote"] for d in by["purchasing_info"]["documents"]}["1300"]
    assert by["rework"]["missing"] == ["4200 Nonconformities and Deviations"] and docs["rework"] == {"2200": False}
    assert "design" not in by                                              # excluded, so it needs no evidence
    applies = {x["control"]: (x["applies"], x["quote"]) for x in got["applies"]}
    assert applies["design"][0] is False and "excluded from section 7.3" in applies["design"][1]
    assert applies["process_validation"][0] is True                        # one program is excluded, not the section


def test_only_what_is_ticked_is_linked_with_a_signature(world):
    ids, who = library(world), Acc.get(world, JORDAN)
    links = [{"control": "records", "document_id": ids["1200"]}]
    for bad in ([{"control": "records", "document_id": ids["1300"]}], [{"control": "nope", "document_id": 1}]):
        with pytest.raises(QMS.QmsError, match="changed"):
            FM.accept(world, who, STD, bad, [], PW, today=AS_OF)
    for bad in ([], [{"x": 1}], ["y"]):
        with pytest.raises(QMS.QmsError, match="tick"):
            FM.accept(world, who, STD, bad, [], PW, today=AS_OF)
    with pytest.raises(Exception, match="password"):
        FM.accept(world, who, STD, links, ["design"], "wrong", today=AS_OF)
    assert QMS.evidence(world, STD) == {} == QMS.applicability(world, STD)
    n = world.execute("select count(*) as n from qms_evaluations").fetchone()["n"]
    assert FM.accept(world, who, STD, links, ["design"], PW, today=AS_OF) == {"linked": 1, "declared": 1}
    assert world.execute("select count(*) as n from qms_evaluations").fetchone()["n"] == n + 1
    res = QMS.latest(world, STD)["results"]
    assert (res["records"]["status"], res["design"]["status"]) == ("met", "not_applicable")
    assert res["policy"]["status"] == "unknown"
    note = world.execute("select note from qms_evidence").fetchone()["note"]
    assert note.startswith("2200 01: ") and "1200 Control of Records" in note
    assert "records" not in {x["control"] for x in FM.suggest(world, who, STD)["links"]}


def test_a_signed_take_over_counts_as_the_approval():
    from tests.test_qms import SET, facts
    docs = [{"id": i, "name": f"P{i}", "doc_type": "procedure", "status": "effective"} for i in (1, 2)]
    out = R.documents_approved(facts(documents=docs, document_approvals={1}, document_adoptions={2}), SET)
    assert out["status"] == "met" and "1 of them were approved before this system" in out["detail"]
    assert R.documents_approved(facts(documents=docs, document_adoptions={2}), SET)["status"] == "not_met"


def test_lots_inspected_here_are_read_without_an_erp(world):
    a = world.execute("insert into doc_adoptions (signed_by, basis, accepted, documents, alone) values (%s, 'list', "
                      "'', 1, '') returning id", (JORDAN,)).fetchone()["id"]
    i = library(world)["1300"]
    world.execute("update documents set adoption = %s where id = %s", (a, i))
    f = QMS.facts(world, QMS.load(STD), STD, AS_OF)
    assert f["document_adoptions"] == {i} and f["incoming_inspections"] == []
    world.execute("insert into iqc_plans (id, item_code, version, status, aql, characteristics, created_by) values "
                  "(9, 'T-1', 1, 'draft', 1, '[]', %s)", (JORDAN,))
    world.execute("insert into iqc_inspections (name, plan_id, item_code, lot_qty, level, n, ac, re, unverified, "
                  "layered, status, result, defectives, signed_by, signed_at, "
                  "decided_by, decided_at, created_by) values ('IQC-1', 9, "
                  "'T-1', 10, 'normal', 2, 0, 1, false, true, 'rejected', 'reject', 1, "
                  "%(e)s, %(t)s, %(o)s, %(t)s, %(e)s)",
                  {"e": SAM, "o": JORDAN, "t": f"{AS_OF} 15:00+00"})
    out = R.rejected_lots_have_ncr(QMS.facts(world, QMS.load(STD), STD, AS_OF), {"window_days": 365})
    assert out["status"] == "not_met" and out["problems"][0]["kind"] == "iqc"


def test_endpoints(db_url, world):
    ids = library(world)
    world.commit()
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))
    c.__enter__()
    assert c.post("/api/login", json={"email": "lee@demo.example", "password": PW}).status_code in (401, 403)
    assert c.post("/api/login", json={"email": SAM, "password": PW}).status_code == 200
    assert c.get(f"/api/qms/{STD}/from-manual").status_code == 403
    assert c.post("/api/login", json={"email": JORDAN, "password": PW}).status_code == 200
    assert c.get(f"/api/qms/{STD}/from-manual").json()["manual"]["number"] == "2200"
    r = c.post(f"/api/qms/{STD}/from-manual", json={"password": PW, "applies": ["design"], "links": [
        {"control": "records", "document_id": ids["1200"]}]})
    assert r.status_code == 200 and r.json()["evidence"]["records"][0]["id"] == ids["1200"]
