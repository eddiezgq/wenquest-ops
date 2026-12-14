"""Event webhooks and the integration centre, ADR-0041 step 41a. The receiver is a local stand-in (no network):
signatures, order, retries with growing waits, giving up, replay, and the published interface description.
"""

import datetime as dt
import json

import pytest
from fastapi.testclient import TestClient

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub import webhooks as WH
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import records as Q

DANA, ALEX = "dana@demo.example", "alex@demo.example"
T0 = dt.datetime(2026, 12, 13, 12, 0, tzinfo=dt.UTC)


class Receiver:
    """Answers with the statuses given, in turn (then 200), and keeps what it got."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.got = []

    def __call__(self, url, body, headers):
        self.got.append((url, body, headers))
        a = self.answers.pop(0) if self.answers else 200
        if isinstance(a, Exception):
            raise a
        return a


def test_signature():
    body = b'{"id": 1}'
    h = WH.sign("whsec_x", body, 1_700_000_000)
    assert WH.verify("whsec_x", body, h, now=1_700_000_100)
    assert not WH.verify("whsec_x", b'{"id": 2}', h, now=1_700_000_100)        # body changed
    assert not WH.verify("whsec_y", body, h, now=1_700_000_100)                 # another secret
    assert not WH.verify("whsec_x", body, h, now=1_700_000_400)                 # too old: a replayed capture
    assert not WH.verify("whsec_x", body, "nonsense")


def _ncr(conn, title):
    return Q.create_ncr(conn, DANA, title=title, description="x")


def test_delivery_order_retries_and_replay(conn):
    Acc.sync(conn, C.load(C.DEMO_FILE))
    _ncr(conn, "before the receiver")                                         # history is not sent
    with pytest.raises(WH.WebhookError, match="https://"):
        WH.register(conn, DANA, name="MES", url="ftp://mes.local/hook")
    with pytest.raises(WH.WebhookError, match="https://"):
        WH.register(conn, DANA, name="MES", url="https://user:pw@mes.local/hook")
    w, secret = WH.register(conn, DANA, name="MES", url="https://mes.local/hook", kinds=["ncr."])
    assert secret.startswith("whsec_") and "secret" not in WH.listing(conn)[0]
    with pytest.raises(WH.WebhookError, match="already called"):
        WH.register(conn, DANA, name="mes", url="https://x.local")
    a, b = _ncr(conn, "first"), _ncr(conn, "second")
    assert WH.enqueue(conn) == 2 and WH.enqueue(conn) == 0

    # the first call fails: the second event waits behind it
    r = Receiver(500)
    assert WH.deliver_due(conn, r, T0) == {"delivered": 0, "failed": 1}
    assert len(r.got) == 1
    url, body, headers = r.got[0]
    assert url == "https://mes.local/hook" and WH.verify(secret, body, headers["X-WQO-Signature"],
                                                         now=int(T0.timestamp()))
    ev = json.loads(body)
    assert ev["kind"] == "ncr.opened" and ev["ref"] == {"kind": "ncr", "id": a["id"], "name": a["name"]}
    assert WH.deliver_due(conn, r, T0 + dt.timedelta(seconds=59)) == {"delivered": 0, "failed": 0}   # waits 1 min
    assert WH.deliver_due(conn, r, T0 + dt.timedelta(seconds=60)) == {"delivered": 2, "failed": 0}   # in order
    assert [json.loads(x[1])["ref"]["name"] for x in r.got[1:]] == [a["name"], b["name"]]

    # a receiver that never answers: retried after 1 min, 5 min, 30 min, 2 h, 6 h, then given up; the next one goes
    c = _ncr(conn, "third")
    d = _ncr(conn, "fourth")
    WH.enqueue(conn)
    down = Receiver(*[ConnectionError("refused")] * 6)
    t = T0 + dt.timedelta(hours=1)
    for wait in (0, *WH.RETRY_AFTER):
        t += dt.timedelta(seconds=wait)
        WH.deliver_due(conn, down, t)
    assert len(down.got) == 7                              # six failures on "third", then "fourth" delivered
    q = {x["event_id"]: x for x in conn.execute("select q.*, e.ref_id from webhook_queue q join hub_events e "
                                                "on e.id = q.event_id").fetchall()}
    third = next(x for x in q.values() if x["ref_id"] == c["id"])
    assert third["state"] == "gave_up" and third["attempts"] == 6 and "refused" in third["last_error"]
    assert next(x for x in q.values() if x["ref_id"] == d["id"])["state"] == "delivered"
    assert len(WH.attempts(conn, w["id"])) == 1 + 2 + 7

    # replay from "third" on sends both again, in order
    first = third["event_id"]
    assert WH.replay(conn, DANA, w["id"], first) == 2
    again = Receiver()
    assert WH.deliver_due(conn, again, t) == {"delivered": 2, "failed": 0}
    assert [json.loads(x[1])["ref"]["id"] for x in again.got] == [c["id"], d["id"]]

    # paused: nothing goes; revoked: kept, cannot be turned on
    WH.set_active(conn, DANA, w["id"], False)
    _ncr(conn, "fifth")
    assert WH.enqueue(conn) == 0 and WH.deliver_due(conn, Receiver(), t) == {"delivered": 0, "failed": 0}
    WH.revoke(conn, DANA, w["id"], "MES replaced")
    with pytest.raises(WH.WebhookError, match="revoked"):
        WH.set_active(conn, DANA, w["id"], True)
    with pytest.raises(Exception, match="webhooks are kept"):
        conn.execute("delete from webhooks")


def test_kinds_filter(conn):
    assert WH._wants([], "ncr.opened")
    assert WH._wants(["ncr."], "ncr.opened") and not WH._wants(["ncr."], "incoming_lot.released")
    assert WH._wants(["incoming_lot.released"], "incoming_lot.released")
    assert not WH._wants(["incoming_lot.released"], "incoming_lot.rejected")
    with pytest.raises(WH.WebhookError, match="event kind"):
        WH.register(conn, DANA, name="x", url="https://x.local", kinds=["ncr.*"])


def test_centre_and_interface_description(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.set_password(conn, DANA, "Dana pass 2026x")
        Acc.set_password(conn, ALEX, "Alex pass 2026x")
    doc = c.get("/api/integration/v1/openapi.json").json()                 # public, no token
    assert doc["paths"] and all(p.startswith("/api/integration/v1/") for p in doc["paths"])
    assert "/api/integration/v1/events" in doc["paths"] and doc["components"]["securitySchemes"]["token"]
    assert c.post("/api/login", json={"email": ALEX, "password": "Alex pass 2026x"}).status_code == 200
    assert c.get("/api/integrations/center").status_code == 403
    c.post("/api/logout")
    assert c.post("/api/login", json={"email": DANA, "password": "Dana pass 2026x"}).status_code == 200
    r = c.post("/api/integrations/webhooks", json={"name": "MES", "url": "https://mes.local/hook"})
    assert r.status_code == 201 and r.json()["secret"].startswith("whsec_")
    t = c.post("/api/integrations/tokens", json={"name": "Line 1", "scopes": ["events:read"]}).json()
    assert c.get("/api/integration/v1/whoami", headers={"Authorization": f"Bearer {t['token']}"}).status_code == 200
    v = c.get("/api/integrations/center").json()
    assert [w["name"] for w in v["webhooks"]] == ["MES"] and "secret" not in v["webhooks"][0]
    tok = next(x for x in v["tokens"] if x["name"] == "Line 1")
    assert tok["calls_7d"] == 1 and tok["errors_7d"] == 0
    assert c.post(f"/api/integrations/webhooks/{v['webhooks'][0]['id']}/replay", json={"from_event": "x"}
                  ).status_code == 400


def test_example_receiver_agrees(monkeypatch):
    """docs/examples/webhook_receiver.py checks a signature the way WenQuest Ops makes it."""
    import importlib.util
    import pathlib
    import time

    monkeypatch.setenv("WQO_WEBHOOK_SECRET", "whsec_example")
    path = pathlib.Path(__file__).parent.parent / "docs" / "examples" / "webhook_receiver.py"
    spec = importlib.util.spec_from_file_location("webhook_receiver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    body = b'{"id": 7}'
    good = WH.sign("whsec_example", body, int(time.time()))
    assert mod.signed(body, good) and not mod.signed(body + b" ", good)
    assert not mod.signed(body, WH.sign("whsec_example", body, int(time.time()) - 600))
