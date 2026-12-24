"""Requests to suppliers for corrective action (ADR-0068): written, sent by a person outside WenQuest Ops, the
supplier's answer entered as it came, accepted or returned, and closed once it is shown to work.

Whoever entered an answer neither accepts it nor closes the request. Nothing is deleted. Plain code: no AI, no network
(tests/test_isolation.py)."""

from __future__ import annotations

import datetime as dt
import io

from psycopg.types.json import Jsonb

from wqops.hub.quality import capa_plan as CPL
from wqops.hub.quality import records as Q
from wqops.hub.quality import scar_rules as R
from wqops.i18n import say

TEXTS = {"supplier": 200, "site": 300, "contact": 200, "po_no": 100, "lots": 500, "issue": 6000, "impact": 4000,
         "containment": 4000}
AFTER = {"contact", "site", "containment"}                  # may still be corrected once it is sent


class ScarError(Q.QualityError):
    pass


def _iso(row: dict) -> dict:
    return {k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in row.items()}


def log(conn, sid: int, email: str | None, action: str, note: str = "") -> None:
    conn.execute("insert into scar_log (scar_id, email, action, note) values (%s, %s, %s, %s)",
                 (sid, email, action, (note or "")[:2000]))


def get(conn, sid: int) -> dict:
    row = conn.execute("select * from scars where id = %s", (sid,)).fetchone()
    if row is None:
        raise KeyError(sid)
    return row


def answers(conn, sid: int) -> list[dict]:
    return conn.execute("select * from scar_answers where scar_id = %s order by id", (sid,)).fetchall()


def _clean(d: dict) -> dict:
    out = {k: str(d[k] or "").strip()[:n] for k, n in TEXTS.items() if k in d}
    if "due" in d:
        out["due"] = CPL._date(d["due"])
    if "items" in d:
        if not isinstance(d["items"], list) or len(d["items"]) > 200 \
                or not all(isinstance(x, dict) for x in d["items"]):
            raise ScarError(say("the items are a list"))
        out["items"] = [{k: str(x.get(k) or "").strip()[:300] for k in ("item", "description", "defective")}
                        for x in d["items"] if any(str(x.get(k) or "").strip() for k in ("item", "description"))]
    return out


def create(conn, email: str, d: dict) -> dict:
    """A draft; from a nonconformance report or a corrective action it takes over what is known there."""
    f = _clean(d)
    ncr = Q.ncr(conn, int(d["ncr_id"])) if d.get("ncr_id") else None
    capa = Q.capa(conn, int(d["capa_id"])) if d.get("capa_id") else None
    if capa and ncr is None:
        linked = Q.capa_ncrs(conn, capa["id"])
        ncr = Q.ncr(conn, linked[0]["id"]) if len(linked) == 1 else None
    if ncr:
        open_ = conn.execute("select name from scars where ncr_id = %s and status not in ('closed', 'cancelled')",
                             (ncr["id"],)).fetchone()
        if open_:
            raise ScarError(say("{name} already has an open request, {name2}", name=ncr["name"], name2=open_["name"]))
        lines = conn.execute("select description, rates from ncr_lines where ncr_id = %s and withdrawn is null "
                             "order by no", (ncr["id"],)).fetchall()
        f.setdefault("supplier", ncr["supplier"] or "")
        f.setdefault("po_no", ncr["po_no"] or "")
        f.setdefault("issue", "\n".join(x["description"] for x in lines) or ncr["description"] or "")
        f.setdefault("containment", ncr["containment"] or "")
        f.setdefault("items", [{"item": r["item_code"], "description": x["description"],
                                "defective": f"{r['failed']}/{r['n']}"} for x in lines for r in x["rates"]]
                     or ([{"item": ncr["item_code"], "description": ncr["title"], "defective": ""}]
                         if ncr["item_code"] else []))
    if capa:
        f.setdefault("issue", capa["description"] or "")
    if not f.get("supplier"):
        raise ScarError(say("give {what}", what=say("the supplier")))
    with conn.transaction():
        name = Q._next_name(conn, "scars", "SCAR")
        f |= {"name": name, "created_by": email, "ncr_id": ncr["id"] if ncr else None,
              "capa_id": capa["id"] if capa else None, "items": Jsonb(f.get("items") or [])}
        row = conn.execute(f"insert into scars ({', '.join(f)}) values ({', '.join(['%s'] * len(f))}) "  # noqa: S608
                           "returning *", list(f.values())).fetchone()
        log(conn, row["id"], email, "opened", f["supplier"])
        for kind, rec in (("ncr", ncr), ("capa", capa)):
            if rec:
                Q.log(conn, kind, rec["id"], email, "supplier request opened", name)
    return row


