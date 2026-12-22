"""Forms and approvals, ADR-0040 step 40a: the general engine (conditions, any / all, parallel branches, manager
chain, send back, add approver, hand over, stand-in) and the red lines (no one approves their own form, a step with no
approver stops the form, final is final, signed steps need the password). The demo company's people (fictional):
Lee (operations) reports to Sam, the head of operations, who reports to Dana, the owner.
"""

import datetime as dt

import pytest

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub.forms import engine as E
from wqops.hub.forms import service as S

ROLES = set(C.ROLES)
TODAY = dt.date(2026, 12, 14)
PW = "Pass word 2026x"
DANA, SAM, LEE, PAT, JORDAN, ALEX = (f"{n}@demo.example" for n in ("dana", "sam", "lee", "pat", "jordan", "alex"))
PR = {"code": "purchase_request", "label": "Purchase request", "numbering": "PR",
      "fields": [{"key": "what", "label": "What", "type": "text", "required": True},
                 {"key": "amount", "label": "Amount", "type": "money", "required": True, "min": 0},
                 {"key": "urgent", "label": "Urgent", "type": "choice", "options": ["no", "yes"]},
                 {"key": "lines", "label": "Lines", "type": "table",
                  "columns": [{"key": "item", "type": "item"}, {"key": "qty", "type": "number"}]}],
      "steps": [{"id": "head", "label": "Department head", "approvers": [{"dept_head": True}]},
                {"parallel": [[{"id": "buyer", "label": "Buyer", "approvers": [{"role": "purchasing"}]}],
                              [{"id": "qa", "label": "Quality", "approvers": [{"role": "quality"}],
                                "when": {"field": "urgent", "op": "==", "value": "yes"}}]]},
                {"id": "gm", "label": "General manager", "approvers": [{"role": "owner"}], "sign": True,
                 "when": {"field": "amount", "op": ">", "value": 5000}}],
      "cc": [{"role": "sales"}]}


def _org():
    m = C.load(C.DEMO_FILE)
    people = {p["email"]: {"roles": p["roles"], "department": p.get("department"), "active": True,
                           "reports_to": p.get("reports_to")} for p in m["people"]}
    return {"people": people, "departments": {d["id"]: {"head": d.get("head")} for d in m["departments"]}}


def test_configuration_is_checked():
    assert E.validate(PR, ROLES) == []
    bad = {**PR, "numbering": "pr", "steps": [{"id": "x", "approvers": [{"role": "boss"}],
                                                "when": {"field": "nope", "op": "~"}}]}
    errs = E.validate(bad, ROLES)
    assert "numbering: 1 to 6 capital letters or digits, starting with a letter" in errs
    assert "step x: boss is not a role" in errs and "step x: the condition's field nope is not on the form" in errs
    assert any("the operator is one of" in e for e in errs)
    assert E.validate({**PR, "steps": [{"parallel": [[{"id": "a", "approvers": [{"role": "owner"}]}]]}]}, ROLES) \
        == ["parallel: two or more branches, each a list of steps"]


def test_route_by_hand():
    o = _org()
    small = E.route(PR, E.clean(PR, {"what": "M8 bolts", "amount": "120"}, set(o["people"])), o, LEE)
    # Lee is in operations: Sam heads it; quality is skipped (not urgent); no general manager under 5000
    assert [[[s["id"] for s in br] for br in st["branches"]] for st in small["stages"]] == [[["head"]], [["buyer"]]]
    assert small["stages"][0]["branches"][0][0]["approvers"] == [SAM] and small["cc"] == [ALEX]
    big = E.route(PR, E.clean(PR, {"what": "Press", "amount": 8000, "urgent": "yes"}, set(o["people"])), o, LEE)
    assert [[[s["id"] for s in br] for br in st["branches"]] for st in big["stages"]] == \
        [[["head"]], [["buyer"], ["qa"]], [["gm"]]]
    # Sam applies: Sam heads operations but never approves his own form, so the step has no one
    with pytest.raises(E.RouteError, match="no one may approve: Department head"):
        E.route(PR, {"what": "x", "amount": 1}, o, SAM)
    chain = {**PR, "steps": [{"id": "up", "label": "Managers", "approvers": [{"chain": 2}]}]}
    r = E.route(chain, {"what": "x", "amount": 1}, o, LEE)
    assert [s["approvers"] for s in r["stages"][0]["branches"][0]] == [[SAM], [DANA]]
    with pytest.raises(E.RouteError, match="Amount is needed"):
        E.clean(PR, {"what": "x"}, set(o["people"]))
    assert E.holds({"any": [{"field": "a", "op": ">", "value": 5}, {"field": "b", "op": "in", "value": [1]}]},
                   {"a": 3, "b": 1})


