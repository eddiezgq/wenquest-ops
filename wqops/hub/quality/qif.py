"""QIF 3.0 out and in, ADR-0041 step 41c (ISO 23952, Quality Information Framework).

- Characteristics: a characteristic list (``wqo-characteristics/1``) written as the QIF ``Characteristics`` section -
  definitions, nominals and items linked by id - read back by ``char_import.from_qif``. What QIF has no element for
  (an ISO 286 fit, the unit, datums, zone, view, method, note, source) rides along as ``AttributeStr`` named
  ``wqo:<field>``, so our own files come back whole; other programs ignore them.
- Plans: an inspection spec as a QIF plan, one numbered step per characteristic to measure
  (``MeasureEvaluateSpecified``); reading a plan gives the characteristics it measures, or all of them.
- Results: measured values and their status per characteristic (``MeasurementResults`` /
  ``CharacteristicMeasurements``); reading results gives, per characteristic number, the value and PASS / FAIL. A value
  that is not in the file stays unknown: nothing is guessed.

Files with a DOCTYPE or entities are refused before parsing. Plain code: no AI, no network, no database.
"""

from __future__ import annotations

import datetime as dt
import uuid
import xml.etree.ElementTree as ET

from wqops.hub.quality import char_import as CI
from wqops.hub.quality import char_rules as R
from wqops.i18n import say

NS = "http://qifstandards.org/xsd/qif3"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
# our kind -> the QIF element prefix written (char_import.QIF_KINDS reads these and more)
QIF_OF = {"diameter": "Diameter", "radius": "Radius", "length": "Length", "width": "Width", "height": "Height",
          "depth": "Depth", "distance": "DistanceBetween", "angle": "Angle", "thickness": "Thickness",
          "chamfer": "Chamfer", "flatness": "Flatness", "straightness": "Straightness",
          "circularity": "Circularity", "cylindricity": "Cylindricity", "line_profile": "LineProfile",
          "surface_profile": "SurfaceProfile", "perpendicularity": "Perpendicularity", "parallelism": "Parallelism",
          "angularity": "Angularity", "position": "Position", "coaxiality": "Coaxiality",
          "concentricity": "Concentricity", "symmetry": "Symmetry", "circular_runout": "CircularRunout",
          "total_runout": "TotalRunout", "roughness": "SurfaceTexture", "thread": "Thread", "note": "UserDefined"}
CARRIED = ("fit", "unit", "zone", "view", "method", "note", "source")      # kept as wqo: attributes
STATUS = {"PASS": "pass", "FAIL": "fail", "REWORK": "fail", "SYSOUT": "fail", "INCONCLUSIVE": "unknown",
          "UNKNOWN": "unknown"}


class QifError(ValueError):
    pass


# ---------------------------------------------------------------- writing

class _Doc:
    def __init__(self):
        ET.register_namespace("", NS)
        ET.register_namespace("xsi", XSI)
        self.root = ET.Element(f"{{{NS}}}QIFDocument", {"versionQIF": "3.0.0"})
        self.next = 1
        self.sub(self.root, "QPId", str(uuid.uuid4()))

    def id(self) -> str:
        n = str(self.next)
        self.next += 1
        return n

    @staticmethod
    def sub(parent, tag: str, text=None, attrs: dict | None = None):
        el = ET.SubElement(parent, f"{{{NS}}}{tag}", attrs or {})
        if text is not None:
            el.text = str(text)
        return el

    def list_(self, parent, tag: str, n: int):
        return self.sub(parent, tag, attrs={"n": str(n)})

    def bytes(self) -> bytes:
        self.root.set("idMax", str(self.next - 1))
        ET.indent(self.root)
        return ET.tostring(self.root, encoding="utf-8", xml_declaration=True)


def _num(v) -> str:
    return format(float(v), ".12g")


def _header(d: _Doc, part: dict, made: dt.datetime | None) -> None:
    v = d.sub(d.root, "Version")
    d.sub(v, "TimeCreated", (made or dt.datetime.now(dt.UTC)).replace(microsecond=0).isoformat())
    h = d.sub(d.root, "Header")
    if part.get("drawing_rev"):
        d.sub(h, "Version", part["drawing_rev"])
    app = d.sub(h, "Application")
    d.sub(app, "Name", "WenQuest Ops")
    d.sub(app, "Organization", "WenQuest")
    fu = d.sub(d.root, "FileUnits")
    pu = d.sub(fu, "PrimaryUnits")
    lu = d.sub(pu, "LinearUnit")
    d.sub(lu, "SIUnitName", "millimeter")
    d.sub(lu, "UnitName", "mm")


def _product(d: _Doc, part: dict) -> None:
    p = d.sub(d.root, "Product")
    ps = d.list_(p, "PartSet", 1)
    pt = d.sub(ps, "Part", attrs={"id": d.id()})
    for tag, k in (("Name", "name"), ("ModelNumber", "code"), ("DrawingNumber", "drawing_no")):
        if part.get(k):
            d.sub(pt, tag, part[k])


