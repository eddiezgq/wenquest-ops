"""MCP server, ADR-0041 step 41b: an AI agent's connection acts for one person; it sees only the tools its scopes
and that person allow; read tools only read; draft tools only propose, and nothing is written until a person
confirms. A scripted client stands in for the model (no model is called, no network).
"""

from fastapi.testclient import TestClient

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.quality import records as Q

DANA, JORDAN, ALEX, PAT = "dana@demo.example", "jordan@demo.example", "alex@demo.example", "pat@demo.example"


def _app(db_url):
    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app)
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.set_password(conn, DANA, "Dana pass 2026x")
    assert c.post("/api/login", json={"email": DANA, "password": "Dana pass 2026x"}).status_code == 200
    return c


def _token(c, name, scopes, acts_for=None):
    r = c.post("/api/integrations/tokens", json={"name": name, "scopes": scopes, "acts_for": acts_for})
    assert r.status_code == 201, r.text
    return r.json()


class Agent:
    def __init__(self, client, token):
        self.c, self.h, self.n = client, {"Authorization": f"Bearer {token}"}, 0

    def rpc(self, method, params=None):
        self.n += 1
        r = self.c.post("/api/mcp", headers=self.h, json={"jsonrpc": "2.0", "id": self.n, "method": method,
                                                          "params": params or {}})
        assert r.status_code == 200, r.text
        return r.json()

    def tools(self):
        return [t["name"] for t in self.rpc("tools/list")["result"]["tools"]]

    def call(self, tool, **args):
        return self.rpc("tools/call", {"name": tool, "arguments": args})


def test_connection_acts_for_one_person(db_url):
    c = _app(db_url)
    j = _token(c, "Claude for Jordan", ["mcp:read", "mcp:draft"], JORDAN)
    assert j["acts_for"] == JORDAN
    assert _token(c, "Line 1", ["events:read"])["acts_for"] is None
    assert _token(c, "Dana's agent", ["mcp:read"])["acts_for"] == DANA            # the person making it
    r = c.post("/api/integrations/tokens", json={"name": "x", "scopes": ["mcp:read"], "acts_for": "nobody@x"})
    assert r.status_code == 409

    agent = Agent(c, j["token"])
    init = agent.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "test", "version": "1"}})["result"]
    assert init["protocolVersion"] == "2025-06-18" and init["capabilities"] == {"tools": {"listChanged": False}}
    assert agent.rpc("initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"] == "2025-06-18"
    n = c.post("/api/mcp", headers=agent.h, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert n.status_code == 202
    assert agent.rpc("ping")["result"] == {}
    assert agent.rpc("resources/list")["error"]["code"] == -32601

    # Jordan (quality): quality reads and drafting a nonconformance; no purchasing, which Jordan may not draft
    tools = agent.tools()
    assert {"list_nonconformances", "get_nonconformance", "trace_lot", "lot_checks",
            "draft_nonconformance"} <= set(tools)
    assert "draft_purchase_order" not in tools
    assert agent.call("draft_purchase_order", supplier="x", items=[{"item_code": "a", "qty": 1}])["error"]["code"] \
        == -32602

    with DB.connect(db_url) as conn:
        n1 = Q.create_ncr(conn, JORDAN, title="Bore oversize", description="12.021", item_code="HSG-LS-U")
    out = agent.call("list_nonconformances")["result"]
    assert not out["isError"] and [x["name"] for x in out["structuredContent"]["nonconformances"]] == [n1["name"]]
    one = agent.call("get_nonconformance", name=n1["name"])["result"]["structuredContent"]
    assert one["title"] == "Bore oversize" and one["containment_balance"] == "none"
    missing = agent.call("get_nonconformance", name="NCR-09999")["result"]
    assert missing["isError"] and "not found" in missing["content"][0]["text"]

    # a draft is only proposed: no report is written until a person confirms it
    d = agent.call("draft_nonconformance", inspection="IQC-00001", item_code="HSG-LS-U", title="Burr at bore",
                   description="seen on 3 of 13")["result"]["structuredContent"]
    assert d["status"] == "pending" and "confirms" in d["note"]
    with DB.connect(db_url) as conn:
        row = conn.execute("select * from erp_drafts where id = %s", (d["draft"],)).fetchone()
        assert (row["source"], row["proposed_by"], row["doctype"]) == ("ai", JORDAN, "Nonconformance Report")
        assert conn.execute("select count(*) as n from ncr_records").fetchone()["n"] == 1
        logged = [r["path"] for r in conn.execute("select path from integration_calls where token_id = %s order by id",
                                                  (j["id"],))]
    assert "/api/mcp tools/call" in logged and "/api/mcp initialize" in logged

    # read-only: no draft tools; a sales person's agent sees no quality data
    ro = Agent(c, _token(c, "Read for Jordan", ["mcp:read"], JORDAN)["token"])
    assert not [t for t in ro.tools() if t.startswith("draft_")]
    sales = Agent(c, _token(c, "Claude for Alex", ["mcp:read", "mcp:draft"], ALEX)["token"])
    assert sales.tools() == ["find_items"]
    buyer = Agent(c, _token(c, "Claude for Pat", ["mcp:draft"], PAT)["token"])
    assert set(buyer.tools()) == {"draft_purchase_order", "draft_material_request"}


def test_who_may_connect(db_url):
    c = _app(db_url)
    assert c.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401
    ev = _token(c, "Line 1", ["events:read"])
    assert c.post("/api/mcp", headers={"Authorization": f"Bearer {ev['token']}"},
                  json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 403
    tok = _token(c, "Claude for Jordan", ["mcp:read"], JORDAN)
    h = {"Authorization": f"Bearer {tok['token']}"}
    bad = c.post("/api/mcp", headers=h, json={"id": 1, "method": "ping"}).json()
    assert bad["error"]["code"] == -32600
    assert c.get("/api/mcp", headers=h).status_code == 405
    c.post(f"/api/integrations/tokens/{tok['id']}/revoke", json={"note": "left"})
    assert c.post("/api/mcp", headers=h, json={"jsonrpc": "2.0", "id": 2, "method": "ping"}).status_code == 401