def _people(conn):
    Acc.sync(conn, C.load(C.DEMO_FILE))
    for e in (DANA, SAM, LEE, PAT, JORDAN, ALEX):
        Acc.set_password(conn, e, PW)
    return S.org(conn, C.load(C.DEMO_FILE))


def _enabled(conn, cfg=PR):
    t = S.type_create(conn, JORDAN, cfg)
    with pytest.raises(PermissionError):
        S.type_enable(conn, Acc.get(conn, JORDAN), t["id"], PW, ROLES)
    return S.type_enable(conn, Acc.get(conn, DANA), t["id"], PW, ROLES)


def _todo(conn, who):
    return S.mine(conn, who)["todo"]


def test_a_purchase_request_through_its_route(conn):
    o = _people(conn)
    t = _enabled(conn)
    assert t["status"] == "enabled" and t["fingerprint"] == E.fingerprint(PR)
    with pytest.raises(Exception, match="start a new version"):
        conn.execute("update form_types set config = '{}' where id = %s", (t["id"],))
    d = S.start(conn, LEE, "purchase_request", {"what": "Press", "amount": 8000, "urgent": "yes",
                                                "lines": [{"item": "PRESS-5T", "qty": 1}]})
    assert d["name"] == "PR-00001"
    S.submit(conn, LEE, d["id"], o, today=TODAY)
    assert [x["step_id"] for x in _todo(conn, SAM)] == ["head"] and _todo(conn, PAT) == []
    assert [x["kind"] for x in S.mine(conn, ALEX)["cc"]] == ["cc"]
    with pytest.raises(S.FormError, match="say why"):
        S.decide(conn, Acc.get(conn, SAM), _todo(conn, SAM)[0]["id"], "reject", today=TODAY)
    S.decide(conn, Acc.get(conn, SAM), _todo(conn, SAM)[0]["id"], "approve", today=TODAY)
    # two branches at once: the buyer and quality
    assert [x["step_id"] for x in _todo(conn, PAT)] == ["buyer"]
    assert [x["step_id"] for x in _todo(conn, JORDAN)] == ["qa"]
    S.decide(conn, Acc.get(conn, PAT), _todo(conn, PAT)[0]["id"], "approve", today=TODAY)
    assert _todo(conn, DANA) == []                                # waits for quality
    # quality sends it back to the department head: Sam decides again
    S.decide(conn, Acc.get(conn, JORDAN), _todo(conn, JORDAN)[0]["id"], "return", note="which press?",
             back_to="head", today=TODAY)
    S.decide(conn, Acc.get(conn, SAM), _todo(conn, SAM)[0]["id"], "approve", today=TODAY)
    # sent back to an earlier step, every step after it is decided again: the buyer too
    assert [x["step_id"] for x in _todo(conn, PAT)] == ["buyer"]
    S.decide(conn, Acc.get(conn, PAT), _todo(conn, PAT)[0]["id"], "approve", today=TODAY)
    S.decide(conn, Acc.get(conn, JORDAN), _todo(conn, JORDAN)[0]["id"], "approve", today=TODAY)
    gm = _todo(conn, DANA)[0]
    with pytest.raises(Exception, match="password"):
        S.decide(conn, Acc.get(conn, DANA), gm["id"], "approve", password="nope", today=TODAY)
    done = S.decide(conn, Acc.get(conn, DANA), gm["id"], "approve", password=PW, today=TODAY)
    assert done["status"] == "approved"
    v = S.view(conn, d["id"])
    assert v["signatures"][0]["meaning"] == "Approved: General manager"
    with pytest.raises(Exception, match="final"):
        conn.execute("update form_docs set values = '{}' where id = %s", (d["id"],))


