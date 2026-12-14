"""问渠 CAD and the characteristic lists (ADR-0038 38c). CAD sends a drawing's characteristics (JSON
``wqo-characteristics/1``): they become a draft list that a quality engineer checks and accepts, as any import. CAD
reads back, by drawing number and revision, how each balloon number was judged in the latest first article report
(signed first, else the newest draft), to colour its balloons. Judging stays here (ADR-0038 §1.6)."""

from __future__ import annotations

from wqops.hub.quality import char_lists as CL
from wqops.i18n import say


class SyncError(ValueError):
    pass


def receive(conn, tok: dict, d: dict) -> dict:
    doc = d.get("doc") if isinstance(d, dict) and "doc" in d else d
    if not isinstance(doc, dict) or doc.get("format") != "wqo-characteristics/1":
        raise SyncError(say("send a characteristic list in the wqo-characteristics/1 format"))
    lst = CL.create(conn, tok["created_by"], "json", doc, file_name=f"from {tok['name']}")
    return {"list_id": lst["id"], "status": lst["status"], "characteristics": len(lst["doc"]["characteristics"])}


def results(conn, drawing_no: str, drawing_rev: str) -> dict:
    if not drawing_no:
        raise SyncError(say("give the drawing number"))
    r = conn.execute(
        "select f.name, f.status, f.outcome, f.results, f.signed_at, l.drawing_rev from fai_reports f "
        "join inspection_specs s on s.id = f.spec_id join char_lists l on l.id = s.char_list_id "
        "where l.drawing_no = %s and l.drawing_rev = %s and f.status <> 'voided' "
        "order by f.status = 'signed' desc, f.id desc limit 1", (drawing_no, drawing_rev)).fetchone()
    if r is None:
        return {"report": None, "results": {}}
    return {"report": r["name"], "status": r["status"], "outcome": r["outcome"],
            "results": {no: (v or {}).get("judged", "unknown") for no, v in (r["results"] or {}).items()}}
