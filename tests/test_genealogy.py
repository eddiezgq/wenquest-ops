"""Lot genealogy, step 42b (ADR-0042 §2): moves recorded, forward and backward tracing, the smallest recall set
checked by hand on a fictional genealogy; lots reached only through a typed (not scanned) move are unknown, with
the move named; substitutes only under an approved substitution. Fictional data only.

    R-1 (casting, 100) --issue 60, scanned--> HSG P-1 --split 30--> P-1a --scrap 5
                                                       --split 30--> P-1b --rework (re-bore)--> P-1b-R
                       --issue 40, TYPED----> HSG P-2 --merge 40, scanned--> P-4
    R-2 (casting, 50)  --issue 50, scanned--> HSG P-3 --merge 50, scanned--> P-4
    P-1a --issue 25, scanned--> ASSY A-1  (a housing into an assembly)

Recall from R-1 by hand: certain P-1, P-1a, P-1b, P-1b-R, A-1 (scanned all the way); unknown P-2 (the typed issue)
and P-4 (only reached through P-2). R-2 and P-3 are not in it.
"""

import datetime as dt

import pytest

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub.quality import genealogy as G
from wqops.hub.quality import records as Q

TODAY = dt.date(2026, 12, 13)
PW = "Owner pass 2026"


def _owner(conn) -> dict:
    Acc.sync(conn, C.load(C.DEMO_FILE))
    Acc.set_password(conn, "dana@demo.example", PW)
    return Acc.get(conn, "dana@demo.example")


def _world(conn):
    for kind, fi, fl, ti, tl, q, sc, extra in (
            ("issue", "CAST", "R-1", "HSG", "P-1", 60, True, {}), ("issue", "CAST", "R-1", "HSG", "P-2", 40, False, {}),
            ("issue", "CAST", "R-2", "HSG", "P-3", 50, True, {}), ("split", "HSG", "P-1", "HSG", "P-1a", 30, True, {}),
            ("split", "HSG", "P-1", "HSG", "P-1b", 30, True, {}),
            ("rework", "HSG", "P-1b", "HSG", "P-1b-R", 30, True, {"route": "re-bore 12H7"}),
            ("merge", "HSG", "P-2", "HSG", "P-4", 40, True, {}), ("merge", "HSG", "P-3", "HSG", "P-4", 50, True, {}),
            ("scrap", "HSG", "P-1a", None, None, 5, True, {}), ("issue", "HSG", "P-1a", "ASSY", "A-1", 25, True, {})):
        G.record(conn, "lin@demo.example", {"kind": kind, "from_item": fi, "from_lot": fl, "to_item": ti,
                                            "to_lot": tl, "qty": q, "scanned": sc, **extra}, today=TODAY)


def test_recall_set_by_hand(conn):
    _world(conn)
    r = G.recall(conn, "CAST", "R-1")
    assert [(x["item"], x["lot"]) for x in r["certain"]] == [("ASSY", "A-1"), ("HSG", "P-1"), ("HSG", "P-1a"),
                                                             ("HSG", "P-1b"), ("HSG", "P-1b-R")]
    assert [(x["item"], x["lot"]) for x in r["unknown"]] == [("HSG", "P-2"), ("HSG", "P-4")]
    assert all("issue CAST R-1 → HSG P-2 was typed, not scanned" in x["why"] for x in r["unknown"])
    by = {x["key"]: x for x in r["certain"] + r["unknown"]}
    assert by["p-1"] == {**by["p-1"], "in": 60, "out": 60, "rest": 0}        # split 30 + 30
    assert by["p-1a"]["in"] == 30 and by["p-1a"]["out"] == 30 and by["p-1a"]["rest"] == 0   # 25 issued + 5 scrap
    assert by["p-4"]["in"] == 90                                             # 40 + 50 merged
    assert r["suspect"]["out"] == 100 and r["suspect"]["rest"] is None       # no released incoming inspection here
    # backward from the merged lot: both castings, R-1 only through the typed issue
    b = G.trace(conn, "HSG", "P-4", "backward")
    assert [(x["item"], x["lot"]) for x in b["certain"]] == [("CAST", "R-2"), ("HSG", "P-2"), ("HSG", "P-3")]
    assert [(x["item"], x["lot"]) for x in b["unknown"]] == [("CAST", "R-1")]
    # R-2 is suspect: P-3, P-4 only
    assert [x["lot"] for x in G.recall(conn, "CAST", "R-2")["certain"]] == ["P-3", "P-4"]


