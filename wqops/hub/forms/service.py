"""Forms and approvals in the database, ADR-0040 step 40a. The rules are in forms/engine.py; here they are kept:
form types and their versions, forms and their routes, the tasks of the people who approve, decisions and the log.

- A form type is drafted, checked and enabled with a signature by someone who did not edit it; then it is fixed.
  A new version starts as a copy; enabling it retires the old one. Forms keep the version they were started on.
- A form is drafted by its applicant, then submitted: its values are checked and its route worked out. Each step
  waiting gives a task to each of its approvers (or their stand-in while they are away). "Any" steps go on with the
  first approval, "all" steps when everyone has approved. A signed step needs the approver's password.
- An approver approves, rejects (the form ends), sends it back to the applicant or to an earlier step, hands the task
  to someone else, or adds an approver before or after themself. The applicant may withdraw a form in progress.
- Copies (cc) go to the people named, who mark them read.
Plain code: no AI, no network.
"""

from __future__ import annotations

import datetime as dt

from psycopg.types.json import Json

from wqops.hub import notices as N
from wqops.hub.forms import engine as E
from wqops.hub.quality import records as Q
from wqops.i18n import say

FINAL = ("approved", "rejected", "withdrawn")


class FormError(ValueError):
    pass


def _iso(row):
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(row).items()}


def log(conn, email: str | None, action: str, note: str = "", *, doc_id: int | None = None,
        type_id: int | None = None) -> None:
    conn.execute("insert into form_log (doc_id, type_id, email, action, note) values (%s, %s, %s, %s, %s)",
                 (doc_id, type_id, email, action, (note or "")[:2000]))


# ---------------------------------------------------------------- who is who

def fallback(conn) -> list[str]:
    r = conn.execute("select approvers from form_settings").fetchone()
    return list(r["approvers"]) if r else []


def org(conn, manifest: dict) -> dict:
    """People (active accounts, their roles and department) and who heads a department and who reports to whom,
    from the company file or, where it says nothing, from the workspace; and who approves when nobody is set."""
    people = {r["email"]: {"roles": list(r["roles"] or []), "department": r["department"], "active": r["active"],
                           "name": r["name"], "reports_to": r["reports_to"]}
              for r in conn.execute("select email, name, roles, department, active, reports_to from users")}
    for p in manifest.get("people") or []:
        e = str(p.get("email") or "").lower()
        if e in people and p.get("reports_to"):
            people[e]["reports_to"] = str(p["reports_to"]).lower()
    return {"people": people, "fallback": fallback(conn),
            "departments": {d["id"]: {"head": str(d["head"]).lower() if d.get("head") else None}
                            for d in manifest.get("departments") or []}}


# ---------------------------------------------------------------- form types

def type_get(conn, tid: int, lock: bool = False) -> dict:
    sql = "select * from form_types where id = %s for update" if lock else "select * from form_types where id = %s"
    r = conn.execute(sql, (tid,)).fetchone()
    if r is None:
        raise KeyError(tid)
    return r


def type_create(conn, email: str, cfg: dict) -> dict:
    """A new form type (version 1), or a new draft version of an enabled one with the same code."""
    code = str((cfg or {}).get("code") or "")
    if not E.CODE.fullmatch(code):
        raise FormError(say("code: small letters, digits and _, starting with a letter"))
    with conn.transaction():
        prev = conn.execute("select * from form_types where code = %s order by version desc limit 1",
                            (code,)).fetchone()
        if prev and prev["status"] == "draft":
            raise FormError(say("{code} already has a draft: change that one", code=code))
        t = conn.execute("insert into form_types (code, version, previous_id, config, editors, created_by) values "
                         "(%s, %s, %s, %s, %s, %s) returning *",
                         (code, (prev["version"] + 1) if prev else 1, prev["id"] if prev else None, Json(cfg),
                          [email], email)).fetchone()
        log(conn, email, "form type drafted", f"{code} v{t['version']}", type_id=t["id"])
    return t


