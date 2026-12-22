"""Refreshers and the training matrix (ADR-0052): who must read which document, when each person last did, when it is
due again, and bringing in what was read before this system.

- A document with a refresher interval is read again by its readers when the interval since their last reading ends.
  The record opens ``LEAD`` days ahead. A reading of an earlier revision counts for the interval; a reader with no
  reading at all is asked at once.
- Earlier readings come in from a workbook. They are kept as "recorded", never as if the person had signed here.
- Nothing is guessed: an unknown document or person, a missing or future date is listed and not taken.
Plain code: no AI, no network.
"""

from __future__ import annotations

import datetime as dt
import io

from psycopg.types.json import Jsonb

from wqops.hub.docs import control as CTL
from wqops.i18n import say

LEAD = 30
NEEDS = {"yes": "yes", "required": "yes", "是": "yes", "必读": "yes", "as needed": "as_needed", "as": "as_needed",
         "按需": "as_needed", "no": "no", "n/a": "no", "否": "no", "不适用": "no"}
DOC_COLS = ("Number", "Department", "Old number", "Risk category", "Refresher months")
READ_COLS = ("Person", "Number", "Need", "Revision read", "Date read")
MAX_ROWS = 20000

CHAIN = """with recursive c(root, id, supersedes) as (
    select id, id, supersedes from documents where status = 'effective' and number is not null
    union all select c.root, d.id, d.supersedes from c join documents d on d.id = c.supersedes)
select c.root, t.email, t.status, t.due, t.done_at, t.round, t.document_id, d.revision
from c join doc_training t on t.document_id = c.id join documents d on d.id = t.document_id
where t.status <> 'superseded' order by t.done_at nulls last, t.id"""


def _records(conn) -> dict[tuple[int, str], dict]:
    """Per document in effect and person: the last reading (any revision) and the record open now."""
    out: dict[tuple[int, str], dict] = {}
    for r in conn.execute(CHAIN):
        e = out.setdefault((r["root"], r["email"]), {"last": None, "revision": None, "open": None, "how": None})
        if r["status"] == "pending":
            if r["document_id"] == r["root"]:
                e["open"] = r["due"]
        elif r["done_at"]:
            e |= {"last": r["done_at"].date(), "revision": r["revision"], "how": r["status"]}
    return out


def refresh_due(conn, today: dt.date) -> int:
    """Open the refreshers that are due within ``LEAD`` days, and the first reading of readers who have none."""
    recs, added = _records(conn), 0
    days = CTL.type_settings(conn)
    for d in conn.execute("select * from documents where status = 'effective' and refresh_months is not null "
                          "order by id").fetchall():
        for who in CTL.readers(conn, d["trainees"]):
            r = recs.get((d["id"], who)) or {}
            if r.get("open"):
                continue
            if r.get("last"):
                due = CTL.add_months(r["last"], d["refresh_months"])
                if due > today + dt.timedelta(days=LEAD):
                    continue
            else:
                due = today + dt.timedelta(days=(days.get(d["doc_type"] or "") or {}).get("training_days") or 30)
            added += conn.execute(
                "insert into doc_training (document_id, email, due, round) select %s, %s, %s, coalesce(max(round), 0) "
                "+ 1 from doc_training where document_id = %s and email = %s on conflict do nothing",
                (d["id"], who, due, d["id"], who)).rowcount
    return added


def cell(need: str, months: int | None, r: dict | None, today: dt.date) -> dict:
    """One person and one document of the matrix."""
    r = r or {}
    last, nxt = r.get("last"), None
    if last and months:
        nxt = CTL.add_months(last, months)
    due = r.get("open") or nxt
    if need != "yes":
        state = need
    elif r.get("open") or not last:
        state = "overdue" if due and due < today else "open" if r.get("open") else "never"
    else:
        state = "overdue" if nxt and nxt < today else "soon" if nxt and nxt <= today + dt.timedelta(days=LEAD) \
            else "current"
    return {"need": need, "last": last.isoformat() if last else None, "revision": r.get("revision"),
            "next": due.isoformat() if due else None, "state": state}


