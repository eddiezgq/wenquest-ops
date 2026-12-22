"""Group chat bots for notices (ADR-0040 §4, step 40d). The owner registers an incoming-webhook address of the
company's Teams, Slack, WeCom, DingTalk or Feishu group; none by default. Each notice of the kinds a bot asks for
becomes one short message: what it is, the form's name and number, who it waits on and a link — never the content of
the form; people sign in to see and decide. Messages are queued here and sent by the hub's loop; each is recorded.
"""

from __future__ import annotations

import json
import os
from urllib.parse import urlsplit

from wqops import i18n as I18N
from wqops.i18n import say

KINDS = ("teams", "slack", "wecom", "dingtalk", "feishu")
DEFAULT = ("alert", "task", "reminder", "escalated", "approved", "rejected", "returned")
SUBJECT = {"task": "To approve", "cc": "Copied to you", "approved": "Approved", "rejected": "Rejected",
           "returned": "Sent back", "reminder": "Overdue: to approve", "escalated": "Overdue in your team",
           "alert": "Please look"}
MAX_ATTEMPTS = 3


class BotError(ValueError):
    pass


def _iso(row) -> dict:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(row).items()}


def shown(url: str) -> str:
    """The address without its secret part: the host and the last four characters."""
    u = urlsplit(url)
    return f"{u.scheme}://{u.netloc}/…{url[-4:]}"


def register(conn, user: dict, *, name: str, kind: str, url: str, kinds=None) -> dict:
    if "owner" not in user["roles"]:
        raise PermissionError(say("only the owner registers a chat bot"))
    name, url = (name or "").strip(), (url or "").strip()
    if not name:
        raise BotError(say("name the bot"))
    if kind not in KINDS:
        raise BotError(say("the bot is one of {list}", list=", ".join(KINDS)))
    if urlsplit(url).scheme != "https" or not urlsplit(url).netloc:
        raise BotError(say("the bot address starts with https://"))
    from wqops.hub import notices as N  # noqa: PLC0415

    kinds = [k for k in (kinds or []) if k]
    if any(k not in N.KINDS for k in kinds):
        raise BotError(say("notice kinds: {list}", list=", ".join(N.KINDS)))
    return _iso(conn.execute("insert into notice_bots (name, kind, url, kinds, created_by) values (%s, %s, %s, %s, %s) "
                             "returning *", (name[:200], kind, url, kinds, user["email"])).fetchone())


def revoke(conn, user: dict, bid: int) -> None:
    if "owner" not in user["roles"]:
        raise PermissionError(say("only the owner registers a chat bot"))
    conn.execute("update notice_bots set revoked_by = %s, revoked_at = now() where id = %s and revoked_at is null",
                 (user["email"], bid))


def enqueue(conn, notice_id: int, kind: str) -> None:
    """Called for every notice: queue it for each bot that wants this kind."""
    conn.execute("insert into notice_bot_queue (bot_id, notice_id) select id, %s from notice_bots where revoked_at "
                 "is null and (case when kinds = '{}' then %s = any(%s) else %s = any(kinds) end) "
                 "on conflict do nothing", (notice_id, kind, list(DEFAULT), kind))


def text(n: dict, public: str = "") -> str:
    link = f"{public}{n['link']}" if public else n["link"]
    who = f" → {n['email']}" if n["kind"] in ("task", "reminder", "escalated") else ""
    return f"{I18N.label(SUBJECT.get(n['kind'], n['kind']))}: {n['title']} {n['ref_name']}{who}\n{link}"


def payload(kind: str, msg: str) -> dict:
    """The message in each service's incoming-webhook format (plain text)."""
    if kind in ("slack", "teams"):
        return {"text": msg}
    if kind in ("wecom", "dingtalk"):
        return {"msgtype": "text", "text": {"content": msg}}
    return {"msg_type": "text", "content": {"text": msg}}          # feishu


def http_send(url: str, body: dict) -> int:  # pragma: no cover - the real network call
    import httpx  # noqa: PLC0415

    return httpx.post(url, content=json.dumps(body, ensure_ascii=False).encode(),
                      headers={"content-type": "application/json"}, timeout=10, follow_redirects=False).status_code


def deliver_due(conn, send=http_send, public: str | None = None) -> dict:
    public = (os.environ.get("WQO_PUBLIC_URL", "") if public is None else public).rstrip("/")
    sent = failed = 0
    rows = conn.execute(
        "select q.id, q.attempts, b.kind as bot, b.url, n.email, n.kind, n.title, n.ref_name, n.link "
        "from notice_bot_queue q join notice_bots b on b.id = q.bot_id join notices n on n.id = q.notice_id "
        "where q.status = 'queued' and b.revoked_at is null order by q.id limit 100").fetchall()
    for r in rows:
        try:
            status, err = send(r["url"], payload(r["bot"], text(r, public))), ""
        except Exception as exc:  # any failure of the call is recorded and retried
            status, err = None, type(exc).__name__
        ok = status is not None and 200 <= status < 300
        conn.execute("update notice_bot_queue set attempts = attempts + 1, last_status = %s, error = %s, "
                     "sent_at = case when %s then now() end, status = case when %s then 'sent' when attempts + 1 >= %s "
                     "then 'failed' else 'queued' end where id = %s",
                     (status, err if not ok else "", ok, ok, MAX_ATTEMPTS, r["id"]))
        sent, failed = sent + ok, failed + (not ok)
    return {"sent": sent, "failed": failed}


def listing(conn) -> list[dict]:
    out = []
    for b in conn.execute("select * from notice_bots order by revoked_at is not null, id"):
        s = conn.execute("select count(*) filter (where status = 'sent') as sent, count(*) filter (where status = "
                         "'failed') as failed, count(*) filter (where status = 'queued') as queued, max(sent_at) as "
                         "last_sent from notice_bot_queue where bot_id = %s", (b["id"],)).fetchone()
        out.append({k: v for k, v in _iso(b).items() if k != "url"} | {"address": shown(b["url"])} | _iso(s))
    return out
