"""Chat bots, AI drafting and the approver's summary, ADR-0040 step 40d. The model is replaced by recorded replies; the
chat services by a recorder. The demo company, its suppliers and items are fictional.
"""

import datetime as dt

import pytest

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import bots as B
from wqops.hub.forms import ai as FAI
from wqops.hub.forms import service as S
from wqops.hub.quality import records as Q

TODAY = dt.date(2026, 12, 14)
PW = "Pass word 2026x"
LEE, SAM, PAT, DANA, JORDAN = (f"{n}@demo.example" for n in ("lee", "sam", "pat", "dana", "jordan"))


class Recorded:
    """A model that gives back recorded replies, in order, and keeps what it was asked."""
    model = "recorded"

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    def configured(self):
        return True

    def create(self, system, messages, tools, max_tokens=2000, tool_choice=None):
        self.asked.append({"system": system, "messages": messages, "tools": tools})
        return self.replies.pop(0)


def _setup(conn):
    m = C.load(C.DEMO_FILE)
    Acc.sync(conn, m)
    for p in m["people"]:
        Acc.set_password(conn, p["email"], PW)
    t = S.from_template(conn, JORDAN, "purchase_request", "en")
    S.type_enable(conn, Acc.get(conn, DANA), t["id"], PW, set(C.ROLES))
    return S.org(conn, m)


def _approved(conn, o, amount):
    d = S.start(conn, LEE, "purchase_request", {"reason": "stock", "amount": amount,
                                                "lines": [{"item": "M8-BOLT", "qty": 10}]})
    S.submit(conn, LEE, d["id"], o, today=TODAY)
    while S.doc_get(conn, d["id"])["status"] == "in_progress":
        t = conn.execute("select * from form_tasks where doc_id = %s and state = 'open' and kind = 'approve' "
                         "order by id limit 1", (d["id"],)).fetchone()
        S.decide(conn, Acc.get(conn, t["assignee"]), t["id"], "approve", password=PW, today=TODAY)
    return d


def test_chat_bots_get_title_number_and_link_only(conn):
    o = _setup(conn)
    with pytest.raises(PermissionError):
        B.register(conn, Acc.get(conn, JORDAN), name="Ops group", kind="wecom", url="https://qyapi.example/send?key=1")
    with pytest.raises(B.BotError, match="https"):
        B.register(conn, Acc.get(conn, DANA), name="Ops group", kind="wecom", url="http://qyapi.example/x")
    dana = Acc.get(conn, DANA)
    B.register(conn, dana, name="Ops group", kind="wecom", url="https://qyapi.example/send?key=secret1")
    B.register(conn, dana, name="Sales channel", kind="slack", url="https://hooks.slack.example/T/B/secret2")
    B.register(conn, dana, name="Results only", kind="feishu", url="https://open.feishu.example/hook/secret3",
               kinds=["approved"])
    assert all("secret" not in b["address"] for b in B.listing(conn))
    d = S.start(conn, LEE, "purchase_request", {"reason": "Confidential press upgrade", "amount": 80,
                                                "lines": [{"item": "M8-BOLT", "qty": 10}]})
    S.submit(conn, LEE, d["id"], o, today=TODAY)
    got = []
    assert B.deliver_due(conn, lambda url, body: got.append((url, body)) or 200, public="https://ops.example") == \
        {"sent": 2, "failed": 0}                                                     # the task: wecom and slack
    (wecom, wb), (slack, sb) = got
    assert "qyapi" in wecom and "slack" in slack
    assert wb["msgtype"] == "text" and "PR-00001" in wb["text"]["content"] and SAM in wb["text"]["content"]
    assert sb["text"] == wb["text"]["content"] and f"https://ops.example/forms/{d['id']}" in sb["text"]
    assert all("Confidential" not in str(b) for _, b in got)                    # not the content of the form
    t = conn.execute("select id from form_tasks where doc_id = %s and state = 'open'", (d["id"],)).fetchone()
    S.decide(conn, Acc.get(conn, SAM), t["id"], "approve", today=TODAY)
    t = conn.execute("select id from form_tasks where doc_id = %s and state = 'open'", (d["id"],)).fetchone()
    S.decide(conn, Acc.get(conn, PAT), t["id"], "approve", today=TODAY)          # approved: feishu too
    got.clear()
    assert B.deliver_due(conn, lambda url, body: got.append((url, body)) or 200, public="") == {"sent": 5, "failed": 0}
    assert [b["content"]["text"].split(":")[0] for u, b in got if "feishu" in u] == ["Approved"]
    # a service that fails is tried three times, then recorded as failed
    B.revoke(conn, dana, B.listing(conn)[1]["id"])
    _approved(conn, o, 50)
    for _ in range(3):
        B.deliver_due(conn, lambda url, body: 500, public="")
    assert conn.execute("select count(*) as n from notice_bot_queue where status = 'failed'").fetchone()["n"] > 0
    assert conn.execute("select count(*) as n from notice_bot_queue where status = 'queued'").fetchone()["n"] == 0


