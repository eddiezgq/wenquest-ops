"""The first article of a delivery of bought goods (ADR-0070): why it is one, the incoming inspections it stands on, and
Quality's verdict, signed by someone who inspected none of them. It neither releases nor rejects a lot.

Plain code: no AI, no network (tests/test_isolation.py)."""

from __future__ import annotations

import datetime as dt
import io

from psycopg.types.json import Jsonb

from wqops.hub import accounts as A
from wqops.hub.quality import records as Q
from wqops.hub.quality import sample_rules as SR
from wqops.hub.system import registers as RG
from wqops.i18n import say

REASONS = {"new_product": "New product", "design": "Design change", "process": "Manufacturing process change",
           "tooling": "Tooling or equipment change", "supplier": "Supplier change",
           "restart": "Production restart", "location": "Manufacturing location transfer",
           "material": "Material change", "nonconformity": "Nonconformity or corrective action",
           "other": "reason::Other"}
CHANGES = {"design", "process", "tooling", "supplier", "location", "material"}
REFS = {"change": "Change request", "ncr": "Nonconformance report", "capa": "Corrective action", "scar":
        "Supplier request"}
RISK_IN = {"change": "Change request", "ncr": "Nonconformance report", "capa": "Corrective action", "scar":
           "Supplier request", "other": "reason::Other"}
VERDICTS = {"approved": "Approved", "conditional": "Approved with conditions", "rejected": "Rejected, inspect again"}


class FirstLotError(Q.QualityError):
    pass


def _iso(row: dict) -> dict:
    return {k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in row.items()}


def log(conn, fid: int, email: str | None, action: str, note: str = "") -> None:
    conn.execute("insert into first_lot_log (first_lot_id, email, action, note) values (%s, %s, %s, %s)",
                 (fid, email, action, (note or "")[:2000]))


def restart_months(conn) -> int | None:
    r = conn.execute("select restart_months from first_lot_settings").fetchone()
    return r["restart_months"] if r else None


def set_restart_months(conn, email: str, months) -> int | None:
    if months is not None and (type(months) is not int or not 1 <= months <= 120):
        raise FirstLotError(say("1 to 120 months, or none"))
    with conn.transaction():
        conn.execute("insert into first_lot_settings (restart_months, set_by) values (%s, %s) on conflict (only_one) "
                     "do update set restart_months = excluded.restart_months, set_by = excluded.set_by, set_at = now()",
                     (months, email))
        A.event(conn, email, "first_lot_settings_saved", f"restart after {months} months")
    return months


def get(conn, fid: int) -> dict:
    row = conn.execute("select * from first_lots where id = %s", (fid,)).fetchone()
    if row is None:
        raise KeyError(fid)
    return row


def inspections(conn, fid: int) -> list[dict]:
    return conn.execute("select i.id, i.name, i.item_code, i.lot_no, i.lot_qty, i.n, i.layered, i.status, i.result, "
                        "i.defectives, i.signed_by, i.signed_at, i.ncr_id, n.name as ncr, p.version as plan_version, "
                        "(select sum(y.n) from iqc_layers y where y.inspection_id = i.id) as layer_n "
                        "from iqc_inspections i join iqc_plans p on p.id = i.plan_id left join ncr_records n on n.id = "
                        "i.ncr_id where i.first_lot_id = %s and i.status <> 'void' order by i.item_code, i.id",
                        (fid,)).fetchall()