def test_moves_are_checked_and_kept(conn):
    def rec(**d):
        return G.record(conn, "x@demo.example", {"scanned": True, "qty": 1, **d}, today=TODAY)

    with pytest.raises(G.LotError, match="one of"):
        rec(kind="teleport", from_item="A", from_lot="1", to_item="A", to_lot="2")
    with pytest.raises(G.LotError, match="keeps the item"):
        rec(kind="split", from_item="A", from_lot="1", to_item="B", to_lot="2")
    with pytest.raises(G.LotError, match="into itself"):
        rec(kind="merge", from_item="A", from_lot="L1", to_item="A", to_lot=" l1 ")
    with pytest.raises(G.LotError, match="route"):
        rec(kind="rework", from_item="A", from_lot="1", to_item="A", to_lot="1-R")
    with pytest.raises(G.LotError, match="above 0"):
        rec(kind="scrap", from_item="A", from_lot="1", qty=0)
    m = rec(kind="scrap", from_item="A", from_lot="1", to_item="X", to_lot="Y")
    assert m["to_lot"] is None
    with pytest.raises(Exception, match="append"):
        conn.execute("update lot_moves set qty = 2 where id = %s", (m["id"],))
    conn.rollback() if conn.info.transaction_status else None


def test_substitute_only_when_approved(conn):
    owner = _owner(conn)
    mv = {"kind": "substitute", "from_item": "BRG-6201-ZZ", "from_lot": "B-9", "to_item": "HSG", "to_lot": "P-7",
          "qty": 2, "scanned": True}
    with pytest.raises(G.LotError, match="approved substitution"):
        G.record(conn, owner["email"], mv, today=TODAY)
    with pytest.raises(Q.SignatureError):
        G.approve_substitute(conn, owner, {"item_code": "BRG-6201-2RS", "substitute": "BRG-6201-ZZ",
                                           "reason": "2RS out of stock"}, "wrong")
    s = G.approve_substitute(conn, owner, {"item_code": "BRG-6201-2RS", "substitute": "BRG-6201-ZZ",
                                           "for_item": "HSG", "reason": "2RS out of stock",
                                           "valid_until": "2026-12-31"}, PW)
    assert G.record(conn, owner["email"], {**mv, "substitute_id": s["id"]}, today=TODAY)["substitute_id"] == s["id"]
    with pytest.raises(G.LotError, match="only in HSG"):
        G.record(conn, owner["email"], {**mv, "to_item": "ASSY", "substitute_id": s["id"]}, today=TODAY)
    with pytest.raises(G.LotError, match="no longer valid"):
        G.record(conn, owner["email"], {**mv, "substitute_id": s["id"]}, today=dt.date(2027, 1, 2))
    assert Q.signatures(conn, "substitute", s["id"])[0]["email"] == owner["email"]


def test_the_api(db_url):
    from fastapi.testclient import TestClient

    from wqops.hub import db as DB
    from wqops.hub.ai import llm as L
    from wqops.hub.app import create_app

    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        _owner(conn)
    assert c.post("/api/login", json={"email": "dana@demo.example", "password": PW}).status_code == 200
    r = c.post("/api/lots/moves", json={"kind": "issue", "from_item": "CAST", "from_lot": "R-1", "to_item": "HSG",
                                        "to_lot": "P-1", "qty": 60, "scanned": True})
    assert r.status_code == 201, r.text
    assert c.post("/api/lots/moves", json={"kind": "split", "from_item": "CAST", "from_lot": "R-1", "to_item": "HSG",
                                           "to_lot": "P-9", "qty": 1}).status_code == 409
    rc = c.get("/api/lots/recall", params={"item": "CAST", "lot": "R-1"}).json()
    assert [x["lot"] for x in rc["certain"]] == ["P-1"]
    assert c.get("/api/lots/trace", params={"item": "HSG", "lot": "P-1", "direction": "backward"}).json()[
        "certain"][0]["item"] == "CAST"
    assert c.get("/api/lots", params={"item": "HSG", "lot": "p-1"}).json()["moves"][0]["qty"] == 60
    s = c.post("/api/lots/substitutes", json={"item_code": "A", "substitute": "B", "reason": "r", "password": PW})
    assert s.status_code == 201
