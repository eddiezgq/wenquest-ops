"""The model reads a certificate of analysis, step 42f (ADR-0042 §6).

It is given the certificate's text and the plan's characteristic names, and returns each value the certificate states,
matched to a characteristic where it is the same one. Code keeps only rows with a value or a pass/fail; the rows are
*read*, not checked: a person confirms them against the certificate before anything is compared. The run is recorded
in ``ai_runs``. Without a model key, or when the file has no text (a photo with no OCR), a person types the values.
"""

from __future__ import annotations

import datetime as dt

from wqops.hub.ai import agent as AG
from wqops.hub.ai import llm as L
from wqops.hub.ai import tools as T
from wqops.hub.quality import coa as CO
from wqops.hub.quality import iqc as IQ
from wqops.i18n import say

MAX_TEXT = 30000


class NoModel(RuntimeError):
    pass


TOOL = {"name": "coa_values", "description": "The values the certificate states.",
        "input_schema": {"type": "object", "properties": {"rows": {"type": "array", "items": {
            "type": "object", "properties": {
                "printed_name": {"type": "string", "description": "the name as printed on the certificate"},
                "characteristic": {"type": "string", "description": "the plan's characteristic it is, if it is one"},
                "value": {"type": "number"}, "passed": {"type": "boolean"}, "unit": {"type": "string"}},
            "required": ["printed_name"]}}}, "required": ["rows"]}}

SYSTEM = (
    "You read a supplier's certificate of analysis. List each test result it states: the name as printed, the value "
    "as a number (or pass/fail for a test without a number) and the unit. When a result is clearly the same as one of "
    "the plan's characteristics given, put that characteristic's name; otherwise leave it out. Copy numbers exactly; "
    "never compute, convert or guess a value. A person checks every row against the certificate.")


def _stated(r: dict) -> bool:
    v = r.get("value")
    return (isinstance(v, (int, float)) and not isinstance(v, bool)) or isinstance(r.get("passed"), bool)


def read(conn, user: dict, cid: int, model, *, today: dt.date) -> dict:
    if model is None or not model.configured():
        raise NoModel(say("there is no model key; enter the values yourself"))
    c = CO.get(conn, cid)
    if c["status"] in ("checked", "void"):
        raise CO.CoaError(say("the certificate is {status}: it is kept as it is", status=c["status"]))
    text = CO.text_of(conn, cid).strip()
    if not text:
        raise CO.CoaError(say("no text could be taken from the file; enter the values yourself"))
    ins = IQ.get(conn, c["inspection_id"])
    chars = IQ.plan(conn, ins["plan_id"])["characteristics"]
    names = "\n".join(f"- {x['name']} ({x['kind']}{', ' + x['unit'] if x.get('unit') else ''})" for x in chars)
    ctx = T.Ctx(conn=conn, user=user, today=today)
    AG.start(ctx, "coa", f"{ins['name']}: {c['file_name']}")
    out = {"engine": "model", "model": model.model, "tool_calls": [], "verified": False, "unverified": [], "usage": {}}
    try:
        ask = f"Item {ins['item_code']}. The plan's characteristics:\n{names}\n\nCertificate:\n{text[:MAX_TEXT]}"
        resp = model.create(SYSTEM, [{"role": "user", "content": ask}], [TOOL], 3000,
                            tool_choice={"type": "tool", "name": "coa_values"})
        use = next((b for b in resp.get("content", []) if b.get("type") == "tool_use"), None)
        if use is None or not isinstance((use.get("input") or {}).get("rows"), list):
            raise L.LlmError(say("the model did not read any value"))
        rows = [r for r in use["input"]["rows"] if isinstance(r, dict) and _stated(r)]
        v = CO.set_values(conn, user["email"], cid, rows, source="ai", ai_run=ctx.run_id)
        out.update(usage=resp.get("usage", {}), answer=say("{n} values read; a person checks them", n=len(rows)),
                   tool_calls=[{"tool": "coa_values", "args": {"certificate": cid}, "ok": True,
                                "summary": say("{n} values read", n=len(rows))}])
        AG.finish(ctx, out)
        return v | {"run": ctx.run_id, "dropped": len(use["input"]["rows"]) - len(rows)}
    except Exception as exc:
        AG.finish(ctx, out | {"engine": "model (failed)", "answer": "", "error": f"{type(exc).__name__}: {exc}"[:1000]})
        raise
