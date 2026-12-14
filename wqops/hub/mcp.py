"""MCP server (Model Context Protocol), ADR-0041 step 41b.

A company's AI agent (Claude, or any MCP client) connects to ``POST /api/mcp`` with an access token made in the
integration centre. The token acts for one person and carries the scopes ``mcp:read`` (look things up) and / or
``mcp:draft`` (draft). The tools an agent sees are those its scopes allow and the person may use; nothing else is
listed or callable.

- Read tools only read.
- Draft tools put a draft in that person's drafts, marked as from AI. A person confirms it on the Drafts page; only
  then is anything written (a Draft document in ERPNext, or a nonconformance report here). No tool writes records,
  sends messages or signs.

Transport: Streamable HTTP, answering each JSON-RPC request with one JSON response (no streaming needed). Every call
is logged like any machine call. This module only turns requests into answers; it calls no model.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

import wqops
from wqops.hub import accounts as Acc
from wqops.hub import drafts as D
from wqops.hub import modules as MOD
from wqops.hub import permissions as P
from wqops.i18n import say

VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
INSTRUCTIONS = ("WenQuest Ops quality and operations data of one company. Read tools look things up as the person "
                "this connection acts for may. Draft tools only propose: a person confirms each draft before anything "
                "is written. Quote record names (NCR-00012, IQC-00005) so people can find them.")


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    scope: str                  # mcp:read or mcp:draft
    permission: str             # what the person must be allowed
    run: Callable               # (conn, user, args) -> json-able
    module: str = "quality"     # the module that must be installed


def _iso(v):
    if isinstance(v, dict):
        return {k: _iso(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_iso(x) for x in v]
    return v.isoformat() if hasattr(v, "isoformat") else (float(v) if type(v).__name__ == "Decimal" else v)


def _str(args: dict, key: str, required: bool = True) -> str | None:
    v = args.get(key)
    if v in (None, "") and not required:
        return None
    if not isinstance(v, str) or not v.strip():
        raise ToolError(say("{key} is needed", key=key))
    return v.strip()


def _limit(args: dict) -> int:
    try:
        return max(1, min(int(args.get("limit") or 20), 100))
    except (TypeError, ValueError) as exc:
        raise ToolError(say("limit is a number from 1 to 100")) from exc


class ToolError(ValueError):
    pass


# ---------------------------------------------------------------- read tools

def _ncrs(conn, user, args):
    status = args.get("status") or "open"
    if status not in ("open", "closed", "all"):
        raise ToolError(say("status is open, closed or all"))
    where = {"open": "where status not in ('closed', 'cancelled')", "closed": "where status = 'closed'",
             "all": ""}[status]
    q = (args.get("item_code") or "").strip()
    sql = f"select name, title, status, severity, item_code, supplier, quantity, owner, created_at from ncr_records {where}"  # noqa: S608,E501
    params: list = []
    if q:
        sql += (" and" if where else " where") + " item_code = %s"
        params.append(q)
    rows = conn.execute(sql + " order by id desc limit %s", [*params, _limit(args)]).fetchall()
    return {"nonconformances": _iso([dict(r) for r in rows])}


def _ncr(conn, user, args):
    name = _str(args, "name")
    r = conn.execute("select * from ncr_records where name = %s", (name,)).fetchone()
    if r is None:
        raise ToolError(say("{name} is not found", name=name))
    e = conn.execute("select sections, complete from eightd where ncr_id = %s", (r["id"],)).fetchone()
    from wqops.hub.quality import containment as CT  # noqa: PLC0415

    ct = CT.view(conn, r["id"])
    return _iso({**{k: r[k] for k in ("name", "title", "description", "status", "severity", "item_code", "supplier",
                                      "quantity", "owner", "containment", "created_at")},
                 "eightd": dict(e) if e else None,
                 "holds": [{"location": h["location"], "lot_no": h["lot_no"], "books": h["books"]}
                           for h in ct["holds"]],
                 "containment_balance": ct["status"]})


def _inspections(conn, user, args):
    status = args.get("status") or "open"
    if status not in ("open", "released", "rejected", "all"):
        raise ToolError(say("status is open, released, rejected or all"))
    where = {"open": "status not in ('released', 'rejected', 'cancelled')", "released": "status = 'released'",
             "rejected": "status = 'rejected'", "all": "true"}[status]
    sql = f"select name, item_code, lot_no, supplier, lot_qty, status, created_at from iqc_inspections where {where}"  # noqa: S608
    rows = conn.execute(sql + " order by id desc limit %s", (_limit(args),)).fetchall()
    return {"incoming_inspections": _iso([dict(r) for r in rows])}


def _trace(conn, user, args):
    from wqops.hub.quality import genealogy as G  # noqa: PLC0415

    item, lot = _str(args, "item_code"), _str(args, "lot_no")
    if args.get("recall"):
        return _iso(G.recall(conn, item, lot))
    d = args.get("direction") or "forward"
    if d not in ("forward", "backward"):
        raise ToolError(say("direction is forward or backward"))
    return _iso(G.trace(conn, item, lot, d))


def _lot_checks(conn, user, args):
    from wqops.hub.quality import control_plans as CP  # noqa: PLC0415

    item, lot = _str(args, "item_code"), _str(args, "lot_no")
    p = CP.approved_for(conn, item)
    if p is None:
        return {"control_plan": None, "note": say("{item} has no approved control plan", item=item)}
    return _iso(CP.lot_status(conn, p["id"], lot))


def _items(conn, user, args):
    q = (args.get("query") or "").strip().lower()
    rows = conn.execute("select name, data->>'item_name' as item_name, data->>'stock_uom' as uom, "
                        "data->>'item_group' as item_group from erp_docs where doctype = 'Item' and not deleted "
                        "and (%s = '' or lower(name) like %s or lower(data->>'item_name') like %s) "
                        "order by name limit %s", (q, f"%{q}%", f"%{q}%", _limit(args))).fetchall()
    return {"items": [dict(r) for r in rows]}


def _events(conn, user, args):
    from wqops.hub import integration as IG  # noqa: PLC0415

    try:
        after = max(0, int(args.get("after") or 0))
    except (TypeError, ValueError) as exc:
        raise ToolError(say("after is an event id")) from exc
    return IG.events(conn, after, _limit(args))


# ---------------------------------------------------------------- draft tools

def _propose(conn, user, doctype: str, payload: dict, summary: str) -> dict:
    try:
        d = D.propose(conn, user, doctype, payload, summary=summary, source="ai", ai_run=None)
    except (D.DraftError, D.NotAllowed) as exc:
        raise ToolError(str(exc)) from exc
    return {"draft": d["id"], "status": d["status"],
            "note": say("Drafted. Nothing is written until a person confirms it on the Drafts page.")}


def _rows(args) -> list[dict]:
    items = args.get("items")
    if not isinstance(items, list) or not items:
        raise ToolError(say("items is a list of {{item_code, qty}}"))
    return [{k: v for k, v in i.items() if k in ("item_code", "qty", "schedule_date", "rate", "warehouse")}
            for i in items if isinstance(i, dict)]


def _draft_po(conn, user, args):
    supplier = _str(args, "supplier")
    payload = {"supplier": supplier, "items": _rows(args)}
    if args.get("schedule_date"):
        payload["schedule_date"] = str(args["schedule_date"])
    return _propose(conn, user, "Purchase Order", payload, str(args.get("why") or "")[:500])


def _draft_mr(conn, user, args):
    payload = {"material_request_type": args.get("material_request_type") or "Purchase", "items": _rows(args)}
    return _propose(conn, user, "Material Request", payload, str(args.get("why") or "")[:500])


def _draft_ncr(conn, user, args):
    payload = {k: _str(args, k) for k in ("inspection", "item_code", "title", "description")}
    return _propose(conn, user, "Nonconformance Report", payload, payload["title"])


def _obj(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


S = {"type": "string"}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 100, "description": "at most this many (default 20)"}
ITEMS = {"type": "array", "minItems": 1,
         "items": _obj({"item_code": S, "qty": {"type": "number", "exclusiveMinimum": 0},
                        "schedule_date": {"type": "string", "format": "date"}, "warehouse": S}, ["item_code", "qty"])}

TOOLS = [
    Tool("list_nonconformances", "List nonconformance reports (NCR), newest first.",
         _obj({"status": {"enum": ["open", "closed", "all"]}, "item_code": S, "limit": LIMIT}, []),
         "mcp:read", "quality:view", _ncrs),
    Tool("get_nonconformance", "One nonconformance report by name (e.g. NCR-00012): description, status, 8D, "
         "containment holds and whether their quantities balance.", _obj({"name": S}, ["name"]),
         "mcp:read", "quality:view", _ncr),
    Tool("list_incoming_inspections", "Incoming inspections of received lots, newest first.",
         _obj({"status": {"enum": ["open", "released", "rejected", "all"]}, "limit": LIMIT}, []),
         "mcp:read", "quality:view", _inspections),
    Tool("trace_lot", "Where a lot went (forward) or came from (backward); with recall=true the smallest set of lots "
         "to recall, lots reached only through typed records marked unknown.",
         _obj({"item_code": S, "lot_no": S, "direction": {"enum": ["forward", "backward"]},
               "recall": {"type": "boolean"}}, ["item_code", "lot_no"]), "mcp:read", "quality:view", _trace),
    Tool("lot_checks", "What the approved control plan of an item asks to check for a lot, from the work reports, "
         "against the checks recorded: due, done, behind.",
         _obj({"item_code": S, "lot_no": S}, ["item_code", "lot_no"]), "mcp:read", "quality:view", _lot_checks),
    Tool("find_items", "Items (parts and materials) by code or name.", _obj({"query": S, "limit": LIMIT}, []),
         "mcp:read", "dashboard:view", _items),
    Tool("read_events", "Events in order (lots released or rejected, NCRs opened) after an event id.",
         _obj({"after": {"type": "integer", "minimum": 0}, "limit": LIMIT}, []), "mcp:read", "quality:view", _events),
    Tool("draft_purchase_order", "Draft a purchase order for a person to confirm. Nothing is ordered until then.",
         _obj({"supplier": S, "items": ITEMS, "schedule_date": {"type": "string", "format": "date"}, "why": S},
              ["supplier", "items"]), "mcp:draft", "purchasing:draft", _draft_po, module="erp"),
    Tool("draft_material_request", "Draft a material request for a person to confirm.",
         _obj({"material_request_type": {"enum": ["Purchase", "Material Transfer", "Material Issue", "Manufacture"]},
               "items": ITEMS, "why": S}, ["items"]), "mcp:draft", "purchasing:draft", _draft_mr, module="erp"),
    Tool("draft_nonconformance", "Draft a nonconformance report from an incoming inspection (e.g. IQC-00005) for a "
         "person to confirm.", _obj({"inspection": S, "item_code": S, "title": S, "description": S},
                                    ["inspection", "item_code", "title", "description"]),
         "mcp:draft", "quality:edit", _draft_ncr),
]
BY_NAME = {t.name: t for t in TOOLS}


def person(conn, tok: dict) -> dict | None:
    u = Acc.get(conn, tok["acts_for"]) if tok.get("acts_for") else None
    return u if u and u.get("active", True) else None


def allowed(tok: dict, user: dict, t: Tool) -> bool:
    return (t.scope in tok["scopes"] and P.allows(user["roles"], t.permission) and MOD.has(t.module)
            and (t.scope != "mcp:draft" or P.allows(user["roles"], "ai:use")))


def _tool_list(tok, user) -> list[dict]:
    return [{"name": t.name, "description": t.description, "inputSchema": t.schema,
             "annotations": {"readOnlyHint": t.scope == "mcp:read", "destructiveHint": False,
                             "idempotentHint": t.scope == "mcp:read", "openWorldHint": False}}
            for t in TOOLS if allowed(tok, user, t)]


def _error(rid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def handle(conn, tok: dict, msg) -> dict | None:  # noqa: PLR0911 - one answer per method
    """One JSON-RPC message in, its answer out (None for a notification)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "invalid request")
    rid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    if "id" not in msg:                                            # notifications: nothing to answer
        return None
    user = person(conn, tok)
    if user is None:
        return _error(rid, -32001, say("the person this connection acts for is not active"))
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "wenquest-ops", "title": "WenQuest Ops", "version": wqops.__version__},
            "instructions": INSTRUCTIONS}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": _tool_list(tok, user)}}
    if method == "tools/call":
        t = BY_NAME.get(params.get("name"))
        if t is None or not allowed(tok, user, t):
            return _error(rid, -32602, say("no such tool for this connection: {name}", name=params.get("name")))
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _error(rid, -32602, say("arguments are an object"))
        try:
            with conn.transaction():
                out = t.run(conn, user, args)
        except ToolError as exc:
            return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": str(exc)}],
                                                            "isError": True}}
        text = json.dumps(out, ensure_ascii=False, default=str)
        return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": text}],
                                                        "structuredContent": json.loads(text), "isError": False}}
    return _error(rid, -32601, say("unknown method: {method}", method=method))