def _tool(args):
    return {"stop_reason": "tool_use", "usage": {"input_tokens": 300, "output_tokens": 40},
            "content": [{"type": "tool_use", "id": "t1", "name": "fill_form", "input": args}]}


def test_ai_drafts_a_form_and_the_person_submits_it(conn):
    o = _setup(conn)
    model = Recorded(_tool({"reason": "M8 bolts for line 2", "supplier": "Coastal Fasteners",
                            "lines": [{"item": "M8-BOLT", "qty": 100}], "amount": "about a hundred"}))
    out = FAI.draft(conn, Acc.get(conn, LEE), "purchase_request", "100 M8 bolts from the usual supplier for line 2",
                    org=o, model=model, today=TODAY)
    assert out["values"] == {"reason": "M8 bolts for line 2", "supplier": "Coastal Fasteners",
                             "lines": [{"item": "M8-BOLT", "qty": 100}]}
    assert out["dropped"] == ["Estimated amount: Estimated amount is a number"]   # not guessed into a number
    d = S.doc_get(conn, out["id"])
    assert (d["applicant"], d["status"]) == (LEE, "draft")                       # nothing submitted by the AI
    assert "fill_form" in str(model.asked[0]["tools"]) and "2026-12-14" in model.asked[0]["messages"][0]["content"]
    run = conn.execute("select * from ai_runs where id = %s", (out["run"],)).fetchone()
    assert (run["kind"], run["verified"], run["answer"]) == ("form_draft", False, d["name"])
    with pytest.raises(FAI.NoModel):
        FAI.draft(conn, Acc.get(conn, LEE), "purchase_request", "x", org=o, model=None, today=TODAY)


def test_summary_facts_by_code_words_by_the_model(conn):
    o = _setup(conn)
    for amount in (100, 300):
        _approved(conn, o, amount)
    Q.create_ncr(conn, JORDAN, title="Thread damage", description="incoming lot", supplier="Coastal Fasteners")
    d = S.start(conn, LEE, "purchase_request", {"reason": "stock", "supplier": "Coastal Fasteners", "amount": 900,
                                                "lines": [{"item": "M8-BOLT", "qty": 10}]})
    S.submit(conn, LEE, d["id"], o, today=TODAY)
    facts = FAI.facts(conn, d["id"])
    assert facts == ["Estimated amount 900; the 2 approved before averaged 200 (highest 300)",
                     "supplier Coastal Fasteners: not on the approved supplier list",
                     "open nonconformances of Coastal Fasteners: NCR-00001"]
    with pytest.raises(PermissionError):
        FAI.summary(conn, Acc.get(conn, PAT), d["id"], None, today=TODAY)       # not on this form yet
    sam = Acc.get(conn, SAM)
    assert FAI.summary(conn, sam, d["id"], None, today=TODAY) == {"facts": facts, "text": None, "checked": None,
                                                                  "run": None}
    good = "PR asks for 900, well above the 200 average of the 2 approved before. The supplier is not on the list."
    out = FAI.summary(conn, sam, d["id"], Recorded({"content": [{"type": "text", "text": good}]}), today=TODAY)
    assert out["text"] == good and out["checked"] is True
    bad = "It is about 450 more than usual."
    out = FAI.summary(conn, sam, d["id"], Recorded({"content": [{"type": "text", "text": bad}]}), today=TODAY)
    assert out["text"] is None and out["checked"] is False and out["unchecked_numbers"] == ["450"]