def _characteristics(d: _Doc, doc: dict) -> dict[str, str]:
    """Write the Characteristics section; returns characteristic number -> QIF item id."""
    chars = doc["characteristics"]
    sec = d.sub(d.root, "Characteristics")
    defs = d.list_(sec, "CharacteristicDefinitions", len(chars))
    noms = d.list_(sec, "CharacteristicNominals", len(chars))
    items = d.list_(sec, "CharacteristicItems", len(chars))
    ids = {}
    for c in chars:
        q = QIF_OF.get(c.get("kind"), "UserDefined")
        did, nid, iid = d.id(), d.id(), d.id()
        de = d.sub(defs, f"{q}CharacteristicDefinition", attrs={"id": did})
        if c.get("kind") == "roughness" and c.get("tolerance") is not None:
            d.sub(de, "RoughnessAverage", _num(c["tolerance"]))
        elif c.get("tolerance") is not None:
            d.sub(de, "ToleranceValue", _num(c["tolerance"]))
        elif c.get("lsl") is not None or c.get("usl") is not None or c.get("upper_dev") is not None:
            tol = d.sub(de, "Tolerance")
            as_limit = c.get("lsl") is not None or c.get("usl") is not None
            hi, lo = (c.get("usl"), c.get("lsl")) if as_limit else (c.get("upper_dev"), c.get("lower_dev"))
            if hi is not None:
                d.sub(tol, "MaxValue", _num(hi))
            if lo is not None:
                d.sub(tol, "MinValue", _num(lo))
            d.sub(tol, "DefinedAsLimit", "true" if as_limit else "false")
        ne = d.sub(noms, f"{q}CharacteristicNominal", attrs={"id": nid})
        d.sub(ne, "CharacteristicDefinitionId", did)
        if c.get("nominal") is not None:
            d.sub(ne, "TargetValue", _num(c["nominal"]))
        ie = d.sub(items, f"{q}CharacteristicItem", attrs={"id": iid})
        extra = {k: c[k] for k in CARRIED if c.get(k) not in (None, "")}
        if c.get("datums"):
            extra["datums"] = ",".join(c["datums"])
        if extra:
            at = d.list_(ie, "Attributes", len(extra))
            for k, v in extra.items():
                d.sub(at, "AttributeStr", attrs={"name": f"wqo:{k}", "value": str(v)})
        d.sub(ie, "Name", c.get("description") or c["no"])
        cd = d.sub(ie, "CharacteristicDesignator")
        d.sub(cd, "Designator", c["no"])
        if c.get("criticality"):
            cr = d.sub(cd, "Criticality")
            d.sub(cr, "LevelEnum", c["criticality"].upper())
        d.sub(ie, "CharacteristicNominalId", nid)
        ids[c["no"]] = iid
    return ids


def export_characteristics(doc: dict, *, made: dt.datetime | None = None) -> bytes:
    """A checked characteristic list as a QIF 3.0 document."""
    d = _Doc()
    _header(d, doc.get("part") or {}, made)
    _product(d, doc.get("part") or {})
    _characteristics(d, doc)
    return d.bytes()


def export_plan(doc: dict, nos: list[str] | None = None, *, made: dt.datetime | None = None) -> bytes:
    """An inspection plan: the characteristics of ``doc`` with one numbered step for each of ``nos`` (all if None),
    in that order."""
    d = _Doc()
    _header(d, doc.get("part") or {}, made)
    _product(d, doc.get("part") or {})
    ids = _characteristics(d, doc)
    order = [n for n in (nos if nos is not None else [c["no"] for c in doc["characteristics"]]) if n in ids]
    plan = d.sub(d.root, "Plan")
    v = d.sub(plan, "Version")
    d.sub(v, "ThisInstanceQPId", str(uuid.uuid4()))
    root = d.sub(plan, "OrderedPlanRoot")
    steps = d.list_(root, "Steps", len(order))
    for i, no in enumerate(order, 1):
        el = d.sub(steps, "NumberedPlanElement")
        d.sub(el, "SequenceNumber", i)
        m = d.sub(el, "MeasureEvaluateSpecified")
        lst = d.list_(m, "CharacteristicItemIds", 1)
        d.sub(lst, "Id", ids[no])
    return d.bytes()