def type_update(conn, email: str, tid: int, cfg: dict) -> dict:
    with conn.transaction():
        t = type_get(conn, tid, lock=True)
        if t["status"] != "draft":
            raise FormError(say("the form type is {status}: start a new version to change it", status=t["status"]))
        if (cfg or {}).get("code") != t["code"]:
            raise FormError(say("the code stays {code}", code=t["code"]))
        editors = t["editors"] if email in t["editors"] else [*t["editors"], email]
        t = conn.execute("update form_types set config = %s, editors = %s, updated_at = now() where id = %s "
                         "returning *", (Json(cfg), editors, tid)).fetchone()
        log(conn, email, "form type changed", type_id=tid)
    return t


def type_enable(conn, user: dict, tid: int, password: str, roles: set[str]) -> dict:
    t = type_get(conn, tid)
    if t["status"] != "draft":
        raise FormError(say("enable a draft"))
    if user["email"] == t["created_by"] or user["email"] in t["editors"]:
        raise PermissionError(say("someone who did not edit the form type enables it"))
    errs = E.validate(t["config"], roles)
    if errs:
        raise FormError(say("fix first: {list}", list="; ".join(errs)))
    Q.check_signer(conn, user, password)
    with conn.transaction():
        conn.execute("update form_types set status = 'retired', updated_at = now() where code = %s and "
                     "status = 'enabled'", (t["code"],))
        Q._sign(conn, user, say("Form type enabled"), "form_type", tid, f"{t['code']} v{t['version']}")
        t = conn.execute("update form_types set status = 'enabled', enabled_by = %s, enabled_at = now(), "
                         "fingerprint = %s, updated_at = now() where id = %s returning *",
                         (user["email"], E.fingerprint(t["config"]), tid)).fetchone()
        log(conn, user["email"], "form type enabled", t["fingerprint"], type_id=tid)
    return t


def types(conn) -> list[dict]:
    return [_iso(r) | {"label": r["config"].get("label"), "numbering": r["config"].get("numbering")}
            for r in conn.execute("select * from form_types where status in ('draft', 'enabled') "
                                  "order by code, version desc")]


# ---------------------------------------------------------------- forms

def doc_get(conn, did: int, lock: bool = False) -> dict:
    sql = "select * from form_docs where id = %s for update" if lock else "select * from form_docs where id = %s"
    r = conn.execute(sql, (did,)).fetchone()
    if r is None:
        raise KeyError(did)
    return r


def start(conn, email: str, code: str, values: dict | None = None) -> dict:
    with conn.transaction():
        t = conn.execute("select * from form_types where code = %s and status = 'enabled'", (code,)).fetchone()
        if t is None:
            raise FormError(say("{code} is not an enabled form", code=code))
        name = Q._next_name(conn, "form_docs", t["config"]["numbering"])
        d = conn.execute("insert into form_docs (name, type_id, applicant, values) values (%s, %s, %s, %s) "
                         "returning *", (name, t["id"], email, Json(values or {}))).fetchone()
        log(conn, email, "started", doc_id=d["id"])
    return d


def save(conn, email: str, did: int, values: dict) -> dict:
    with conn.transaction():
        d = doc_get(conn, did, lock=True)
        if d["applicant"] != email:
            raise PermissionError(say("only the applicant changes the form"))
        if d["status"] not in ("draft", "returned"):
            raise FormError(say("the form is {status}: it cannot be changed", status=d["status"]))
        return conn.execute("update form_docs set values = %s, updated_at = now() where id = %s returning *",
                            (Json(values if isinstance(values, dict) else {}), did)).fetchone()


def _tell(conn, d: dict, email: str, kind: str) -> None:
    label = conn.execute("select config->>'label' as l from form_types where id = %s", (d["type_id"],)).fetchone()["l"]
    N.notify(conn, email, kind, label or "", d["name"], f"/forms/{d['id']}")


def _people(o: dict) -> set[str]:
    return {e for e, p in o["people"].items() if p.get("active", True)}


def _stand_in(conn, email: str, today: dt.date) -> str | None:
    r = conn.execute("select delegate from form_delegations where email = %s and ended_at is null and "
                     "%s between starts_on and ends_on order by id desc limit 1", (email, today)).fetchone()
    return r["delegate"] if r else None


