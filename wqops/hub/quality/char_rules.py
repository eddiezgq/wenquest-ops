"""The characteristic list of a drawing (ADR-0038 step 38a): the one format every inspection reads.

A list is a JSON document, ``{"format": "wqo-characteristics/1", "part": {...}, "characteristics": [...]}``; the field
by field mapping to QIF 3.0 is in docs/integration/characteristics.md. Here: check a list, and work out each
characteristic's lower and upper limit from what the drawing says - limits, deviations, a fit (ISO 286 H or h,
IT5-IT11), a geometric tolerance, a roughness, or the general tolerance in the title block (ISO 2768-1 f/m/c/v). What
cannot be worked out stays unknown with the reason; nothing is guessed (ADR-0038 §1.6).

Plain code: no AI, no network, no database (tests/test_isolation.py).
"""

from __future__ import annotations

import math
import re

from wqops.i18n import say

FORMAT = "wqo-characteristics/1"

# what a characteristic is; the QIF 3.0 definition element of each is in docs/integration/characteristics.md
SIZE = ("diameter", "radius", "length", "width", "height", "depth", "distance", "angle", "thickness", "chamfer")
GEOMETRIC = ("flatness", "straightness", "circularity", "cylindricity", "line_profile", "surface_profile",
             "perpendicularity", "parallelism", "angularity", "position", "coaxiality", "concentricity", "symmetry",
             "circular_runout", "total_runout")
OTHER = ("roughness", "thread", "note")
KINDS = SIZE + GEOMETRIC + OTHER
CRITICALITY = ("minor", "major", "critical", "key")                    # QIF CriticalityLevelEnum, lower case
SOURCES = ("drawing", "ai_unchecked", "manual")                        # ADR-0038 §4: AI-read items need a person
LINEAR = ("mm", "um", "in")

# ISO 286-1:2010 table 1: standard tolerance grades IT5-IT11 in micrometres, nominal sizes up to 500 mm
IT_RANGES = (3, 6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400, 500)
IT = {
    5: (4, 5, 6, 8, 9, 11, 13, 15, 18, 20, 23, 25, 27),
    6: (6, 8, 9, 11, 13, 16, 19, 22, 25, 29, 32, 36, 40),
    7: (10, 12, 15, 18, 21, 25, 30, 35, 40, 46, 52, 57, 63),
    8: (14, 18, 22, 27, 33, 39, 46, 54, 63, 72, 81, 89, 97),
    9: (25, 30, 36, 43, 52, 62, 74, 87, 100, 115, 130, 140, 155),
    10: (40, 48, 58, 70, 84, 100, 120, 140, 160, 185, 210, 230, 250),
    11: (60, 75, 90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400),
}
# ISO 2768-1:1989 table 1: permissible deviations (±mm) for linear sizes; None = not given for that class
GT_RANGES = (3, 6, 30, 120, 400, 1000, 2000, 4000)                     # upper ends; the first starts at 0.5
GT = {
    "f": (0.05, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, None),
    "m": (0.1, 0.1, 0.2, 0.3, 0.5, 0.8, 1.2, 2.0),
    "c": (0.2, 0.3, 0.5, 0.8, 1.2, 2.0, 3.0, 4.0),
    "v": (None, 0.5, 1.0, 1.5, 2.5, 4.0, 6.0, 8.0),
}
_FIT = re.compile(r"^([Hh])(\d{1,2})$")
_GENERAL = re.compile(r"^ISO\s*2768-?([fmcv])[a-z]?$", re.I)


class CharError(ValueError):
    pass


def it_um(size: float, grade: int) -> float | None:
    """ISO 286-1 standard tolerance in micrometres; None outside IT5-IT11 or 0-500 mm."""
    if grade not in IT or not 0 < size <= IT_RANGES[-1]:
        return None
    for i, top in enumerate(IT_RANGES):
        if size <= top:
            return float(IT[grade][i])
    return None


def fit_limits(size: float, fit: str) -> tuple[float, float] | None:
    """H (hole, lower deviation 0) or h (shaft, upper deviation 0) with an IT grade: the limits in mm."""
    m = _FIT.match(fit.strip())
    if not m:
        return None
    t = it_um(size, int(m.group(2)))
    if t is None:
        return None
    t /= 1000
    return (size, size + t) if m.group(1) == "H" else (size - t, size)