def hint(conn, ins: dict) -> str | None:
    """Why this delivery may need a first article, from the records alone. Only a hint; a person decides."""
    if not ins["supplier"]:
        return None
    rows = conn.execute("select coalesce(signed_at, created_at)::date as d from iqc_inspections where supplier = %s "
                        "and item_code = %s and status <> 'void' and id <> %s and (po_no <> %s or po_no = '') and "
                        "id < %s",
                        (ins["supplier"], ins["item_code"], ins["id"], ins["po_no"], ins["id"])).fetchall()
    days = [r["d"] for r in rows]
    for e in RG.entries(conn, "past_inspections", with_void=False):
        v = e["values"]
        # the old log may write a supplier in short: the same first word counts as the same supplier
        whose = str(v.get("supplier") or "").lower().split()[:1]
        if str(v.get("item") or "").strip().lower() == ins["item_code"].lower() and (
                not whose or whose == ins["supplier"].lower().split()[:1]):
            try:
                days.append(dt.date.fromisoformat(str(v.get("inspected_on") or "")[:10]))
            except ValueError:
                days.append(dt.date.min)                          # inspected before, the day is not known
    if not days:
        return say("No earlier inspection of {item} from this supplier is on record.", item=ins["item_code"])
    months, last = restart_months(conn), max(days)
    now = ins["created_at"].date()
    if months and last != dt.date.min and SR.add_months(last, months) < now:
        return say("The last lot of {item} was inspected on {day}, more than {n} months ago.", item=ins["item_code"],
                   day=last.isoformat(), n=months)
    return None


def _reasons(d: dict, old: dict | None = None) -> dict:
    reasons = d.get("reasons", (old or {}).get("reasons"))
    if not isinstance(reasons, list) or not reasons or set(reasons) - set(REASONS):
        raise FirstLotError(say("choose why this is a first article"))
    note = str(d.get("note", (old or {}).get("note")) or "").strip()[:1000]
    if "other" in reasons and not note:
        raise FirstLotError(say("say what the other reason is"))
    return {"reasons": [r for r in REASONS if r in reasons], "note": note}


def create(conn, email: str, inspection_id: int, d: dict) -> dict:
    """Over this inspection and the others of the same supplier and purchase order that have no first article yet."""
    i = conn.execute("select * from iqc_inspections where id = %s and status <> 'void'", (inspection_id,)).fetchone()
    if i is None:
        raise KeyError(inspection_id)
    if i["first_lot_id"]:
        raise FirstLotError(say("this inspection belongs to a first article already"))
    if not i["supplier"]:
        raise FirstLotError(say("this inspection has no supplier"))
    f = _reasons(d)
    with conn.transaction():
        row = conn.execute("insert into first_lots (name, supplier, po_no, reasons, note, created_by) values "
                           "(%s, %s, %s, %s, %s, %s) returning *",
                           (Q._next_name(conn, "first_lots", "IFA"), i["supplier"], i["po_no"], Jsonb(f["reasons"]),
                            f["note"], email)).fetchone()
        n = conn.execute("update iqc_inspections set first_lot_id = %(f)s where status <> 'void' and first_lot_id is "
                         "null and (id = %(i)s or (%(p)s <> '' and supplier = %(s)s and po_no = %(p)s))",
                         {"f": row["id"], "i": i["id"], "s": i["supplier"], "p": i["po_no"]}).rowcount
        log(conn, row["id"], email, "opened", say("{n} inspections", n=n))
    return row


def _open(conn, fid: int) -> dict:
    row = get(conn, fid)
    if row["status"] != "open":
        raise FirstLotError(say("the first article is {status}", status=Q.word(row["status"])))
    return row


def update(conn, email: str, fid: int, d: dict) -> dict:
    row = _open(conn, fid)
    f = _reasons(d, row) if {"reasons", "note"} & set(d) else {}
    if "refs" in d:
        if not isinstance(d["refs"], dict) or set(d["refs"]) - set(REFS):
            raise FirstLotError(say("a first article has no such reference"))
        f["refs"] = {k: str(v or "").strip()[:200] for k, v in d["refs"].items() if str(v or "").strip()}
    if "risk_in" in d:
        if not isinstance(d["risk_in"], list) or set(d["risk_in"]) - set(RISK_IN):
            raise FirstLotError(say("say where the risk was assessed"))
        f["risk_in"] = [k for k in RISK_IN if k in d["risk_in"]]
    if "risk_note" in d:
        f["risk_note"] = str(d["risk_note"] or "").strip()[:1000]
    f = {k: v for k, v in f.items() if v != row[k]}
    if not f:
        return row
    with conn.transaction():
        out = Q._set(conn, "first_lots", fid, **{k: Jsonb(v) if k in ("reasons", "refs", "risk_in") else v
                                                 for k, v in f.items()})
        log(conn, fid, email, "changed", ", ".join(sorted(f)))
    return out


