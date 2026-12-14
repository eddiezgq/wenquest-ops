"""Ready-made form types, ADR-0040 step 40c: every template, in English and Chinese, passes the configuration check;
each one is added, enabled by someone else and taken through its whole route by the fictional demo company's people.
An approved purchase request drafts an ERPNext material request (confirmed by a person in Drafts, never written
directly); approved meeting minutes start one task per action, each due on its date.
"""

import datetime as dt

import pytest

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import drafts as D
from wqops.hub.forms import engine as E
from wqops.hub.forms import service as S
from wqops.hub.forms import templates as TPL

TODAY = dt.date(2026, 12, 14)
PW = "Pass word 2026x"
LEE, SAM, PAT, DANA, JORDAN, ALEX = (f"{n}@demo.example" for n in ("lee", "sam", "pat", "dana", "jordan", "alex"))


def test_every_template_is_a_valid_form_type():
    assert len(TPL.TEMPLATES) == len({t["code"] for t in TPL.TEMPLATES}) >= 20
    assert {t["category"] for t in TPL.TEMPLATES} == set(TPL.CATEGORIES)
    for t in TPL.TEMPLATES:
        for lang in ("en", "zh"):
            assert E.validate(TPL.config(t["code"], lang), set(C.ROLES)) == [], (t["code"], lang)
    assert TPL.config("leave", "zh")["label"] == "请假" and TPL.config("leave", "en")["fields"][1]["label"] == "From"


def _value(f):
    ty = f["type"]
    if ty == "table":
        return [{c["key"]: _value({"type": c["type"], "key": c["key"]}) for c in f["columns"]}]
    return {"text": SAM if f["key"] == "owner" else "Example", "long_text": "Example text", "number": 5,
            "money": 100, "date": "2026-12-20", "choice": (f.get("options") or ["x"])[0], "person": SAM,
            "department": "operations", "item": "HSG-LS-U", "supplier": "Coastal Fasteners",
            "customer": "Bayside Hardware", "attachment": None}[ty]


def _setup(conn):
    m = C.load(C.DEMO_FILE)
    Acc.sync(conn, m)
    for p in m["people"]:
        Acc.set_password(conn, p["email"], PW)
    return S.org(conn, m)


def _through(conn, d):
    for _ in range(20):
        d = S.doc_get(conn, d["id"])
        if d["status"] != "in_progress":
            return d
        t = conn.execute("select * from form_tasks where doc_id = %s and state = 'open' and kind = 'approve' "
                         "order by id limit 1", (d["id"],)).fetchone()
        S.decide(conn, Acc.get(conn, t["assignee"]), t["id"], "approve", password=PW, today=TODAY)
    raise AssertionError("the route did not finish")


def test_each_template_goes_through(conn):
    o = _setup(conn)
    done = {}
    for t in TPL.TEMPLATES:
        ft = S.from_template(conn, JORDAN, t["code"], "en")
        S.type_enable(conn, Acc.get(conn, DANA), ft["id"], PW, set(C.ROLES))
        cfg = ft["config"]
        values = {f["key"]: _value(f) for f in cfg["fields"] if _value(f) is not None}
        d = S.start(conn, LEE, t["code"], values)
        S.submit(conn, LEE, d["id"], o, today=TODAY)
        done[t["code"]] = _through(conn, d)
        assert done[t["code"]]["status"] == "approved", t["code"]
    again = S.from_template(conn, JORDAN, "leave", "en")             # a new draft version of the enabled one
    assert (again["version"], again["status"]) == (2, "draft")
    with pytest.raises(S.FormError, match="already has a draft"):
        S.from_template(conn, JORDAN, "leave", "en")

    # everyone gets the announcement and confirms reading it
    an = S.view(conn, done["announcement"]["id"])
    assert {x["assignee"] for x in an["tasks"] if x["kind"] == "cc"} == \
        {p["email"] for p in C.load(C.DEMO_FILE)["people"]} - {LEE}

    # purchase request: a material request draft for a person to confirm, once
    pr = done["purchase_request"]
    with pytest.raises(D.NotAllowed):
        S.follow(conn, Acc.get(conn, LEE), pr["id"], "material_request", o, today=TODAY)   # Lee may not draft
    out = S.follow(conn, Acc.get(conn, PAT), pr["id"], "material_request", o, today=TODAY)
    draft = D.get(conn, out["draft_id"])
    assert draft["status"] == "pending" and draft["payload"]["items"] == [
        {"item_code": "HSG-LS-U", "qty": 5.0, "schedule_date": "2026-12-20"}]
    with pytest.raises(S.FormError, match="already done"):
        S.follow(conn, Acc.get(conn, PAT), pr["id"], "material_request", o, today=TODAY)

    # meeting minutes: one task per action, to Sam, due on its date
    mm = done["meeting_minutes"]
    started = S.follow(conn, Acc.get(conn, LEE), mm["id"], "tasks", o, today=TODAY)["tasks"]
    assert len(started) == 1
    task = conn.execute("select t.* from form_tasks t join form_docs d on d.id = t.doc_id where d.name = %s",
                        (started[0],)).fetchone()
    assert task["assignee"] == SAM and task["due_at"].date() == dt.date(2026, 12, 21)
    assert [a["kind"] for a in S.view(conn, mm["id"])["after"] if a["done"]] == ["tasks"]


def test_templates_through_the_web_endpoints(db_url):
    from fastapi.testclient import TestClient

    from wqops.hub import db as DB
    from wqops.hub.ai import llm as L
    from wqops.hub.app import create_app

    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    jordan, lee = TestClient(app), TestClient(app)
    jordan.__enter__()
    lee.__enter__()
    with DB.connect(db_url) as conn:
        _setup(conn)
    assert jordan.post("/api/login", json={"email": JORDAN, "password": PW}).status_code == 200
    assert lee.post("/api/login", json={"email": LEE, "password": PW}).status_code == 200
    assert lee.get("/api/forms/templates").status_code == 403
    zh = jordan.get("/api/forms/templates", params={"lang": "zh"}).json()["templates"]
    assert next(x for x in zh if x["code"] == "leave")["label"] == "请假"
    tid = jordan.post("/api/forms/templates/leave", params={"lang": "zh"}).json()["id"]
    t = jordan.get(f"/api/forms/types/{tid}").json()
    assert t["config"]["label"] == "请假" and t["status"] == "draft" and t["problems"] == []
    assert next(x for x in jordan.get("/api/forms/templates").json()["templates"] if x["code"] == "leave")["added"]
