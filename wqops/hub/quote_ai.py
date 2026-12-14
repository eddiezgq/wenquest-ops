"""The model drafts an estimate's operations, materials and outside work (ADR-0037).

It is given the part, the drawing's text if there is one, the shop's work centres, and the actual minutes per piece
from the shop's own work reports for this item and similar ones. Every line must name its basis: one of the history
references given, a work centre's rate, or nothing. Code checks each reference; a line whose basis is not among those
given is marked as an AI estimate with no basis, and the estimate cannot be confirmed until a person changes it. The
model never prices: the code does, from the shop's rates. The run is recorded in ``ai_runs``.
"""

from __future__ import annotations

import datetime as dt

from wqops.hub import quotes as QT
from wqops.hub.ai import agent as AG
from wqops.hub.ai import llm as L
from wqops.hub.ai import tools as T
from wqops.hub.docs import extract as X
from wqops.hub.docs import store as ST
from wqops.i18n import say

MAX_TEXT = 20000


class NoModel(RuntimeError):
    pass


_REF = {"type": "string", "description": "the basis: a history reference or rate:<work centre> given, or empty"}
TOOL = {"name": "estimate_lines", "description": "Operations, materials and outside work to make the part.",
        "input_schema": {"type": "object", "properties": {
            "operations": {"type": "array", "items": {"type": "object", "properties": {
                "name": {"type": "string"}, "work_center": {"type": "string"},
                "setup_min": {"type": "number"}, "run_min": {"type": "number", "description": "minutes per piece"},
                "ref": _REF, "basis": {"type": "string"}}, "required": ["name", "work_center"]}},
            "materials": {"type": "array", "items": {"type": "object", "properties": {
                "name": {"type": "string"}, "item_code": {"type": "string"}, "qty_per_piece": {"type": "number"},
                "unit": {"type": "string"}, "ref": _REF, "basis": {"type": "string"}}, "required": ["name"]}},
            "outside": {"type": "array", "items": {"type": "object", "properties": {
                "name": {"type": "string"}, "vendor": {"type": "string"}, "ref": _REF,
                "basis": {"type": "string"}}, "required": ["name"]}}}}}

SYSTEM = (
    "You plan how a machine shop would make a part, for an estimate. List the operations in order with the shop's "
    "work centre for each, setup minutes and minutes per piece; the materials with the quantity per piece; and work "
    "done outside (plating, heat treatment). For each line give its basis: when the shop's own history for the same "
    "or a similar operation is given, use its minutes and put its reference in ref; otherwise leave ref empty and say "
    "in basis that it is your estimate. Use only work centres from the list. Never give prices or costs: the shop "
    "prices from its own rates. A person checks every line.")


def draft(conn, user: dict, eid: int, model, *, today: dt.date) -> dict:
    if model is None or not model.configured():
        raise NoModel(say("there is no model key; enter the lines yourself"))
    e = QT.get(conn, eid)
    if e["status"] != "draft":
        raise QT.QuoteError(say("{name} is confirmed: it is kept as it is", name=e["name"]))
    hist = QT.history(conn, e["item_code"], e["part"])
    wcs = QT.rates(conn)
    refs = {h["ref"] for h in hist} | {f"rate:{k}" for k in wcs}
    text = ""
    if e["drawing_sha"]:
        text = X.text_of(e["drawing_name"] or "drawing", ST.path(e["drawing_sha"]).read_bytes()).body[:MAX_TEXT]
    ask = (f"Part: {e['part']}" + (f" (item {e['item_code']})" if e["item_code"] else "") +
           f"\nQuantities: {', '.join(map(str, e['quantities']))}\nWork centres: {', '.join(sorted(wcs)) or 'none'}"
           "\nThe shop's history (actual minutes per good piece):\n" +
           ("\n".join(f"- {h['ref']}: {h['item_code']} {h['item_name']} {h['operation']}: {h['min_per_piece']} min "
                      f"per piece over {h['lots']} lots" for h in hist) or "- none") +
           (f"\n\nDrawing:\n{text}" if text else ""))
    ctx = T.Ctx(conn=conn, user=user, today=today)
    AG.start(ctx, "quote", f"{e['name']}: {e['part'][:200]}")
    out = {"engine": "model", "model": model.model, "tool_calls": [], "verified": True, "unverified": [], "usage": {}}
    try:
        resp = model.create(SYSTEM, [{"role": "user", "content": ask}], [TOOL], 3000,
                            tool_choice={"type": "tool", "name": "estimate_lines"})
        use = next((b for b in resp.get("content", []) if b.get("type") == "tool_use"), None)
        if use is None or not isinstance(use.get("input"), dict):
            raise L.LlmError(say("the model did not draft any line"))
        lines, unbacked = {}, []
        for kind in ("operations", "materials", "outside"):
            got = []
            for x in (use["input"].get(kind) or [])[:QT.MAX_LINES]:
                if not isinstance(x, dict) or not str(x.get("name") or "").strip():
                    continue
                ok = x.get("ref") in refs
                if kind == "operations" and x.get("work_center") not in wcs:
                    ok = False
                y = {k: x.get(k) for k in ("name", "work_center", "setup_min", "run_min", "item_code",
                                           "qty_per_piece", "unit", "vendor") if x.get(k) not in (None, "")}
                y.update(source="ai", basis_ok=ok, ref=x.get("ref") if ok else None,
                         basis=str(x.get("basis") or "")[:300] or (x.get("ref") if ok else say("AI estimate")))
                if not ok:
                    unbacked.append(y["name"])
                got.append(y)
            lines[kind] = got
        QT.set_lines_from_ai(conn, eid, lines, ctx.run_id)
        QT.log(conn, eid, user["email"], "drafted by AI", f"run #{ctx.run_id}")
        out.update(usage=resp.get("usage", {}), answer=say("{n} lines", n=sum(len(v) for v in lines.values())),
                   verified=not unbacked, unverified=unbacked)
        AG.finish(ctx, out)
        return QT.view(conn, eid) | {"run": ctx.run_id, "unbacked": unbacked}
    except Exception as exc:
        AG.finish(ctx, out | {"engine": "model (failed)", "answer": "", "verified": False,
                              "error": f"{type(exc).__name__}: {exc}"[:1000]})
        raise