def add(conn, email: str, fid: int) -> int:
    """Inspections of the same purchase order started since."""
    row = _open(conn, fid)
    with conn.transaction():
        n = conn.execute("update iqc_inspections set first_lot_id = %s where status <> 'void' and first_lot_id is null "
                         "and supplier = %s and po_no = %s and po_no <> ''",
                         (fid, row["supplier"], row["po_no"])).rowcount
        if n:
            log(conn, fid, email, "inspections added", str(n))
    return n


def missing(row: dict, ins: list[dict]) -> list[str]:
    """What the verdict still waits for."""
    out = []
    if not ins:
        out.append(say("an inspection"))
    wait = [i["name"] for i in ins if i["status"] == "in_progress"]
    if wait:
        out.append(say("the inspector's signature on {list}", list=Q.join(wait)))
    if CHANGES & set(row["reasons"]) and not row["refs"].get("change"):
        out.append(say("the number of the change request"))
    if not row["risk_in"]:
        out.append(say("where the risk was assessed"))
    elif "other" in row["risk_in"] and not row["risk_note"]:
        out.append(say("the other place where the risk was assessed"))
    return out


def decide(conn, user: dict, fid: int, password: str, *, verdict, comments: str = "") -> dict:
    row, ins = _open(conn, fid), inspections(conn, fid)
    if verdict not in VERDICTS:
        raise FirstLotError(say("choose the verdict"))
    lacks = missing(row, ins)
    if lacks:
        raise FirstLotError(say("still needed: {list}", list=Q.join(lacks, "; ")))
    if user["email"] in {i["signed_by"] for i in ins}:
        raise PermissionError(say("someone who inspected none of it decides"))
    failed = [i["name"] for i in ins if i["result"] != "accept"]
    if verdict == "approved" and failed:
        raise FirstLotError(say("not approved while this inspection failed: {list}", list=Q.join(failed)))
    if verdict != "approved" and not comments.strip():
        raise FirstLotError(say("write the conditions, or why it is rejected"))
    Q.check_signer(conn, user, password)
    with conn.transaction():
        out = Q._set(conn, "first_lots", fid, status="decided", verdict=verdict, comments=comments.strip()[:4000],
                     decided_by=user["email"], decided_at=dt.datetime.now(dt.UTC))
        Q._sign(conn, user, say("First article: {verdict}", verdict=say(VERDICTS[verdict])), "first_lot", fid,
                row["name"])
        log(conn, fid, user["email"], verdict, comments.strip())
    return out


def void(conn, email: str, fid: int, reason: str) -> dict:
    row = _open(conn, fid)
    if not reason.strip():
        raise FirstLotError(say("give the reason"))
    with conn.transaction():
        conn.execute("update iqc_inspections set first_lot_id = null where first_lot_id = %s", (fid,))
        out = Q._set(conn, "first_lots", fid, status="void", void_reason=reason.strip()[:1000])
        log(conn, row["id"], email, "void", reason.strip())
    return out


def listing(conn) -> list[dict]:
    return [_iso(r) for r in conn.execute(
        "select f.*, (select count(*) from iqc_inspections i where i.first_lot_id = f.id and i.status <> 'void') as "
        "inspections from first_lots f order by (f.status = 'open') desc, f.id desc limit 300").fetchall()]


def of_inspection(conn, ins: dict) -> dict:
    """What the page of an inspection shows about its first article."""
    row = conn.execute("select id, name, status, verdict from first_lots where id = %s",
                       (ins["first_lot_id"],)).fetchone() if ins["first_lot_id"] else None
    return {"record": row, "hint": None if row or ins["status"] == "void" else hint(conn, ins),
            "reasons": {k: say(v) for k, v in REASONS.items()}}