def test_all_mode_hand_over_add_approver_and_stand_in(conn):
    o = _people(conn)
    cfg = {"code": "contract_review", "label": "Contract review", "numbering": "CR",
           "fields": [{"key": "customer", "label": "Customer", "type": "customer", "required": True}],
           "steps": [{"id": "review", "label": "Review", "mode": "all",
                      "approvers": [{"person": PAT}, {"person": JORDAN}]}]}
    _enabled(conn, cfg)
    # Pat is away: Sam stands in
    S.delegate(conn, PAT, SAM, o, starts_on="2026-12-01", ends_on="2026-12-31")
    d = S.start(conn, ALEX, "contract_review", {"customer": "Bayside Hardware"})
    S.submit(conn, ALEX, d["id"], o, today=TODAY)
    sam = _todo(conn, SAM)[0]
    assert sam["on_behalf_of"] == PAT and _todo(conn, PAT) == []
    S.decide(conn, Acc.get(conn, SAM), sam["id"], "approve", today=TODAY)
    assert S.doc_get(conn, d["id"])["status"] == "in_progress"     # all must approve: Jordan has not
    jt = _todo(conn, JORDAN)[0]
    S.add_approver(conn, JORDAN, jt["id"], [DANA], o, before=False, today=TODAY)
    with pytest.raises(S.FormError, match="not the applicant"):
        S.transfer(conn, JORDAN, jt["id"], ALEX, o)
    S.transfer(conn, JORDAN, jt["id"], LEE, o, note="Lee knows this customer")
    S.decide(conn, Acc.get(conn, LEE), _todo(conn, LEE)[0]["id"], "approve", today=TODAY)
    added = _todo(conn, DANA)
    assert [x["step_id"] for x in added] == ["added_1"]
    assert S.decide(conn, Acc.get(conn, DANA), added[0]["id"], "approve", today=TODAY)["status"] == "approved"
    log = [h["action"] for h in S.view(conn, d["id"])["history"]]
    assert log == ["started", "submitted", "approved", "approver added", "handed over", "approved", "approved"]


def test_returned_rejected_withdrawn(conn):
    o = _people(conn)
    _enabled(conn)
    d = S.start(conn, LEE, "purchase_request", {"what": "Gloves", "amount": 40})
    S.submit(conn, LEE, d["id"], o, today=TODAY)
    S.decide(conn, Acc.get(conn, SAM), _todo(conn, SAM)[0]["id"], "return", note="which size?", today=TODAY)
    assert S.doc_get(conn, d["id"])["status"] == "returned"
    with pytest.raises(PermissionError):
        S.save(conn, SAM, d["id"], {"what": "x"})
    S.save(conn, LEE, d["id"], {"what": "Gloves, size L", "amount": 40})
    S.submit(conn, LEE, d["id"], o, today=TODAY)
    S.decide(conn, Acc.get(conn, SAM), _todo(conn, SAM)[0]["id"], "reject", note="we have stock", today=TODAY)
    assert S.doc_get(conn, d["id"])["status"] == "rejected"
    with pytest.raises(S.FormError, match="rejected"):
        S.withdraw(conn, LEE, d["id"], "no")
    d2 = S.start(conn, LEE, "purchase_request", {"what": "Tape", "amount": 5})
    S.submit(conn, LEE, d2["id"], o, today=TODAY)
    S.withdraw(conn, LEE, d2["id"], "found some")
    assert _todo(conn, SAM) == []


