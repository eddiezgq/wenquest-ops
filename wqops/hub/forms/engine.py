"""The general form and approval engine, ADR-0040 step 40a. Pure functions: a form type's configuration is checked
here, a submitted form's route is worked out here, and every decision moves the route here. The database, signatures
and pages are in forms/service.py. No AI, no network, no database (tests/test_isolation.py).

A form type is a configuration with a version:

    {"code": "purchase_request", "label": "Purchase request", "numbering": "PR",
     "fields": [{"key": "amount", "label": "Amount", "type": "money", "required": true}, ...],
     "steps": [{"id": "head", "label": "Department head", "approvers": [{"dept_head": true}], "mode": "any"},
               {"id": "gm", "label": "General manager", "approvers": [{"role": "owner"}], "sign": true,
                "when": {"field": "amount", "op": ">", "value": 5000}},
               {"parallel": [[{"id": "qa", ...}], [{"id": "fin", ...}]]}],
     "cc": [{"role": "purchasing"}]}

Who approves a step: a named person, everyone with a role, the head of the applicant's department, the applicant's
manager chain (``{"chain": 2}``: their manager, then that manager's manager, one step each), or the person chosen in a
person field of the form. ``mode`` "any" (one approval is enough) or "all" (everyone). ``when`` skips a step whose
condition is false; conditions can be combined with ``all`` / ``any``. Parallel branches run at the same time and the
form goes on when all of them are through.

Red lines that no configuration removes (ADR-0010): the applicant never approves their own form; a step with no one
to approve it stops the form at submission (unknown is not approval); a rejected, withdrawn or approved form is
final; every decision is kept.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import math
import re

from wqops.i18n import say

FIELD_TYPES = ("text", "long_text", "number", "money", "date", "choice", "person", "department", "item",
               "supplier", "customer", "attachment", "table")
COLUMN_TYPES = ("text", "number", "money", "date", "choice", "item")
OPS = (">", ">=", "<", "<=", "==", "!=", "in")
MODES = ("any", "all")
AFTER = ("material_request", "tasks")
KEY = re.compile(r"[a-z][a-z0-9_]{0,39}")
CODE = re.compile(r"[a-z][a-z0-9_]{1,39}")
PREFIX = re.compile(r"[A-Z][A-Z0-9]{0,5}")
MAX_CHAIN = 5


class ConfigError(ValueError):
    pass


class RouteError(ValueError):
    pass


# ---------------------------------------------------------------- the configuration

def _steps(steps) -> list[dict]:
    """Every step, parallel branches included, in order."""
    out = []
    for s in steps or []:
        if isinstance(s, dict) and "parallel" in s:
            for br in s["parallel"] or []:
                out += _steps(br)
        else:
            out.append(s)
    return out


def _check_cond(c, fields: dict, where: str) -> list[str]:
    if not isinstance(c, dict):
        return [say("{where}: a condition is an object", where=where)]
    if "all" in c or "any" in c:
        parts = c.get("all", c.get("any"))
        if not isinstance(parts, list) or not parts:
            return [say("{where}: all / any takes a list of conditions", where=where)]
        return [e for p in parts for e in _check_cond(p, fields, where)]
    errs = []
    f = fields.get(c.get("field"))
    if f is None:
        errs.append(say("{where}: the condition's field {field} is not on the form", where=where,
                        field=c.get("field")))
    if c.get("op") not in OPS:
        errs.append(say("{where}: the operator is one of {ops}", where=where, ops=" ".join(OPS)))
    if c.get("op") == "in" and not isinstance(c.get("value"), list):
        errs.append(say("{where}: in takes a list", where=where))
    if f is not None and f["type"] in ("number", "money") and c.get("op") in (">", ">=", "<", "<=") \
            and not isinstance(c.get("value"), (int, float)):
        errs.append(say("{where}: compare {field} with a number", where=where, field=f["key"]))
    return errs


def _check_approvers(specs, fields: dict, roles: set[str], where: str) -> list[str]:
    if not isinstance(specs, list) or not specs:
        return [say("{where}: say who approves", where=where)]
    errs = []
    for a in specs:
        if not isinstance(a, dict) or len(a) != 1:
            errs.append(say("{where}: each approver is one of person, role, dept_head, chain, field", where=where))
            continue
        (k, v), = a.items()
        if k == "person" and not (isinstance(v, str) and "@" in v):
            errs.append(say("{where}: person is an email address", where=where))
        elif k == "role" and v not in roles:
            errs.append(say("{where}: {role} is not a role", where=where, role=v))
        elif k == "dept_head" and v is not True:
            errs.append(say("{where}: dept_head is true", where=where))
        elif k == "chain" and not (isinstance(v, int) and 1 <= v <= MAX_CHAIN):
            errs.append(say("{where}: chain is 1 to {n} levels", where=where, n=MAX_CHAIN))
        elif k == "everyone" and v is not True:
            errs.append(say("{where}: everyone is true", where=where))
        elif k == "field" and (fields.get(v) or {}).get("type") != "person":
            errs.append(say("{where}: {field} is not a person field of the form", where=where, field=v))
        elif k not in ("person", "role", "dept_head", "chain", "field", "everyone"):
            errs.append(say("{where}: each approver is one of person, role, dept_head, chain, field", where=where))
    return errs


def validate(cfg, roles: set[str]) -> list[str]:  # noqa: PLR0912, PLR0915 - one check after another
    """What is wrong with a form type's configuration; empty when it can be enabled."""
    if not isinstance(cfg, dict):
        return [say("the configuration is an object")]
    errs = []
    if not CODE.fullmatch(str(cfg.get("code") or "")):
        errs.append(say("code: small letters, digits and _, starting with a letter"))
    if not str(cfg.get("label") or "").strip():
        errs.append(say("label: give the form a name"))
    if not PREFIX.fullmatch(str(cfg.get("numbering") or "")):
        errs.append(say("numbering: 1 to 6 capital letters or digits, starting with a letter"))
    fields = {}
    for i, f in enumerate(cfg.get("fields") or []):
        where = say("field {n}", n=i + 1)
        if not isinstance(f, dict) or not KEY.fullmatch(str(f.get("key") or "")):
            errs.append(say("{where}: key is small letters, digits and _", where=where))
            continue
        if f["key"] in fields:
            errs.append(say("{where}: {key} is there twice", where=where, key=f["key"]))
        if f.get("type") not in FIELD_TYPES:
            errs.append(say("{where}: the type is one of {types}", where=where, types=" ".join(FIELD_TYPES)))
        if f.get("type") == "choice" and not (isinstance(f.get("options"), list) and f["options"]):
            errs.append(say("{where}: a choice needs options", where=where))
        if f.get("type") == "table":
            cols = f.get("columns")
            if not isinstance(cols, list) or not cols or any(
                    not isinstance(c, dict) or not KEY.fullmatch(str(c.get("key") or ""))
                    or c.get("type") not in COLUMN_TYPES for c in cols):
                errs.append(say("{where}: a table needs columns with a key and a type ({types})", where=where,
                                types=" ".join(COLUMN_TYPES)))
        fields[f["key"]] = f
    if not fields:
        errs.append(say("fields: at least one"))
    steps = cfg.get("steps")
    if not isinstance(steps, list) or not steps:
        errs.append(say("steps: at least one"))
        steps = []
    for s in steps:
        if isinstance(s, dict) and "parallel" in s:
            br = s["parallel"]
            if not isinstance(br, list) or len(br) < 2 or any(not isinstance(b, list) or not b for b in br):
                errs.append(say("parallel: two or more branches, each a list of steps"))
            elif any(isinstance(x, dict) and "parallel" in x for b in br for x in b):
                errs.append(say("parallel: branches do not hold parallel branches"))
    ids = set()
    for s in _steps(steps):
        if not isinstance(s, dict) or not KEY.fullmatch(str(s.get("id") or "")):
            errs.append(say("each step has an id: small letters, digits and _"))
            continue
        where = say("step {id}", id=s["id"])
        if s["id"] in ids:
            errs.append(say("{where}: the id is used twice", where=where))
        ids.add(s["id"])
        errs += _check_approvers(s.get("approvers"), fields, roles, where)
        if s.get("mode", "any") not in MODES:
            errs.append(say("{where}: mode is any or all", where=where))
        if s.get("when") is not None:
            errs += _check_cond(s["when"], fields, where)
        if s.get("due_hours") is not None and not (isinstance(s["due_hours"], int) and s["due_hours"] > 0):
            errs.append(say("{where}: due_hours is a whole number of hours", where=where))
        if not isinstance(s.get("sign", False), bool):
            errs.append(say("{where}: sign is true or false", where=where))
        if s.get("due_field") is not None and (fields.get(s["due_field"]) or {}).get("type") != "date":
            errs.append(say("{where}: due_field is a date field of the form", where=where))
    if cfg.get("cc") is not None:
        errs += _check_approvers(cfg["cc"], fields, roles, say("cc"))
    errs += _check_after(cfg.get("after"), fields)
    return errs


