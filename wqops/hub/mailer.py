"""Email for notices (ADR-0040 40b) through the company's own mail server. Settings come from the environment only:

    WQO_SMTP_HOST, WQO_SMTP_PORT (587), WQO_SMTP_USER, WQO_SMTP_PASSWORD, WQO_SMTP_FROM, WQO_SMTP_TLS (starttls / ssl /
    none, default starttls), WQO_PUBLIC_URL (the address people open the workspace at, for the link)

Without WQO_SMTP_HOST nothing is sent and queued mails stay queued. The mail holds a title, the number and a link —
not the content of the form.
"""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage

from wqops import i18n as I18N
from wqops.hub import notices as N

SUBJECT = {"task": "To approve", "cc": "Copied to you", "approved": "Approved", "rejected": "Rejected",
           "returned": "Sent back to you", "reminder": "Overdue: to approve", "escalated": "Overdue in your team",
           "alert": "Please look"}


def settings(env=None) -> dict | None:
    env = os.environ if env is None else env
    host = env.get("WQO_SMTP_HOST", "").strip()
    if not host:
        return None
    return {"host": host, "port": int(env.get("WQO_SMTP_PORT") or 587), "user": env.get("WQO_SMTP_USER", ""),
            "password": env.get("WQO_SMTP_PASSWORD", ""), "from": env.get("WQO_SMTP_FROM") or env.get("WQO_SMTP_USER"),
            "tls": (env.get("WQO_SMTP_TLS") or "starttls").lower(), "public": env.get("WQO_PUBLIC_URL", "").rstrip("/")}


def message(m: dict, cfg: dict) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = cfg["from"]
    msg["To"] = m["email"]
    msg["Subject"] = f"{I18N.label(SUBJECT.get(m['kind'], m['kind']))}: {m['title']} {m['ref_name']}".strip()
    link = f"{cfg['public']}{m['link']}" if cfg["public"] else m["link"]
    msg.set_content(f"{m['title']} {m['ref_name']}\n{link}\n")
    return msg


def send_due(conn, cfg: dict | None = None) -> dict:
    """Send what is queued; nothing when email is off or no mail server is set."""
    cfg = settings() if cfg is None else cfg
    if not cfg or not N.email_on(conn):
        return {"sent": 0, "failed": 0}
    sent = failed = 0
    todo = N.queued(conn)
    if not todo:
        return {"sent": 0, "failed": 0}
    try:
        cls = smtplib.SMTP_SSL if cfg["tls"] == "ssl" else smtplib.SMTP
        with cls(cfg["host"], cfg["port"], timeout=20) as s:
            if cfg["tls"] == "starttls":
                s.starttls()
            if cfg["user"]:
                s.login(cfg["user"], cfg["password"])
            for m in todo:
                try:
                    s.send_message(message(m, cfg))
                    N.mail_result(conn, m["id"], True)
                    sent += 1
                except smtplib.SMTPException as exc:
                    N.mail_result(conn, m["id"], False, str(exc))
                    failed += 1
    except (OSError, smtplib.SMTPException) as exc:
        for m in todo[sent + failed:]:
            N.mail_result(conn, m["id"], False, str(exc))
            failed += 1
    return {"sent": sent, "failed": failed}