def export_results(doc: dict, results: dict, *, serial: str = "", report: str = "",
                   made: dt.datetime | None = None) -> bytes:
    """Results: ``results`` maps characteristic number -> {value, judged: pass / fail / unknown}. A characteristic
    without a value is written with its status only."""
    d = _Doc()
    _header(d, doc.get("part") or {}, made)
    _product(d, doc.get("part") or {})
    ids = _characteristics(d, doc)
    res = d.sub(d.root, "Results")
    mrs = d.list_(res, "MeasurementResultsSet", 1)
    mr = d.sub(mrs, "MeasurementResults", attrs={"id": d.id()})
    d.sub(mr, "ThisResultsInstanceQPId", str(uuid.uuid4()))
    got = [(no, r) for no, r in results.items() if no in ids]
    judged = [r.get("judged") for _, r in got]
    overall = "FAIL" if "fail" in judged else ("PASS" if got and all(j == "pass" for j in judged) else "INCONCLUSIVE")
    st = d.sub(mr, "InspectionStatus")
    d.sub(st, "InspectionStatusEnum", overall)
    mc = d.sub(mr, "MeasuredCharacteristics")
    cms = d.list_(mc, "CharacteristicMeasurements", len(got))
    kind = {c["no"]: QIF_OF.get(c.get("kind"), "UserDefined") for c in doc["characteristics"]}
    for no, r in got:
        m = d.sub(cms, f"{kind[no]}CharacteristicMeasurement", attrs={"id": d.id()})
        s = d.sub(m, "Status")
        d.sub(s, "CharacteristicStatusEnum", {"pass": "PASS", "fail": "FAIL"}.get(r.get("judged"), "INCONCLUSIVE"))
        d.sub(m, "CharacteristicItemId", ids[no])
        val = CI._float(str(r.get("value"))) if r.get("value") not in (None, "") else None
        if val is not None:
            d.sub(m, "Value", _num(val))
    if serial or report:
        tr = d.sub(res, "InspectionTraceability")
        if report:
            d.sub(tr, "ReportNumber", report)
        if serial:
            d.sub(tr, "ReportPreparer", serial)
    return d.bytes()


# ---------------------------------------------------------------- reading

def _root(data: bytes):
    if len(data) > CI.MAX_BYTES:
        raise QifError(say("the file is larger than 20 MB"))
    if "<!DOCTYPE" in data[:4096].decode("utf-8", "ignore") or "<!ENTITY" in data.decode("utf-8", "ignore"):
        raise QifError(say("QIF files with a DOCTYPE or entities are not read"))
    try:
        root = ET.fromstring(data)  # noqa: S314 - checked above: no DOCTYPE, no entities
    except ET.ParseError as exc:
        raise QifError(say("not a readable QIF file: {exc}", exc=exc)) from exc
    if CI._local(root.tag) != "QIFDocument":
        raise QifError(say("not a QIF document (the first element is {t})", t=CI._local(root.tag)))
    return root


def _numbers(root) -> dict[str, str]:
    """QIF item id -> characteristic number (designator, else name, else id)."""
    chars = CI._child(root, "Characteristics")
    out = {}
    for item in CI._kids(CI._child(chars, "CharacteristicItems") if chars is not None else None):
        out[item.get("id")] = CI._text(item, "CharacteristicDesignator", "Designator") or CI._text(item, "Name") \
            or item.get("id")
    return out


def read_plan(data: bytes) -> dict:
    """The characteristics a QIF plan measures, step by step: {"all": bool, "steps": [[no, ...], ...]}."""
    root = _root(data)
    nos = _numbers(root)
    plan = CI._child(root, "Plan")
    if plan is None:
        raise QifError(say("the QIF file has no Plan section"))
    steps, every = [], False
    for el in plan.iter():
        tag = CI._local(el.tag)
        if tag == "MeasureEvaluateAll":
            every = True
        elif tag in ("MeasureEvaluateSpecified", "MeasureSpecifiedCharacteristics", "EvaluateSpecified"):
            ids = [i.text.strip() for i in el.iter() if CI._local(i.tag) == "Id" and i.text]
            steps.append([nos.get(i, i) for i in ids])
    return {"all": every, "steps": steps}


def read_results(data: bytes) -> dict:
    """Per characteristic number, the measured value (None when the file has none: unknown) and the status the
    measuring program gave; the inspection status overall; and the serial numbers of the parts."""
    root = _root(data)
    nos = _numbers(root)
    res = CI._child(root, "Results")
    if res is None:
        raise QifError(say("the QIF file has no Results section"))
    out, overall = [], None
    for mr in res.iter():
        tag = CI._local(mr.tag)
        if tag == "InspectionStatusEnum" and overall is None:
            overall = STATUS.get((mr.text or "").strip().upper(), "unknown")
        if not tag.endswith("CharacteristicMeasurement"):
            continue
        iid = CI._text(mr, "CharacteristicItemId")
        status = CI._text(mr, "Status", "CharacteristicStatusEnum")
        out.append({"no": nos.get(iid, iid), "qif_item": iid, "value": CI._float(CI._text(mr, "Value")),
                    "status": STATUS.get((status or "").upper(), "unknown"),
                    "kind": CI.QIF_KINDS.get(tag[: -len("CharacteristicMeasurement")], "note")})
    serials = [s.text.strip() for s in res.iter() if CI._local(s.tag) == "SerialNumber" and s.text]
    return {"inspection_status": overall or "unknown", "serials": serials, "results": out}


def roundtrip_check(doc: dict) -> list[str]:
    """What would not come back the same through QIF (for the tests and for an export warning)."""
    back, _errs = R.check(CI.from_qif(export_characteristics(doc), doc.get("part")))
    mine, _ = R.check(doc)
    keys = ("no", "kind", "description", "nominal", "upper_dev", "lower_dev", "lsl", "usl", "tolerance", "fit",
            "unit", "criticality", "datums", "zone", "view", "method", "note", "source")
    lost = []
    for a, b in zip(mine["characteristics"], back["characteristics"], strict=False):
        for k in keys:
            if a.get(k) != b.get(k):
                lost.append(f"{a['no']}: {k}")
    return lost