def _set(conn, s: dict, email: str, action: str, note: str = "", **cols) -> dict:
    row = conn.execute("update scars set " + ", ".join(f"{k} = %s" for k in cols) + ", updated_at = now() "  # noqa: S608
                       "where id = %s and status = %s returning *", (*cols.values(), s["id"], s["status"])).fetchone()
    if row is None:
        raise ScarError(say("the request changed meanwhile: open it again"))
    log(conn, s["id"], email, action, note)
    return row


def update(conn, email: str, sid: int, d: dict) -> dict:
    s = get(conn, sid)
    if s["status"] in ("closed", "cancelled"):
        raise ScarError(say("the request is {status}", status=Q.word(s["status"])))
    f = {k: v for k, v in _clean(d).items() if v != s[k]}
    if s["status"] != "draft" and set(f) - AFTER:
        raise ScarError(say("the request was sent: what it asks is fixed"))
    if "supplier" in f and not f["supplier"]:
        raise ScarError(say("give {what}", what=say("the supplier")))
    if not f:
        return s
    with conn.transaction():
        return _set(conn, s, email, "changed", ", ".join(sorted(f)),
                    **{k: Jsonb(v) if k == "items" else v for k, v in f.items()})


def send(conn, email: str, sid: int, today: dt.date, sent_on=None) -> dict:
    """A person has sent it, or is about to. WenQuest Ops does not write to the supplier."""
    s = get(conn, sid)
    if s["status"] != "draft":
        raise ScarError(say("the request is {status}", status=Q.word(s["status"])))
    lacks = R.to_send(s, today)
    if lacks:
        raise ScarError(say("still needed: {list}", list=Q.join(lacks)))
    on = CPL._date(sent_on) or today
    if on > today:
        raise ScarError(say("{k} cannot be after today", k=say("the day it was sent")))
    n = CPL.settings(conn)["contain_days"]
    with conn.transaction():
        return _set(conn, s, email, "sent", on.isoformat(), status="sent", sent_on=on, sent_by=email,
                    first_due=s["due"], contain_due=R.working_days(on, n) if n else None)


def _between(s: dict, v, today: dt.date) -> dt.date:
    on = CPL._date(v) or today
    if not s["sent_on"] <= on <= today:
        raise ScarError(say("the day is between the day it was sent and today"))
    return on


def contained(conn, email: str, sid: int, on, today: dt.date) -> dict:
    """The supplier has answered with its containment, before the full answer."""
    s = get(conn, sid)
    if s["status"] != "sent" or s["contained_on"]:
        raise ScarError(say("only a request that was sent and has no containment yet"))
    with conn.transaction():
        return _set(conn, s, email, "containment received", contained_on=_between(s, on, today))


def answer(conn, email: str, sid: int, data, *, on, today: dt.date) -> dict:
    s = get(conn, sid)
    if s["status"] != "sent":
        raise ScarError(say("the request is {status}", status=Q.word(s["status"])))
    if not isinstance(data, dict) or set(data) - set(R.ANSWER):
        raise ScarError(say("the answer has no such field"))
    data = {k: str(v or "").strip()[:6000] for k, v in data.items() if str(v or "").strip()}
    lacks = R.to_answer(data)
    if lacks:
        raise ScarError(say("still needed: {list}", list=Q.join(lacks)))
    day = _between(s, on, today)
    with conn.transaction():
        conn.execute("insert into scar_answers (scar_id, answered_on, data, entered_by) values (%s, %s, %s, %s)",
                     (sid, day, Jsonb(data), email))
        extra = {"contained_on": day} if data.get("interim") and not s["contained_on"] else {}
        return _set(conn, s, email, "answer entered", day.isoformat(), status="answered", **extra)


