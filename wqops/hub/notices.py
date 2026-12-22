"""Notices (ADR-0040 40b): in the workspace, and by email when the owner has turned email on.

A notice carries only what it is about (kind), a title (the form's name), a number and a link — never the content of
a form; the reader opens it in the workspace (signed in). Emails are queued here and sent by ``mailer.py`` through the
company's own mail server; each one is recorded as sent, failed or off. Reminders for overdue approvals go once to the
approver when the task is due, and once to their manager (``reports_to``) when it is twice as late; a reminder never
moves the task.
"""

from __future__ import annotations

import datetime as dt

from wqops.i18n import say

KINDS = ("task", "cc", "approved", "rejected", "returned", "reminder", "escalated", "alert")


def email_on(conn) -> bool:
    return bool(conn.execute("select email_on from notice_settings where id = 1").fetchone()["email_on"])


def set_email(conn, user: dict, on: bool) -> None:
    """Only the owner turns email for the whole company on or off; each change is recorded."""
    if "owner" not in user["roles"]:
        raise PermissionError(say("only the owner turns email notices on or off"))
    with conn.transaction():
        conn.execute("update notice_settings set email_on = %s, changed_by = %s, changed_at = now() where id = 1",
                     (bool(on), user["email"]))
        conn.execute("insert into notice_settings_log (email, email_on) values (%s, %s)", (user["email"], bool(on)))


def set_optout(conn, email: str, out: bool) -> None:
    if out:
        conn.execute("insert into notice_optout (email) values (%s) on conflict do nothing", (email,))
    else:
        conn.execute("delete from notice_optout where email = %s", (email,))


def notify(conn, email: str, kind: str, title: str, ref_name: str = "", link: str = "") -> int:  # noqa: PLR0917
    """One notice; an email is queued too when email is on and the person has not turned it off."""
    assert kind in KINDS, kind
    n = conn.execute("insert into notices (email, kind, title, ref_name, link) values (%s, %s, %s, %s, %s) "
                     "returning id", (email, kind, title[:200], ref_name, link)).fetchone()["id"]
    if email_on(conn) and not conn.execute("select 1 from notice_optout where email = %s", (email,)).fetchone():
        conn.execute("insert into notice_mail (notice_id, email) values (%s, %s)", (n, email))
    from wqops.hub import bots as B  # noqa: PLC0415

    B.enqueue(conn, n, kind)
    return n


def mine(conn, email: str, limit: int = 50) -> dict:
    rows = conn.execute("select * from notices where email = %s order by id desc limit %s", (email, limit)).fetchall()
    unread = conn.execute("select count(*) as n from notices where email = %s and read_at is null",
                          (email,)).fetchone()["n"]
    return {"unread": unread, "notices": [{k: (v.isoformat() if hasattr(v, "isoformat") else v)
                                           for k, v in dict(r).items()} for r in rows],
            "email_on": email_on(conn),
            "opted_out": bool(conn.execute("select 1 from notice_optout where email = %s", (email,)).fetchone())}


def mark_read(conn, email: str, ids: list[int] | None = None) -> None:
    if ids:
        conn.execute("update notices set read_at = now() where email = %s and read_at is null and id = any(%s)",
                     (email, ids))
    else:
        conn.execute("update notices set read_at = now() where email = %s and read_at is null", (email,))


def queued(conn, limit: int = 50) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "select m.id, m.email, m.attempts, n.kind, n.title, n.ref_name, n.link from notice_mail m "
        "join notices n on n.id = m.notice_id where m.status = 'queued' order by m.id limit %s", (limit,))]


def mail_result(conn, mid: int, ok: bool, error: str = "", *, max_attempts: int = 3) -> None:
    if ok:
        conn.execute("update notice_mail set status = 'sent', attempts = attempts + 1, sent_at = now(), error = '' "
                     "where id = %s", (mid,))
    else:
        conn.execute("update notice_mail set attempts = attempts + 1, error = %s, status = case when attempts + 1 >= "
                     "%s then 'failed' else 'queued' end where id = %s", (error[:500], max_attempts, mid))


def mail_log(conn, limit: int = 100) -> list[dict]:
    return [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(r).items()} for r in conn.execute(
        "select m.id, m.email, m.status, m.attempts, m.error, m.sent_at, m.created_at, n.kind, n.ref_name "
        "from notice_mail m join notices n on n.id = m.notice_id order by m.id desc limit %s", (limit,))]


def reminders_due(conn, org: dict, now: dt.datetime) -> int:
    """Overdue approvals: remind the approver once when due, tell their manager once when twice as late."""
    sent = 0
    rows = conn.execute(
        "select t.id, t.assignee, t.created_at, t.due_at, d.id as doc_id, d.name, ft.config->>'label' as label "
        "from form_tasks t join form_docs d on d.id = t.doc_id join form_types ft on ft.id = d.type_id "
        "where t.state = 'open' and t.kind = 'approve' and d.status = 'in_progress' and t.due_at is not null "
        "and t.due_at <= %s order by t.id", (now,)).fetchall()
    for r in rows:
        link = f"/forms/{r['doc_id']}"
        if conn.execute("insert into form_reminders (task_id, kind) values (%s, 'reminder') on conflict do nothing "
                        "returning task_id", (r["id"],)).fetchone():
            notify(conn, r["assignee"], "reminder", r["label"] or "", r["name"], link)
            sent += 1
        late = r["due_at"] + (r["due_at"] - r["created_at"])
        boss = (org["people"].get(r["assignee"]) or {}).get("reports_to")
        if now >= late and boss and conn.execute(
                "insert into form_reminders (task_id, kind) values (%s, 'escalated') on conflict do nothing "
                "returning task_id", (r["id"],)).fetchone():
            notify(conn, boss, "escalated", r["label"] or "", r["name"], link)
            sent += 1
    return sent
