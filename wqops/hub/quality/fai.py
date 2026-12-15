"""First article inspection reports, step 38b (ADR-0038 §1.4), after the three forms of AS9102 (no certification).

- Form 1, the part: part number and name, drawing number and revision, serial or lot, supplier, why a first article
  (new part, design change, new supplier, process change, new location, two years without production, other).
- Form 2, the product: raw materials, special processes and functional tests, each with its specification,
  certificate and supplier; materials can be brought in from released incoming inspections.
- Form 3, the characteristics: one result per characteristic of the released inspection specification - the value,
  the equipment, and pass / fail / unknown judged by code (char_rules.judge). No value, no limit, or equipment
  out of calibration is unknown, never pass (ADR-0038 §1.6).

Signed with the signer's password once nothing is unknown, frozen, and only ever voided with a reason. Exported as
Excel (three sheets) and PDF (three forms, Chinese and English).

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json

from psycopg.types.json import Jsonb

from wqops.hub.quality import cal_rules as CALR
from wqops.hub.quality import calibration as CAL
from wqops.hub.quality import cam_programs as CP
from wqops.hub.quality import char_lists as CL
from wqops.hub.quality import char_rules as R
from wqops.hub.quality import records as Q
from wqops.hub.quality import revision_gate as RG
from wqops.i18n import say

REASONS = ("new_part", "design_change", "new_supplier", "process_change", "new_location", "lapse", "other")
REASON_TEXT = {"new_part": ("New part", "新零件"), "design_change": ("Design change", "设计更改"),
               "new_supplier": ("New supplier", "更换供方"), "process_change": ("Process change", "工艺更改"),
               "new_location": ("New location", "更换地点"),
               "lapse": ("Two years without production", "停产两年以上"), "other": ("Other", "其他")}
FORM2 = {"materials": ("name", "spec", "cert", "supplier", "lot"),
         "processes": ("name", "spec", "cert", "supplier"),
         "tests": ("name", "procedure", "result", "report")}
ATTR_PASS = {"pass", "ok", "accept", "合格", "通过", "y", "yes"}
ATTR_FAIL = {"fail", "ng", "reject", "不合格", "n", "no"}


class FaiError(ValueError):
    pass


def _iso(row: dict | None) -> dict | None:
    return None if row is None else {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}


def get(conn, fid: int) -> dict:
    row = conn.execute("select * from fai_reports where id = %s", (fid,)).fetchone()
    if row is None:
        raise KeyError(fid)
    return row


def listing(conn, part_code: str | None = None) -> list[dict]:
    return [_iso(r) for r in conn.execute(
        "select id, name, part_code, spec_id, reason, serial, status, outcome, created_at, signed_by, signed_at "
        "from fai_reports where %s::text is null or part_code = %s order by id desc", (part_code, part_code))]


def _text(v, n: int = 300) -> str:
    return str(v or "").strip()[:n]


def _form2(raw) -> dict:
    if not isinstance(raw, dict):
        raise FaiError(say("form 2 is materials, processes and tests"))
    out = {}
    for part, fields in FORM2.items():
        rows = raw.get(part) or []
        if not isinstance(rows, list) or len(rows) > 200:
            raise FaiError(say("form 2: {part} is a list (at most 200)", part=part))
        out[part] = [{f: _text(r.get(f)) for f in fields} for r in rows if isinstance(r, dict) and _text(r.get("name"))]
    return out


def create(conn, email: str, spec_id: int, reason: str, *, reason_note: str = "", serial: str = "",
           supplier: str = "", delta_from: int | None = None) -> dict:
    """A draft report. ``delta_from``: the accepted list of the drawing revision before; the report then covers only
    the characteristics added or changed since (a delta first article, ADR-0038 §1.9)."""
    s = CL.spec(conn, spec_id)
    if s["status"] != "released":
        raise FaiError(say("a first article is inspected to a released inspection specification"))
    held = RG.why_held(conn, s["part_code"], "spec")                  # ADR-0042 §1: inspection follows the revision
    if held:
        raise FaiError(held)
    only = None
    if delta_from:
        old = CL.get(conn, delta_from)
        if old["status"] != "accepted" or old["part_code"] != s["part_code"] or old["id"] == s["char_list_id"]:
            raise FaiError(say("a delta first article compares with an earlier accepted list of the same part"))
        only = R.to_inspect_again(R.diff(old["doc"], CL.get(conn, s["char_list_id"])["doc"]))
        if not only:
            raise FaiError(say("nothing that needs inspecting changed since that list"))
    if reason not in REASONS:
        raise FaiError(say("why a first article: {list}", list=Q.join(REASONS)))
    if reason == "other" and not _text(reason_note):
        raise FaiError(say("say why when the reason is other"))
    with conn.transaction():
        name = Q._next_name(conn, "fai_reports", "FAI")
        row = conn.execute("insert into fai_reports (name, part_code, spec_id, reason, reason_note, serial, supplier, "
                           "created_by, delta_from, only_nos) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                           "returning *", (name, s["part_code"], spec_id, reason, _text(reason_note, 500),
                                           _text(serial, 100), _text(supplier, 140), email, delta_from,
                                           None if only is None else Jsonb(only))).fetchone()
        CL.log(conn, "fai", row["id"], email, "drafted", say("to specification version {v}", v=s["version"]) + (
            say("; only what changed: {nos}", nos=Q.join(only)) if only else ""))
    return row


def update(conn, email: str, fid: int, data: dict) -> dict:
    """Form 1 fields and form 2 of a draft."""
    r = get(conn, fid)
    if r["status"] != "draft":
        raise FaiError(say("the report is {status}", status=Q.word(r["status"])))
    reason = data.get("reason", r["reason"])
    if reason not in REASONS:
        raise FaiError(say("why a first article: {list}", list=Q.join(REASONS)))
    note = _text(data.get("reason_note", r["reason_note"]), 500)
    if reason == "other" and not note:
        raise FaiError(say("say why when the reason is other"))
    form2 = r["form2"] if data.get("form2") is None else _form2(data["form2"])
    with conn.transaction():
        row = conn.execute("update fai_reports set reason = %s, reason_note = %s, serial = %s, supplier = %s, "
                           "form2 = %s, updated_at = now() where id = %s and status = 'draft' returning *",
                           (reason, note, _text(data.get("serial", r["serial"]), 100),
                            _text(data.get("supplier", r["supplier"]), 140), Jsonb(form2), fid)).fetchone()
        CL.log(conn, "fai", fid, email, "changed")
    return row


def _chars(conn, r: dict) -> tuple[dict, list[dict], dict]:
    s = CL.spec(conn, r["spec_id"])
    lst = CL.get(conn, s["char_list_id"])
    chars = {c["no"]: c for c in lst["doc"]["characteristics"]}
    only = set(r["only_nos"]) if r.get("only_nos") else None
    return s, [dict(row, characteristic=chars[row["no"]]) for row in s["rows"] if only is None or row["no"] in only], \
        lst["doc"]["part"]


def judge(conn, c: dict, res: dict, today: dt.date) -> tuple[str, str]:
    """One result: pass / fail / unknown and why."""
    value = res.get("value")
    if value in (None, ""):
        return "unknown", say("no result")
    if c["limits"]["basis"] == "attribute":
        v = str(value).strip().lower()
        if v in ATTR_PASS:
            j = "pass"
        elif v in ATTR_FAIL:
            j = "fail"
        else:
            return "unknown", say("write pass or fail")
    else:
        j = R.judge(c, value)
        if j == "unknown":
            return j, c["limits"].get("reason") or say("not a number")
    gid = res.get("gauge_id")
    if gid:
        try:
            g = CAL.get(conn, int(gid))
        except (KeyError, ValueError):
            return "unknown", say("equipment {id} is not registered", id=gid)
        ok, why = CALR.usable(g, today)
        if not ok:
            return "unknown", why
    return j, ""


def enter(conn, email: str, fid: int, values: list[dict], *, today: dt.date) -> dict:
    """Results for some characteristics: {no, value, gauge_id or gauge, note}; each judged at once."""
    r = get(conn, fid)
    if r["status"] != "draft":
        raise FaiError(say("the report is {status}", status=Q.word(r["status"])))
    _s, lines, _p = _chars(conn, r)
    by = {ln["no"]: ln["characteristic"] for ln in lines}
    results = dict(r["results"])
    if not isinstance(values, list):
        raise FaiError(say("results are a list"))
    for v in values:
        no = _text(v.get("no") if isinstance(v, dict) else None, 20)
        if no not in by:
            raise FaiError(say("characteristic {no} is not in the specification", no=no or "?"))
        res = {"value": _text(v.get("value"), 60), "gauge": _text(v.get("gauge"), 100), "note": _text(v.get("note"))}
        if v.get("gauge_id"):
            res["gauge_id"] = int(v["gauge_id"])
            try:
                res["gauge"] = res["gauge"] or CAL.get(conn, res["gauge_id"])["code"]
            except KeyError:
                pass
        res["judged"], res["why"] = judge(conn, by[no], res, today)
        results[no] = res
    with conn.transaction():
        row = conn.execute("update fai_reports set results = %s, updated_at = now() where id = %s and "
                           "status = 'draft' returning *", (Jsonb(results), fid)).fetchone()
        CL.log(conn, "fai", fid, email, "results entered", say("{n} results", n=len(values)))
    return row


def bring_in_materials(conn, item_codes: list[str]) -> list[dict]:
    """Form 2 material rows from the newest released incoming inspection of each item (supplier, lot, receipt)."""
    out = []
    for code in [_text(x, 140) for x in item_codes if _text(x)][:50]:
        i = conn.execute("select name, item_code, supplier, lot_no, receipt from iqc_inspections where item_code = %s "
                         "and status = 'released' order by decided_at desc limit 1", (code,)).fetchone()
        if i:
            out.append({"name": code, "spec": "", "cert": i["receipt"] or "", "supplier": i["supplier"] or "",
                        "lot": i["lot_no"], "from": i["name"]})
        else:
            out.append({"name": code, "spec": "", "cert": "", "supplier": "", "lot": "",
                        "from": say("no released incoming inspection")})
    return out


def view(conn, fid: int, today: dt.date) -> dict:
    r = get(conn, fid)
    s, lines, part = _chars(conn, r)
    form3 = []
    for ln in lines:
        res = r["results"].get(ln["no"], {})
        if r["status"] == "draft":           # equipment may have gone out of calibration since entry
            j, why = judge(conn, ln["characteristic"], res, today)
        else:
            j, why = res.get("judged", "unknown"), res.get("why", "")
        form3.append({"no": ln["no"], "characteristic": ln["characteristic"], "method": ln["method"],
                      "planned_gauge": ln["gauge"], "special": ln["special"], "value": res.get("value", ""),
                      "gauge": res.get("gauge", ""), "note": res.get("note", ""), "judged": j, "why": why})
    counts = {k: sum(1 for x in form3 if x["judged"] == k) for k in ("pass", "fail", "unknown")}
    return {**_iso(r), "form1": {**part, "serial": r["serial"], "supplier": r["supplier"], "reason": r["reason"],
                                 "reason_note": r["reason_note"], "spec_version": s["version"],
                                 "spec_fingerprint": s["fingerprint"]},
            "form3": form3, "counts": counts, "history": CL.history(conn, "fai", fid),
            "delta": None if not r.get("only_nos") else {"from_list": r["delta_from"], "nos": r["only_nos"]},
            "ncr": None if not r.get("ncr_id") else _iso(conn.execute(
                "select id, name, status from ncr_records where id = %s", (r["ncr_id"],)).fetchone()),
            "ncr_proposal": ncr_proposal(conn, r, form3) if r["status"] == "signed" and r["outcome"] == "fail"
            and not r.get("ncr_id") else None,
            "signatures": Q.signatures(conn, "fai", fid),
            # ADR-0043 43e: approved CAM programs and their checks at the machine; frozen with the signature
            "cam_evidence": (CP.evidence(conn, r["part_code"]) if r["status"] == "draft"
                             else r.get("cam_evidence") or [])}


def sign(conn, user: dict, fid: int, password: str, *, today: dt.date) -> dict:
    """Signed once every characteristic is judged pass or fail; the outcome is fail if any one fails."""
    r = get(conn, fid)
    if r["status"] != "draft":
        raise FaiError(say("the report is {status}", status=Q.word(r["status"])))
    v = view(conn, fid, today)
    unknown = [x["no"] for x in v["form3"] if x["judged"] == "unknown"]
    if unknown:
        raise FaiError(say("not judged yet: {nos}", nos=Q.join(unknown[:20])))
    Q.check_signer(conn, user, password)
    outcome = "fail" if v["counts"]["fail"] else "pass"
    results = {x["no"]: {**r["results"][x["no"]], "judged": x["judged"], "why": x["why"]} for x in v["form3"]}
    body = {"name": r["name"], "form1": v["form1"], "form2": r["form2"], "results": results, "outcome": outcome}
    cam = CP.evidence(conn, r["part_code"])
    if cam:                                 # only then: reports without CAM keep the fingerprint they always had
        body["cam_evidence"] = cam
    fp = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
    with conn.transaction():
        row = conn.execute("update fai_reports set status = 'signed', outcome = %s, results = %s, fingerprint = %s, "
                           "signed_by = %s, signed_at = now(), cam_evidence = %s where id = %s and status = 'draft' "
                           "and updated_at = %s returning *", (outcome, Jsonb(results), fp, user["email"],
                                                               Jsonb(cam) if cam else None, fid, r["updated_at"])
                           ).fetchone()
        if row is None:
            raise FaiError(say("the report changed meanwhile: open it again"))
        Q._sign(conn, user, say("First article report signed"), "fai", fid, r["name"])
        CL.log(conn, "fai", fid, user["email"], "signed", outcome)
    return row


CAM_COLS = ("Program / 程序", "Op / 工序", "SHA-256", "CAM", "Simulation / 仿真指纹", "Approved / 批准",
            "Check at the machine / 上机核对")


def _cam_rows(v: dict) -> list[list[str]]:
    word = {"pass": "pass 一致", "fail": "fail 不一致", "unknown": "unknown 未知"}
    return [[e["program_no"], e["operation"], e["program_sha256"][:16], e["cam_version"], e["fingerprint"][:16],
             f"{e['approved_by']} {e['approved_at'][:10]}",
             "none 未核对" if not e["check"] else f"{word[e['check']['result']]} {e['check']['machine']} "
             f"{e['check']['at'][:10]}"] for e in v["cam_evidence"]]


def ncr_proposal(conn, r: dict, form3: list[dict]) -> dict:
    """The nonconformance report a failed first article would open: what failed, measured how, on which drawing."""
    _s, _lines, part = _chars(conn, r)
    bad = [x for x in form3 if x["judged"] == "fail"]
    lines = [say("{no} {what}: required {req}, measured {value}{gauge}", no=x["no"],
                 what=x["characteristic"].get("description") or x["characteristic"]["kind"],
                 req=_req(x["characteristic"]).split("  ")[-1], value=x["value"],
                 gauge=say(" with {g}", g=x["gauge"]) if x["gauge"] else "") for x in bad]
    desc = say("First article {name} of {part}, drawing {no} revision {rev}, serial or lot {serial}, failed:",
               name=r["name"], part=r["part_code"], no=part.get("drawing_no") or "-",
               rev=part.get("drawing_rev") or "-", serial=r["serial"] or "-") + "\n" + "\n".join(lines)
    nos = Q.join([x["no"] for x in bad][:8])
    return {"title": say("First article {name} failed: {nos}", name=r["name"], nos=nos),
            "description": desc, "severity": "major" if any(x["special"] for x in bad) else "minor"}


def open_ncr(conn, user: dict, fid: int, *, today: dt.date) -> dict:
    """A person confirms the proposed nonconformance report of a failed, signed first article."""
    r = get(conn, fid)
    if r["status"] != "signed" or r["outcome"] != "fail":
        raise FaiError(say("only a signed first article that failed opens a nonconformance report"))
    if r.get("ncr_id"):
        raise FaiError(say("{name} already has its nonconformance report", name=r["name"]))
    p = view(conn, fid, today)["ncr_proposal"]
    with conn.transaction():
        ncr = Q.create_ncr(conn, user["email"], title=p["title"], description=p["description"],
                           severity=p["severity"], inspection=r["name"], item_code=r["part_code"],
                           supplier=r["supplier"] or None, quantity=1)
        conn.execute("update fai_reports set ncr_id = %s where id = %s", (ncr["id"], fid))
        CL.log(conn, "fai", fid, user["email"], "nonconformance opened", ncr["name"])
    return ncr


def void(conn, email: str, fid: int, reason: str) -> dict:
    if not _text(reason):
        raise FaiError(say("say why it is voided"))
    with conn.transaction():
        row = conn.execute("update fai_reports set status = 'voided', voided_by = %s, voided_at = now(), "
                           "void_reason = %s where id = %s and status <> 'voided' returning *",
                           (email, _text(reason, 500), fid)).fetchone()
        if row is None:
            raise FaiError(say("the report is voided already"))
        CL.log(conn, "fai", fid, email, "voided", reason)
    return row


# ---- export

def _req(c: dict) -> str:
    lim = c["limits"]
    head = c.get("description") or c["kind"]
    nom = "" if c.get("nominal") is None else f" {c['nominal']:g}"
    fit = f" {c['fit']}" if c.get("fit") else ""
    if lim["basis"] == "attribute":
        return f"{head}{nom}"
    if lim["basis"] == "unknown":
        return f"{head}{nom}{fit} (?)"
    lo = "" if lim["lsl"] is None else f"{lim['lsl']:g}"
    hi = "" if lim["usl"] is None else f"{lim['usl']:g}"
    return f"{head}{nom}{fit}  [{lo} … {hi}] {c.get('unit', '')}".rstrip()


def _form1_rows(v: dict) -> list[tuple[str, str]]:
    f = v["form1"]
    en, zh = REASON_TEXT[f["reason"]]
    return [("Report / 报告", v["name"]), ("Part number / 零件号", f["code"]), ("Part name / 零件名称", f["name"]),
            ("Drawing / 图号", f["drawing_no"]), ("Revision / 版次", f["drawing_rev"]),
            ("Serial or lot / 序列号或批号", f["serial"]), ("Supplier / 制造方", f["supplier"]),
            ("Reason / 首件原因", f"{en} / {zh}" + (f": {f['reason_note']}" if f["reason_note"] else "")),
            ("Inspection specification / 检验规程", f"v{f['spec_version']}"),
            ("Outcome / 结论", {"pass": "Pass / 合格", "fail": "Fail / 不合格"}.get(v.get("outcome") or "", "—")),
            ("Signed / 签字", f"{v.get('signed_by') or '—'}  {(v.get('signed_at') or '')[:19]}")]


def to_excel(v: dict) -> bytes:
    from openpyxl import Workbook  # noqa: PLC0415
    from openpyxl.styles import Font  # noqa: PLC0415

    wb = Workbook()
    ws = wb.active
    ws.title = "Form 1 Part"
    for k, val in _form1_rows(v):
        ws.append([k, val])
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 36, 60
    w2 = wb.create_sheet("Form 2 Product")
    for part, fields in FORM2.items():
        w2.append([{"materials": "Materials / 材料", "processes": "Special processes / 特殊工艺",
                    "tests": "Functional tests / 功能试验"}[part]])
        w2.cell(w2.max_row, 1).font = Font(bold=True)
        w2.append(list(fields))
        for row in v["form2"].get(part, []):
            w2.append([row.get(f, "") for f in fields])
        w2.append([])
    if v["cam_evidence"]:
        w2.append(["CAM programs / 数控程序（ADR-0043）"])
        w2.cell(w2.max_row, 1).font = Font(bold=True)
        w2.append(list(CAM_COLS))
        for row in _cam_rows(v):
            w2.append(row)
    w3 = wb.create_sheet("Form 3 Characteristics")
    w3.append(["No / 编号", "Requirement / 要求", "CC/SC", "Result / 实测", "Equipment / 量具", "Judged / 判定",
               "Why / 说明"])
    for x in v["form3"]:
        w3.append([x["no"], _req(x["characteristic"]), x["special"], x["value"], x["gauge"], x["judged"], x["why"]])
    for col, w in zip("ABCDEFG", (10, 60, 8, 14, 20, 10, 40), strict=True):
        w3.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(v: dict) -> bytes:
    """Three forms on A4 landscape pages, Chinese and English, in the open font the manuals use."""
    from reportlab.lib import colors  # noqa: PLC0415
    from reportlab.lib.pagesizes import A4, landscape  # noqa: PLC0415
    from reportlab.lib.styles import ParagraphStyle  # noqa: PLC0415
    from reportlab.lib.units import mm  # noqa: PLC0415
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle  # noqa: PLC0415

    from wqops.hub.plm import manual_print as MP  # noqa: PLC0415

    font = MP.font()
    title = ParagraphStyle("t", fontName=font, fontSize=14, leading=18, spaceAfter=6)
    cell = ParagraphStyle("c", fontName=font, fontSize=8.5, leading=11)
    head = ParagraphStyle("h", parent=cell, textColor=colors.white)
    line = ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9aa0a8"))
    grid = TableStyle([("FONT", (0, 0), (-1, -1), font, 8.5), line, ("VALIGN", (0, 0), (-1, -1), "TOP"),
                       ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#3a4150"))])

    def table(rows: list[list], widths: list[float], header: bool = True) -> Table:
        body = [[Paragraph(MP._esc(x), head if header and i == 0 else cell) for x in r] for i, r in enumerate(rows)]
        t = Table(body, colWidths=[w * mm for w in widths], repeatRows=1 if header else 0)
        t.setStyle(grid if header else TableStyle([("FONT", (0, 0), (-1, -1), font, 8.5), line]))
        return t

    first = f"First article inspection / 首件检验报告 {v['name']} — Form 1 Part / 表 1 零件"
    story = [Paragraph(MP._esc(first), title),
             table([list(r) for r in _form1_rows(v)], [80, 180], header=False),
             Spacer(1, 4 * mm),
             Paragraph("Laid out after AS9102; no certification is claimed. / 格式参照 AS9102，不代表认证。", cell),
             PageBreak(), Paragraph(f"{v['name']} — Form 2 Product / 表 2 产品", title)]
    names = {"materials": "Materials / 原材料", "processes": "Special processes / 特殊工艺",
             "tests": "Functional tests / 功能试验"}
    for part, fields in FORM2.items():
        story.append(Paragraph(names[part], cell))
        rows = [list(fields)] + [[r.get(f, "") for f in fields] for r in v["form2"].get(part, [])]
        if len(rows) == 1:
            rows.append(["—"] * len(fields))
        story += [table(rows, [260 / len(fields)] * len(fields)), Spacer(1, 4 * mm)]
    if v["cam_evidence"]:
        story += [Paragraph("CAM programs / 数控程序", cell),
                  table([list(CAM_COLS), *_cam_rows(v)], [22, 18, 52, 24, 40, 40, 64]), Spacer(1, 4 * mm)]
    story += [PageBreak(), Paragraph(f"{v['name']} — Form 3 Characteristics / 表 3 特性", title)]
    word = {"pass": "Pass 合格", "fail": "Fail 不合格", "unknown": "Unknown 未知"}
    rows = [["No 编号", "Requirement 要求", "CC/SC", "Result 实测", "Equipment 量具", "Judged 判定", "Why 说明"]]
    rows += [[x["no"], _req(x["characteristic"]), x["special"], x["value"], x["gauge"], word[x["judged"]], x["why"]]
             for x in v["form3"]]
    story.append(table(rows, [18, 105, 14, 25, 35, 22, 48]))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm,
                      bottomMargin=12 * mm, title=f"{v['name']} first article inspection").build(story)
    return buf.getvalue()
