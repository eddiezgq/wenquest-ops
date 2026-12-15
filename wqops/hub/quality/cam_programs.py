"""Controlled CAM programs (ADR-0043 43a). 问渠 CAM sends a released program (``wqo-cam-program/1``: item, program
number, operation, drawing and revision, CAM version, text); its identity is the SHA-256 of the canonical text
(``cam_rules``). It waits until a person approves it with their password; approving replaces the version approved
before. The text never changes once received.

At the machine, before running, the program as read from the control (its text, or its hash) is compared with the
approved version: same → pass; different → fail, do not run; no approved version or nothing read → unknown, never
pass. Every check is kept. A work report may name the program a lot ran with; only an approved program is taken.
Plain code: no AI, no network.
"""

from __future__ import annotations

import difflib

from wqops.hub.quality import cam_rules as R
from wqops.hub.quality import records as Q
from wqops.i18n import say

FORMAT = "wqo-cam-program/1"
MAX_TEXT = 8_000_000                     # characters; a large 5-axis program is a few MB
FIELDS = ("operation", "drawing_no", "drawing_rev", "cam_version", "post", "fingerprint", "note")
LIST_COLS = ("id, item_code, program_no, operation, drawing_no, drawing_rev, cam_version, post, fingerprint, "
             "program_sha256, lines, note, source, created_by, created_at, status, decided_by, decided_at, "
             "decision_note")


class ProgramError(ValueError):
    pass


def _why(code: str) -> str:
    return {"no_approved": say("no approved version of this program: unknown, ask quality before running"),
            "nothing_read": say("nothing was read from the machine to compare: unknown"),
            "same": say("same as the approved version"),
            "differs": say("differs from the approved version: do not run")}[code]


def _out(r: dict | None) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    for k in ("created_at", "decided_at", "at"):
        if d.get(k) is not None:
            d[k] = d[k].isoformat()
    return d


def _log(conn, pid: int, email: str | None, action: str, note: str = "") -> None:
    conn.execute("insert into cam_program_events (program_id, email, action, note) values (%s, %s, %s, %s)",
                 (pid, email, action, (note or "")[:2000]))


def _clean(v, n: int = 200) -> str:
    return str(v or "").strip()[:n]


def add(conn, by: str, source: str, d: dict, *, strict_format: bool) -> dict:
    """Keep a program as pending. The same text again for the same item and number is not added twice."""
    if not isinstance(d, dict):
        raise ProgramError(say("send a program in the {f} format", f=FORMAT))
    if strict_format and d.get("format") != FORMAT:
        raise ProgramError(say("send a program in the {f} format", f=FORMAT))
    item, no = _clean(d.get("item_code")), _clean(d.get("program_no"), 40)
    if not item:
        raise ProgramError(say("give {what}", what=say("the item")))
    if not no:
        raise ProgramError(say("give the program number"))
    text = d.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ProgramError(say("give the program text: the controlled copy is the text itself"))
    if len(text) > MAX_TEXT:
        raise ProgramError(say("the program is longer than {n} characters", n=MAX_TEXT))
    canon = R.canonical_text(text)
    h = R.sha256(text)
    sent = d.get("program_sha256")
    if sent not in (None, "") and str(sent).strip().lower() != h:
        raise ProgramError(say("the text does not give the hash sent ({sent}); computed {h}", sent=str(sent)[:64],
                               h=h))
    old = conn.execute(f"select {LIST_COLS} from cam_programs where item_code = %s and program_no = %s "  # noqa: S608
                       "and program_sha256 = %s", (item, no, h)).fetchone()
    if old:
        return dict(_out(old), duplicate=True)
    f = {k: _clean(d.get(k), 2000 if k == "note" else 200) for k in FIELDS}
    with conn.transaction():
        r = conn.execute(
            "insert into cam_programs (item_code, program_no, operation, drawing_no, drawing_rev, cam_version, post, "  # noqa: S608
            "fingerprint, program_sha256, text, lines, note, source, created_by) values "
            f"(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning {LIST_COLS}",
            (item, no, f["operation"], f["drawing_no"], f["drawing_rev"], f["cam_version"], f["post"],
             f["fingerprint"], h, canon, canon.count("\n"), f["note"], source[:200], by)).fetchone()
        _log(conn, r["id"], by, "received", say("from {source}", source=source))
    return dict(_out(r), duplicate=False)


def receive(conn, tok: dict, d: dict) -> dict:
    """From 问渠 CAM through the integration centre (scope cam:send)."""
    r = add(conn, tok["created_by"], f"token {tok['name']}", d, strict_format=True)
    return {"program_id": r["id"], "status": r["status"], "program_sha256": r["program_sha256"],
            "duplicate": r["duplicate"]}