def matrix(conn, today: dt.date) -> dict:
    """Every controlled document in effect against every active person."""
    recs = _records(conn)
    people = conn.execute("select email, name from users where active order by name, email").fetchall()
    from wqops.hub.docs import library as LIB  # noqa: PLC0415

    docs, sums = [], {p["email"]: {"required": 0, "overdue": 0, "open": 0} for p in people}
    for d in conn.execute("select * from documents where status = 'effective' and doc_type = any(%s) "
                          "order by number nulls last, id", (sorted(LIB.controlled(conn)),)).fetchall():
        must, asked = set(CTL.readers(conn, d["trainees"])), set((d["trainees"] or {}).get("as_needed") or [])
        cells = {}
        for p in people:
            e = p["email"]
            need = "yes" if e in must else "as_needed" if e in asked else "no"
            c = cells[e] = cell(need, d["refresh_months"], recs.get((d["id"], e)), today)
            sums[e]["required"] += need == "yes"
            sums[e]["overdue"] += c["state"] == "overdue"
            sums[e]["open"] += c["state"] in ("open", "never")
        docs.append({"id": d["id"], "number": d["number"], "title": d["title"], "revision": d["revision"],
                     "doc_type": d["doc_type"], "effective_date": d["effective_date"].isoformat()
                     if d["effective_date"] else None, "department": d["owning_dept"], "old_number": d["old_number"],
                     "risk_category": d["risk_category"], "refresh_months": d["refresh_months"], "cells": cells})
    return {"people": [{"email": p["email"], "name": p["name"], **sums[p["email"]]} for p in people], "docs": docs}


# ---------------------------------------------------------------- the workbook

def _date(v) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    try:
        return dt.date.fromisoformat(str(v).strip()[:10])
    except ValueError:
        return None


def _text(v) -> str:
    return "" if v is None else str(v).strip()


def _sheet(wb, name: str, cols: tuple) -> list[tuple[int, dict]]:
    ws = next((s for s in wb.worksheets if s.title.strip().lower() == name.lower()), None)
    if ws is None:
        return []
    rows = ws.iter_rows(values_only=True)
    head = [_text(x).lower() for x in next(rows, ())]
    if missing := [c for c in cols if c.lower() not in head]:
        raise CTL.ControlError(say("sheet {name}: the columns {list} are missing", name=name, list=", ".join(missing)))
    at = {c: head.index(c.lower()) for c in cols}
    out = []
    for n, r in enumerate(rows, start=2):
        if any(_text(x) for x in r):
            out.append((n, {c: r[i] if i < len(r) else None for c, i in at.items()}))
        if len(out) > MAX_ROWS:
            raise CTL.ControlError(say("the workbook has more than {n} rows", n=MAX_ROWS))
    return out


def read_workbook(data: bytes) -> dict:
    from zipfile import BadZipFile  # noqa: PLC0415

    import openpyxl  # noqa: PLC0415

    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (BadZipFile, KeyError, ValueError, OSError) as exc:
        raise CTL.ControlError(say("this is not an Excel workbook (.xlsx)")) from exc
    out = {"docs": _sheet(wb, "Documents", DOC_COLS), "reads": _sheet(wb, "Reading", READ_COLS)}
    if not out["docs"] and not out["reads"]:
        raise CTL.ControlError(say("the workbook needs a sheet Documents or a sheet Reading"))
    return out


def plan(conn, book: dict, today: dt.date) -> dict:
    """What the workbook would change, and every row that is not taken with the reason. Nothing is written."""
    docs = {d["number"].strip().lower(): d for d in conn.execute(
        "select * from documents where status = 'effective' and number is not null order by id")}
    who = {}
    for u in conn.execute("select email, name from users where active"):
        who[u["email"].lower()] = who[" ".join(u["name"].lower().split())] = u["email"]
    problems, notes, setting, needs, reads = [], [], {}, {}, []

    def bad(sheet, n, why):
        problems.append({"sheet": sheet, "row": n, "why": why})

    for n, r in book["docs"]:
        num = _text(r["Number"])
        d = docs.get(num.lower())
        if d is None:
            bad("Documents", n, say("{number}: not in effect in the library", number=num or "?"))
            continue
        raw = _text(r["Refresher months"])
        months = None
        if raw:
            try:
                months = int(float(raw))
            except ValueError:
                months = 0
            if not 1 <= months <= 120:
                bad("Documents", n, say("{number}: refresher months are 1 to 120, or empty", number=num))
                continue
        setting[d["id"]] = {"owning_dept": _text(r["Department"])[:80], "old_number": _text(r["Old number"])[:80],
                            "risk_category": _text(r["Risk category"])[:120], "refresh_months": months}
    for n, r in book["reads"]:
        num, name = _text(r["Number"]), _text(r["Person"])
        d, email = docs.get(num.lower()), who.get(" ".join(name.lower().split()))
        need = NEEDS.get(_text(r["Need"]).lower())
        if d is None or email is None or need is None:
            bad("Reading", n, say("{number}: not in effect in the library", number=num or "?") if d is None else
                say("{name}: nobody with this name or email has an account", name=name or "?") if email is None else
                say("{number}, {name}: need is yes, as needed or no", number=num, name=name))
            continue
        needs.setdefault(d["id"], {})[email] = need
        if not _text(r["Date read"]):
            continue
        day, rev = _date(r["Date read"]), _text(r["Revision read"])
        if day is None or day > today:
            bad("Reading", n, say("{number}, {name}: the date read is missing or after today", number=num, name=name))
            continue
        if not rev:
            bad("Reading", n, say("{number}, {name}: the revision read is missing", number=num, name=name))
            continue
        if rev != (d["revision"] or ""):
            notes.append({"row": n, "number": d["number"], "person": email, "read": rev, "current": d["revision"]})
        reads.append({"id": d["id"], "email": email, "day": day, "revision": rev})
    return {"settings": setting, "needs": needs, "reads": reads, "problems": problems, "other_revision": notes}


