"""The assistant finds and counts quality records, tells a lot's story and reads the documents in force (ADR-0065), with
the role of the person who asks. No model is called. Fictional data only."""

import datetime as dt

import pytest

from tests.test_ai import ALEX, DANA, ctx, world  # noqa: F401 - the fixture
from wqops.hub.ai import agent as AG
from wqops.hub.ai import brief as BR
from wqops.hub.ai import quality_tools as QT
from wqops.hub.ai import record_tool as RT
from wqops.hub.docs import access as ACC
from wqops.hub.docs import library as LIB
from wqops.hub.quality import causes as C
from wqops.hub.quality import complaints as CP

DAY = dt.date(2026, 3, 10)
JORDAN = "jordan@demo.example"


def complaint(conn, item, lot, what):
    return CP.create(conn, JORDAN, {"received_on": str(DAY), "customer": "Harbor Clinic", "description": what,
                                    "item_code": item, "lot_no": lot}, today=DAY)


def test_records_found_and_counted(world):  # noqa: F811
    c = ctx(world, DANA)
    for lot in ("L1", "L1", "L2"):
        complaint(world, "T-1", lot, "100% of cuffs leak")
    got = QT.find_records(c, "complaint", lot=" l1 ", limit=1)
    assert (got["count"], got["listed"]) == (2, 1) and got["records"][0]["ref"].startswith("[Record:complaint/")
    assert QT.find_records(c, "complaint", words="harbor 100%", item="t-1", status="open")["count"] == 3
    assert QT.find_records(c, "complaint", words="1000%")["count"] == 0 == QT.find_records(c, "ncr", words="_")["count"]
    assert QT.find_records(c, "complaint", status="closed")["count"] == 0
    for kind in QT.RECORDS:                                                # every kind can be listed
        assert QT.find_records(c, kind, status="open")["count"] >= 0
    with pytest.raises(QT.T.ToolError, match="lot_story"):
        QT.find_records(c, "ncr", lot="L1")
    with pytest.raises(QT.T.ToolError, match="no record kind"):
        QT.find_records(c, "users")
    s = QT.lot_story(c, "L1")
    assert "[Record:complaint/" in s["complaints"][0]["ref"]
    assert s["counts"]["complaints"] == 2 and s["items"] == ["T-1"]
    assert QT.lot_story(c, "nope") == {"found": False, "lot": "nope"}
    assert QT.quality_figures(c)["open"]["complaints"] == 3
    for call in (lambda x: QT.find_records(x, "complaint"), lambda x: QT.lot_story(x, "L1"), QT.quality_figures):
        with pytest.raises(QT.T.ToolError, match="role"):
            call(ctx(world, ALEX))                                         # sales does not see quality


def test_documents_in_force_and_who_may_open_them(world, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("WQO_FILES_DIR", str(tmp_path))
    imp = LIB.new_import(world, DANA["email"], "x")
    body = b"QP-07 Disposition. Three people decide every disposition. " + b"More words here. " * 1000
    d = LIB.add_file(world, imp["id"], "QP-07 Disposition.txt", body)
    LIB.extract_one(world, LIB.get(world, d["id"]))
    c = ctx(world, DANA)
    world.execute("update documents set number = 'QP-07', title = 'Disposition', doc_type = 'procedure' where id = %s",
                  (d["id"],))
    assert QT.find_in_documents(c, "three people")["count"] == 0           # not in force yet
    world.execute("update documents set status = 'effective' where id = %s", (d["id"],))
    got = QT.find_in_documents(c, "three people")
    assert got["count"] == 1 and got["documents"][0]["ref"] == f"[Record:document/{d['id']}/QP-07]"
    p = QT.read_document(c, d["id"])
    assert p["parts"] == 2 and "Three people decide" in p["text"] and QT.read_document(c, d["id"], 9)["part"] == 2
    monkeypatch.setattr(ACC, "may_open", lambda *_a, **_k: False)
    with pytest.raises(QT.T.ToolError, match="only some people"):
        QT.read_document(c, d["id"])
    assert set(RT.get_record(c, "document", d["id"])["record"]) == {"id", "number", "title", "revision", "status"}


def test_the_brief_and_the_causes_say_what_the_records_say(world):  # noqa: F811
    one = complaint(world, "T-1", "L1", "Leaks")
    assert C.subject(world, "complaint", one["id"])["text"] == "[item T-1, lot L1] From Harbor Clinic: Leaks"
    f = BR.facts(world, DAY)
    assert f["quality"]["complaints"] == 1 and f["metrics"]
    assert "1 complaints" in BR.text(f, "X") and "complaints" not in BR.text(BR.for_roles(f, ALEX["roles"]), "X")
    world.execute("update ont_objects set deleted = true where type <> 'Item'")     # no ERP: no unknown figures
    assert BR.facts(world, DAY)["metrics"] == {} and "Last 30 days" not in BR.text(BR.facts(world, DAY), "X")


def test_a_file_decided_by_a_person_is_left_as_it_is(world, tmp_path, monkeypatch):  # noqa: F811
    from wqops.hub.docs import ai_classify as AIC

    monkeypatch.setenv("WQO_FILES_DIR", str(tmp_path))
    imp = LIB.new_import(world, DANA["email"], "x")
    ids = [LIB.add_file(world, imp["id"], f"QP-0{i} Rule.txt", f"QP-0{i} Rule. Revision 01".encode())["id"]
           for i in (1, 2)]
    for i in ids:
        LIB.extract_one(world, LIB.get(world, i))

    class Slow:
        model = name = "slow"

        def configured(self):
            return True

        def create(self, *_a, **_k):                                       # meanwhile a person decides the first
            world.execute("update documents set status = 'effective', title = 'Mine' where id = %s", (ids[0],))
            return {"stop_reason": "tool_use", "usage": {}, "content": [{"type": "tool_use", "input": {
                "doc_type": "procedure", "title": "Rule", "confidence": "low"}}]}

    AIC.run(world, DANA, imp["id"], Slow(), today=DAY)
    assert (LIB.get(world, ids[0])["title"], LIB.get(world, ids[0])["status"]) == ("Mine", "effective")
    assert LIB.get(world, ids[1])["status"] == "to_review"


def test_a_date_in_words_is_checked_like_the_date_in_the_data():
    data = '{"on": "2026-03-14", "text": "Effective October 5, 2025"}'
    assert AG.verify("Found on March 14, 2026.", data) == [] == AG.verify("In force since 2025-10-05.", data)
    assert AG.verify("Found on Mar 15, 2026.", data) and AG.verify("Found on March 14, 2027.", data)


def test_a_number_at_the_start_of_a_line_is_in_the_data(world):  # noqa: F811
    tool = QT.T.Tool("read", "x", {"properties": {}}, lambda _c: {"text": "Upper limit:\n86\n\t50"})
    corpus: list[str] = []
    AG._run_tool(ctx(world, DANA), {"read": tool}, "read", {}, [], corpus)
    assert AG.verify("Between 50 and 86.", corpus[0]) == [] and AG.verify("Up to 87.", corpus[0])