def _open_tasks(conn, d: dict, *, today: dt.date) -> None:
    """Tasks for every step waiting now that has none open."""
    rnd = _round(conn, d["id"])
    for b, s in E.current(d["route"]):
        if conn.execute("select 1 from form_tasks where doc_id = %s and round = %s and step_id = %s and branch = %s "
                        "and state = 'open'", (d["id"], rnd, s["id"], b)).fetchone():
            continue
        due = s.get("due_hours")
        for who in s["approvers"]:
            sub = _stand_in(conn, who, today)
            sub = sub if sub and sub != d["applicant"] else None
            conn.execute("insert into form_tasks (doc_id, round, step_id, branch, assignee, on_behalf_of, due_at) "
                         "values (%s, %s, %s, %s, %s, %s, coalesce(%s::date + interval '1 day', "
                         "now() + make_interval(hours => %s)))",
                         (d["id"], rnd, s["id"], b, sub or who, who if sub else None, s.get("due_on"), due))
            _tell(conn, d, sub or who, "task")


def _round(conn, did: int) -> int:
    return conn.execute("select count(*) as n from form_log where doc_id = %s and action = 'submitted'",
                        (did,)).fetchone()["n"]


def submit(conn, email: str, did: int, o: dict, *, today: dt.date) -> dict:
    with conn.transaction():
        d = doc_get(conn, did, lock=True)
        if d["applicant"] != email:
            raise PermissionError(say("only the applicant submits the form"))
        if d["status"] not in ("draft", "returned"):
            raise FormError(say("the form is {status}: it cannot be submitted", status=d["status"]))
        cfg = type_get(conn, d["type_id"])["config"]
        try:
            vals = E.clean(cfg, d["values"], _people(o))
            r = E.route(cfg, vals, o, email)
        except E.RouteError as exc:
            raise FormError(str(exc)) from exc
        d = conn.execute("update form_docs set values = %s, route = %s, status = 'in_progress', submitted_at = now(), "
                         "updated_at = now() where id = %s returning *", (Json(vals), Json(r), did)).fetchone()
        log(conn, email, "submitted", doc_id=did)
        _open_tasks(conn, d, today=today)
        rnd = _round(conn, did)
        for p in r["cc"]:
            conn.execute("insert into form_tasks (doc_id, round, step_id, assignee, kind) values (%s, %s, 'cc', %s, "
                         "'cc')", (did, rnd, p))
            _tell(conn, d, p, "cc")
    return d


def _task(conn, tid: int, email: str) -> tuple[dict, dict]:
    t = conn.execute("select * from form_tasks where id = %s for update", (tid,)).fetchone()
    if t is None:
        raise KeyError(tid)
    if t["assignee"] != email:
        raise PermissionError(say("this task is not yours"))
    if t["state"] != "open":
        raise FormError(say("the task is already {state}", state=t["state"]))
    d = doc_get(conn, t["doc_id"], lock=True)
    if d["status"] != "in_progress" and t["kind"] == "approve":
        raise FormError(say("the form is {status}", status=d["status"]))
    return t, d


def _close_others(conn, d: dict, *, step_id: str | None = None, branch: int | None = None) -> None:
    sql = "update form_tasks set state = 'skipped', decided_at = now() where doc_id = %s and state = 'open' and " \
          "kind = 'approve'"
    args: list = [d["id"]]
    if step_id is not None:
        sql += " and step_id = %s and branch = %s"
        args += [step_id, branch]
    conn.execute(sql, args)


def _step(d: dict, t: dict) -> dict:
    for b, s in E.current(d["route"]):
        if b == t["branch"] and s["id"] == t["step_id"]:
            return s
    raise FormError(say("this step is no longer waiting"))