def _together(problems: list[dict]) -> list[dict]:
    """The same reason on several rows is one line: {sheet, row (the first), rows, why}."""
    out: dict[str, dict] = {}
    for x in problems:
        e = out.setdefault(x["why"], {**x, "rows": 0})
        e["rows"] += 1
    return list(out.values())


def summary(p: dict) -> dict:
    return {"documents": len(p["settings"]), "people": len({e for x in p["needs"].values() for e in x}),
            "required": sum(n == "yes" for x in p["needs"].values() for n in x.values()),
            "readings": len(p["reads"]), "problems": _together(p["problems"]),
            "rows_left": len(p["problems"]), "other_revision": p["other_revision"]}


def apply(conn, email: str, p: dict, source: str, today: dt.date) -> dict:
    """Write what ``plan`` found: settings, who must read, earlier readings as recorded; then open what is due."""
    from wqops.hub.docs import library as LIB  # noqa: PLC0415

    taken = 0
    with conn.transaction():
        for did, s in p["settings"].items():
            conn.execute("update documents set owning_dept = %s, old_number = %s, risk_category = %s, "
                         "refresh_months = %s, updated_at = now() where id = %s", (*s.values(), did))
        for did, x in p["needs"].items():
            t = conn.execute("select trainees from documents where id = %s for update", (did,)).fetchone()["trainees"]
            people = (set(t.get("people") or []) - set(x)) | {e for e, n in x.items() if n == "yes"}
            asked = (set(t.get("as_needed") or []) - set(x)) | {e for e, n in x.items() if n == "as_needed"}
            conn.execute("update documents set trainees = %s, updated_at = now() where id = %s",
                         (Jsonb({"roles": t.get("roles") or [], "people": sorted(people),
                                 "as_needed": sorted(asked)}), did))
        for r in p["reads"]:
            note = say("read revision {revision} before this system; from {source}", revision=r["revision"],
                       source=source)
            taken += conn.execute(
                "insert into doc_training (document_id, email, due, status, done_at, done_by, note, round) select %s, "
                "%s, %s, 'recorded', %s, %s, %s, coalesce(max(round), 0) + 1 from doc_training where document_id = %s "
                "and email = %s having not exists (select 1 from doc_training where document_id = %s and email = %s "
                "and status in ('recorded', 'acknowledged') and done_at::date >= %s)",
                (r["id"], r["email"], r["day"], dt.datetime.combine(r["day"], dt.time(12), dt.UTC), email, note,
                 r["id"], r["email"], r["id"], r["email"], r["day"])).rowcount
        for did in {*p["settings"], *p["needs"]}:
            LIB.log(conn, did, email, "training matrix imported", source)
        opened = refresh_due(conn, today)
    return {"recorded": taken, "opened": opened}


def workbook(m: dict | None) -> bytes:
    """The matrix as a workbook, in the layout the import reads; without a matrix, the empty layout."""
    from openpyxl import Workbook  # noqa: PLC0415
    from openpyxl.styles import Font  # noqa: PLC0415

    wb = Workbook()
    a, b = wb.active, wb.create_sheet("Reading")
    a.title = "Documents"
    a.append([*DOC_COLS, "Title", "Revision", "Effective date"])
    b.append([*READ_COLS, "Next due", "State"])
    for d in (m or {}).get("docs", []):
        a.append([d["number"], d["department"], d["old_number"], d["risk_category"], d["refresh_months"], d["title"],
                  d["revision"], d["effective_date"]])
        for p in m["people"]:
            c = d["cells"][p["email"]]
            b.append([p["email"], d["number"], {"yes": "yes", "no": "no", "as_needed": "as needed"}[c["need"]],
                      c["revision"], c["last"], c["next"] if c["need"] == "yes" else None,
                      c["state"] if c["need"] == "yes" else None])
    for ws in (a, b):
        for x in ws[1]:
            x.font = Font(bold=True)
        ws.freeze_panes = "A2"
        for col in "ABCDEFGH":
            ws.column_dimensions[col].width = 22
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
