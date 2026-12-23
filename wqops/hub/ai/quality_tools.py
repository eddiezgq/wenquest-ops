"""The assistant answers from the quality records and the documents in force (ADR-0065): it finds and counts records,
tells the story of a lot, gives the quality figures of the first page and looks words up in the company's documents.
Reading only, with the role of the person who asks; what is not open to this person is not read out.
"""

from __future__ import annotations

from wqops.hub import permissions as P
from wqops.hub.ai import tools as T
from wqops.i18n import say

# kind: (table, columns shown, columns the words are looked for in, item column, lot column, statuses that are over)
OVER = ("closed", "cancelled", "void", "retired", "removed")
RECORDS = {
    "complaint": ("complaints", ("name", "received_on", "customer", "item_code", "lot_no", "status", "owner",
                                 "description"), "lot_no"),
    "ncr": ("ncr_records", ("name", "created_at", "title", "item_code", "supplier", "severity", "status", "owner",
                            "disposition"), None),
    "capa": ("capas", ("name", "created_at", "title", "kind", "status", "owner"), None),
    "iqc": ("iqc_inspections", ("name", "created_at", "item_code", "supplier", "lot_no", "po_no", "lot_qty", "n",
                                "defectives", "result", "status"), "lot_no"),
    "change": ("changes", ("name", "created_at", "title", "kind", "status", "owner"), None),
    "recall": ("recalls", ("name", "created_at", "title", "status", "owner"), None),
    "gauge": ("gauges", ("code", "name", "location", "status", "next_due", "owner"), None),
    "asl": ("asl_entries", ("supplier", "item_code", "risk", "status", "review_due"), None),
}
PART = 12000                                      # characters of a document read at a time


def _need(ctx: T.Ctx, perm: str) -> None:
    if not P.allows(ctx.roles, perm):
        raise T.ToolError(say("your role does not allow: {PERMISSIONS}", PERMISSIONS=P.describe(perm)))


def _like(s) -> str:
    return "%" + str(s).strip().replace("\\", r"\\").replace("%", r"\%").replace("_", r"\_") + "%"


def find_records(ctx: T.Ctx, kind: str, words: str = "", item: str = "", lot: str = "",  # noqa: PLR0917
                 status: str = "", limit: int = 20) -> dict:
    if kind not in RECORDS:
        raise T.ToolError(say("no record kind {kind}; kinds: {KINDS}", kind=kind, KINDS=", ".join(RECORDS)))
    _need(ctx, "quality:view")
    table, cols, lot_col = RECORDS[kind]
    where, args = ["true"], []
    for w in str(words).split()[:8]:
        where.append("(" + " or ".join(f"{c}::text ilike %s" for c in cols) + ")")
        args += [_like(w)] * len(cols)
    if str(item).strip():
        if "item_code" not in cols:
            raise T.ToolError(say("these records have no item; look for words instead"))
        where.append("lower(item_code) = lower(%s)")
        args.append(str(item).strip())
    if str(lot).strip():
        if not lot_col:
            raise T.ToolError(say("these records have no lot number; use lot_story"))
        where.append(f"lower(btrim({lot_col})) = lower(%s)")
        args.append(str(lot).strip())
    if status == "open":
        where.append("status <> all(%s)")
        args.append(list(OVER))
    elif str(status).strip():
        where.append("status = %s")
        args.append(str(status).strip())
    sql = f" from {table} where " + " and ".join(where)          # names from RECORDS only
    n = ctx.conn.execute("select count(*) as n" + sql, args).fetchone()["n"]
    rows = ctx.conn.execute(f"select id, {', '.join(cols)}{sql} order by id desc limit %s",
                            [*args, max(1, min(int(limit), 50))]).fetchall()
    return {"count": n, "listed": len(rows), "records": [
        {"ref": ctx.ref("Record", f"{kind}/{r['id']}/{r[cols[0]]}"),
         **{c: str(v)[:300] if isinstance(v := r[c], str) else v for c in cols}} for r in rows]}


def lot_story(ctx: T.Ctx, lot: str, item: str = "") -> dict:
    from wqops.hub.quality import lots_bought as LB  # noqa: PLC0415 - kept out of the tools' import time

    _need(ctx, "quality:view")
    s = LB.story(ctx.conn, str(lot), str(item).strip() or None)
    if not s["found"]:
        return {"found": False, "lot": str(lot)}
    out = {k: s[k][:40] if isinstance(s[k], list) else s[k] for k in
           ("found", "items", "suppliers", "inspections", "ncrs", "retained", "scrapped", "shipments", "customers",
            "item_only", "sent_until", "complaints", "recalls")}
    out["counts"] = {k: len(s[k]) for k in ("inspections", "ncrs", "shipments", "customers", "complaints", "recalls")}
    for key, kind in (("inspections", "iqc"), ("ncrs", "ncr"), ("complaints", "complaint"), ("recalls", "recall")):
        out[key] = [{**r, **({"ref": ctx.ref("Record", f"{kind}/{r['id']}/{r['name']}")} if r["id"] else {})}
                    for r in out[key]]
    return out