def general_deviation(size: float, general: str | None) -> float | None:
    """± of ISO 2768-1 for a linear size, from the title block's general tolerance (e.g. "ISO 2768-m")."""
    m = _GENERAL.match((general or "").strip())
    if not m or not 0.5 <= abs(size) <= GT_RANGES[-1]:
        return None
    for i, top in enumerate(GT_RANGES):
        if abs(size) <= top:
            return GT[m.group(1).lower()][i]
    return None


def _num(v) -> float | None:
    if v is None or v == "" or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if math.isnan(v) else float(v)
    try:
        return float(str(v).strip().replace("−", "-").replace(",", "."))
    except ValueError:
        return None


def _r(x: float) -> float:
    return round(x, 6)


def limits(c: dict, general: str | None = None) -> dict:  # noqa: PLR0911 - one return a way of giving limits
    """Lower and upper limit of one characteristic and how they were found; unknown with the reason otherwise.

    Order: limits given; deviations; a fit; a geometric tolerance or roughness (0 to the value); the general
    tolerance for a size without its own tolerance."""
    kind, nominal = c.get("kind"), _num(c.get("nominal"))
    lsl, usl = _num(c.get("lsl")), _num(c.get("usl"))
    if lsl is not None or usl is not None:
        return {"lsl": lsl, "usl": usl, "basis": "limits"}
    up, lo = _num(c.get("upper_dev")), _num(c.get("lower_dev"))
    if nominal is not None and (up is not None or lo is not None):
        return {"lsl": _r(nominal + (lo or 0.0)), "usl": _r(nominal + (up or 0.0)), "basis": "deviations"}
    fit = str(c.get("fit") or "").strip()
    if fit:
        if nominal is None:
            return {"lsl": None, "usl": None, "basis": "unknown", "reason": say("a fit needs the nominal size")}
        got = fit_limits(nominal, fit)
        if got is None:
            return {"lsl": None, "usl": None, "basis": "unknown",
                    "reason": say("fit {fit} is not worked out here (H or h, IT5 to IT11, up to 500 mm): give the "
                                  "limits", fit=fit)}
        return {"lsl": _r(got[0]), "usl": _r(got[1]), "basis": f"ISO 286 {fit}"}
    tol = _num(c.get("tolerance"))
    if kind in GEOMETRIC or kind == "roughness":
        if tol is None:
            return {"lsl": None, "usl": None, "basis": "unknown", "reason": say("no tolerance value")}
        return {"lsl": 0.0, "usl": tol, "basis": "zone"}
    if kind in SIZE and kind != "angle" and nominal is not None:
        d = general_deviation(nominal, general)
        if d is not None:
            return {"lsl": _r(nominal - d), "usl": _r(nominal + d), "basis": f"general {general}"}
        why = say("no tolerance on the drawing and no general tolerance in the title block") if not general else \
            say("no tolerance on the drawing; {general} does not give one for this size", general=general)
        return {"lsl": None, "usl": None, "basis": "unknown", "reason": why}
    if kind in ("thread", "note"):
        return {"lsl": None, "usl": None, "basis": "attribute"}
    return {"lsl": None, "usl": None, "basis": "unknown", "reason": say("no tolerance")}