def test_through_the_web_endpoints(db_url):
    from fastapi.testclient import TestClient

    from wqops.hub import db as DB
    from wqops.hub.ai import llm as L
    from wqops.hub.app import create_app

    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    clients = {}
    for who in (DANA, SAM, LEE, JORDAN):
        cl = TestClient(app)
        cl.__enter__()                                   # the first one starts the hub and builds the tables
        if not clients:
            with DB.connect(db_url) as conn:
                _people(conn)
        assert cl.post("/api/login", json={"email": who, "password": PW}).status_code == 200
        clients[who] = cl
    jordan, dana, lee, sam = clients[JORDAN], clients[DANA], clients[LEE], clients[SAM]
    assert lee.post("/api/forms/types", json={"config": PR}).status_code == 403     # Lee may not design forms
    tid = jordan.post("/api/forms/types", json={"config": PR}).json()["id"]
    assert jordan.get(f"/api/forms/types/{tid}").json()["problems"] == []
    assert jordan.post(f"/api/forms/types/{tid}/enable", json={"password": PW}).status_code == 403
    assert dana.post(f"/api/forms/types/{tid}/enable", json={"password": PW}).json()["status"] == "enabled"
    did = lee.post("/api/forms/docs", json={"code": "purchase_request",
                                            "values": {"what": "Gloves", "amount": 40}}).json()["id"]
    assert lee.post(f"/api/forms/docs/{did}/submit").json()["status"] == "in_progress"
    assert dana.get(f"/api/forms/docs/{did}").status_code == 200                      # owner may see every form
    task = sam.get("/api/forms").json()["todo"][0]
    page = sam.post(f"/api/forms/tasks/{task['id']}/decide", json={"action": "approve"}).json()
    assert page["status"] == "in_progress" and page["waiting"][0]["id"] == "buyer"
    assert sam.post(f"/api/forms/tasks/{task['id']}/decide", json={"action": "approve"}).status_code == 409
    assert lee.get("/api/forms").json()["started"][0]["name"] == "PR-00001"


def test_everyone_and_people_who_left():
    o = _org()
    note = {"code": "notice", "label": "Notice", "numbering": "NT",
            "fields": [{"key": "text", "label": "Text", "type": "long_text", "required": True}],
            "steps": [{"id": "ok", "label": "Owner", "approvers": [{"role": "owner"}]}], "cc": [{"everyone": True}]}
    assert E.validate(note, ROLES) == []
    o["people"][PAT]["active"] = False                       # Pat has left: no copy, never an approver
    r = E.route(note, {"text": "Closed on Friday"}, o, LEE)
    assert PAT not in r["cc"] and LEE not in r["cc"] and SAM in r["cc"]
    o["people"][DANA]["active"] = False
    with pytest.raises(E.RouteError, match="no one may approve"):
        E.route(note, {"text": "x"}, o, LEE)


# ---------------------------------------------------------------- the office forms in one step (ADR-0051)

def test_who_approves_when_nobody_is_set():
    o = _org() | {"departments": {}, "fallback": [DANA, SAM]}
    for p in o["people"].values():
        p["reports_to"] = None
    vals = {"what": "Tape", "amount": 5.0}
    who = [s["approvers"] for st in E.route(PR, vals, o, LEE)["stages"] for br in st["branches"] for s in br]
    assert who[0] == [DANA]                                           # no head, no manager: the first one named
    o["people"][LEE]["reports_to"] = ALEX
    assert E.route(PR, vals, o, LEE)["stages"][0]["branches"][0][0]["approvers"] == [ALEX]       # their manager first
    assert E.route(PR, vals, o, DANA)["stages"][0]["branches"][0][0]["approvers"] == [SAM]       # not their own form
    for p in o["people"].values():                                    # nobody buys either: Dana is asked once
        p["roles"] = [r for r in p["roles"] if r != "purchasing"]
    o["people"][LEE]["reports_to"] = None
    r = E.route(PR, vals, o, LEE)
    assert [[s["id"] for br in st["branches"] for s in br] for st in r["stages"]] == [["head"]]
    named = {**PR, "steps": [{"id": "x", "approvers": [{"person": "gone@demo.example"}]}], "cc": []}
    with pytest.raises(E.RouteError):                                 # a named person who left is put right by hand
        E.route(named, vals, o, LEE)
    with pytest.raises(E.RouteError):
        E.route(PR, vals, o | {"fallback": []}, LEE)


