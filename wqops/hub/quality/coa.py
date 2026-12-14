"""Certificates of analysis (COA) as data, step 42f (ADR-0042 §6). Plain code: no AI, no network.

The supplier's certificate for a lot (PDF or photo) is kept on the hub with the incoming inspection. Its values are
filled in by the AI (``coa_ai.py``) or typed by a person; either way they are only *read* until a person checks them
against the certificate and confirms. Only a checked certificate is compared with the plan's limits — by code, the
same rule as for our own readings — and counted in the supplier's facts. A checked certificate is frozen; a wrong one
is voided with a reason.
"""

from __future__ import annotations

from wqops.hub.docs import extract as X
from wqops.hub.docs import store as ST
from wqops.hub.quality import iqc as IQ
from wqops.hub.quality import records as Q
from wqops.hub.quality import sampling as S
from wqops.i18n import say

MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 200


class CoaError(ValueError):
    pass


def _iso(row) -> dict:
    return {k: (float(v) if k == "value" and v is not None else v.isoformat() if hasattr(v, "isoformat") else v)
            for k, v in dict(row).items()}


def get(conn, cid: int) -> dict:
    r = conn.execute("select * from iqc_coas where id = %s", (cid,)).fetchone()
    if r is None:
        raise KeyError(cid)
    return r


def add(conn, email: str, ins_id: int, name: str, data: bytes) -> dict:
    """Keep the certificate's file with the inspection; its text is taken out for the AI to read."""
    ins = IQ.get(conn, ins_id)
    if ins["status"] == "void":
        raise CoaError(say("the inspection is {status}", status=Q.word(ins["status"])))
    if not data or len(data) > MAX_BYTES:
        raise CoaError(say("the file is empty or larger than 20 MB"))
    if not X.accepted(name):
        raise CoaError(say("a certificate is a PDF, a photo, a spreadsheet or a text file"))
    sha = ST.put(data)
    text = X.text_of(name, data)
    with conn.transaction():
        c = conn.execute("insert into iqc_coas (inspection_id, file_sha, file_name, text_status, created_by) values "
                         "(%s, %s, %s, %s, %s) returning *", (ins_id, sha, name[:200], text.status, email)).fetchone()
        IQ.log(conn, "coa", c["id"], email, "added", f"{ins['name']}: {name[:200]}")
    return c


def text_of(conn, cid: int) -> str:
    c = get(conn, cid)
    return X.text_of(c["file_name"], ST.path(c["file_sha"]).read_bytes()).body


def _rows(raw, chars: dict, source: str) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > MAX_ROWS:
        raise CoaError(say("the values are a list of rows"))
    out = []
    for i, r in enumerate(raw, start=1):
        if not isinstance(r, dict):
            raise CoaError(say("row {n}: not a row", n=i))
        printed = str(r.get("printed_name") or r.get("characteristic") or "").strip()[:200]
        if not printed:
            raise CoaError(say("row {n}: what the certificate calls it", n=i))
        ch = r.get("characteristic") or None
        if ch is not None and ch not in chars:
            ch = None                              # not a characteristic of the plan: kept, not compared
        value, passed = r.get("value"), r.get("passed")
        if value in ("", None):
            value = None
        else:
            try:
                value = float(value)
            except (TypeError, ValueError) as exc:
                raise CoaError(say("row {n}: the value is a number", n=i)) from exc
        if passed is not None and not isinstance(passed, bool):
            raise CoaError(say("row {n}: pass is yes or no", n=i))
        out.append({"printed_name": printed, "characteristic": ch, "value": value, "passed": passed,
                    "unit": str(r.get("unit") or "").strip()[:30], "source": source, "sort": i})
    return out


