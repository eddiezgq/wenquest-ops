"""Characteristic lists from an Excel sheet or a QIF 3.0 file (ADR-0038 38a, §4).

Both give the JSON of char_rules (format wqo-characteristics/1); char_rules.check then works out the limits. The Excel
template has a "Characteristics" sheet (one row a characteristic; English or Chinese headings) and an optional "Part"
sheet (key, value). QIF: the Characteristics section - definitions, nominals and items, linked by id - as written by
SolidWorks MBD, Creo and others; the element names follow the QIF 3.0 schema (docs/integration/characteristics.md).

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET

from wqops.hub.quality import char_rules as R
from wqops.i18n import say

MAX_ROWS = 2000
MAX_BYTES = 20 * 1024 * 1024

# Excel headings (lower case) -> field
HEADINGS = {
    "no": "no", "number": "no", "balloon": "no", "编号": "no", "序号": "no", "气泡号": "no",
    "kind": "kind", "type": "kind", "类型": "kind", "特性类型": "kind",
    "description": "description", "name": "description", "说明": "description", "名称": "description",
    "nominal": "nominal", "名义值": "nominal", "基本尺寸": "nominal", "公称": "nominal",
    "tolerance": "tolerance_text", "公差": "tolerance_text",
    "fit": "fit", "配合": "fit", "公差带": "fit",
    "upper dev": "upper_dev", "upper deviation": "upper_dev", "上偏差": "upper_dev",
    "lower dev": "lower_dev", "lower deviation": "lower_dev", "下偏差": "lower_dev",
    "lsl": "lsl", "lower limit": "lsl", "下限": "lsl", "usl": "usl", "upper limit": "usl", "上限": "usl",
    "unit": "unit", "单位": "unit", "datums": "datums", "datum": "datums", "基准": "datums",
    "criticality": "criticality", "关键度": "criticality", "重要度": "criticality",
    "zone": "zone", "区域": "zone", "图区": "zone", "view": "view", "视图": "view",
    "method": "method", "检验方法": "method", "测量方法": "method", "note": "note", "备注": "note",
    "source": "source", "来源": "source",
}
PART_KEYS = {"part code": "code", "code": "code", "零件号": "code", "物料编码": "code", "part name": "name",
             "name": "name", "零件名称": "name", "drawing no": "drawing_no", "图号": "drawing_no",
             "drawing rev": "drawing_rev", "revision": "drawing_rev", "版次": "drawing_rev",
             "general tolerance": "general_tolerance", "一般公差": "general_tolerance", "未注公差": "general_tolerance",
             "material": "material", "材料": "material"}
KIND_WORDS = {
    "直径": "diameter", "孔径": "diameter", "半径": "radius", "长度": "length", "宽度": "width", "高度": "height",
    "深度": "depth", "距离": "distance", "中心距": "distance", "角度": "angle", "厚度": "thickness", "倒角": "chamfer",
    "平面度": "flatness", "直线度": "straightness", "圆度": "circularity", "圆柱度": "cylindricity",
    "线轮廓度": "line_profile", "面轮廓度": "surface_profile", "垂直度": "perpendicularity", "平行度": "parallelism",
    "倾斜度": "angularity", "位置度": "position", "同轴度": "coaxiality", "同心度": "concentricity",
    "对称度": "symmetry", "圆跳动": "circular_runout", "全跳动": "total_runout", "粗糙度": "roughness",
    "表面粗糙度": "roughness", "螺纹": "thread", "技术要求": "note", "注": "note",
}
CRIT_WORDS = {"一般": "minor", "重要": "major", "关键": "critical", "关键特性": "key", "cc": "critical", "sc": "major"}
_PM = re.compile(r"^[±+]/?-?\s*([\d.]+)$")
_DEVS = re.compile(r"^([+-]?[\d.]+)\s*/\s*([+-]?[\d.]+)$")


class ImportError_(ValueError):
    pass


def tolerance_text(text: str) -> dict:
    """"H7", "±0.05", "+0.018/0", "0/-0.03" or a plain value (a geometric tolerance or a roughness)."""
    s = str(text).strip().replace("−", "-").replace("–", "-").replace(" ", "")
    if not s:
        return {}
    if re.match(r"^[A-Za-z]{1,2}\d{1,2}$", s):
        return {"fit": s}
    m = _PM.match(s)
    if m:
        return {"upper_dev": float(m.group(1)), "lower_dev": -float(m.group(1))}
    m = _DEVS.match(s)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        return {"upper_dev": max(a, b), "lower_dev": min(a, b)}
    try:
        return {"tolerance": float(s)}
    except ValueError:
        raise ImportError_(say("tolerance {t}: write a fit (H7), ±0.05, +0.018/0 or a value", t=text)) from None


def _kind(v) -> str:
    s = str(v or "").strip()
    return KIND_WORDS.get(s, s.lower().replace(" ", "_"))


def from_rows(rows: list[dict], part: dict) -> dict:
    out = []
    for i, r in enumerate(rows, 2):
        c = {k: v for k, v in r.items() if v not in (None, "")}
        if not c:
            continue
        if "tolerance_text" in c:
            try:
                c.update(tolerance_text(c.pop("tolerance_text")))
            except ImportError_ as exc:
                raise ImportError_(say("row {i}: {exc}", i=i, exc=exc)) from exc
        if "kind" in c:
            c["kind"] = _kind(c["kind"])
        if "criticality" in c:
            w = str(c["criticality"]).strip()
            c["criticality"] = CRIT_WORDS.get(w.lower(), CRIT_WORDS.get(w, w.lower()))
        if "datums" in c:
            c["datums"] = [x for x in re.split(r"[\s,|，、]+", str(c["datums"])) if x]
        if isinstance(c.get("no"), float) and c["no"].is_integer():
            c["no"] = int(c["no"])
        c["no"] = str(c.get("no", "")).strip()
        out.append(c)
    return {"format": R.FORMAT, "part": part, "characteristics": out}


def from_excel(data: bytes, part: dict | None = None) -> dict:
    from openpyxl import load_workbook  # noqa: PLC0415

    if len(data) > MAX_BYTES:
        raise ImportError_(say("the file is larger than 20 MB"))
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # any unreadable workbook is the same answer
        raise ImportError_(say("not an Excel workbook (.xlsx)")) from exc
    names = {n.lower(): n for n in wb.sheetnames}
    sheet = wb[names.get("characteristics") or names.get("特性清单") or wb.sheetnames[0]]
    it = sheet.iter_rows(values_only=True)
    head = next(it, None) or ()
    fields = [HEADINGS.get(str(h or "").strip().lower()) for h in head]
    if "no" not in fields or "kind" not in fields:
        raise ImportError_(say("the first row needs the headings No and Kind (编号、类型); see the template"))
    rows = []
    for n, vals in enumerate(it, 1):
        if n > MAX_ROWS:
            raise ImportError_(say("at most {n} rows", n=MAX_ROWS))
        row = {f: v for f, v in zip(fields, vals, strict=False) if f}
        if HEADINGS.get(str(row.get("no") or "").strip().lower()) == "no":
            continue                                  # the template's second heading row (Chinese)
        rows.append(row)
    got = dict(part or {})
    psheet = wb[names["part"]] if "part" in names else wb[names["零件"]] if "零件" in names else None
    if psheet is not None:
        for k, v in psheet.iter_rows(min_col=1, max_col=2, values_only=True):
            f = PART_KEYS.get(str(k or "").strip().lower())
            if f and v not in (None, "") and not got.get(f):
                got[f] = str(v).strip()
    return from_rows(rows, got)


# ---- QIF 3.0

QIF_KINDS = {
    "Diameter": "diameter", "Radius": "radius", "Length": "length", "Width": "width", "Height": "height",
    "Depth": "depth", "DistanceBetween": "distance", "DistanceFrom": "distance", "Angle": "angle",
    "AngleBetween": "angle", "AngleFrom": "angle", "Thickness": "thickness", "ChamferCharacteristic": "chamfer",
    "Flatness": "flatness", "Straightness": "straightness", "Circularity": "circularity",
    "Cylindricity": "cylindricity", "LineProfile": "line_profile", "SurfaceProfile": "surface_profile",
    "PointProfile": "surface_profile", "Perpendicularity": "perpendicularity", "Parallelism": "parallelism",
    "Angularity": "angularity", "Position": "position", "Coaxiality": "coaxiality",
    "Concentricity": "concentricity", "Symmetry": "symmetry", "CircularRunout": "circular_runout",
    "TotalRunout": "total_runout", "SurfaceTexture": "roughness", "Thread": "thread", "UserDefined": "note",
    "Chamfer": "chamfer",
}
_SUFFIX = re.compile(r"(CharacteristicDefinition|CharacteristicNominal|CharacteristicItem)$")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _kids(el) -> list:
    """The children of an element, none when it is missing (an empty element is not False)."""
    return [] if el is None else list(el)


def _child(el, name: str):
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _text(el, *path: str) -> str | None:
    for p in path:
        if el is None:
            return None
        el = _child(el, p)
    return el.text.strip() if el is not None and el.text else None


def _float(v: str | None) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def _qif_kind(tag: str) -> str | None:
    base = _SUFFIX.sub("", _local(tag))
    return QIF_KINDS.get(base) or QIF_KINDS.get(base.replace("Characteristic", ""))


def from_qif(data: bytes, part: dict | None = None) -> dict:  # noqa: PLR0912, PLR0915 - one QIF field a branch
    """The characteristics of a QIF 3.0 document; part fields not in the file come from ``part``."""
    if len(data) > MAX_BYTES:
        raise ImportError_(say("the file is larger than 20 MB"))
    head = data[:4096].decode("utf-8", "ignore")
    if "<!DOCTYPE" in head or "<!ENTITY" in data.decode("utf-8", "ignore"):
        raise ImportError_(say("QIF files with a DOCTYPE or entities are not read"))
    try:
        root = ET.fromstring(data)  # noqa: S314 - checked above: no DOCTYPE, no entities
    except ET.ParseError as exc:
        raise ImportError_(say("not a readable QIF file: {exc}", exc=exc)) from exc
    if _local(root.tag) != "QIFDocument":
        raise ImportError_(say("not a QIF document (the first element is {t})", t=_local(root.tag)))
    chars = _child(root, "Characteristics")
    if chars is None:
        raise ImportError_(say("the QIF file has no Characteristics section"))
    defs = {d.get("id"): d for d in _kids(_child(chars, "CharacteristicDefinitions"))}
    noms = {n.get("id"): n for n in _kids(_child(chars, "CharacteristicNominals"))}
    out = []
    for item in _kids(_child(chars, "CharacteristicItems")):
        nom = noms.get(_text(item, "CharacteristicNominalId"))
        d = defs.get(_text(nom, "CharacteristicDefinitionId")) if nom is not None else None
        kind = _qif_kind(item.tag) or (_qif_kind(d.tag) if d is not None else None) or "note"
        no = _text(item, "CharacteristicDesignator", "Designator") or _text(item, "Name") or item.get("id")
        c = {"no": no, "kind": kind, "description": _text(item, "Description") or _text(item, "Name") or "",
             "qif_id": item.get("id")}
        level = _text(item, "CharacteristicDesignator", "Criticality", "LevelEnum") or \
            _text(item, "Criticality", "LevelEnum")
        if level and level.lower() in R.CRITICALITY:
            c["criticality"] = level.lower()
        for at in _kids(_child(item, "Attributes")):            # fields QIF has no element for, written by us
            name = at.get("name") or ""
            if _local(at.tag) == "AttributeStr" and name.startswith("wqo:") and at.get("value") is not None:
                key = name[4:]
                if key == "datums":
                    c["datums"] = [x for x in at.get("value").split(",") if x]
                elif key in ("fit", "unit", "zone", "view", "method", "note", "source"):
                    c[key] = at.get("value")
        if nom is not None:
            target = _float(_text(nom, "TargetValue"))
            if target is None:
                target = _float(_text(nom, "Angle"))
            if target is not None:
                c["nominal"] = target
        if d is not None:
            tol = _child(d, "Tolerance")
            if tol is not None:
                hi, lo = _float(_text(tol, "MaxValue")), _float(_text(tol, "MinValue"))
                as_limit = (_text(tol, "DefinedAsLimit") or "false").lower() == "true"
                if as_limit:
                    c["lsl"], c["usl"] = lo, hi
                elif "nominal" in c:
                    c["upper_dev"], c["lower_dev"] = hi, lo
                else:
                    c["lsl"], c["usl"] = lo, hi
            tv = _float(_text(d, "ToleranceValue")) or _float(_text(d, "RoughnessAverage"))
            if tv is not None:
                c["tolerance"] = tv
        out.append(c)
    if not out:
        raise ImportError_(say("the QIF file lists no characteristic items"))
    got = dict(part or {})
    hdr = _child(root, "Header")
    if hdr is not None:
        got.setdefault("drawing_rev", _text(hdr, "Version") or "")
    return {"format": R.FORMAT, "part": got, "characteristics": out}


def template() -> bytes:
    """The Excel template (two sheets, English and Chinese headings, one example row each kind of tolerance)."""
    from openpyxl import Workbook  # noqa: PLC0415

    wb = Workbook()
    ws = wb.active
    ws.title = "Characteristics"
    ws.append(["No", "Kind", "Description", "Nominal", "Tolerance", "Unit", "Datums", "Criticality", "Zone",
               "Method"])
    ws.append(["编号", "类型", "说明", "名义值", "公差（H7 / ±0.05 / +0.018/0 / 0.02）", "单位", "基准", "关键度",
               "图区", "检验方法"])
    ws.append([1, "diameter", "Bore", 12, "H7", "mm", "", "major", "B3", "plug gauge"])
    ws.append([2, "distance", "Height to A", 62, "±0.05", "mm", "A", "", "C2", ""])
    ws.append([3, "flatness", "Joint face C", "", "0.02", "mm", "", "", "", "CMM"])
    ws.append([4, "roughness", "Joint face C", "", "1.6", "um", "", "", "", ""])
    p = wb.create_sheet("Part")
    for row in (["Part code", ""], ["Part name", ""], ["Drawing no", ""], ["Drawing rev", ""],
                ["General tolerance", "ISO 2768-m"], ["Material", ""]):
        p.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
