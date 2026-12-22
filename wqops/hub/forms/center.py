"""The to-do centre and process monitoring (ADR-0040 40b).

To-do: everything waiting on one person across the modules, in one list ordered by due date — form approvals, the
nonconformances, CAPAs and CAPA actions, complaints, changes, recalls and management-review actions they own, quality
system to-dos, documents they must read, and the gauges they look after that are due for calibration within the look-
ahead. An item with no due date sorts last; overdue is worked out here against today, not stored.

Monitoring: per form type, how many forms are in each state, the average hours from submitting to the final decision
(finished forms only), where the forms in progress are waiting (step and count), and the overdue approvals. All counted
here from the records.
"""

from __future__ import annotations

import datetime as dt

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.docs import approvals as AP
from wqops.hub.docs import requests as RQ
from wqops.hub.forms import engine as E
from wqops.hub.quality import environment as ENV

LOOK_AHEAD_DAYS = 30


def _d(v):
    if isinstance(v, dt.datetime):
        return v.date()
    return v


def _item(source: str, ref: str, title: str, link: str, due, today: dt.date, **more) -> dict:  # noqa: PLR0917
    due = _d(due)
    return {"source": source, "ref": ref, "title": title, "link": link,
            "due": due.isoformat() if due else None, "overdue": bool(due and due < today), **more}


def todo(conn, email: str, today: dt.date) -> list[dict]:  # noqa: PLR0912
    out = []
    for r in conn.execute(
            "select t.id, t.step_id, t.due_at, t.on_behalf_of, d.id as doc_id, d.name, d.route, "
            "ft.config->>'label' as label from form_tasks t join form_docs d on d.id = t.doc_id "
            "join form_types ft on ft.id = d.type_id where t.assignee = %s and t.state = 'open' and t.kind = 'approve' "
            "and d.status = 'in_progress'", (email,)):
        step = {p["id"]: p["label"] for p in E.positions(r["route"])}.get(r["step_id"], r["step_id"])
        out.append(_item("form", r["name"], f"{r['label']}: {step}", f"/forms/{r['doc_id']}", r["due_at"], today,
                         on_behalf_of=r["on_behalf_of"]))
    for r in conn.execute("select id, name, title from ncr_records where owner = %s and status not in "
                          "('closed', 'cancelled')", (email,)):
        out.append(_item("ncr", r["name"], r["title"], f"/quality/ncr/{r['id']}", None, today))
    for r in conn.execute("select id, name, title from capas where owner = %s and status not in "
                          "('closed', 'cancelled')", (email,)):
        out.append(_item("capa", r["name"], r["title"], f"/quality/capa/{r['id']}", None, today))
    for r in conn.execute("select a.text, a.due, c.id, c.name from capa_actions a join capas c on c.id = a.capa_id "
                          "where a.owner = %s and not a.done and c.status not in ('closed', 'cancelled')", (email,)):
        out.append(_item("capa_action", r["name"], r["text"], f"/quality/capa/{r['id']}", r["due"], today))
    for r in conn.execute("select id, name, description from complaints where owner = %s and status not in "
                          "('closed', 'cancelled')", (email,)):
        out.append(_item("complaint", r["name"], r["description"][:120], f"/quality/complaints/{r['id']}", None,
                         today))
    for r in conn.execute("select id, name, title from changes where owner = %s and status not in "
                          "('closed', 'cancelled')", (email,)):
        out.append(_item("change", r["name"], r["title"], f"/quality/changes/{r['id']}", None, today))
    for r in conn.execute("select id, name, title from recalls where owner = %s and status in ('draft', 'open')",
                          (email,)):
        out.append(_item("recall", r["name"], r["title"], f"/quality/recalls/{r['id']}", None, today))
    for r in conn.execute("select a.text, a.due, m.id, m.name from mgmt_review_actions a join mgmt_reviews m "
                          "on m.id = a.review_id where a.owner = %s and a.status = 'open' and m.status <> 'cancelled'",
                          (email,)):
        out.append(_item("review_action", r["name"], r["text"], f"/quality/reviews/{r['id']}", r["due"], today))
    for r in conn.execute("select standard, title, due from qms_todos where owner = %s and status = 'open'", (email,)):
        out.append(_item("qms_todo", r["standard"], r["title"], "/system/gaps", r["due"], today))
    for r in conn.execute("select t.due, d.id, d.number, d.title, d.revision from doc_training t join documents d "
                          "on d.id = t.document_id where t.email = %s and t.status = 'pending'", (email,)):
        out.append(_item("reading", f"{r['number'] or ''} {r['revision'] or ''}".strip(), r["title"] or "",
                         f"/documents/{r['id']}", r["due"], today))
    for r in AP.waiting(conn, email):
        out.append(_item("signature", f"{r['number'] or ''} {r['revision'] or ''}".strip(), r["title"] or "",
                         f"/documents/{r['id']}", None, today))
    for r in ENV.waiting(conn, email):
        out.append(_item("environment", r["day"].isoformat(), I18N.label(ENV.WORD[r["result"]]),
                         f"/quality/environment/{r['day'].isoformat()}", r["day"] + dt.timedelta(days=1), today))
    who = [r["email"] for r in conn.execute("select email, roles from users where active")
           if P.allows(r["roles"], "qms:configure")]
    for r in RQ.waiting(conn, email, who, today):
        out.append(_item("doc_request", r["name"], r["title"], f"/documents/requests/{r['id']}", None, today))
    for r in conn.execute("select id, code, name, next_due from gauges where owner = %s and status = 'in_service' "
                          "and next_due <= %s", (email, today + dt.timedelta(days=LOOK_AHEAD_DAYS))):
        out.append(_item("calibration", r["code"], r["name"], f"/quality/gauges/{r['id']}", r["next_due"], today))
    return sorted(out, key=lambda x: (x["due"] is None, x["due"] or "", x["source"], x["ref"]))