def decide(conn, user: dict, tid: int, action: str, *, note: str = "", password: str = "",
           back_to: str | None = None, today: dt.date) -> dict:
    """approve / reject / return (to the applicant, or ``back_to`` an earlier step)."""
    if action not in ("approve", "reject", "return"):
        raise FormError(say("the decision is approve, reject or return"))
    if action != "approve" and not (note or "").strip():
        raise FormError(say("say why"))
    with conn.transaction():
        t, d = _task(conn, tid, user["email"])
        if t["kind"] != "approve":
            raise FormError(say("a copy is only read"))
        s = _step(d, t)
        if s["sign"] and action == "approve":
            Q.check_signer(conn, user, password)
            Q._sign(conn, user, say("Approved: {step}", step=s["label"]), "form", d["id"], d["name"])
        state = {"approve": "approved", "reject": "rejected", "return": "returned"}[action]
        conn.execute("update form_tasks set state = %s, decided_at = now(), note = %s, signed = %s where id = %s",
                     (state, (note or "").strip()[:2000], bool(s["sign"] and action == "approve"), tid))
        log(conn, user["email"], {"approve": "approved", "reject": "rejected", "return": "returned"}[action],
            f"{s['label']}{': ' + note.strip() if note and note.strip() else ''}", doc_id=d["id"])
        if action == "reject":
            _close_others(conn, d)
            _tell(conn, d, d["applicant"], "rejected")
            return conn.execute("update form_docs set status = 'rejected', finished_at = now(), updated_at = now() "
                                "where id = %s returning *", (d["id"],)).fetchone()
        if action == "return":
            _close_others(conn, d)
            if not back_to:
                _tell(conn, d, d["applicant"], "returned")
                return conn.execute("update form_docs set status = 'returned', updated_at = now() where id = %s "
                                    "returning *", (d["id"],)).fetchone()
            try:
                r = E.back_to(d["route"], back_to)
            except E.RouteError as exc:
                raise FormError(str(exc)) from exc
            d = conn.execute("update form_docs set route = %s, updated_at = now() where id = %s returning *",
                             (Json(r), d["id"])).fetchone()
            _open_tasks(conn, d, today=today)
            return d
        rnd = _round(conn, d["id"])
        if s["mode"] == "all":
            left = conn.execute("select count(*) as n from form_tasks where doc_id = %s and round = %s and "
                                "step_id = %s and branch = %s and state = 'open' and kind = 'approve'",
                                (d["id"], rnd, s["id"], t["branch"])).fetchone()["n"]
            if left:
                return d
        else:
            _close_others(conn, d, step_id=s["id"], branch=t["branch"])
        r, through = E.advance(d["route"], t["branch"])
        if through:
            _tell(conn, d, d["applicant"], "approved")
            return conn.execute("update form_docs set route = %s, status = 'approved', finished_at = now(), "
                                "updated_at = now() where id = %s returning *", (Json(r), d["id"])).fetchone()
        d = conn.execute("update form_docs set route = %s, updated_at = now() where id = %s returning *",
                         (Json(r), d["id"])).fetchone()
        _open_tasks(conn, d, today=today)
        return d


def transfer(conn, email: str, tid: int, to: str, o: dict, *, note: str = "") -> dict:
    """转交: the task goes to someone else (not the applicant)."""
    to = str(to or "").strip().lower()
    with conn.transaction():
        t, d = _task(conn, tid, email)
        if to not in _people(o) or to == d["applicant"] or to == email:
            raise FormError(say("hand it to another person in the company, not the applicant"))
        conn.execute("update form_tasks set state = 'transferred', decided_at = now(), note = %s where id = %s",
                     (say("to {who}", who=to) + (f": {note.strip()}" if note and note.strip() else ""), tid))
        conn.execute("insert into form_tasks (doc_id, round, step_id, branch, assignee, on_behalf_of, kind, due_at) "
                     "values (%s, %s, %s, %s, %s, %s, %s, %s)", (t["doc_id"], t["round"], t["step_id"], t["branch"],
                                                                 to, t["on_behalf_of"] or email, t["kind"],
                                                                 t["due_at"]))
        _tell(conn, d, to, "cc" if t["kind"] == "cc" else "task")
        log(conn, email, "handed over", say("to {who}", who=to), doc_id=d["id"])
    return doc_get(conn, d["id"])