def check(doc) -> tuple[dict, list[str]]:  # noqa: PLR0912 - one rule a branch
    """A list as stored: fields checked, limits worked out per characteristic. Returns (list, errors)."""
    errs: list[str] = []
    if not isinstance(doc, dict):
        return {}, [say("a characteristic list is a JSON object")]
    if doc.get("format", FORMAT) != FORMAT:
        errs.append(say("format {f} is not {want}", f=doc.get("format"), want=FORMAT))
    part = doc.get("part") or {}
    out_part = {k: str(part.get(k) or "").strip()[:140] for k in ("code", "name", "drawing_no", "drawing_rev",
                                                                  "general_tolerance", "material")}
    if not out_part["code"]:
        errs.append(say("which part is it for (part code)?"))
    if out_part["general_tolerance"] and not _GENERAL.match(out_part["general_tolerance"]):
        errs.append(say("general tolerance {g}: write it as ISO 2768-f, -m, -c or -v",
                        g=out_part["general_tolerance"]))
    chars = doc.get("characteristics")
    if not isinstance(chars, list) or not chars:
        return {"format": FORMAT, "part": out_part, "characteristics": []}, \
            [*errs, say("a list has at least one characteristic")]
    seen: set[str] = set()
    out = []
    for i, c in enumerate(chars, 1):
        if not isinstance(c, dict):
            errs.append(say("characteristic {i} is not described", i=i))
            continue
        no = str(c.get("no") or "").strip()[:20]
        x = {"no": no, "kind": str(c.get("kind") or "").strip().lower(),
             "description": str(c.get("description") or "").strip()[:300],
             "unit": str(c.get("unit") or ("" if c.get("kind") in ("thread", "note") else "mm")).strip()[:10],
             "criticality": str(c.get("criticality") or "").strip().lower() or None,
             "source": str(c.get("source") or "drawing").strip().lower()}
        for k in ("nominal", "upper_dev", "lower_dev", "lsl", "usl", "tolerance"):
            if c.get(k) not in (None, ""):
                v = _num(c.get(k))
                if v is None:
                    errs.append(say("{no}: {k} is not a number", no=no or i, k=k))
                x[k] = v
        for k in ("fit", "datums", "zone", "view", "method", "note"):
            if c.get(k):
                x[k] = c[k] if k == "datums" and isinstance(c[k], list) else str(c[k]).strip()[:200]
        if not no:
            errs.append(say("characteristic {i} needs a number (its balloon)", i=i))
        elif no.lower() in seen:
            errs.append(say("characteristic {no} twice", no=no))
        seen.add(no.lower())
        if x["kind"] not in KINDS:
            errs.append(say("{no}: kind {k} is not one of the characteristic kinds", no=no or i, k=x["kind"] or "?"))
        if x["criticality"] and x["criticality"] not in CRITICALITY:
            errs.append(say("{no}: criticality is minor, major, critical or key", no=no or i))
        if x["source"] not in SOURCES:
            errs.append(say("{no}: source is drawing, ai_unchecked or manual", no=no or i))
        lim = limits(x, out_part["general_tolerance"] or None)
        if lim["lsl"] is not None and lim["usl"] is not None and lim["lsl"] > lim["usl"]:
            errs.append(say("{no}: the lower limit is above the upper limit", no=no or i))
        x["limits"] = lim
        out.append(x)
    return {"format": FORMAT, "part": out_part, "characteristics": out}, errs


def unknown(doc: dict) -> list[dict]:
    """The characteristics whose limits are unknown, with the reason (to fix before an inspection uses them)."""
    return [{"no": c["no"], "reason": c["limits"].get("reason", "")} for c in doc.get("characteristics", [])
            if c["limits"]["basis"] == "unknown"]


def judge(c: dict, value) -> str:
    """pass / fail / unknown for one reading against a stored characteristic; a missing value or limit is unknown."""
    v = _num(value)
    lim = c.get("limits") or {}
    lo, hi = lim.get("lsl"), lim.get("usl")
    if v is None or lim.get("basis") in (None, "unknown", "attribute") or (lo is None and hi is None):
        return "unknown"
    if (lo is not None and v < lo - 1e-12) or (hi is not None and v > hi + 1e-12):
        return "fail"
    return "pass"


# what a characteristic requires; a change in any of these needs it inspected again (ADR-0038 §1.9)
REQUIREMENT = ("kind", "nominal", "unit", "datums")


def _requirement(c: dict) -> dict:
    out = {k: c.get(k) for k in REQUIREMENT}
    out["lsl"], out["usl"] = c["limits"].get("lsl"), c["limits"].get("usl")
    out["basis"] = "unknown" if c["limits"]["basis"] == "unknown" else "known"
    return out


def diff(old: dict, new: dict) -> dict:
    """Two lists of the same part (checked, with limits), characteristic by characteristic, matched by number:
    added, removed, changed (what it requires: kind, nominal, limits, unit, datums) and only reworded."""
    a = {c["no"]: c for c in old.get("characteristics", [])}
    b = {c["no"]: c for c in new.get("characteristics", [])}
    changed, reworded = [], []
    for no in [n for n in b if n in a]:
        ra, rb = _requirement(a[no]), _requirement(b[no])
        fields = [k for k in ra if ra[k] != rb[k]]
        if fields:
            changed.append({"no": no, "fields": fields, "before": ra, "after": rb})
        elif any(a[no].get(k) != b[no].get(k) for k in ("description", "criticality")):
            reworded.append(no)
    return {"added": [n for n in b if n not in a], "removed": [n for n in a if n not in b], "changed": changed,
            "reworded": reworded, "same": sum(1 for n in b if n in a) - len(changed) - len(reworded)}


def to_inspect_again(d: dict) -> list[str]:
    """The characteristics a delta first article covers: added and changed ones."""
    return d["added"] + [c["no"] for c in d["changed"]]