def _cols(f: dict | None) -> set[str]:
    return {c.get("key") for c in (f or {}).get("columns") or [] if isinstance(c, dict)}


def _check_after(after, fields: dict) -> list[str]:
    """What an approved form can lead to, and the fields each needs."""
    if after is None:
        return []
    if not isinstance(after, list) or any(a not in AFTER for a in after):
        return [say("after: one or more of {list}", list=", ".join(AFTER))]
    errs = []
    if "material_request" in after and not {"item", "qty"} <= _cols(fields.get("lines")):
        errs.append(say("after material_request: a table lines with the columns item and qty"))
    if "tasks" in after and not {"task", "owner"} <= _cols(fields.get("actions")):
        errs.append(say("after tasks: a table actions with the columns task and owner (and due)"))
    return errs


def fingerprint(cfg: dict) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# ---------------------------------------------------------------- values

def _num(v, what: str) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError) as exc:
        raise RouteError(say("{what} is a number", what=what)) from exc
    if not math.isfinite(x):
        raise RouteError(say("{what} is a number", what=what))
    return x


def clean(cfg: dict, values, people: set[str]) -> dict:  # noqa: PLR0912 - one branch a field type
    """The form's values, checked against its fields; required ones are needed."""
    if not isinstance(values, dict):
        raise RouteError(say("the values are an object"))
    out = {}
    for f in cfg["fields"]:
        k, label = f["key"], f.get("label") or f["key"]
        v = values.get(k, f.get("default"))
        if v in (None, "", []):
            if f.get("required"):
                raise RouteError(say("{field} is needed", field=label))
            continue
        t = f["type"]
        if t in ("number", "money"):
            v = _num(v, label)
            if f.get("min") is not None and v < f["min"]:
                raise RouteError(say("{field} is at least {n}", field=label, n=f["min"]))
            if f.get("max") is not None and v > f["max"]:
                raise RouteError(say("{field} is at most {n}", field=label, n=f["max"]))
        elif t == "date":
            try:
                v = dt.date.fromisoformat(str(v)).isoformat()
            except ValueError as exc:
                raise RouteError(say("{field} is a date", field=label)) from exc
        elif t == "choice":
            if v not in f["options"]:
                raise RouteError(say("{field} is one of: {options}", field=label,
                                     options=", ".join(map(str, f["options"]))))
        elif t == "person":
            v = str(v).strip().lower()
            if v not in people:
                raise RouteError(say("{field}: {v} is not a person in the company", field=label, v=v))
        elif t == "table":
            if not isinstance(v, list):
                raise RouteError(say("{field} is a list of rows", field=label))
            rows = []
            for r in v:
                if not isinstance(r, dict):
                    raise RouteError(say("{field} is a list of rows", field=label))
                row = {}
                for c in f["columns"]:
                    x = r.get(c["key"])
                    if x in (None, ""):
                        continue
                    row[c["key"]] = _num(x, f"{label}: {c.get('label') or c['key']}") \
                        if c["type"] in ("number", "money") else str(x).strip()[:500]
                if row:
                    rows.append(row)
            if f.get("required") and not rows:
                raise RouteError(say("{field} is needed", field=label))
            v = rows
        else:
            v = str(v).strip()[:4000 if t == "long_text" else 500]
        out[k] = v
    return out


