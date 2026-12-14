"""QuickBooks Online sync, ADR-0035. A simulated QuickBooks (the API's reply shapes) instead of the network: connect
through OAuth, tokens kept encrypted and refreshed, customers / vendors / items in (page by page; QuickBooks wins a
conflict and it is recorded), invoices and bills out only when the owner sends them and only when everything is
matched, payment status back. The companies, people and documents are fictional.
"""

import datetime as dt
import json
import urllib.parse

import httpx
import pytest

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import drafts as D
from wqops.hub import masterdata as MD
from wqops.hub import qbo as QB
from wqops.hub import qbo_sync as QS
from wqops.hub import sync as Y

DANA, SAM = "dana@demo.example", "sam@demo.example"
ENV = {"WQO_QBO_CLIENT_ID": "test-client", "WQO_QBO_CLIENT_SECRET": "test-secret-not-real",
       "WQO_QBO_ENV": "sandbox", "WQO_PUBLIC_URL": "https://ops.demo.example"}


class FakeQbo:
    """Enough of QuickBooks Online for the sync: tokens, query, create invoice / bill, read them back."""

    def __init__(self):
        self.records = {
            "Customer": [{"Id": "1", "DisplayName": "Bayside Hardware", "SyncToken": "0"},
                         {"Id": "2", "DisplayName": "Gulf Marine Supply", "CompanyName": "Gulf Marine Supply LLC",
                          "SyncToken": "3"}],
            "Vendor": [{"Id": "30", "DisplayName": "Coastal Fasteners", "SyncToken": "1"}],
            "Item": [{"Id": "40", "Name": "M8 bolt", "Sku": "M8-BOLT", "SyncToken": "0"},
                     {"Id": "41", "Name": "Housing", "Sku": "HSG-LS-U", "SyncToken": "0"},
                     {"Id": "42", "Name": "Gasket", "Sku": "GSK-20", "SyncToken": "0"}]}
        self.made, self.calls, self.n, self.fail_next = {}, [], 0, 0
        self.tokens = []

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.calls.append((req.method, req.url.path))
        if req.url.host == "oauth.platform.intuit.com":
            form = dict(urllib.parse.parse_qsl(req.content.decode()))
            assert req.headers["authorization"].startswith("Basic ")
            self.n += 1
            self.tokens.append(form)
            return httpx.Response(200, json={"access_token": f"access-{self.n}", "refresh_token": f"refresh-{self.n}",
                                             "expires_in": 3600, "x_refresh_token_expires_in": 8726400})
        if req.url.host == "developer.api.intuit.com":                  # revoking on disconnect
            self.revoked = json.loads(req.content)["token"]
            return httpx.Response(200)
        assert req.url.host == "sandbox-quickbooks.api.intuit.com" and req.url.params["minorversion"] == "75"
        assert req.headers["authorization"].startswith("Bearer access-")
        path = req.url.path.split("/v3/company/9130/")[1]
        if path == "query":
            q = req.url.params["query"].split()
            entity, start, size = q[3], int(q[q.index("startposition") + 1]), int(q[q.index("maxresults") + 1])
            got = self.records[entity][start - 1:start - 1 + size]
            return httpx.Response(200, json={"QueryResponse": {entity: got, "startPosition": start,
                                                               "maxResults": len(got)}})
        if req.method == "POST":
            if self.fail_next:
                self.fail_next -= 1
                return httpx.Response(500, json={"Fault": {"Error": [{"Message": "Service unavailable",
                                                                      "Detail": "try later"}]}})
            body, entity = json.loads(req.content), path.capitalize()
            rid = str(100 + len(self.made))
            total = sum(x["Amount"] for x in body["Line"])
            self.made[rid] = {"Id": rid, **body, "TotalAmt": total, "Balance": total}
            return httpx.Response(200, json={entity: self.made[rid]})
        entity, rid = path.split("/")
        return httpx.Response(200, json={entity.capitalize(): self.made[rid]})


