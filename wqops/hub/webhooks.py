"""Event webhooks, ADR-0041 step 41a.

The owner registers a receiver (a URL, the event kinds it wants, a secret shown once). Events are queued for it from
the moment it is registered - not the history before - and sent oldest first. Each call is a POST of the event as
JSON, signed:

    X-WQO-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>." + body, keyed by the secret>
    X-WQO-Event-Id, X-WQO-Event-Kind, X-WQO-Delivery

A 2xx answer is delivered. Anything else (or no answer in 10 s) is retried after 1 min, 5 min, 30 min, 2 h and 6 h;
after the sixth failed attempt the event is given up and the next one goes. While an event is waiting to be retried,
later events for that receiver wait too, so a receiver sees them in order. A person can send events again from any
event on (replay); every attempt is kept.

The network call is passed in (``send``), so tests use a local stand-in and never the network.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable
from urllib.parse import urlsplit

from wqops.i18n import say

RETRY_AFTER = (60, 300, 1800, 7200, 21600)       # seconds after attempts 1..5; the sixth failure gives up
MAX_ATTEMPTS = len(RETRY_AFTER) + 1
TIMEOUT = 10.0
BATCH = 50

Send = Callable[[str, bytes, dict], int]          # (url, body, headers) -> HTTP status; raises when unreachable


class WebhookError(ValueError):
    pass


def _iso(row):
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(row).items()}


def sign(secret: str, body: bytes, t: int) -> str:
    mac = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={t},v1={mac}"


def verify(secret: str, body: bytes, header: str, *, now: int | None = None, tolerance: int = 300) -> bool:
    """What a receiver does: check the signature and that it is recent (shipped for receivers and tests)."""
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        t = int(parts["t"])
    except (ValueError, KeyError):
        return False
    if abs((now if now is not None else int(time.time())) - t) > tolerance:
        return False
    return hmac.compare_digest(sign(secret, body, t), header)


def _url(url: str) -> str:
    url = (url or "").strip()
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        raise WebhookError(say("give the receiver's address, starting with https:// (or http:// inside the company)"))
    return url


def _kinds(kinds) -> list[str]:
    out = sorted({str(k).strip() for k in (kinds or []) if str(k).strip()})
    for k in out:
        if not all(c.isalnum() or c in "._" for c in k):
            raise WebhookError(say("an event kind is letters, digits, dots and underscores: {kind}", kind=k))
    return out


def log(conn, wid: int, email: str, action: str, note: str = "") -> None:
    conn.execute("insert into webhook_log (webhook_id, email, action, note) values (%s, %s, %s, %s)",
                 (wid, email, action, note[:1000]))


def register(conn, email: str, *, name: str, url: str, kinds=None) -> tuple[dict, str]:
    """A new receiver; returns it and its secret, which is shown this once."""
    name = (name or "").strip()
    if not name:
        raise WebhookError(say("name the receiver"))
    url, kinds = _url(url), _kinds(kinds)
    secret = "whsec_" + secrets.token_urlsafe(32)
    with conn.transaction():
        if conn.execute("select 1 from webhooks where lower(name) = lower(%s) and revoked_at is null",
                        (name,)).fetchone():
            raise WebhookError(say("a receiver is already called {name}", name=name))
        start = conn.execute("select coalesce(max(id), 0) as m from hub_events").fetchone()["m"]
        w = conn.execute("insert into webhooks (name, url, kinds, secret, cursor, created_by) values "
                         "(%s, %s, %s, %s, %s, %s) returning *",
                         (name[:200], url, kinds, secret, start, email)).fetchone()
        log(conn, w["id"], email, "registered", f"{url} {' '.join(kinds) or '*'}")
    return w, secret


def get(conn, wid: int) -> dict:
    w = conn.execute("select * from webhooks where id = %s", (wid,)).fetchone()
    if w is None:
        raise KeyError(wid)
    return w


def set_active(conn, email: str, wid: int, active: bool) -> dict:
    w = get(conn, wid)
    if w["revoked_at"]:
        raise WebhookError(say("the receiver is revoked"))
    with conn.transaction():
        w = conn.execute("update webhooks set active = %s where id = %s returning *", (active, wid)).fetchone()
        log(conn, wid, email, "turned on" if active else "paused")
    return w


def revoke(conn, email: str, wid: int, note: str = "") -> dict:
    w = get(conn, wid)
    if w["revoked_at"]:
        raise WebhookError(say("the receiver is revoked"))
    with conn.transaction():
        w = conn.execute("update webhooks set active = false, revoked_by = %s, revoked_at = now() where id = %s "
                         "returning *", (email, wid)).fetchone()
        log(conn, wid, email, "revoked", note)
    return w


def _wants(kinds: list[str], kind: str) -> bool:
    return not kinds or any(kind == k or (k.endswith(".") and kind.startswith(k)) for k in kinds)


def enqueue(conn) -> int:
    """Queue the events each active receiver has not had yet. Returns how many were queued."""
    n = 0
    with conn.transaction():
        for w in conn.execute("select * from webhooks where active for update").fetchall():
            evs = conn.execute("select id, kind from hub_events where id > %s order by id", (w["cursor"],)).fetchall()
            for e in evs:
                if _wants(w["kinds"], e["kind"]):
                    conn.execute("insert into webhook_queue (webhook_id, event_id) values (%s, %s) "
                                 "on conflict do nothing", (w["id"], e["id"]))
                    n += 1
            if evs:
                conn.execute("update webhooks set cursor = %s where id = %s", (evs[-1]["id"], w["id"]))
    return n


def body_of(event: dict) -> bytes:
    e = _iso(event)
    return json.dumps({"id": e["id"], "kind": e["kind"],
                       "ref": {"kind": e["ref_kind"], "id": e["ref_id"], "name": e["ref_name"]},
                       "data": e["data"], "at": e["at"]}, ensure_ascii=False, sort_keys=True).encode()


def _attempt(conn, w: dict, q: dict, send: Send, *, now: dt.datetime, by: str | None = None) -> bool:
    ev = conn.execute("select * from hub_events where id = %s", (q["event_id"],)).fetchone()
    body = body_of(ev)
    headers = {"Content-Type": "application/json", "User-Agent": "WenQuest-Ops-Webhook",
               "X-WQO-Signature": sign(w["secret"], body, int(now.timestamp())),
               "X-WQO-Event-Id": str(ev["id"]), "X-WQO-Event-Kind": ev["kind"], "X-WQO-Delivery": str(q["id"])}
    t0 = time.monotonic()
    status, error = None, ""
    try:
        status = int(send(w["url"], body, headers))
        if not 200 <= status < 300:
            error = say("the receiver answered {status}", status=status)
    except Exception as exc:  # whatever stops the call is logged as the receiver's problem
        error = f"{type(exc).__name__}: {exc}"[:500]
    ms = int((time.monotonic() - t0) * 1000)
    ok = not error
    attempts = q["attempts"] + 1
    conn.execute("insert into webhook_attempts (queue_id, status, error, ms, by_person) values (%s, %s, %s, %s, %s)",
                 (q["id"], status, error, ms, by))
    if ok:
        conn.execute("update webhook_queue set state = 'delivered', attempts = %s, last_status = %s, last_error = '', "
                     "delivered_at = %s where id = %s", (attempts, status, now, q["id"]))
    elif attempts >= MAX_ATTEMPTS:
        conn.execute("update webhook_queue set state = 'gave_up', attempts = %s, last_status = %s, last_error = %s "
                     "where id = %s", (attempts, status, error, q["id"]))
    else:
        conn.execute("update webhook_queue set attempts = %s, last_status = %s, last_error = %s, next_at = %s "
                     "where id = %s", (attempts, status, error, now + dt.timedelta(seconds=RETRY_AFTER[attempts - 1]),
                                       q["id"]))
    return ok


def deliver_due(conn, send: Send, now: dt.datetime | None = None) -> dict:
    """Send what is due, receiver by receiver, oldest event first; stop for a receiver at its first failure."""
    now = now or dt.datetime.now(dt.UTC)
    out = {"delivered": 0, "failed": 0}
    for w in conn.execute("select * from webhooks where active order by id").fetchall():
        for _ in range(BATCH):
            with conn.transaction():
                q = conn.execute("select * from webhook_queue where webhook_id = %s and state = 'pending' "
                                 "order by event_id limit 1 for update skip locked", (w["id"],)).fetchone()
                if q is None or q["next_at"] > now:
                    break
                ok = _attempt(conn, w, q, send, now=now)
            out["delivered" if ok else "failed"] += 1
            if not ok and q["attempts"] + 1 < MAX_ATTEMPTS:      # waiting to be retried: later events wait too
                break
    return out


def replay(conn, email: str, wid: int, from_event: int) -> int:
    """Send again every event for this receiver from ``from_event`` on (those it wants), oldest first."""
    w = get(conn, wid)
    if not w["active"]:
        raise WebhookError(say("turn the receiver on first"))
    with conn.transaction():
        n = 0
        for e in conn.execute("select id, kind from hub_events where id >= %s and id <= %s order by id",
                              (int(from_event), w["cursor"])).fetchall():
            if _wants(w["kinds"], e["kind"]):
                conn.execute("insert into webhook_queue (webhook_id, event_id) values (%s, %s) on conflict "
                             "(webhook_id, event_id) do update set state = 'pending', attempts = 0, next_at = 'epoch', "
                             "last_error = ''", (wid, e["id"]))
                n += 1
        log(conn, wid, email, "replay", say("{n} events from event {id}", n=n, id=int(from_event)))
    return n


def http_send(url: str, body: bytes, headers: dict) -> int:  # pragma: no cover - the real network call
    import httpx  # noqa: PLC0415

    return httpx.post(url, content=body, headers=headers, timeout=TIMEOUT, follow_redirects=False).status_code


def listing(conn) -> list[dict]:
    out = []
    for w in conn.execute("select * from webhooks order by revoked_at is not null, id").fetchall():
        s = conn.execute("select count(*) filter (where state = 'pending') as pending, "
                         "count(*) filter (where state = 'delivered') as delivered, "
                         "count(*) filter (where state = 'gave_up') as gave_up, "
                         "max(delivered_at) as last_delivered from webhook_queue where webhook_id = %s",
                         (w["id"],)).fetchone()
        last = conn.execute("select q.event_id, q.attempts, q.last_status, q.last_error, q.next_at "
                            "from webhook_queue q where webhook_id = %s and state <> 'delivered' "
                            "order by event_id limit 1",
                            (w["id"],)).fetchone()
        out.append({**{k: v for k, v in _iso(w).items() if k != "secret"}, **_iso(s),
                    "waiting": _iso(last) if last else None})
    return out


def attempts(conn, wid: int, limit: int = 50) -> list[dict]:
    return [_iso(r) for r in conn.execute(
        "select a.*, q.event_id, e.kind from webhook_attempts a join webhook_queue q on q.id = a.queue_id "
        "join hub_events e on e.id = q.event_id where q.webhook_id = %s order by a.id desc limit %s", (wid, limit))]
