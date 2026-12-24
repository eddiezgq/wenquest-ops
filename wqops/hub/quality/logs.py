"""The inspection log and the nonconformance log as workbooks (ADR-0061), made from the records: nobody keeps them by
hand. Rows brought in from the old spreadsheets stand beside what was inspected here, with what looks wrong in a row.

Plain code: no AI, no network (tests/test_isolation.py)."""

from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

from wqops import i18n as I18N
from wqops.hub.docs import lists as DL
from wqops.hub.quality import records as Q
from wqops.hub.system import registers as RG
from wqops.i18n import say


def _day(v) -> dt.date | None:
    if isinstance(v, dt.date):
        return v
    try:
        return dt.date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _local(r: dict, tz: ZoneInfo) -> dict:
    """The row with its moments as days where the company is."""
    return {k: v.astimezone(tz).date() if isinstance(v, dt.datetime) else v for k, v in r.items()}


def _count(v) -> int | None:
    s = str(v if v is not None else "").strip()
    return int(s) if re.fullmatch(r"\d{1,9}", s) else None


def doubts(r: dict, today: dt.date) -> list[str]:
    """What looks wrong in one line of the inspection log. Nothing is corrected."""
    made, exp, seen = (_day(r.get(k)) for k in ("made_on", "expires_on", "inspected_on"))
    n, bad = _count(r.get("sample")), _count(r.get("defective"))
    out = []
    if made and exp and exp <= made:
        out.append(say("expires before it was made"))
    if made and seen and seen < made:
        out.append(say("inspected before it was made"))
    if any(d and d > today for d in (made, seen)):
        out.append(say("a date still to come"))
    if n is not None and bad is not None and bad > n:
        out.append(say("more defective than sampled"))
    if bad and not str(r.get("ncr") or "").strip(" -/").upper().replace("N/A", ""):
        out.append(say("defective, but no nonconformance number"))
    return out


def inspections(conn, today: dt.date, tz: ZoneInfo) -> list[dict]:
    """Every inspection there is, old and new, oldest first."""
    out = [{**e["values"], "from": say("old log, row {n}", n=e["source_row"]) if e["source_row"] else say("old log")}
           for e in reversed(RG.entries(conn, "past_inspections", with_void=False))]
    out += [{"po": i["po_no"], "lot": i["lot_no"], "item": i["item_code"], "supplier": i["supplier"],
             "kind": "FAI" if i["first_lot_id"] else "IQC",
             "inspected_on": i["signed_at"], "inspector": i["signed_by"], "made_on": i["mfg_date"],
             "expires_on": i["exp_date"], "defective": i["defectives"], "ncr": i["ncr"], "capa": i["capas"],
             "sample": "; ".join(str(y) for y in i["layer_n"]) if i["layer_n"] else i["n"], "mrb": i["board"],
             "result": Q.word(i["status"]), "verified_by": i["decided_by"], "verified_on": i["decided_at"],
             "note": i["decision_note"], "from": i["name"]} for i in conn.execute(
                 "select i.*, n.name as ncr, (select array_agg(y.n order by y.no) from iqc_layers y where "
                 "y.inspection_id = i.id) as layer_n, (select string_agg(c.name, ', ') from capa_ncrs l join capas c "
                 "on c.id = l.capa_id where l.ncr_id = i.ncr_id) as capas, exists (select 1 from ncr_board_signs b "
                 "where b.ncr_id = i.ncr_id) as board from iqc_inspections i left join ncr_records n on n.id = "
                 "i.ncr_id where i.signed_at is not null order by i.signed_at, i.id").fetchall()]
    out = [_local(r, tz) for r in out]
    for r in out:
        r["check"] = doubts(r, today)
    return sorted(out, key=lambda r: (_day(r.get("inspected_on")) or dt.date.min))