def _not_enterer(conn, email: str, sid: int) -> None:
    if any(a["entered_by"] == email for a in answers(conn, sid)):
        raise PermissionError(say("someone who did not enter an answer decides"))


def decide(conn, user: dict, sid: int, password: str, *, accept, note: str = "", due=None,
           today: dt.date | None = None) -> dict:
    """Accept the answer, signed; or return it with what is missing and a new day."""
    s = get(conn, sid)
    if s["status"] != "answered":
        raise ScarError(say("the request is {status}", status=Q.word(s["status"])))
    if type(accept) is not bool:
        raise ScarError(say("accept the answer or return it"))
    _not_enterer(conn, user["email"], sid)
    new = CPL._date(due)
    if not accept and not note.strip():
        raise ScarError(say("say what is missing in the answer"))
    if not accept and (new is None or new < today):
        raise ScarError(say("give a new day that is not past"))
    Q.check_signer(conn, user, password)
    now = dt.datetime.now(dt.UTC)
    with conn.transaction():
        conn.execute("update scar_answers set decision = %s, note = %s, decided_by = %s, decided_at = %s where id = "
                     "(select max(id) from scar_answers where scar_id = %s)",
                     ("accepted" if accept else "returned", note.strip()[:2000], user["email"], now, sid))
        Q._sign(conn, user, say("Supplier's answer accepted") if accept else say("Supplier's answer returned"), "scar",
                sid, s["name"])
        cols = {"status": "accepted", "accepted_by": user["email"], "accepted_at": now} if accept else \
            {"status": "sent", "due": new}
        return _set(conn, s, user["email"], "accepted" if accept else "returned", note.strip(), **cols)


def close(conn, user: dict, sid: int, password: str, verification: str) -> dict:
    s = get(conn, sid)
    if s["status"] != "accepted":
        raise ScarError(say("the request is {status}", status=Q.word(s["status"])))
    if not verification.strip():
        raise ScarError(say("say how it was shown to work"))
    _not_enterer(conn, user["email"], sid)
    Q.check_signer(conn, user, password)
    with conn.transaction():
        Q._sign(conn, user, say("Supplier request closed"), "scar", sid, s["name"])
        return _set(conn, s, user["email"], "closed", verification.strip(), status="closed", closed_by=user["email"],
                    closed_at=dt.datetime.now(dt.UTC), verification=verification.strip()[:4000])


def cancel(conn, email: str, sid: int, reason: str) -> dict:
    s = get(conn, sid)
    if s["status"] not in ("draft", "sent"):
        raise ScarError(say("the request is {status}", status=Q.word(s["status"])))
    if not reason.strip():
        raise ScarError(say("say why it is cancelled"))
    with conn.transaction():
        return _set(conn, s, email, "cancelled", reason.strip(), status="cancelled",
                    cancel_reason=reason.strip()[:1000])


def _late(conn, s: dict, today: dt.date) -> dict:
    first = conn.execute("select min(answered_on) as d from scar_answers where scar_id = %s", (s["id"],)).fetchone()
    return R.late(s, first["d"], today)


def listing(conn, status: str, today: dt.date) -> list[dict]:
    where = {"active": "status not in ('closed', 'cancelled')", "all": "true"}.get(status, "status = %s")
    rows = conn.execute(f"select * from scars where {where} order by id desc limit 500",  # noqa: S608
                        (status,) if "%s" in where else ()).fetchall()
    return [{**_iso(s), "late": _late(conn, s, today)} for s in rows]