def test_office_forms_in_one_step(db_url):
    from fastapi.testclient import TestClient

    from wqops.hub import db as DB
    from wqops.hub.app import create_app

    m = {**C.load(C.DEMO_FILE), "departments": []}
    m["people"] = [{k: v for k, v in p.items() if k not in ("department", "reports_to")} for p in m["people"]]
    app = create_app(None, lambda: (m, "ok"), db_url=db_url)
    cl = {}
    for who in (JORDAN, LEE, DANA):
        cl[who] = TestClient(app)
        cl[who].__enter__()
        if len(cl) == 1:
            with DB.connect(db_url) as conn:
                for p in (JORDAN, LEE, DANA, SAM):
                    Acc.set_password(conn, p, PW)
        assert cl[who].post("/api/login", json={"email": who, "password": PW}).status_code == 200
    j = cl[JORDAN]
    s = j.get("/api/forms/setup?lang=en").json()
    assert not any(t["status"] for t in s["templates"]) and s["approvers"] == []
    assert {t["code"] for t in s["templates"] if not t["usual"]} == {"seal_use", "cash_advance", "document_borrow"}
    codes = [t["code"] for t in s["templates"] if t["usual"]]
    ok = {"codes": codes, "approvers": [DANA, SAM], "password": PW}
    assert cl[LEE].post("/api/forms/setup", json=ok).status_code == 403
    assert j.post("/api/forms/setup", json=ok | {"password": "wrong"}).status_code == 403
    for bad in ({"approvers": [DANA]}, {"approvers": [DANA, "x@y.example"]}, {"codes": ["nope"]}):
        assert j.post("/api/forms/setup", json=ok | bad).status_code == 409
    assert j.get("/api/forms").json()["types"] == []                  # all or nothing
    assert j.post("/api/forms/setup", json=ok).json()["enabled"] == codes
    assert j.post("/api/forms/setup", json=ok).json()["enabled"] == []          # again: nothing twice
    with DB.connect(db_url) as conn:
        n = conn.execute("select count(*) as n from signatures where kind = 'form_type' and email = %s",
                         (JORDAN,)).fetchone()["n"]
        assert n == len(codes)
        o = S.org(conn, m)
        for code in codes:                                            # each one finds its approvers in such a company
            cfg = conn.execute("select config from form_types where code = %s", (code,)).fetchone()["config"]
            vals = {f["key"]: LEE for f in cfg["fields"] if f["type"] == "person"} | {"amount": 10}
            assert E.route(cfg, vals, o, SAM)["stages"], code
    did = cl[LEE].post("/api/forms/docs", json={"code": "leave"}).json()["id"]
    assert cl[LEE].get(f"/api/forms/docs/{did}").status_code == 200
    assert cl[DANA].post("/api/users/manager", json={"email": LEE, "reports_to": JORDAN}).json() == {"ok": True}
    assert cl[DANA].post("/api/users/manager", json={"email": LEE, "reports_to": LEE}).status_code == 400
    assert cl[LEE].post("/api/users/manager", json={"email": LEE, "reports_to": DANA}).status_code == 403
    assert next(u for u in cl[DANA].get("/api/users").json() if u["email"] == LEE)["reports_to"] == JORDAN
    with DB.connect(db_url) as conn:
        assert S.org(conn, m)["people"][LEE]["reports_to"] == JORDAN
        assert S.org(conn, C.load(C.DEMO_FILE))["people"][LEE]["reports_to"] in (JORDAN, SAM, DANA)
