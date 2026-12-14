"""AI on forms (ADR-0040 §5, step 40d): it drafts, people decide.

- **Draft from one sentence**: the model fills a form from what the person wrote. Each value is checked by the same
  rules as a typed one (``engine.clean``, field by field); a value that fails is left empty and listed, never guessed
  into shape. The result is an ordinary draft form of that person: nothing is submitted until they submit it.
- **Summary for the approver**: the facts are worked out here from the records — the amount against the forms of the
  same kind approved before, whether the supplier is on the approved supplier list, the open nonconformances of the
  supplier and of the items. The model only puts them in words; a summary that states a number not among the facts is
  not shown (the facts are, marked as not checked). Without a model key the facts alone are shown.

The model never approves, signs or changes a form type. Every run is recorded in ``ai_runs``.
"""

from __future__ import annotations

import datetime as dt
import re

from wqops.hub.ai import agent as AG
from wqops.hub.ai import llm as L
from wqops.hub.ai import tools as T
from wqops.hub.forms import engine as E
from wqops.hub.forms import service as S
from wqops.i18n import say


class NoModel(RuntimeError):
    pass


_JSON = {"text": "string", "long_text": "string", "number": "number", "money": "number", "date": "string",
         "choice": "string", "person": "string", "department": "string", "item": "string", "supplier": "string",
         "customer": "string"}


def _schema(cfg: dict) -> dict:
    props = {}
    for f in cfg["fields"]:
        if f["type"] == "table":
            props[f["key"]] = {"type": "array", "description": f.get("label") or f["key"], "items": {
                "type": "object", "properties": {c["key"]: {"type": _JSON.get(c["type"], "string")}
                                                 for c in f.get("columns") or []}}}
        elif f["type"] in _JSON:
            p = {"type": _JSON[f["type"]], "description": f.get("label") or f["key"]}
            if f["type"] == "choice":
                p["enum"] = list(f.get("options") or [])
            if f["type"] == "date":
                p["description"] += " (YYYY-MM-DD)"
            props[f["key"]] = p
    return {"name": "fill_form", "description": "Fill in the form from what the person wrote.",
            "input_schema": {"type": "object", "properties": props}}


SYSTEM_DRAFT = (
    "You fill in a company form from what a person wrote. Use only what they wrote and the date given; leave a field "
    "out when they did not say it. Never invent an amount, a supplier, an item code, a person or a date. Persons are "
    "email addresses from the list given.")


def checked(cfg: dict, raw: dict, people: set[str]) -> tuple[dict, list[str]]:
    """Each value checked on its own by the form's rules; what fails is dropped and named."""
    out, dropped = {}, []
    for f in cfg["fields"]:
        if f["type"] == "attachment" or f["key"] not in raw:
            continue
        try:
            got = E.clean({"fields": [{**f, "required": False}]}, {f["key"]: raw[f["key"]]}, people)
        except E.RouteError as exc:
            dropped.append(f"{f.get('label') or f['key']}: {exc}")
            continue
        out.update(got)
    return out, dropped


def draft(conn, user: dict, code: str, text: str, *, org: dict, model, today: dt.date) -> dict:
    if model is None or not model.configured():
        raise NoModel(say("there is no model key; fill in the form yourself"))
    text = (text or "").strip()
    if not text:
        raise S.FormError(say("say what the form is for"))
    t = conn.execute("select * from form_types where code = %s and status = 'enabled'", (code,)).fetchone()
    if t is None:
        raise S.FormError(say("{code} is not an enabled form", code=code))
    cfg = t["config"]
    people = sorted(e for e, p in org["people"].items() if p.get("active", True))
    ctx = T.Ctx(conn=conn, user=user, today=today)
    AG.start(ctx, "form_draft", f"{code}: {text[:500]}")
    out = {"engine": "model", "model": model.model, "tool_calls": [], "verified": True, "unverified": [], "usage": {}}
    try:
        tool = _schema(cfg)
        ask = f"Today is {today.isoformat()}. Form: {cfg.get('label')}.\nPeople: {', '.join(people)}\n\n{text}"
        resp = model.create(SYSTEM_DRAFT, [{"role": "user", "content": ask}], [tool], 2000,
                            tool_choice={"type": "tool", "name": "fill_form"})
        use = next((b for b in resp.get("content", []) if b.get("type") == "tool_use"), None)
        if use is None or not isinstance(use.get("input"), dict):
            raise L.LlmError(say("the model did not fill in the form"))
        values, dropped = checked(cfg, use["input"], set(people))
        d = S.start(conn, user["email"], code, values)
        S.log(conn, user["email"], "drafted by AI", f"run #{ctx.run_id}" + (f"; left empty: {'; '.join(dropped)}"
                                                                           if dropped else ""), doc_id=d["id"])
        out.update(usage=resp.get("usage", {}), answer=d["name"], verified=not dropped, unverified=dropped,
                   tool_calls=[{"tool": "fill_form", "args": {"form": code}, "ok": True,
                                "summary": say("{kept} filled, {dropped} left empty", kept=len(values),
                                               dropped=len(dropped))}])
        AG.finish(ctx, out)
        return {"id": d["id"], "name": d["name"], "values": values, "dropped": dropped, "run": ctx.run_id}
    except Exception as exc:
        AG.finish(ctx, out | {"engine": "model (failed)", "answer": "", "verified": False,
                              "error": f"{type(exc).__name__}: {exc}"[:1000]})
        raise