def add_approver(conn, email: str, tid: int, people: list[str], o: dict, *, before: bool, today: dt.date) -> dict:
    """加签: more approvers, as a step before this one (it waits for them first) or right after it."""
    ppl = sorted({str(p).strip().lower() for p in people or []})
    with conn.transaction():
        t, d = _task(conn, tid, email)
        if t["kind"] != "approve" or not ppl or any(p not in _people(o) or p == d["applicant"] for p in ppl):
            raise FormError(say("add people of the company, not the applicant"))
        s = _step(d, t)
        r = E.add_step(d["route"], t["branch"], ppl, label=say("added by {who}", who=email), by=email, before=before)
        if before:
            _close_others(conn, d, step_id=s["id"], branch=t["branch"])     # the step waits again after them
        d = conn.execute("update form_docs set route = %s, updated_at = now() where id = %s returning *",
                         (Json(r), d["id"])).fetchone()
        log(conn, email, "approver added", f"{', '.join(ppl)} {'before' if before else 'after'} {s['label']}",
            doc_id=d["id"])
        _open_tasks(conn, d, today=today)
    return d


def withdraw(conn, email: str, did: int, note: str) -> dict:
    if not (note or "").strip():
        raise FormError(say("say why"))
    with conn.transaction():
        d = doc_get(conn, did, lock=True)
        if d["applicant"] != email:
            raise PermissionError(say("only the applicant withdraws the form"))
        if d["status"] in FINAL:
            raise FormError(say("the form is {status}", status=d["status"]))
        _close_others(conn, d)
        log(conn, email, "withdrawn", note.strip(), doc_id=did)
        return conn.execute("update form_docs set status = 'withdrawn', finished_at = now(), updated_at = now() "
                            "where id = %s returning *", (did,)).fetchone()


def read(conn, email: str, tid: int) -> None:
    with conn.transaction():
        t = conn.execute("select * from form_tasks where id = %s for update", (tid,)).fetchone()
        if t is None or t["assignee"] != email or t["kind"] != "cc":
            raise KeyError(tid)
        if t["state"] == "open":
            conn.execute("update form_tasks set state = 'read', decided_at = now() where id = %s", (tid,))


def delegate(conn, email: str, to: str, o: dict, *, starts_on: str, ends_on: str) -> dict:
    to = str(to or "").strip().lower()
    if to not in _people(o) or to == email:
        raise FormError(say("choose another person in the company"))
    try:
        a, b = dt.date.fromisoformat(starts_on), dt.date.fromisoformat(ends_on)
    except (TypeError, ValueError) as exc:
        raise FormError(say("the dates are YYYY-MM-DD")) from exc
    if b < a:
        raise FormError(say("the end is before the start"))
    return conn.execute("insert into form_delegations (email, delegate, starts_on, ends_on, created_by) values "
                        "(%s, %s, %s, %s, %s) returning *", (email, to, a, b, email)).fetchone()


# ---------------------------------------------------------------- reading

def view(conn, did: int) -> dict:
    d = doc_get(conn, did)
    t = type_get(conn, d["type_id"])
    tasks = [_iso(r) for r in conn.execute("select * from form_tasks where doc_id = %s order by id", (did,))]
    return {**_iso(d), "type": {"code": t["code"], "version": t["version"], "label": t["config"].get("label"),
                                "fields": t["config"]["fields"]},
            "waiting": [{"branch": b, **s} for b, s in E.current(d["route"])] if d["route"] and
            d["status"] == "in_progress" else [],
            "steps": E.positions(d["route"]) if d["route"] else [], "tasks": tasks,
            "history": [_iso(r) for r in conn.execute("select at, email, action, note from form_log where doc_id = %s "
                                                      "order by id", (did,))],
            "signatures": Q.signatures(conn, "form", did),
            "after": [{"kind": k, "done": _followed(conn, did, k)} for k in t["config"].get("after") or []]
            if d["status"] == "approved" else []}


# ---------------------------------------------------------------- templates and what an approved form leads to (40c)

FOLLOWED = {"material_request": "material request drafted", "tasks": "tasks started"}


def from_template(conn, email: str, code: str, lang: str) -> dict:
    """A draft form type from a ready-made template; someone who did not edit it enables it."""
    from wqops.hub.forms import templates as TPL  # noqa: PLC0415

    return type_create(conn, email, TPL.config(code, lang))


def _followed(conn, did: int, kind: str) -> str | None:
    r = conn.execute("select note from form_log where doc_id = %s and action = %s order by id limit 1",
                     (did, FOLLOWED[kind])).fetchone()
    return r["note"] if r else None