def nonconformities(conn, tz: ZoneInfo) -> list[dict]:
    """One line for each nonconformity; a report without separate ones is one line itself."""
    types = {k: I18N.label(t["name"]) for k, t in Q.disposition_types(conn, False).items()}
    out = []
    for r in conn.execute("select n.*, (select string_agg(c.name, ', ') from capa_ncrs l join capas c on c.id = "
                          "l.capa_id where l.ncr_id = n.id) as capas from ncr_records n where status <> 'cancelled' "
                          "order by coalesce(n.reported_on, n.created_at::date), n.id").fetchall():
        head = {"ncr": r["external_no"] or r["name"], "on": r["reported_on"] or r["created_at"], "po": r["po_no"],
                "supplier": r["supplier"], "approved_on": r["approved_at"], "capa": r["capas"],
                "closed_on": r["closed_at"], "status": Q.word(r["status"]), "severity": Q.word(r["severity"])}
        lines = conn.execute("select * from ncr_lines where ncr_id = %s and withdrawn is null order by no",
                             (r["id"],)).fetchall()
        for x in lines:
            out.append({**head, "no": x["external_no"] or f"{r['name']}-{x['no']}", "product": x["product"],
                        "what": x["description"], "severity": say(f"defect::{x['severity']}"),
                        "rates": "\n".join(f"{y['item_code']} {y['failed']}/{y['n']}" for y in x["rates"]),
                        "disposition": types.get(x["disposition"]), "comment": x["rationale"],
                        "rpn": x["sev"] * x["occ"] * x["det"] if x["sev"] and x["occ"] and x["det"] else None})
        if not lines:
            out.append({**head, "no": None, "product": r["item_code"], "what": r["description"], "comment": None,
                        "rates": None, "rpn": None, "disposition": types.get(r["disposition"]) or r["disposition"]})
    return [_local(r, tz) for r in out]


def _cells(rows: list[dict], keys: list[str]) -> list[list]:
    out = []
    for r in rows:
        line = []
        for k in keys:
            v = r.get(k)
            if k.endswith("_on") or k == "on":
                v = _day(v) or v
            if isinstance(v, bool):
                v = say("Y") if v else say("N")
            line.append("; ".join(v) if isinstance(v, list) else v)
        out.append(line)
    return out


def inspection_book(conn, company: str, today: dt.date, tz: ZoneInfo) -> bytes:
    cols = {"po": say("Purchase order"), "received_on": say("Received on"), "lot": say("Lot number"),
            "item": say("Item"), "product": say("Product"), "supplier": say("Supplier"), "kind": say("Type"),
            "inspected_on": say("Inspected on"), "sample": say("Sample size"), "made_on": say("Made on"),
            "expires_on": say("Expires on"), "defective": say("Number defective"), "inspector": say("Inspector"),
            "ncr": say("Nonconformance number"), "capa": say("Corrective action"), "mrb": say("Review board"),
            "result": say("Result"), "note": say("Comments"), "verified_by": say("Verified by"),
            "verified_on": say("Verified on"), "from": say("Record"), "check": say("Please check")}
    return DL.book([(say("Inspection log"), list(cols.values()), _cells(inspections(conn, today, tz), list(cols)))],
                   company, today)


def ncr_book(conn, company: str, today: dt.date, tz: ZoneInfo) -> bytes:
    cols = {"ncr": say("Nonconformance number"), "no": say("Nonconformity"), "on": say("Found on"),
            "po": say("Purchase order"), "supplier": say("Supplier"), "product": say("Product"),
            "what": say("Description"), "severity": say("Severity"), "rates": say("Failed of checked"),
            "approved_on": say("Approved on"), "disposition": say("Disposition"), "rpn": "RPN",
            "comment": say("Comments"), "capa": say("Corrective action"), "status": say("Status"),
            "closed_on": say("Closed on")}
    return DL.book([(say("Nonconformance log"), list(cols.values()), _cells(nonconformities(conn, tz), list(cols)))],
                   company, today)