def holds(c: dict, values: dict) -> bool:  # noqa: PLR0911 - one answer per operator
    """Whether a condition holds for the form's values; a missing value makes a comparison false."""
    if "all" in c:
        return all(holds(x, values) for x in c["all"])
    if "any" in c:
        return any(holds(x, values) for x in c["any"])
    v, op, w = values.get(c["field"]), c["op"], c.get("value")
    if v is None:
        return op == "!=" and w is not None
    if op == "in":
        return v in w
    if op in ("==", "!="):
        return (v == w) == (op == "==")
    try:
        a, b = float(v), float(w)
    except (TypeError, ValueError):
        return False
    return {">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}[op]


# ---------------------------------------------------------------- the route

def _approvers(spec: dict, values: dict, org: dict, applicant: str) -> list[list[str]]:
    """The people a spec names: a list of levels (one level, or one per level of a chain). Only active people."""
    people = {e: p for e, p in org["people"].items() if p.get("active", True)}
    return [[e for e in lv if e in people] for lv in _named(spec, values, org, applicant)]


def _named(spec: dict, values: dict, org: dict, applicant: str) -> list[list[str]]:
    (k, v), = spec.items()
    people = org["people"]
    if k == "everyone":
        return [sorted(people)]
    if k == "person":
        return [[v.lower()] if v.lower() in people else []]
    if k == "role":
        return [sorted(e for e, p in people.items() if v in p["roles"])]
    if k == "field":
        return [[values[v]] if values.get(v) else []]
    if k == "dept_head":
        d = people.get(applicant, {}).get("department")
        head = (org["departments"].get(d) or {}).get("head")
        return [[head] if head else []]
    levels, who = [], applicant
    for _ in range(v):
        who = people.get(who, {}).get("reports_to")
        levels.append([who] if who else [])
        if not who:
            break
    return levels


def _instead(specs: list[dict], org: dict, applicant: str) -> list[str]:
    kinds, people = {k for s in specs for k in s}, org["people"]
    # only where the company named someone for it; a named person who left is put right by hand
    if not org.get("fallback") or not kinds <= {"dept_head", "chain", "role"}:
        return []
    boss = people.get(applicant, {}).get("reports_to") if "dept_head" in kinds else None
    return next(([e] for e in [boss, *org["fallback"]]
                 if e and e != applicant and e in people and people[e].get("active", True)), [])


def route(cfg: dict, values: dict, org: dict, applicant: str) -> dict:
    """The route of a submitted form: stages in order; each stage one or more branches; each branch steps with the
    people who approve them. Raises RouteError when a step has no one who may approve it.

    ``org``: {"people": {email: {"roles", "department", "reports_to", "active"}}, "departments": {id: {"head"}},
    "fallback": [email]}. A step for a department head, manager or role nobody holds goes to the applicant's manager
    (a head's step) or to the first of ``fallback`` who is not the applicant (ADR-0051); the same person is not asked
    twice that way, unless the later step is signed."""
    stages, missing, stood_in = [], [], {}

    def steps_of(seq) -> list[dict]:
        out = []
        for s in seq:
            if s.get("when") is not None and not holds(s["when"], values):
                continue
            levels: list[list[str]] = [[]]
            for spec in s["approvers"]:
                got = _approvers(spec, values, org, applicant)
                while len(levels) < len(got):
                    levels.append([])
                for i, ppl in enumerate(got):
                    levels[i] += ppl
            for i, lv in enumerate(levels):
                who = sorted({p for p in lv if p != applicant and org["people"].get(p, {}).get("active", True)})
                label = s.get("label") or s["id"]
                if not who:
                    who = _instead(s["approvers"], org, applicant)
                    if not who:
                        missing.append(label)
                    elif stood_in.get(who[0], -1) >= bool(s.get("sign")):
                        continue
                    else:
                        stood_in[who[0]] = bool(s.get("sign"))
                out.append({"id": s["id"] if len(levels) == 1 else f"{s['id']}_{i + 1}", "step": s["id"],
                            "label": label if len(levels) == 1 else f"{label} ({i + 1})", "approvers": who,
                            "mode": s.get("mode", "any"), "sign": bool(s.get("sign")),
                            "due_hours": s.get("due_hours"), "due_on": values.get(s["due_field"])
                            if s.get("due_field") else None, "added_by": None})
        return out

    for s in cfg["steps"]:
        if "parallel" in s:
            branches = [b for b in (steps_of(br) for br in s["parallel"]) if b]
            if branches:
                stages.append({"branches": branches})
        else:
            got = steps_of([s])
            if got:
                stages.append({"branches": [got]})
    if missing:
        raise RouteError(say("no one may approve: {steps} (set who approves when nobody else is set, under Forms and "
                             "approvals, or give someone the role)", steps=", ".join(missing)))
    if not stages:
        raise RouteError(say("no step applies to this form"))
    cc = sorted({p for spec in cfg.get("cc") or [] for lv in _approvers(spec, values, org, applicant) for p in lv
                 if p != applicant})
    return {"stages": stages, "cc": cc, "stage": 0, "cursor": [0] * len(stages[0]["branches"]), "done": []}


def current(r: dict) -> list[tuple[int, dict]]:
    """The steps waiting now: (branch index, step) for each branch of the current stage not yet through."""
    st = r["stages"][r["stage"]]
    return [(b, br[r["cursor"][b]]) for b, br in enumerate(st["branches"]) if r["cursor"][b] < len(br)]


def advance(r: dict, branch: int) -> tuple[dict, bool]:
    """The route after the current step of ``branch`` is through; True when the whole route is through."""
    r = copy.deepcopy(r)
    r["cursor"][branch] += 1
    st = r["stages"][r["stage"]]
    if all(r["cursor"][b] >= len(br) for b, br in enumerate(st["branches"])):
        r["stage"] += 1
        if r["stage"] >= len(r["stages"]):
            return r, True
        r["cursor"] = [0] * len(r["stages"][r["stage"]]["branches"])
    return r, False


def positions(r: dict) -> list[dict]:
    """Every step of the route with where it is: [{stage, branch, index, id, label}] in order."""
    return [{"stage": si, "branch": bi, "index": i, "id": s["id"], "label": s["label"]}
            for si, st in enumerate(r["stages"]) for bi, br in enumerate(st["branches"]) for i, s in enumerate(br)]


def back_to(r: dict, step_id: str) -> dict:
    """The route sent back to an earlier step: that step waits again and every step after it is decided again; in
    its own stage, the other parallel branches keep what they had done."""
    target = next((p for p in positions(r) if p["id"] == step_id), None)
    if target is None:
        raise RouteError(say("{step} is not a step of this form", step=step_id))
    if target["stage"] > r["stage"] or (target["stage"] == r["stage"]
                                        and target["index"] >= r["cursor"][target["branch"]]):
        raise RouteError(say("send it back to a step already through"))
    r = copy.deepcopy(r)
    if target["stage"] < r["stage"]:
        r["stage"] = target["stage"]
        r["cursor"] = [len(br) for br in r["stages"][r["stage"]]["branches"]]
    r["cursor"][target["branch"]] = target["index"]
    return r


def add_step(r: dict, branch: int, people: list[str], *, label: str, by: str, before: bool) -> dict:
    """加签: one more step in the current branch, before the current step (it waits first) or just after it."""
    r = copy.deepcopy(r)
    br = r["stages"][r["stage"]]["branches"][branch]
    at = r["cursor"][branch] + (0 if before else 1)
    n = sum(1 for p in positions(r) if p["id"].startswith("added_")) + 1
    br.insert(at, {"id": f"added_{n}", "step": "added", "label": label, "approvers": sorted(set(people)),
                   "mode": "all", "sign": False, "due_hours": None, "added_by": by})
    return r