def listing(conn, status: str | None = None, item: str | None = None) -> list[dict]:
    where, args = [], []
    if status:
        where.append("status = %s")
        args.append(status)
    if item:
        where.append("item_code = %s")
        args.append(item.strip())
    sql = f"select {LIST_COLS} from cam_programs"  # noqa: S608
    if where:
        sql += " where " + " and ".join(where)
    return [_out(r) for r in conn.execute(sql + " order by id desc limit 300", args).fetchall()]


def get(conn, pid: int) -> dict:
    r = conn.execute("select * from cam_programs where id = %s", (pid,)).fetchone()
    if r is None:
        raise KeyError(pid)
    out = _out(r)
    out["history"] = [dict(e, at=e["at"].isoformat(), action=Q.word(e["action"])) for e in conn.execute(
        "select at, email, action, note from cam_program_events where program_id = %s order by id", (pid,)).fetchall()]
    out["signatures"] = Q.signatures(conn, "cam_program", pid)
    ap = approved(conn, r["item_code"], r["program_no"])
    out["approved_id"] = ap["id"] if ap else None
    return out


def approved(conn, item: str, program_no: str) -> dict | None:
    return conn.execute("select * from cam_programs where item_code = %s and program_no = %s and status = 'approved'",
                        ((item or "").strip(), (program_no or "").strip())).fetchone()


def approve(conn, user: dict, pid: int, password: str, note: str = "") -> dict:
    """Approved with the approver's password; the version approved before is superseded."""
    r = conn.execute("select * from cam_programs where id = %s", (pid,)).fetchone()
    if r is None:
        raise KeyError(pid)
    if r["status"] != "pending":
        raise ProgramError(say("the program is {status}", status=Q.word(r["status"])))
    Q.check_signer(conn, user, password)
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"wqo-cam:{r['item_code']}:{r['program_no']}",))
        if conn.execute("select status from cam_programs where id = %s for update", (pid,)).fetchone()["status"] \
                != "pending":
            raise ProgramError(say("the program changed since you opened it: look at it again"))
        old = approved(conn, r["item_code"], r["program_no"])
        if old:
            conn.execute("update cam_programs set status = 'superseded' where id = %s", (old["id"],))
            _log(conn, old["id"], user["email"], "superseded",
                  say("replaced by {h}", h=r["program_sha256"][:16]))
        row = conn.execute("update cam_programs set status = 'approved', decided_by = %s, decided_at = now(), "  # noqa: S608
                           f"decision_note = %s where id = %s returning {LIST_COLS}",
                           (user["email"], _clean(note, 2000), pid)).fetchone()
        Q._sign(conn, user, say("CAM program approved"), "cam_program", pid,
                f"{r['item_code']} {r['program_no']} {r['program_sha256'][:16]}")
        _log(conn, pid, user["email"], "approved", _clean(note, 2000))
    return _out(row)


def reject(conn, email: str, pid: int, note: str) -> dict:
    r = conn.execute("select status from cam_programs where id = %s", (pid,)).fetchone()
    if r is None:
        raise KeyError(pid)
    if r["status"] != "pending":
        raise ProgramError(say("the program is {status}", status=Q.word(r["status"])))
    if not (note or "").strip():
        raise ProgramError(say("say why the program is sent back"))
    with conn.transaction():
        row = conn.execute("update cam_programs set status = 'rejected', decided_by = %s, decided_at = now(), "  # noqa: S608
                           f"decision_note = %s where id = %s returning {LIST_COLS}",
                           (email, _clean(note, 2000), pid)).fetchone()
        _log(conn, pid, email, "rejected", _clean(note, 2000))
    return _out(row)


def differences(approved_text: str, read_text: str, limit: int = 5) -> list[dict]:
    """The first lines where the program read differs from the approved one (line numbers of the approved text)."""
    a, b = R.canonical_text(approved_text).splitlines(), R.canonical_text(read_text).splitlines()
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        for k in range(max(i2 - i1, j2 - j1)):
            out.append({"line": i1 + k + 1, "approved": a[i1 + k] if i1 + k < i2 else None,
                        "read": b[j1 + k] if j1 + k < j2 else None})
            if len(out) >= limit:
                return out
    return out