def follow(conn, user: dict, did: int, kind: str, o: dict, *, today: dt.date) -> dict:
    """Do what the form type says an approved form leads to, once: draft an ERPNext material request from the rows
    (a person with the right confirms it in Drafts), or start one task form per action row."""
    from wqops.hub import drafts as D  # noqa: PLC0415

    d = doc_get(conn, did)
    cfg = type_get(conn, d["type_id"])["config"]
    if kind not in (cfg.get("after") or []) or kind not in FOLLOWED:
        raise FormError(say("this form does not lead to {kind}", kind=kind))
    if d["status"] != "approved":
        raise FormError(say("the form is {status}", status=d["status"]))
    if _followed(conn, did, kind):
        raise FormError(say("already done: {what}", what=_followed(conn, did, kind)))
    v = d["values"]
    if kind == "material_request":
        items = []
        for n, row in enumerate(v.get("lines") or [], start=1):
            try:
                qty = float(row.get("qty"))
            except (TypeError, ValueError):
                qty = 0
            if not row.get("item") or qty <= 0:
                raise FormError(say("row {n}: needs an item and a quantity above 0", n=n))
            items.append({"item_code": row["item"], "qty": qty} |
                         ({"schedule_date": row["needed_by"]} if row.get("needed_by") else {}))
        r = D.propose(conn, user, "Material Request", {"material_request_type": "Purchase", "items": items},
                      summary=f"{d['name']}: {str(v.get('reason') or '')[:120]}")
        log(conn, user["email"], FOLLOWED[kind], f"draft #{r['id']}", doc_id=did)
        return {"draft_id": r["id"]}
    if d["applicant"] != user["email"]:
        raise PermissionError(say("only the applicant starts the tasks"))
    people = _people(o)
    rows = [r for r in v.get("actions") or [] if str(r.get("task") or "").strip()]
    bad = [str(r.get("owner") or "") for r in rows if str(r.get("owner") or "").strip().lower() not in people
           or str(r.get("owner")).strip().lower() == d["applicant"]]
    if bad:
        raise FormError(say("each action needs an owner in the company other than you: {list}", list=", ".join(bad)))
    started = []
    with conn.transaction():                                  # all the tasks or none
        for r in rows:
            t = start(conn, user["email"], "task", {"task": r["task"], "owner": str(r["owner"]).strip().lower(),
                                                    **({"due": r["due"]} if r.get("due") else {}), "source": d["name"]})
            submit(conn, user["email"], t["id"], o, today=today)
            started.append(t["name"])
        log(conn, user["email"], FOLLOWED[kind], ", ".join(started), doc_id=did)
    return {"tasks": started}


def _labelled(rows) -> list[dict]:
    out = []
    for row in rows:
        r = _iso(row)
        route = r.pop("route", None)
        names = {p["id"]: p["label"] for p in E.positions(route)} if route else {}
        out.append(r | {"step_label": names.get(r["step_id"], r["step_id"])})
    return out


def mine(conn, email: str) -> dict:
    """My tasks to do, the forms I started, copies to me, and what I decided."""
    q = ("select t.*, d.name, d.status as doc_status, d.applicant, d.route, ft.config->>'label' as form "
         "from form_tasks t join form_docs d on d.id = t.doc_id join form_types ft on ft.id = d.type_id "
         "where t.assignee = %s ")
    return {"todo": _labelled(conn.execute(q + "and t.state = 'open' and t.kind = 'approve' and "
                                           "d.status = 'in_progress' order by t.due_at nulls last, t.id", (email,))),
            "cc": _labelled(conn.execute(q + "and t.kind = 'cc' order by t.id desc limit 50", (email,))),
            "done": _labelled(conn.execute(q + "and t.state not in ('open', 'read') order by t.decided_at "
                                           "desc limit 50", (email,))),
            "started": [_iso(r) for r in conn.execute(
                "select d.id, d.name, d.status, d.created_at, d.updated_at, ft.config->>'label' as form "
                "from form_docs d join form_types ft on ft.id = d.type_id "
                "where d.applicant = %s order by d.id desc limit 50", (email,))]}