def quality_figures(ctx: T.Ctx) -> dict:
    from wqops.hub.ont import quality_home as QH  # noqa: PLC0415

    _need(ctx, "quality:view")
    tz = ((ctx.manifest or {}).get("company") or {}).get("timezone") or "UTC"
    return QH.build(ctx.conn, ctx.user, ctx.today, tz=tz)


def find_in_documents(ctx: T.Ctx, words: str, limit: int = 8) -> dict:
    from wqops.hub.docs import access as ACC  # noqa: PLC0415
    from wqops.hub.docs import library as LIB  # noqa: PLC0415

    _need(ctx, "documents:view")
    if not str(words).strip():
        raise T.ToolError(say("say which words to look for"))
    rows = ACC.shown(ctx.conn, ctx.user, LIB.listing(ctx.conn, status="effective", q=str(words), limit=50), str(words))
    return {"count": len(rows) if len(rows) < 50 else "50 or more", "documents": [
        {"ref": ctx.ref("Record", f"document/{r['id']}/{r['number'] or r['id']}"), "id": r["id"], "title": r["title"],
         "revision": r["revision"], "words": r.get("snippet"),
         **({"closed": "only some people open this document"} if r.get("closed") else {})}
        for r in rows[:max(1, min(int(limit), 15))]]}


def read_document(ctx: T.Ctx, id: int, part: int = 1) -> dict:
    from wqops.hub.docs import access as ACC  # noqa: PLC0415
    from wqops.hub.docs import library as LIB  # noqa: PLC0415

    _need(ctx, "documents:view")
    try:
        d = LIB.get(ctx.conn, int(id))
    except (KeyError, ValueError, TypeError) as exc:
        raise T.ToolError(say("no {kind} {id}", kind="document", id=id)) from exc
    if not ACC.may_open(ctx.conn, ctx.user, d):
        raise T.ToolError(say("only some people open this document; ask Quality if you need it"))
    body = LIB.text(ctx.conn, d["id"])
    parts = max(1, -(-len(body) // PART))
    n = max(1, min(int(part), parts))
    return {"ref": ctx.ref("Record", f"document/{d['id']}/{d['number'] or d['id']}"), "title": d["title"],
            "revision": d["revision"], "status": d["status"], "part": n, "parts": parts,
            "text": body[(n - 1) * PART:n * PART]}


TOOLS = [
    T.Tool("find_records", "Find, list or count quality records: complaints, nonconformance reports (ncr), corrective "
           "actions (capa), incoming inspections (iqc), changes, recalls, gauges, approved suppliers (asl). 'count' is "
           "the whole number that match, 'listed' how many are shown. Status 'open' means not finished.",
           {"properties": {"kind": {"type": "string", "enum": list(RECORDS)},
                           "words": {"type": "string", "description": "words the record holds, all of them"},
                           "item": {"type": "string", "description": "the exact item number"},
                           "lot": {"type": "string", "description": "the exact lot number"},
                           "status": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["kind"]},
           find_records),
    T.Tool("lot_story", "Everything the records say about a lot number: inspections, nonconformances, retained and "
           "scrapped pieces, customers it was sent to, complaints, recalls. Start here when a lot is named.",
           {"properties": {"lot": {"type": "string"}, "item": {"type": "string"}}, "required": ["lot"]}, lot_story),
    T.Tool("quality_figures", "The company's quality at a glance: lots inspected and with defects by month, supplier "
           "and item, open and overdue records, frequent defects, what waits for this person.",
           {"properties": {}}, quality_figures),
    T.Tool("find_in_documents", "Look words up in the company's documents in force (procedures, instructions, forms, "
           "specifications). Every word must be in the document, so give one to three; try others if nothing is found.",
           {"properties": {"words": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["words"]},
           find_in_documents),
    T.Tool("read_document", "Read the text of one document by its id from find_in_documents, a part at a time. Read "
           "it before saying what a procedure asks for.",
           {"properties": {"id": {"type": "integer"}, "part": {"type": "integer"}}, "required": ["id"]},
           read_document),
]
