"""The monitoring system's weekly mail (ADR-0062): its exports are read like a file a person loads. Plain code: no AI,
no network (tests/test_isolation.py). The mail is not kept, links in it are not opened, and the sender proves nothing:
only the secret address does."""

from __future__ import annotations

import datetime as dt
import email
import email.policy
import html
import io
import re
import zipfile
from zoneinfo import ZoneInfo

from wqops.hub import notices as N
from wqops.hub.quality import environment as E
from wqops.hub.quality import records as Q
from wqops.i18n import say

MAX_BYTES = 10 * 1024 * 1024
MAX_OPEN = 30 * 1024 * 1024                              # what a packed export may grow to
MAX_FILES = 20


def exports(m) -> tuple[list[tuple[str, bytes]], list[str]]:
    """(CSV files attached to the mail, also inside a zip; what could not be opened)."""
    out, bad, room = [], [], MAX_OPEN
    for part in m.walk():
        name = part.get_filename() or ""
        kind = part.get_content_type()
        if part.is_multipart() or not (name or kind == "text/csv"):
            continue
        try:
            data = part.get_payload(decode=True) or b""
        except (ValueError, AssertionError):
            bad.append(name)
            continue
        if name.lower().endswith(".csv") or kind in ("text/csv", "application/csv"):
            out.append((name or "readings.csv", data))
        elif name.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    for i in z.infolist():
                        if not i.filename.lower().endswith(".csv"):
                            continue
                        if i.file_size > room:
                            raise ValueError("too large")
                        room -= i.file_size
                        out.append((i.filename.rsplit("/", 1)[-1], z.read(i)))
            except (zipfile.BadZipFile, ValueError, RuntimeError, NotImplementedError, OSError):
                bad.append(name)
    return out[:MAX_FILES], bad


def words(m) -> str:
    """The first words of the mail, for a person to see what it was."""
    try:
        part = m.get_body(preferencelist=("plain", "html"))
        text = part.get_content() if part else ""
    except (KeyError, LookupError, ValueError, AttributeError):
        return ""
    if part and part.get_content_type() == "text/html":
        text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(style|script)\b.*?</\1>", " ", text)))
    return re.sub(r"\s+", " ", text).strip()[:1500]


def _clean(x) -> str:
    return re.sub(r"[\x00-\x1f]+", " ", str(x or "")).strip()[:300]


def receive(conn, data: bytes, *, tz: ZoneInfo, today: dt.date) -> dict:
    """Read one mail. The same mail twice changes nothing: each reading is stored once."""
    m = email.message_from_bytes(data, policy=email.policy.default)
    files, bad = exports(m)
    sender, subject = _clean(m.get("From")), _clean(m.get("Subject"))
    read, new, why = 0, 0, [say("{name}: could not be opened", name=n) for n in bad]
    for name, content in files:
        try:
            r = E.take(conn, Q.SYSTEM, name, content, tz=tz, today=today)
        except E.EnvError as exc:
            why.append(f"{name}: {exc}")
            continue
        read, new = read + 1, new + r["import"]["new"]
        if r["import"]["refused"]:
            why.append(say("{name}: {n} lines could not be read", name=name, n=len(r["import"]["refused"])))
    if not files and not bad:
        why.append(say("the mail has no export attached"))
    note = "; ".join(why)[:1000]
    if not read:
        note = f"{note}\n{words(m)}".strip().replace("\x00", "")
    conn.execute("insert into env_mails (sender, subject, files, new, note) values (%s, %s, %s, %s, %s)",
                 (sender, subject, read, new, note))
    if not read:
        for who in (E.config(conn) or {}).get("signers", []):
            N.notify(conn, who, "alert", say("The mail with the temperature and humidity report could not be read"),
                     subject[:100], "/quality/environment?tab=settings")
    return {"files": read, "new": new}