def set_values(conn, email: str, cid: int, raw, *, source: str = "person", ai_run: int | None = None) -> dict:
    """The certificate's values as read; replaces what was read before (until it is checked)."""
    c = get(conn, cid)
    if c["status"] in ("checked", "void"):
        raise CoaError(say("the certificate is {status}: it is kept as it is", status=c["status"]))
    chars = {x["name"]: x for x in IQ.plan(conn, IQ.get(conn, c["inspection_id"])["plan_id"])["characteristics"]}
    rows = _rows(raw, chars, source)
    with conn.transaction():
        conn.execute("delete from iqc_coa_values where coa_id = %s", (cid,))
        with conn.cursor() as cur:
            cur.executemany("insert into iqc_coa_values (coa_id, printed_name, characteristic, value, passed, unit, "
                            "source, sort) values (%s, %s, %s, %s, %s, %s, %s, %s)",
                            [(cid, r["printed_name"], r["characteristic"], r["value"], r["passed"], r["unit"],
                              r["source"], r["sort"]) for r in rows])
        conn.execute("update iqc_coas set status = 'read', read_by_ai_run = %s where id = %s",
                     (ai_run if source == "ai" else c["read_by_ai_run"], cid))
        IQ.log(conn, "coa", cid, email, "read by AI" if source == "ai" else "values entered",
               say("{n} values", n=len(rows)))
    return view(conn, cid)


def check(conn, user: dict, cid: int, raw=None) -> dict:
    """A person has compared the values with the certificate (and corrected them): they are confirmed and frozen."""
    c = get(conn, cid)
    if c["status"] != "read" and raw is None:
        raise CoaError(say("read or enter the values first"))
    if raw is not None:
        set_values(conn, user["email"], cid, raw)
    with conn.transaction():
        if not conn.execute("select 1 from iqc_coa_values where coa_id = %s", (cid,)).fetchone():
            raise CoaError(say("read or enter the values first"))
        conn.execute("update iqc_coas set status = 'checked', checked_by = %s, checked_at = now() where id = %s",
                     (user["email"], cid))
        IQ.log(conn, "coa", cid, user["email"], "checked")
    return view(conn, cid)


def void(conn, email: str, cid: int, reason: str) -> dict:
    if not (reason or "").strip():
        raise CoaError(say("say why"))
    c = get(conn, cid)
    if c["status"] == "void":
        raise CoaError(say("the certificate is {status}: it is kept as it is", status=c["status"]))
    conn.execute("update iqc_coas set status = 'void', void_reason = %s where id = %s", (reason.strip(), cid))
    IQ.log(conn, "coa", cid, email, "voided", reason.strip())
    return view(conn, cid)


def compare(conn, cid: int) -> list[dict] | None:
    """Each value of a checked certificate against the plan's limits; None while it is not checked (unknown)."""
    c = get(conn, cid)
    if c["status"] != "checked":
        return None
    chars = {x["name"]: x for x in IQ.plan(conn, IQ.get(conn, c["inspection_id"])["plan_id"])["characteristics"]}
    out = []
    for r in conn.execute("select * from iqc_coa_values where coa_id = %s order by sort, id", (cid,)):
        ch = chars.get(r["characteristic"]) if r["characteristic"] else None
        ok = S.conforms(ch, float(r["value"]) if r["value"] is not None else None, r["passed"]) if ch else None
        out.append(_iso(r) | {"conforms": ok, "lsl": ch.get("lsl") if ch else None,
                              "usl": ch.get("usl") if ch else None})
    return out


def view(conn, cid: int) -> dict:
    c = get(conn, cid)
    vals = [_iso(r) for r in conn.execute("select * from iqc_coa_values where coa_id = %s order by sort, id", (cid,))]
    return _iso(c) | {"values": vals, "comparison": compare(conn, cid)}


def for_inspection(conn, ins_id: int) -> list[dict]:
    return [view(conn, r["id"]) for r in conn.execute("select id from iqc_coas where inspection_id = %s order by id",
                                                      (ins_id,))]


def supplier_facts(conn) -> dict[str, dict]:
    """Per supplier: checked certificates, and how many had a value outside the plan's limits (facts, no score)."""
    out: dict[str, dict] = {}
    for r in conn.execute("select c.id, i.supplier from iqc_coas c join iqc_inspections i on i.id = c.inspection_id "
                          "where c.status = 'checked' and i.supplier is not null order by c.id"):
        x = out.setdefault(r["supplier"], {"coas": 0, "coas_out": 0})
        x["coas"] += 1
        x["coas_out"] += any(v["conforms"] is False for v in compare(conn, r["id"]) or [])
    return out