@pytest.fixture
def qbo(conn, monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    Acc.sync(conn, C.load(C.DEMO_FILE))
    fake = FakeQbo()
    cfg = QB.settings()
    return conn, fake, cfg, QB.Client(cfg, transport=httpx.MockTransport(fake.handle))


def _connect(conn, fake, cfg, client):
    url = QS.start(conn, Acc.get(conn, DANA), cfg)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert url.startswith(QB.AUTHORIZE) and q["scope"] == QB.SCOPE
    assert q["redirect_uri"] == "https://ops.demo.example/auth/quickbooks/callback"
    return QS.finish(conn, cfg, client, state=q["state"], code="auth-code", realm="9130")


def test_connect_tokens_sealed_and_refreshed(qbo):
    conn, fake, cfg, client = qbo
    with pytest.raises(PermissionError):
        QS.start(conn, Acc.get(conn, SAM), cfg)                      # only the owner connects
    with pytest.raises(QS.SyncError, match="expired or was not started here"):
        QS.finish(conn, cfg, client, state="made-up", code="x", realm="9130")
    assert _connect(conn, fake, cfg, client)["realm_id"] == "9130"
    row = conn.execute("select tokens from qbo_connection").fetchone()
    assert "access-1" not in row["tokens"] and "refresh-1" not in row["tokens"]      # stored encrypted
    assert QB.unseal(cfg, row["tokens"])["refresh_token"] == "refresh-1"
    with pytest.raises(QB.QboError, match="connect again"):
        QB.unseal({**cfg, "secret": "another"}, row["tokens"])
    # within the hour the access token is used as it is; after it, refreshed and the rotated refresh token kept
    assert QS.access(conn, cfg, client)[1] == "access-1"
    later = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=58)
    assert QS.access(conn, cfg, client, now=later)[1] == "access-2"
    assert fake.tokens[-1] == {"grant_type": "refresh_token", "refresh_token": "refresh-1"}
    assert QB.unseal(cfg, conn.execute("select tokens from qbo_connection").fetchone()["tokens"])["refresh_token"] \
        == "refresh-2"


def test_import_without_erpnext_and_quickbooks_wins(qbo, monkeypatch):
    conn, fake, cfg, client = qbo
    monkeypatch.setenv("WQO_INSTALL", "quality")
    monkeypatch.setattr(QB, "PAGE", 2)                               # three items come in two pages
    _connect(conn, fake, cfg, client)
    out = QS.import_records(conn, Acc.get(conn, DANA), cfg, client)
    assert (out["created"], out["drafts"], out["conflicts"]) == (6, 0, 0)
    assert {x["code"] for x in MD.listing(conn, "Item")} == {"M8-BOLT", "HSG-LS-U", "GSK-20"}
    assert next(x for x in MD.listing(conn, "Customer") if x["code"] == "Gulf Marine Supply")["name"] == \
        "Gulf Marine Supply LLC"
    # changed here and in QuickBooks: QuickBooks wins, the difference is recorded
    MD.save(conn, "Customer", [{"code": "Bayside Hardware", "name": "Bayside Hardware Inc"}], SAM)
    fake.records["Customer"][0]["CompanyName"] = "Bayside Hardware Co"
    out = QS.import_records(conn, Acc.get(conn, DANA), cfg, client)
    assert out["conflicts"] == 1 and out["updated"] == 1
    assert next(x for x in MD.listing(conn, "Customer") if x["code"] == "Bayside Hardware")["name"] == \
        "Bayside Hardware Co"
    c = conn.execute("select * from qbo_conflicts").fetchone()
    assert (c["local_value"], c["qbo_value"], c["note"]) == ("Bayside Hardware Inc", "Bayside Hardware Co",
                                                             "QuickBooks wins")


def _invoice(conn, doctype, name, party, items, total):
    field = "customer" if doctype == "Sales Invoice" else "supplier"
    Y.record(conn, None, doctype, {"name": name, "docstatus": 1, "modified": "2026-12-10 09:00:00", field: party,
                                   "posting_date": "2026-12-10", "due_date": "2027-01-09", "grand_total": total,
                                   "items": items})