def check(conn, source: str, d: dict) -> dict:
    """The check at the machine. ``text`` (the program as read from the control) or ``read_sha256``."""
    if not isinstance(d, dict):
        d = {}
    item, no = _clean(d.get("item_code")), _clean(d.get("program_no"), 40)
    if not item:
        raise ProgramError(say("give {what}", what=say("the item")))
    if not no:
        raise ProgramError(say("give the program number"))
    text, given = d.get("text"), str(d.get("read_sha256") or "").strip().lower()
    if isinstance(text, str) and len(text) > MAX_TEXT:
        raise ProgramError(say("the program is longer than {n} characters", n=MAX_TEXT))
    if given and not R.is_hash(given):
        raise ProgramError(say("a program hash is 64 hexadecimal characters"))
    read = R.sha256(text) if isinstance(text, str) and text.strip() else (given or None)
    if read and given and read != given:
        raise ProgramError(say("the text does not give the hash sent ({sent}); computed {h}", sent=given, h=read))
    ap = approved(conn, item, no)
    result, code = R.check(ap["program_sha256"] if ap else None, read)
    diff = differences(ap["text"], text) if result == "fail" and isinstance(text, str) else []
    row = conn.execute(
        "insert into cam_program_checks (item_code, program_no, lot_no, machine, read_sha256, program_id, result, "
        "reason, source) values (%s, %s, %s, %s, %s, %s, %s, %s, %s) returning id, at",
        (item, no, _clean(d.get("lot_no")), _clean(d.get("machine")), read, ap["id"] if ap else None, result, code,
         source[:200])).fetchone()
    return {"check_id": row["id"], "at": row["at"].isoformat(), "result": result, "reason": _why(code),
            "item_code": item, "program_no": no, "read_sha256": read,
            "approved": None if ap is None else {
                "id": ap["id"], "program_sha256": ap["program_sha256"], "operation": ap["operation"],
                "drawing_rev": ap["drawing_rev"], "cam_version": ap["cam_version"], "approved_by": ap["decided_by"],
                "approved_at": ap["decided_at"].isoformat()},
            "differences": diff}


def checks(conn, limit: int = 50) -> list[dict]:
    rows = conn.execute("select * from cam_program_checks order by id desc limit %s", (limit,)).fetchall()
    return [dict(_out(r), reason=_why(r["reason"])) for r in rows]


def for_report(conn, item: str, program: str) -> str | None:
    """The hash a work report keeps: ``program`` is a program number (its approved version) or a hash, which must be
    an approved program of the item. Empty → None (unknown which program)."""
    p = (program or "").strip()
    if not p:
        return None
    if R.is_hash(p.lower()):
        if conn.execute("select 1 from cam_programs where item_code = %s and program_sha256 = %s "
                        "and status = 'approved'", (item, p.lower())).fetchone() is None:
            raise ProgramError(say("{p} is not an approved program of {item}: check the program at the machine",
                                   p=p[:16], item=item))
        return p.lower()
    ap = approved(conn, item, p)
    if ap is None:
        raise ProgramError(say("{p} is not an approved program of {item}: check the program at the machine",
                               p=p, item=item))
    return ap["program_sha256"]


def of_lot(conn, item: str, lot: str) -> list[dict]:
    """Which programs a lot ran with, per operation, from its live work reports."""
    rows = conn.execute(
        "select w.operation, w.program_sha256, count(*) as reports, "
        "(select string_agg(distinct p.program_no, ', ') from cam_programs p "
        " where p.item_code = w.item_code and p.program_sha256 = w.program_sha256) as program_no "
        "from work_reports w where w.item_code = %s and lower(w.lot_no) = lower(%s) and w.voids is null "
        "and not exists (select 1 from work_reports v where v.voids = w.id) "
        "group by w.item_code, w.operation, w.program_sha256 order by min(w.id)", (item.strip(), lot.strip())
    ).fetchall()
    return [dict(r) for r in rows]


def evidence(conn, item: str) -> list[dict]:
    """CAM evidence for a first article report (ADR-0043 43e): each approved program of the item, its simulation
    fingerprint and CAM version, who approved it, and the latest check at the machine (or none)."""
    out = []
    for p in conn.execute("select * from cam_programs where item_code = %s and status = 'approved' "
                          "order by program_no", ((item or "").strip(),)).fetchall():
        ck = conn.execute("select result, machine, at from cam_program_checks where program_id = %s "
                          "order by id desc limit 1", (p["id"],)).fetchone()
        out.append({"program_no": p["program_no"], "operation": p["operation"], "program_sha256": p["program_sha256"],
                    "drawing_rev": p["drawing_rev"], "cam_version": p["cam_version"], "post": p["post"],
                    "fingerprint": p["fingerprint"], "approved_by": p["decided_by"],
                    "approved_at": p["decided_at"].isoformat(),
                    "check": None if ck is None else {"result": ck["result"], "machine": ck["machine"],
                                                      "at": ck["at"].isoformat()}})
    return out