# ---------------------------------------------------------------- the approver's summary

def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _fmt(x: float) -> str:
    return f"{round(x, 2):g}"


def facts(conn, did: int) -> list[str]:
    """What an approver should know, worked out from the records. Each fact is one plain sentence."""
    d = S.doc_get(conn, did)
    t = S.type_get(conn, d["type_id"])
    cfg, v = t["config"], d["values"] or {}
    out = []
    money = [f for f in cfg["fields"] if f["type"] == "money" and _num(v.get(f["key"])) is not None]
    if money:
        f = money[0]
        amt = _num(v[f["key"]])
        past = [x for x in (_num((r["values"] or {}).get(f["key"])) for r in conn.execute(
            "select d.values from form_docs d join form_types ft on ft.id = d.type_id where ft.code = %s and "
            "d.status = 'approved' and d.id <> %s", (t["code"], did))) if x is not None]
        if past:
            avg = sum(past) / len(past)
            out.append(say("{field} {amount}; the {n} approved before averaged {avg} (highest {top})",
                           field=f.get("label") or f["key"], amount=_fmt(amt), n=len(past), avg=_fmt(avg),
                           top=_fmt(max(past))))
        else:
            out.append(say("{field} {amount}; none of this kind approved before", field=f.get("label") or f["key"],
                           amount=_fmt(amt)))
    for f in cfg["fields"]:
        if f["type"] == "supplier" and v.get(f["key"]):
            s = v[f["key"]]
            asl = conn.execute("select status from asl_entries where supplier = %s and item_code is null order by id "
                               "desc limit 1", (s,)).fetchone()
            out.append(say("supplier {s}: {status} on the approved supplier list", s=s, status=asl["status"])
                       if asl else say("supplier {s}: not on the approved supplier list", s=s))
            ncrs = [r["name"] for r in conn.execute("select name from ncr_records where supplier = %s and status not "
                                                    "in ('closed', 'cancelled') order by id", (s,))]
            out.append(say("open nonconformances of {s}: {list}", s=s, list=", ".join(ncrs)) if ncrs else
                       say("no open nonconformance of {s}", s=s))
    items = sorted({str(x) for f in cfg["fields"] for x in (
        [v.get(f["key"])] if f["type"] == "item" else
        [r.get(c["key"]) for r in (v.get(f["key"]) or []) for c in f.get("columns") or [] if c["type"] == "item"]
        if f["type"] == "table" else []) if x})
    for it in items:
        ncrs = [r["name"] for r in conn.execute("select name from ncr_records where item_code = %s and status not in "
                                                "('closed', 'cancelled') order by id", (it,))]
        if ncrs:
            out.append(say("open nonconformances of item {item}: {list}", item=it, list=", ".join(ncrs)))
    return out


SYSTEM_SUMMARY = (
    "You write a short summary for the person who approves a company form: two or three sentences in plain words. "
    "Use only the facts given; do not add a number, a name or a judgement that is not in them, and do not recommend "
    "approving or rejecting. The person decides.")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def _numbers(s: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(s)}


def summary(conn, user: dict, did: int, model, *, today: dt.date) -> dict:
    d = S.doc_get(conn, did)
    if user["email"] != d["applicant"] and not conn.execute(
            "select 1 from form_tasks where doc_id = %s and assignee = %s", (did, user["email"])).fetchone():
        raise PermissionError(say("this form is not yours to see"))
    fs = facts(conn, did)
    if model is None or not model.configured() or not fs:
        return {"facts": fs, "text": None, "checked": None, "run": None}
    ctx = T.Ctx(conn=conn, user=user, today=today)
    AG.start(ctx, "form_summary", d["name"])
    out = {"engine": "model", "model": model.model, "tool_calls": [], "verified": True, "unverified": [], "usage": {}}
    try:
        label = S.type_get(conn, d["type_id"])["config"].get("label")
        ask = f"Form {d['name']} ({label}), from {d['applicant']}.\nFacts:\n" + "\n".join(f"- {x}" for x in fs)
        resp = model.create(SYSTEM_SUMMARY, [{"role": "user", "content": ask}], [], 600)
        text = L._text(resp.get("content")).strip()
        extra = sorted(_numbers(text) - _numbers(ask))
        out.update(usage=resp.get("usage", {}), answer=text, verified=not extra, unverified=extra)
        AG.finish(ctx, out)
        return {"facts": fs, "text": None if extra else text, "checked": not extra, "run": ctx.run_id,
                "unchecked_numbers": extra}
    except Exception as exc:
        AG.finish(ctx, out | {"engine": "model (failed)", "answer": "", "verified": False,
                              "error": f"{type(exc).__name__}: {exc}"[:1000]})
        raise
