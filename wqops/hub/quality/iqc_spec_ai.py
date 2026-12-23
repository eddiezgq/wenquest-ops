"""The model reads the product specification and proposes an inspection plan (ADR-0060). It gives the words each value
stands on; iqc_spec.py keeps only what those words hold. The result is a draft a person checks and another enables. The
run is recorded in ``ai_runs``."""

from __future__ import annotations

import datetime as dt

from wqops.hub.ai import agent as AG
from wqops.hub.ai import llm as L
from wqops.hub.ai import tools as T
from wqops.hub.quality import iqc as I
from wqops.hub.quality import iqc_spec as SP
from wqops.i18n import say

SEV = {"type": "string", "enum": ["critical", "major", "minor"]}
TOOL = {"name": "inspection_plan", "description": "What to check when a lot of this item arrives.",
        "input_schema": {"type": "object", "required": ["layers", "characteristics"], "properties": {
            "layers": {"type": "array", "items": {"type": "object", "required": ["name", "how"], "properties": {
                "name": {"type": "string"},
                "how": {"type": "string", "enum": ["table", "fixed", "ask"]},
                "n": {"type": "integer"}, "quote": {"type": "string"}}}},
            "characteristics": {"type": "array", "items": {
                "type": "object", "required": ["name", "kind", "layer", "quote"], "properties": {
                    "name": {"type": "string"}, "kind": {"type": "string", "enum": ["measured", "attribute"]},
                    "layer": {"type": "string"}, "severity": SEV, "method": {"type": "string"},
                    "unit": {"type": "string"}, "nominal": {"type": "number"}, "minus": {"type": "number"},
                    "plus": {"type": "number"}, "lsl": {"type": "number"}, "usl": {"type": "number"},
                    "quote": {"type": "string"}, "tolerance_quote": {"type": "string"},
                    "defects": {"type": "array", "items": {"type": "object", "required": ["name", "severity"],
                                                           "properties": {"name": {"type": "string"},
                                                                          "severity": SEV}}}}}}}}}

SYSTEM = (
    "You draft an incoming inspection plan from a product specification, for the buyer's own inspection when a lot "
    "arrives. Leave out what the supplier tests and what is only done once (raw materials, biocompatibility, "
    "stability). Group the checks in layers by what is sampled: for example shipping carton, inner bag, single pack, "
    "and pieces that are measured or taken apart. A layer's 'how' is 'table' when the specification sends you to the "
    "sampling procedure or an AQL and single packs or pieces are counted, 'fixed' when it states the number (quote "
    "it), otherwise 'ask'. Every characteristic has a quote: words copied exactly from the specification, at most 25 "
    "words. For a measured one of a table by item, quote the item's whole row, give the nominal from that row, and put "
    "the words with the tolerance (the column heading, for example) in tolerance_quote with minus and plus; when the "
    "specification states limits, give lsl and usl instead. Take every dimension of the item's row that has a "
    "tolerance. What the specification asks for without a number is an attribute, not measured. Never compute, "
    "convert or guess a number; leave out what "
    "is not written. severity is how bad failing it is, only if the specification says so. List as defects the "
    "defects the specification classifies for the buyer's inspection, each in the specification's own short words, "
    "under the characteristic they belong to. Keep names under 60 characters and methods under 200. A person checks "
    "all of it.")


class NoModel(RuntimeError):
    pass


def draft(conn, user: dict, item_code: str, aql, model, *, also=(), chapters=None, today: dt.date) -> dict:
    """Draft plans for the item, and by code for the other items of the same product named in ``also``."""
    if model is None or not model.configured():
        raise NoModel(say("there is no model key; write the plan yourself"))
    item_code = str(item_code or "").strip()
    spec = SP.chapters(conn, user, item_code)
    also = [x for x in dict.fromkeys(str(a).strip() for a in also) if x and x != item_code]
    strange = [x for x in also if x not in spec["items"]]
    if strange:
        raise SP.SpecError(say("{list}: not an item of this specification", list=", ".join(strange)))
    busy = [r["item_code"] for r in conn.execute("select item_code from iqc_plans where status = 'draft' and item_code "
                                                 "= any(%s) order by 1", ([item_code, *also],))]
    if busy:
        raise SP.SpecError(say("{list}: there is a draft plan already; change or discard it first",
                               list=", ".join(busy)))
    docs = SP.texts(conn, spec, chapters)
    ctx = T.Ctx(conn=conn, user=user, today=today)
    AG.start(ctx, "plan_draft", f"{item_code}: " + ", ".join(f"{d['number']}.{d['revision']}" for d in docs))
    out = {"engine": "model", "model": model.model, "tool_calls": [], "verified": True, "unverified": [], "usage": {}}
    try:
        text = "\n\n".join(f"=== {d['number']} revision {d['revision']}: {d['title']}\n{d['text']}" for d in docs)
        resp = model.create(SYSTEM, [{"role": "user", "content": f"Item: {item_code} ({spec['family']})\n\n{text}"}],
                            [TOOL], 14000, tool_choice={"type": "tool", "name": "inspection_plan"})
        if resp.get("stop_reason") == "max_tokens":
            raise L.LlmError(say("the model's answer was cut off"))
        use = next((b for b in resp.get("content", []) if b.get("type") == "tool_use"), None)
        if use is None or not isinstance(use.get("input"), dict):
            raise L.LlmError(say("the model did not draft a plan"))
        d = SP.build(docs, item_code, spec["items"], use["input"])
        made = []
        with conn.transaction():
            for code, x in [(item_code, d), *((o, SP.for_other(docs, d, item_code, o, spec["items"])) for o in also)]:
                p = I.new_plan(conn, user["email"], code, aql, x["characteristics"], layers=x["layers"] or None,
                               accept={"critical": 0, "major": 0, "minor": 0}, sources=x["sources"])
                made.append({"id": p["id"], "item_code": code,
                             "to_check": sum(bool(s["problem"]) for s in x["sources"]["chars"].values())})
        wrong = [n for n, s in d["sources"]["chars"].items() if s["problem"]]
        out.update(usage=resp.get("usage", {}), verified=not wrong, unverified=wrong,
                   answer=say("{n} characteristics drafted for {item}", n=len(d["characteristics"]), item=item_code),
                   tool_calls=[{"tool": "inspection_plan", "args": {"item": item_code}, "ok": True,
                                "summary": say("{n} characteristics drafted for {item}",
                                               n=len(d["characteristics"]), item=item_code)}])
        AG.finish(ctx, out)
        return {"plans": made, "run": ctx.run_id}
    except Exception as exc:
        AG.finish(ctx, out | {"engine": "model (failed)", "answer": "", "error": f"{type(exc).__name__}: {exc}"[:1000]})
        raise