def monitor(conn, now: dt.datetime) -> list[dict]:
    """Per form type (all its versions): forms by state, average hours to finish, where they wait, overdue."""
    out = []
    for t in conn.execute("select code, (array_agg(config->>'label' order by version desc))[1] as label "
                          "from form_types group by code order by code"):
        docs = conn.execute("select d.* from form_docs d join form_types ft on ft.id = d.type_id where ft.code = %s",
                            (t["code"],)).fetchall()
        states: dict[str, int] = {}
        for d in docs:
            states[d["status"]] = states.get(d["status"], 0) + 1
        done = [(d["finished_at"] - d["submitted_at"]).total_seconds() / 3600 for d in docs
                if d["status"] in ("approved", "rejected") and d["finished_at"] and d["submitted_at"]]
        waiting: dict[str, int] = {}
        for d in docs:
            if d["status"] == "in_progress" and d["route"]:
                for _b, s in E.current(d["route"]):
                    waiting[s["label"]] = waiting.get(s["label"], 0) + 1
        overdue = [{"name": r["name"], "doc_id": r["doc_id"], "assignee": r["assignee"], "step_id": r["step_id"],
                    "due_at": r["due_at"].isoformat(),
                    "hours_late": round((now - r["due_at"]).total_seconds() / 3600, 1)}
                   for r in conn.execute(
                       "select t.*, d.name from form_tasks t join form_docs d on d.id = t.doc_id join form_types ft "
                       "on ft.id = d.type_id where ft.code = %s and t.state = 'open' and t.kind = 'approve' and "
                       "d.status = 'in_progress' and t.due_at < %s order by t.due_at", (t["code"], now))]
        out.append({"code": t["code"], "label": t["label"], "total": len(docs), "states": states,
                    "finished": len(done), "avg_hours": round(sum(done) / len(done), 1) if done else None,
                    "waiting": sorted(waiting.items(), key=lambda x: -x[1]), "overdue": overdue})
    return out