def view(conn, sid: int, today: dt.date) -> dict:
    s = get(conn, sid)
    link = {k: conn.execute(f"select id, name, status from {t} where id = %s", (s[f"{k}_id"],)).fetchone()  # noqa: S608
            if s[f"{k}_id"] else None for k, t in (("ncr", "ncr_records"), ("capa", "capas"))}
    return {**_iso(s), **link, "answers": [_iso(a) for a in answers(conn, sid)], "late": _late(conn, s, today),
            "to_send": R.to_send(s, today) if s["status"] == "draft" else [],
            "answer_fields": {k: say(v) for k, v in R.ANSWER.items()},
            "history": [_iso(r) for r in conn.execute("select at, email, action, note from scar_log where scar_id = %s "
                                                      "order by id", (sid,)).fetchall()],
            "signatures": Q.signatures(conn, "scar", sid)}


def pdf(conn, sid: int, company: str) -> bytes:
    """What goes to the supplier: the problem, and the questions with room to answer (or the answer accepted)."""
    from reportlab.lib import colors as C  # noqa: PLC0415
    from reportlab.lib.pagesizes import letter  # noqa: PLC0415
    from reportlab.lib.styles import ParagraphStyle  # noqa: PLC0415
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table  # noqa: PLC0415

    from wqops.hub.plm import manual_print as MP  # noqa: PLC0415

    s, f, esc = get(conn, sid), MP.font(), MP._esc
    done = next((a["data"] for a in reversed(answers(conn, sid)) if a["decision"] != "returned"), {})
    base = ParagraphStyle("b", fontName=f, fontSize=9.5, leading=13)
    title = ParagraphStyle("t", parent=base, fontSize=15, leading=20, spaceAfter=6)
    head = ParagraphStyle("h", parent=base, fontSize=11.5, leading=16, spaceBefore=12, spaceAfter=4, keepWithNext=1)
    grid = [("GRID", (0, 0), (-1, -1), .5, C.HexColor("#B8C0CC")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BACKGROUND", (0, 0), (0, -1), C.HexColor("#F1F4F8"))]

    def cell(v) -> Paragraph:
        return Paragraph(esc(str(v or "")).replace("\n", "<br/>"), base)

    def table(rows, high=None) -> Table:
        return Table([[cell(a), cell(b)] for a, b in rows], colWidths=[170, 350], style=grid,
                     rowHeights=None if high is None else [None if b else high for _a, b in rows], splitInRow=1)

    ask = [(say("Supplier"), s["supplier"]), (say("Site"), s["site"]), (say("Contact"), s["contact"]),
           (say("Date"), s["sent_on"]), (say("Purchase order"), s["po_no"]), (say("Lot number"), s["lots"]),
           (say("What is wrong"), s["issue"]), (say("Possible effect"), s["impact"]),
           (say("Containment at {company}", company=company), s["containment"]),
           (say("Containment answer due"), s["contain_due"]), (say("Answer due"), s["due"])]
    story = [Paragraph(f"{esc(say('Supplier corrective action request'))} {esc(s['name'])}", title),
             Paragraph(esc(say("{company} asks for an investigation and an answer to the problem below.",
                               company=company)), base),
             Paragraph(esc(say("1. The problem")), head), table([r for r in ask if r[1]])]
    if s["items"]:
        rows = [[cell(say("Item")), cell(say("Description")), cell(say("Number defective"))]] + [
            [cell(x["item"]), cell(x["description"]), cell(x["defective"])] for x in s["items"]]
        story += [Paragraph(esc(say("Items")), head),
                  Table(rows, colWidths=[110, 300, 110], repeatRows=1, style=[
                      *grid[:2], ("BACKGROUND", (0, 0), (-1, 0), C.HexColor("#F1F4F8"))])]
    fields = [(say(v), done.get(k)) for k, v in R.ANSWER.items() if k != "on_behalf" or done.get(k)]
    story += [Paragraph(esc(say("2. The supplier's answer")), head), table(fields, 44)]
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=letter, leftMargin=46, rightMargin=46, topMargin=44, bottomMargin=44,
                      title=s["name"], author=company).build(story)
    return out.getvalue()
