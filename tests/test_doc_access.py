"""Documents only some people open (ADR-0055). Fictional data only."""

import re

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_doc_control import DANA, JORDAN, LEE, PW, SAM, files_dir, u, world  # noqa: F401
from tests.test_doc_sets import add
from tests.test_documents import DEMO
from wqops.hub.app import create_app
from wqops.hub.docs import access as ACC
from wqops.hub.docs import control as CTL
from wqops.hub.docs import library as LIB

RULE = {"shape": "*-C05", "label": "Suppliers", "roles": ["quality"], "people": [SAM], "reason": "supplier terms"}


def test_who_opens_what(world):  # noqa: F811
    five, two = add(world, "SP-CL-C05", "05: Suppliers"), add(world, "SP-CL-C02", "02: Drawings")
    five, two = LIB.get(world, five["id"]), LIB.get(world, two["id"])
    assert ACC.may_open(world, u(world, LEE), five)                              # no rule: everyone, as before
    r = ACC.add(world, JORDAN, RULE)
    assert [ACC.may_open(world, u(world, e), five) for e in (DANA, JORDAN, SAM, LEE)] == [True, True, True, False]
    assert ACC.may_open(world, u(world, LEE), two)
    fresh = {"id": 0, "number": None, "original_name": "SP-CL-C05.01 Clamps_Ch 5.pdf"}       # just imported
    assert not ACC.may_open(world, u(world, LEE), fresh)
    assert ACC.may_open(world, u(world, LEE), fresh | {"original_name": "SP-CL-C06.01 Clamps.pdf"})
    ACC.add(world, JORDAN, RULE | {"shape": "SP-*", "roles": ["warehouse"], "people": []})   # under both: needs both
    assert not ACC.may_open(world, u(world, SAM), five) and not ACC.may_open(world, u(world, LEE), five)
    world.execute("insert into doc_training (document_id, email, due) values (%s, %s, '2026-12-31')", (five["id"], LEE))
    assert ACC.may_open(world, u(world, LEE), five)                              # asked to read it
    ACC.end(world, JORDAN, r["id"], "no longer secret")
    with pytest.raises(KeyError):
        ACC.end(world, JORDAN, r["id"], "again")
    with pytest.raises(psycopg.errors.RaiseException, match="is fixed"):
        world.execute("update doc_access set roles = '{sales}'")
    with pytest.raises(psycopg.errors.RaiseException, match="kept"):
        world.execute("delete from doc_access")
    for bad in ({"shape": "*"}, {"roles": ["boss"]}, {"people": ["x@y.example"]}, {"roles": [], "people": []},
                {"reason": " "}):
        with pytest.raises(CTL.ControlError):
            ACC.add(world, JORDAN, RULE | bad)


def test_every_way_to_a_document_is_closed(db_url, world):  # noqa: F811
    doc = add(world, "SP-CL-C05", "05: Suppliers and zebrafish")
    world.execute("update documents set summary = 'who supplies the zebrafish' where id = %s", (doc["id"],))
    add(world, "SP-CL-C02", "02: Drawings")
    ACC.add(world, JORDAN, RULE)
    app = create_app({}, lambda: (DEMO, "ok"), db_url=db_url)
    c = TestClient(app)
    c.post("/api/login", json={"email": LEE, "password": PW})
    n = 0
    for r in app.routes:                                          # each one, also those added later
        if re.match(r"/api/docs/\{\w+\}", getattr(r, "path", "")):
            for method in r.methods - {"HEAD", "OPTIONS"}:
                path = re.sub(r"\{\w+\}", str(doc["id"]), r.path)
                got = c.request(method, path, json={} if method != "GET" else None)
                assert got.status_code == 403, (method, r.path, got.status_code)
                n += 1
    assert n >= 15
    assert c.get(f"/api/ledgers?document_id={doc['id']}").status_code == 403
    assert c.post("/api/ledgers", json={"document_id": doc["id"]}).status_code == 403
    rows = {x["number"]: x for x in c.get("/api/docs?status=all").json()}
    assert rows["SP-CL-C05"]["closed"] and rows["SP-CL-C05"]["summary"] is None and rows["SP-CL-C05"]["evidence"] == {}
    assert "closed" not in rows["SP-CL-C02"]
    assert c.get("/api/docs?status=all&q=zebrafish").json() == []                 # a word that stands only inside it
    assert [x["snippet"] for x in c.get("/api/docs?status=all&q=SP-CL-C05").json()] == [None]
    assert c.post("/api/doc-access", json=RULE).status_code == 403
    c.post("/api/login", json={"email": JORDAN, "password": PW})
    for path in ("", "/file"):
        assert c.get(f"/api/docs/{doc['id']}{path}").status_code == 200
    assert len(c.get("/api/docs?status=all&q=zebrafish").json()) == 1
    v = c.post("/api/doc-access", json=RULE | {"shape": "*-C11"}).json()
    assert [r["shape"] for r in v["rules"]] == ["*-C05", "*-C11"]
    assert c.post(f"/api/doc-access/{v['rules'][1]['id']}/end", json={"reason": ""}).status_code == 409
    v = c.post(f"/api/doc-access/{v['rules'][1]['id']}/end", json={"reason": "not needed"}).json()
    assert v["rules"][-1]["ended_by"] == JORDAN
