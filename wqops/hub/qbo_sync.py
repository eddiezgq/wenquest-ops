"""QuickBooks Online sync (ADR-0035): connect, import customers / vendors / items, push invoices and bills a person
confirms, pull payment status. QuickBooks wins a conflict and the conflict is recorded; every call is logged.

What goes into ERPNext goes as drafts a person confirms (ADR-0008); without ERPNext the hub's own master data takes
the records (ADR-0039). Nothing is written to QuickBooks without a person confirming that push.
"""

from __future__ import annotations

import datetime as dt

from psycopg.types.json import Jsonb

from wqops.hub import drafts as D
from wqops.hub import masterdata as MD
from wqops.hub import modules as MOD
from wqops.hub import qbo as QB
from wqops.i18n import say

# QuickBooks entity -> (ERPNext doctype, the name ERPNext keys it by, how to read the QuickBooks record)
KINDS = {
    "Customer": ("Customer", lambda r: r.get("DisplayName")),
    "Vendor": ("Supplier", lambda r: r.get("DisplayName")),
    "Item": ("Item", lambda r: r.get("Sku") or r.get("Name")),
}
PUSH = {"Sales Invoice": ("Invoice", "customer", "Customer"), "Purchase Invoice": ("Bill", "supplier", "Vendor")}


class SyncError(ValueError):
    pass