def view(conn, fid: int) -> dict:
    row, ins = get(conn, fid), inspections(conn, fid)
    more = conn.execute("select count(*) as n from iqc_inspections where status <> 'void' and first_lot_id is null and "
                        "supplier = %s and po_no = %s and po_no <> ''",
                        (row["supplier"], row["po_no"])).fetchone()["n"] if row["status"] == "open" else 0
    differs = [i["name"] for i in ins if (row["verdict"] == "rejected" and i["status"] == "released")
               or (row["verdict"] == "approved" and i["status"] == "rejected")]
    return {**_iso(row), "inspections": [_iso(i) for i in ins], "missing": missing(row, ins), "more": more,
            "passed": bool(ins) and all(i["result"] == "accept" for i in ins), "differs": differs,
            "names": {"reasons": {k: say(v) for k, v in REASONS.items()}, "refs": {k: say(v) for k, v in REFS.items()},
                      "risk_in": {k: say(v) for k, v in RISK_IN.items()},
                      "verdicts": {k: say(v) for k, v in VERDICTS.items()}},
            "history": [_iso(r) for r in conn.execute("select at, email, action, note from first_lot_log where "
                                                      "first_lot_id = %s order by id", (fid,)).fetchall()],
            "signatures": Q.signatures(conn, "first_lot", fid)}


def pdf(conn, fid: int, company: str) -> bytes:
    from reportlab.lib import colors as C  # noqa: PLC0415
    from reportlab.lib.pagesizes import letter  # noqa: PLC0415
    from reportlab.lib.styles import ParagraphStyle  # noqa: PLC0415
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table  # noqa: PLC0415

    from wqops.hub.plm import manual_print as MP  # noqa: PLC0415

    v, f, esc = view(conn, fid), MP.font(), MP._esc
    base = ParagraphStyle("b", fontName=f, fontSize=9, leading=12)
    title = ParagraphStyle("t", parent=base, fontSize=15, leading=20, spaceAfter=6)
    head = ParagraphStyle("h", parent=base, fontSize=11, leading=15, spaceBefore=10, spaceAfter=4)
    tint, line = C.HexColor("#F1F4F8"), ("GRID", (0, 0), (-1, -1), .5, C.HexColor("#B8C0CC"))
    names = v["names"]

    def cell(x) -> Paragraph:
        return Paragraph(esc(str(x if x is not None else "")).replace("\n", "<br/>"), base)

    def facts(rows) -> Table:
        return Table([[cell(a), cell(b)] for a, b in rows], colWidths=[160, 360], style=[
            line, ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (0, -1), tint)])

    word = {"accept": say("Pass"), "reject": say("Fail")}
    rows = [[cell(say(x)) for x in ("Inspection", "Item", "Lot number", "Sample size", "Result", "Inspector",
                                    "Nonconformance report")]]
    rows += [[cell(x) for x in (i["name"], i["item_code"], i["lot_no"], i["layer_n"] if i["layered"] else i["n"],
                                word.get(i["result"]), i["signed_by"], i["ncr"])] for i in v["inspections"]]
    story = [Paragraph(f"{esc(say('First article inspection report'))} {esc(v['name'])}", title),
             Paragraph(esc(company), base), Paragraph(esc(say("1. Inspection")), head),
             facts([(say("Supplier"), v["supplier"]), (say("Purchase order"), v["po_no"]),
                    (say("Reason for the first article"), "\n".join(names["reasons"][r] for r in v["reasons"])),
                    *([(say("Note"), v["note"])] if v["note"] else [])]),
             Paragraph(esc(say("Results by inspection")), head),
             Table(rows, colWidths=[64, 60, 80, 54, 48, 128, 86], repeatRows=1, style=[
                 line, ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (-1, 0), tint)]),
             Paragraph(esc(say("2. Verification by Quality")), head),
             facts([*((names["refs"][k], x) for k, x in v["refs"].items()),
                    (say("Risk assessed in"), Q.join([names["risk_in"][k] for k in v["risk_in"]] + (
                        [v["risk_note"]] if v["risk_note"] else []))),
                    (say("Verdict"), names["verdicts"].get(v["verdict"]) or say("not decided yet")),
                    (say("Comments"), v["comments"]), (say("Decided by"), v["decided_by"]),
                    (say("Decided at"), (v["decided_at"] or "")[:16].replace("T", " ") + (
                        " UTC" if v["decided_at"] else ""))])]
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=letter, leftMargin=46, rightMargin=46, topMargin=44, bottomMargin=44,
                      title=v["name"], author=company).build(story)
    return out.getvalue()
