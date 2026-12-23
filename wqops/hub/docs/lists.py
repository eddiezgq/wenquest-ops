"""The master list and the review log of the controlled documents, as workbooks (ADR-0057). Read from the library at the
moment of the download; what is not known stays empty. Plain code: no AI, no network.
"""

from __future__ import annotations

import datetime as dt
import io

from wqops import i18n as I18N
from wqops.hub.docs import classify as K
from wqops.hub.docs import control as CTL
from wqops.hub.docs import sets as SETS
from wqops.i18n import say


def _names(conn) -> dict[str, str]:
    return {r["email"]: r["name"] for r in conn.execute("select email, name from users")}


def review_log(conn, today: dt.date) -> list[list]:
    """Every review of the documents in effect, and a line without one for each document that is due some day."""
    who, out = _names(conn), []
    for d in conn.execute("select * from documents where status = 'effective' and number is not null order by number, "
                          "id").fetchall():
        due = CTL.next_review(conn, d)
        rows = conn.execute("select r.*, d.revision as rev, d.effective_date as eff, n.revision as new_rev from "
                            "doc_reviews r join documents d on d.id = r.document_id left join documents n on n.id = "
                            "r.revision_id where d.number = %s and r.status <> 'rejected' order by r.reviewed_on, r.id",
                            (d["number"],)).fetchall()
        head = [d["old_number"], d["number"], d["title"]]
        for r in rows:
            last = r is rows[-1]
            change = r["outcome"] == "change"
            said = say("Postponed") if r["outcome"] == "postponed" else \
                say("Revision required") if change else say("Suitable, adequate, effective")
            more = [r["note"], say("new version {v}", v=r["new_rev"]) if r["new_rev"] else "",
                    "" if r["status"] == "approved" else say("waiting for approval")]
            out.append([*head, r["rev"], r["eff"], d["owning_dept"], say(CTL.WHY[r["why"]]), r["reviewed_on"], said,
                        "" if r["outcome"] == "postponed" else say("Y") if change else say("N"), r["reference"],
                        who.get(r["reviewed_by"], r["reviewed_by"]), who.get(r["approved_by"], r["approved_by"]),
                        due if last else None, "; ".join(x for x in more if x)])
        if not rows and due:
            out.append([*head, d["revision"], d["effective_date"], d["owning_dept"], None, None, None, None, None, None,
                        None, due, say("overdue") if due < today else None])
    return out


def master(conn, today: dt.date) -> dict[str, list[list]]:
    """What is in effect or approved for a later day; what is obsolete; the products and their items."""
    from wqops.hub.docs import library as LIB  # noqa: PLC0415

    who, kinds = _names(conn), K.type_names()
    now, old = [], []
    for d in conn.execute("select d.*, a.signed_by as taken_by, a.signed_at as taken_at, a.basis from documents d left "
                          "join doc_adoptions a on a.id = d.adoption where d.doc_type = any(%s) and d.status in "
                          "('effective', 'approved', 'obsolete') order by d.number nulls last, d.effective_date, d.id",
                          (sorted(LIB.controlled(conn)),)).fetchall():
        row = [d["number"], d["title"], kinds.get(d["doc_type"], d["doc_type"]), d["owning_dept"], d["old_number"],
               d["revision"], d["effective_date"]]
        if d["status"] == "obsolete":
            old.append([*row, d["obsolete_reason"], d["updated_at"].date()])
            continue
        due = CTL.next_review(conn, d)
        signed = conn.execute("select email from doc_approvals where document_id = %s and signed_at is not null and "
                              "round = (select max(round) from doc_approvals where document_id = %s) order by "
                              "signed_at", (d["id"], d["id"])).fetchall()
        by = ", ".join(who.get(s["email"], s["email"]) for s in signed) or \
            (say("before this system; list signed by {name} on {date}", name=who.get(d["taken_by"], d["taken_by"]),
                 date=d["taken_at"].date()) if d["taken_by"] else who.get(d["approved_by"], d["approved_by"]))
        now.append([*row, say("in effect") if d["status"] == "effective" else say("approved, not yet in effect"), due,
                    say("overdue") if due and due < today else None, d["risk_category"], d["refresh_months"],
                    len(CTL.readers(conn, d["trainees"])), by, d["basis"], d["original_name"]])
    products = [[s["key"], s["family"], s["supplier"], s["customer"], ", ".join(s["items"]), len(s["items"]),
                 ", ".join(f"{c['no']}.{c['revision']}" if c["revision"] else c["no"] for c in s["chapters"])]
                for s in SETS.sets(conn)]
    return {"now": now, "old": old, "products": products}


# ---------------------------------------------------------------- the workbooks

def _book(sheets: list[tuple[str, list[str], list[list]]], company: str, today: dt.date) -> bytes:
    from openpyxl import Workbook  # noqa: PLC0415
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE  # noqa: PLC0415
    from openpyxl.styles import Alignment, Font, PatternFill  # noqa: PLC0415
    from openpyxl.utils import get_column_letter  # noqa: PLC0415

    wb = Workbook()
    wb.remove(wb.active)
    for name, head, rows in sheets:
        ws = wb.create_sheet(name[:31])
        ws.append(head)
        for r in rows:
            # a title that starts with = stays text: nothing from a document runs as a formula
            ws.append([ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in r])
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.data_type == "f":
                    c.data_type = "s"
                if isinstance(c.value, dt.date):
                    c.number_format = "yyyy-mm-dd"
                c.alignment = Alignment(vertical="top", wrap_text=True)
        for i, h in enumerate(head, start=1):
            c = ws.cell(1, i)
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E8EDF2")
            c.alignment = Alignment(wrap_text=True, vertical="center")
            widest = max([len(str(x[i - 1] or "")) for x in rows[:400]] + [len(h) // 2 + 4])
            ws.column_dimensions[get_column_letter(i)].width = max(11, min(46, widest + 2))
        ws.freeze_panes = "C2"
        ws.auto_filter.ref = ws.dimensions
        ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_title_rows = "1:1"
        ws.oddFooter.left.text = f"{company}, {today.isoformat()}".replace("&", "&&")
        ws.oddFooter.right.text = "&P / &N"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def review_book(conn, company: str, today: dt.date) -> bytes:
    head = [say(x) for x in ("Previous Doc. ID", "Doc. ID", "Document title", "Version No.", "Effective date",
                             "Owning function", "Review type", "Review date", "Outcome", "Changes required (Y/N)",
                             "Reference (ECR/CAPA/Audit)", "Reviewer", "Approval (QA)", "Next review due", "Comments")]
    return _book([(say("Review log"), head, review_log(conn, today))], company, today)


def master_book(conn, company: str, today: dt.date) -> bytes:
    m = master(conn, today)
    first = [say(x) for x in ("Doc. ID", "Document title", "Type", "Owning function", "Previous Doc. ID", "Version No.",
                              "Effective date")]
    now = [*first, *(say(x) for x in ("Status", "Next review due", "Review", "Risk category", "Refresher months",
                                      "Readers", "Approved by", "Original approvals", "File"))]
    old = [*first, say("Why it is obsolete"), say("Obsolete since")]
    products = [say(x) for x in ("Specification", "Product", "Supplier", "Customer", "Items", "Number of items",
                                 "Chapters and versions")]
    return _book([(say("In effect"), now, m["now"]), (say("Obsolete"), old, m["old"]),
                  (say("Products"), products, m["products"])], company, today)


def file_name(what: str, today: dt.date) -> str:
    return f"{what}-{today.isoformat()}{'-zh' if I18N.current() == 'zh' else ''}.xlsx"