def test_with_erpnext_drafts_push_and_payments(qbo):
    conn, fake, cfg, client = qbo
    Y.record(conn, None, "Item", {"name": "M8-BOLT", "item_name": "M8 bolt", "modified": "2026-12-01"})
    _connect(conn, fake, cfg, client)
    dana = Acc.get(conn, DANA)
    out = QS.import_records(conn, dana, cfg, client)
    assert out["drafts"] == 5 and out["created"] == 0               # ERPNext has M8-BOLT; the rest are drafts
    assert {(d["doctype"], d["status"]) for d in D.visible(conn, dana)} == {
        ("Customer", "pending"), ("Supplier", "pending"), ("Item", "pending")}
    _invoice(conn, "Sales Invoice", "ACC-SINV-0001", "Bayside Hardware",
             [{"item_code": "M8-BOLT", "qty": 100, "rate": 0.5, "amount": 50.0},
              {"item_code": "HSG-LS-U", "qty": 2, "rate": 25.0, "amount": 50.0}], 100.0)
    _invoice(conn, "Sales Invoice", "ACC-SINV-0002", "Bayside Hardware",
             [{"item_code": "NOT-IN-QBO", "qty": 1, "rate": 9.0, "amount": 9.0}], 9.0)
    _invoice(conn, "Purchase Invoice", "ACC-PINV-0001", "Coastal Fasteners",
             [{"item_code": "M8-BOLT", "qty": 1000, "rate": 0.2, "amount": 200.0}], 200.0)
    waiting = {x["name"]: x for x in QS.to_push(conn)}
    assert waiting["ACC-SINV-0002"]["missing"] == ["item NOT-IN-QBO is not in QuickBooks"]
    with pytest.raises(PermissionError):
        QS.disconnect(conn, Acc.get(conn, SAM), cfg, client)
    fake.fail_next = 1                                                  # the bill fails once, then goes on retry
    before = len(fake.calls)
    res = QS.push(conn, dana, cfg, client, [{"doctype": "Sales Invoice", "name": "ACC-SINV-0002"},
                                             {"doctype": "Purchase Invoice", "name": "ACC-PINV-0001"},
                                             {"doctype": "Sales Invoice", "name": "ACC-SINV-0001"}])
    assert [(r["name"], r["ok"]) for r in res] == [("ACC-SINV-0002", False), ("ACC-PINV-0001", False),
                                                   ("ACC-SINV-0001", True)]
    assert "NOT-IN-QBO" in res[0]["error"] and "Service unavailable" in res[1]["error"]
    assert len(fake.calls) - before == 2                                # the unmatched invoice never left
    inv = fake.made[res[2]["qbo_id"]]
    assert inv["CustomerRef"] == {"value": "1"} and inv["DocNumber"] == "ACC-SINV-0001" and inv["TotalAmt"] == 100
    assert [x["SalesItemLineDetail"]["ItemRef"]["value"] for x in inv["Line"]] == ["40", "41"]
    assert QS.push(conn, dana, cfg, client, [{"doctype": "Purchase Invoice", "name": "ACC-PINV-0001"}])[0]["ok"]
    assert QS.push(conn, dana, cfg, client, [{"doctype": "Sales Invoice", "name": "ACC-SINV-0001"}])[0]["error"] \
        == "already in QuickBooks"
    # payments: half the invoice paid; the bill's total changed in QuickBooks (a conflict, QuickBooks wins)
    fake.made[res[2]["qbo_id"]]["Balance"] = 50
    bill = next(r for r in fake.made.values() if "VendorRef" in r)
    bill.update(TotalAmt=210, Balance=0)
    assert QS.payments(conn, cfg, client) == 2
    st = {r["name"]: r for r in QS.view(conn)["pushed"]}
    assert st["ACC-SINV-0001"]["pay_status"] == "partly paid" and st["ACC-PINV-0001"]["pay_status"] == "paid"
    assert conn.execute("select local_value, qbo_value from qbo_conflicts where field = 'total'").fetchone() == \
        {"local_value": "200.0", "qbo_value": "210.0"}
    assert [r["action"] for r in QS.view(conn)["log"]][:2] == ["payments", "push Purchase Invoice"]


def test_quickbooks_endpoints(db_url, monkeypatch):
    from fastapi.testclient import TestClient

    from wqops.hub import db as DB
    from wqops.hub import qbo_api as QBA
    from wqops.hub.ai import llm as L
    from wqops.hub.app import create_app

    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    fake = FakeQbo()
    monkeypatch.setattr(QBA, "TRANSPORT", httpx.MockTransport(fake.handle))
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    dana, sam = TestClient(app), TestClient(app)
    dana.__enter__()
    sam.__enter__()
    with DB.connect(db_url) as conn:
        for e in (DANA, SAM):
            Acc.set_password(conn, e, "Pass word 2026x")
    assert dana.post("/api/login", json={"email": DANA, "password": "Pass word 2026x"}).status_code == 200
    assert sam.post("/api/login", json={"email": SAM, "password": "Pass word 2026x"}).status_code == 200
    assert sam.get("/api/quickbooks").status_code == 403
    page = dana.get("/api/quickbooks").json()
    assert (page["configured"], page["connected"], page["is_owner"]) == (True, False, True)
    url = dana.post("/api/quickbooks/connect").json()["url"]
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["state"]
    r = dana.get("/auth/quickbooks/callback", params={"code": "c", "state": state, "realmId": "9130"},
                 follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/integrations?quickbooks=connected"
    assert dana.get("/api/quickbooks").json()["connected"] is True
    bad = dana.get("/auth/quickbooks/callback", params={"code": "c", "state": state, "realmId": "9130"},
                   follow_redirects=False)                               # a state is used once
    assert "expired" in urllib.parse.unquote(bad.headers["location"])
    assert dana.post("/api/quickbooks/push", json={"items": []}).status_code == 422
    assert dana.post("/api/quickbooks/disconnect").json()["connected"] is False
    assert fake.revoked == "refresh-1"