def _iso(row) -> dict:
    return {k: (float(v) if hasattr(v, "as_integer_ratio") and not isinstance(v, (int, float)) else
                v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(row).items()}


def log(conn, email: str | None, action: str, ok: bool, detail: str = "") -> None:
    conn.execute("insert into qbo_log (email, action, ok, detail) values (%s, %s, %s, %s)",
                 (email, action, ok, detail[:2000]))


def _owner(user: dict) -> None:
    if "owner" not in user["roles"]:
        raise PermissionError(say("only the owner connects or disconnects QuickBooks"))


# ---------------------------------------------------------------- the connection

def start(conn, user: dict, cfg: dict) -> str:
    _owner(user)
    url, state = QB.authorize_url(cfg)
    conn.execute("delete from qbo_states where created_at < now() - interval '15 minutes'")
    conn.execute("insert into qbo_states (state, email) values (%s, %s)", (state, user["email"]))
    return url


def finish(conn, cfg: dict, client: QB.Client, *, state: str, code: str, realm: str) -> dict:
    r = conn.execute("delete from qbo_states where state = %s and created_at >= now() - interval '15 minutes' "
                     "returning email", (state,)).fetchone()
    if r is None:
        raise SyncError(say("the QuickBooks sign-in expired or was not started here; connect again"))
    if not realm:
        raise SyncError(say("QuickBooks did not say which company"))
    t = client.exchange(code)
    conn.execute("insert into qbo_connection (id, realm_id, env, tokens, access_expires, connected_by) values "
                 "(1, %s, %s, %s, %s, %s) on conflict (id) do update set realm_id = excluded.realm_id, env = "
                 "excluded.env, tokens = excluded.tokens, access_expires = excluded.access_expires, connected_by = "
                 "excluded.connected_by, connected_at = now()",
                 (realm, cfg["env"], QB.seal(cfg, t), t["access_expires"], r["email"]))
    log(conn, r["email"], "connected", True, f"company {realm} ({cfg['env']})")
    return status(conn)


def disconnect(conn, user: dict, cfg: dict | None, client: QB.Client | None) -> None:
    _owner(user)
    c = conn.execute("select * from qbo_connection where id = 1").fetchone()
    if c is None:
        return
    if cfg and client:
        try:
            client.revoke(QB.unseal(cfg, c["tokens"])["refresh_token"])
        except (QB.QboError, OSError):
            pass                                  # forgotten here either way
    conn.execute("delete from qbo_connection where id = 1")
    log(conn, user["email"], "disconnected", True)


def status(conn) -> dict:
    c = conn.execute("select realm_id, env, connected_by, connected_at from qbo_connection where id = 1").fetchone()
    return {"connected": c is not None, **(_iso(c) if c else {})}


def access(conn, cfg: dict, client: QB.Client, now: dt.datetime | None = None) -> tuple[str, str]:
    """The company id and a working access token, refreshed (and the rotated refresh token kept) when due."""
    c = conn.execute("select * from qbo_connection where id = 1 for update").fetchone()
    if c is None:
        raise SyncError(say("QuickBooks is not connected"))
    t = QB.unseal(cfg, c["tokens"])
    now = now or dt.datetime.now(dt.UTC)
    if c["access_expires"] - dt.timedelta(minutes=5) <= now:
        try:
            t = client.refresh(t["refresh_token"])
        except QB.QboError as exc:
            log(conn, None, "refresh", False, str(exc))
            raise
        conn.execute("update qbo_connection set tokens = %s, access_expires = %s where id = 1",
                     (QB.seal(cfg, t), t["access_expires"]))
        log(conn, None, "refresh", True)
    return c["realm_id"], t["access_token"]


# ---------------------------------------------------------------- customers, vendors and items in

def _fields(kind: str, r: dict, key: str) -> dict:
    if kind == "Item":
        return {"code": key, "name": r.get("Name") or key, "description": r.get("Description") or None}
    return {"code": key, "name": r.get("CompanyName") or r.get("DisplayName") or key}


def import_records(conn, user: dict, cfg: dict, client: QB.Client) -> dict:
    """Bring customers, vendors and items in. Without ERPNext they go into the hub's master data; with it, records
    ERPNext does not have yet become drafts a person confirms, and differences on records it has are listed."""
    realm, tok = access(conn, cfg, client)
    erp = MOD.has("erp")
    out = {"created": 0, "updated": 0, "unchanged": 0, "drafts": 0, "conflicts": 0, "skipped": 0}
    for kind, (doctype, key_of) in KINDS.items():
        try:
            recs = client.query_all(realm, tok, kind, "Active = true")
        except QB.QboError as exc:
            log(conn, user["email"], f"import {kind}", False, str(exc))
            raise
        rows = []
        for r in recs:
            key = (key_of(r) or "").strip()
            if not key:
                out["skipped"] += 1
                continue
            f = _fields(kind, r, key)
            link = conn.execute("select * from qbo_links where kind = %s and qbo_id = %s",
                                (kind, str(r["Id"]))).fetchone()
            have = conn.execute("select data from erp_docs where doctype = %s and name = %s and not deleted",
                                (doctype, key)).fetchone()
            name_field = MD.TYPES[doctype]["name_field"]
            local = (have["data"] or {}).get(name_field) if have else None
            if have and link and local != (link["snapshot"] or {}).get("name") and local != f["name"]:
                # changed on both sides: QuickBooks wins, the difference is kept for people to see
                conn.execute("insert into qbo_conflicts (kind, local_key, qbo_id, field, local_value, qbo_value, note) "
                             "values (%s, %s, %s, 'name', %s, %s, %s)",
                             (kind, key, str(r["Id"]), local, f["name"],
                              "QuickBooks wins" if not erp else "change it in ERPNext"))
                out["conflicts"] += 1
            if erp:
                if not have:
                    payload = {"Customer": {"customer_name": f["name"]}, "Supplier": {"supplier_name": f["name"]},
                               "Item": {"item_code": key, "item_name": f["name"]}}[doctype]
                    D.propose(conn, user, doctype, payload, summary=say("from QuickBooks: {name}", name=f["name"]))
                    out["drafts"] += 1
            else:
                rows.append({k: v for k, v in f.items() if v is not None})
            conn.execute("insert into qbo_links (kind, qbo_id, local_key, sync_token, qbo_updated, snapshot) values "
                         "(%s, %s, %s, %s, %s, %s) on conflict (kind, qbo_id) do update set local_key = "
                         "excluded.local_key, sync_token = excluded.sync_token, qbo_updated = excluded.qbo_updated, "
                         "snapshot = excluded.snapshot, updated_at = now()",
                         (kind, str(r["Id"]), key, r.get("SyncToken"),
                          (r.get("MetaData") or {}).get("LastUpdatedTime"), Jsonb(f)))
        if rows:
            got = MD.save(conn, doctype, rows, user["email"])
            for k in ("created", "updated", "unchanged"):
                out[k] += got[k]
        log(conn, user["email"], f"import {kind}", True, say("{n} records", n=len(recs)))
    return out


# ---------------------------------------------------------------- invoices and bills out, payments back

def _doc(conn, doctype: str, name: str) -> dict | None:
    r = conn.execute("select data, docstatus from erp_docs where doctype = %s and name = %s and not deleted",
                     (doctype, name)).fetchone()
    return dict(r["data"]) | {"docstatus": r["docstatus"]} if r else None


def _qbo_id(conn, kind: str, key: str | None) -> str | None:
    r = conn.execute("select qbo_id from qbo_links where kind = %s and local_key = %s", (kind, key or "")).fetchone()
    return r["qbo_id"] if r else None


def missing(conn, doctype: str, doc: dict) -> list[str]:
    """What is not matched with QuickBooks yet; a document with anything missing is not pushed."""
    _, party_field, party_kind = PUSH[doctype]
    out = []
    if not _qbo_id(conn, party_kind, doc.get(party_field)):
        out.append(say("{kind} {name} is not in QuickBooks", kind=party_kind, name=doc.get(party_field) or "?"))
    for it in doc.get("items") or []:
        if not _qbo_id(conn, "Item", it.get("item_code")):
            out.append(say("item {code} is not in QuickBooks", code=it.get("item_code") or "?"))
    return sorted(set(out))


def to_push(conn) -> list[dict]:
    """Submitted sales and purchase invoices not in QuickBooks yet, with what stops each one."""
    out = []
    for doctype in PUSH:
        for r in conn.execute("select name from erp_docs d where doctype = %s and docstatus = 1 and not deleted and "
                              "not exists (select 1 from qbo_pushes p where p.doctype = d.doctype and p.name = d.name "
                              "and p.status = 'sent') order by name", (doctype,)):
            doc = _doc(conn, doctype, r["name"])
            last = conn.execute("select error from qbo_pushes where doctype = %s and name = %s order by id desc "
                                "limit 1", (doctype, r["name"])).fetchone()
            out.append({"doctype": doctype, "name": r["name"], "party": doc.get(PUSH[doctype][1]),
                        "date": doc.get("posting_date"), "total": doc.get("grand_total"),
                        "missing": missing(conn, doctype, doc), "last_error": last["error"] if last else None})
    return out


def _body(conn, doctype: str, doc: dict) -> dict:
    entity, party_field, party_kind = PUSH[doctype]
    lines = []
    for it in doc.get("items") or []:
        detail = {"ItemRef": {"value": _qbo_id(conn, "Item", it["item_code"])}, "Qty": it.get("qty"),
                  "UnitPrice": it.get("rate")}
        lines.append({"DetailType": "SalesItemLineDetail" if entity == "Invoice" else "ItemBasedExpenseLineDetail",
                      "Amount": it.get("amount"),
                      ("SalesItemLineDetail" if entity == "Invoice" else "ItemBasedExpenseLineDetail"): detail})
    body = {("CustomerRef" if entity == "Invoice" else "VendorRef"): {"value": _qbo_id(conn, party_kind,
                                                                                       doc[party_field])},
            "Line": lines, "DocNumber": doc["name"][:21], "TxnDate": doc.get("posting_date")}
    if doc.get("due_date"):
        body["DueDate"] = doc["due_date"]
    return body


def push(conn, user: dict, cfg: dict, client: QB.Client, items: list[dict]) -> list[dict]:
    """Push what a person picked, one document at a time; each result is recorded, a failure can be tried again."""
    realm, tok = access(conn, cfg, client)
    res = []
    for want in items:
        doctype, name = want.get("doctype"), want.get("name")
        if doctype not in PUSH:
            raise SyncError(say("only sales and purchase invoices go to QuickBooks"))
        doc = _doc(conn, doctype, str(name))
        if doc is None or doc["docstatus"] != 1:
            raise SyncError(say("{name} is not a submitted {doctype}", name=name, doctype=doctype))
        if conn.execute("select 1 from qbo_pushes where doctype = %s and name = %s and status = 'sent'",
                        (doctype, name)).fetchone():
            res.append({"name": name, "ok": False, "error": say("already in QuickBooks")})
            continue
        gaps = missing(conn, doctype, doc)
        entity = PUSH[doctype][0]
        if gaps:
            err, qid, ok = "; ".join(gaps), None, False
        else:
            try:
                got = client.call("POST", realm, tok, entity.lower(), body=_body(conn, doctype, doc))[entity]
                err, qid, ok = "", str(got["Id"]), True
            except QB.QboError as exc:
                err, qid, ok = str(exc), None, False
        conn.execute("insert into qbo_pushes (doctype, name, status, qbo_id, total, error, pushed_by) values "
                     "(%s, %s, %s, %s, %s, %s, %s)", (doctype, name, "sent" if ok else "failed", qid,
                                                      doc.get("grand_total"), err, user["email"]))
        if ok:
            conn.execute("insert into qbo_links (kind, qbo_id, local_key) values (%s, %s, %s) on conflict do nothing",
                         (entity, qid, name))
        log(conn, user["email"], f"push {doctype}", ok, f"{name}: {err or qid}")
        res.append({"name": name, "ok": ok, "error": err, "qbo_id": qid})
    return res


def payments(conn, cfg: dict, client: QB.Client) -> int:
    """Read the balance of what was pushed: paid, partly paid or unpaid. A total changed in QuickBooks is recorded
    as a conflict and shown as QuickBooks has it. Read-only: nothing changes in ERPNext."""
    realm, tok = access(conn, cfg, client)
    n = 0
    for p in conn.execute("select * from qbo_pushes where status = 'sent' and (pay_status is distinct from 'paid') "
                          "order by id").fetchall():
        entity = PUSH[p["doctype"]][0]
        try:
            got = client.call("GET", realm, tok, f"{entity.lower()}/{p['qbo_id']}")[entity]
        except QB.QboError as exc:
            log(conn, None, "payments", False, f"{p['name']}: {exc}")
            continue
        total, bal = float(got.get("TotalAmt") or 0), float(got.get("Balance") or 0)
        st = "paid" if bal <= 0 else "unpaid" if bal >= total else "partly paid"
        if p["total"] is not None and abs(float(p["total"]) - total) > 0.005 and p["qbo_total"] != total:
            conn.execute("insert into qbo_conflicts (kind, local_key, qbo_id, field, local_value, qbo_value, note) "
                         "values (%s, %s, %s, 'total', %s, %s, 'QuickBooks wins')",
                         (entity, p["name"], p["qbo_id"], str(float(p["total"])), str(total)))
        conn.execute("update qbo_pushes set balance = %s, qbo_total = %s, pay_status = %s, checked_at = now() "
                     "where id = %s", (bal, total, st, p["id"]))
        n += 1
    if n:
        log(conn, None, "payments", True, say("{n} checked", n=n))
    return n


def view(conn) -> dict:
    return {**status(conn),
            "pushed": [_iso(r) for r in conn.execute("select * from qbo_pushes where status = 'sent' order by id desc "
                                                     "limit 200")],
            "conflicts": [_iso(r) for r in conn.execute("select * from qbo_conflicts order by id desc limit 100")],
            "log": [_iso(r) for r in conn.execute("select * from qbo_log order by id desc limit 100")],
            "links": {r["kind"]: r["n"] for r in conn.execute("select kind, count(*) as n from qbo_links "
                                                                 "group by kind")},
            "has_erp": MOD.has("erp")}
