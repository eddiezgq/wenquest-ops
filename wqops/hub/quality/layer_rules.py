"""Inspecting a lot in layers (ADR-0058): shipping cartons, inner bags, single pieces and pieces taken apart, each with
its own sample, and defects counted by severity. What is wrong with a plan's layers, reading "1-15, 20", judging the
lot and the share of units with each defect.

Plain code: no AI, no network, no database (tests/test_isolation.py). The layers, the severities and the numbers
allowed are the company's configuration data.
"""

from __future__ import annotations

import re

from wqops.hub.quality import sampling as S
from wqops.i18n import say

HOW = ("table", "fixed", "ask")
SEVERITIES = ("critical", "major", "minor")                       # worst first
WORDS = {"critical": "defect::critical", "major": "defect::major", "minor": "defect::minor"}
ACCEPT = {"critical": 0, "major": 0, "minor": 0}
MAX_N = 5000


def _whole(v, low: int) -> bool:
    return type(v) is int and low <= v <= 10**9


def check_layers(layers, accept) -> list[str]:
    if not isinstance(layers, list) or not layers:
        return [say("a plan in layers has at least one layer")]
    errs, seen = [], set()
    for i, x in enumerate(layers, start=1):
        name = str(x.get("name") or "").strip() if isinstance(x, dict) else ""
        if not name:
            errs.append(say("layer {i} needs a name", i=i))
            continue
        if name.lower() in seen:
            errs.append(say("layer {name} twice", name=repr(name)))
        seen.add(name.lower())
        if x.get("how") not in HOW:
            errs.append(say("{name}: its sample comes from the sampling table, is a fixed number, or is set when the "
                            "lot arrives", name=name))
        elif x["how"] == "fixed" and not (_whole(x.get("n"), 1) and x["n"] <= MAX_N):
            errs.append(say("{name}: give the fixed number, 1 to {max}", name=name, max=MAX_N))
        aql = x.get("aql")
        if aql is not None and (isinstance(aql, bool) or not isinstance(aql, (int, float)) or not 0 < aql <= 1000):
            errs.append(say("the AQL is a number above 0"))
    if not isinstance(accept, dict) or set(accept) != set(SEVERITIES):
        return [*errs, say("say how many units with a critical, a major and a minor defect are allowed")]
    for s in SEVERITIES:
        if not (_whole(accept[s], 0) or (s == "minor" and accept[s] == "table")):
            errs.append(say("the number allowed is a whole number, 0 or more"))
            break
    return errs


def check_chars(chars: list[dict], layers: list[dict]) -> list[str]:
    """Every characteristic is on one of the layers, with a severity; its known defects have theirs."""
    errs, names = [], {x["name"] for x in layers}
    for c in chars:
        if c.get("layer") not in names:
            errs.append(say("{name}: say on which layer it is checked", name=c["name"]))
        if c.get("severity") not in SEVERITIES:
            errs.append(say("{name}: say whether failing it is critical, major or minor", name=c["name"]))
        seen = set()
        for d in c.get("defects") or []:
            if not d["name"] or d["severity"] not in SEVERITIES:
                errs.append(say("{name}: each defect has a name and a severity", name=c["name"]))
            elif d["name"].lower() in seen:
                errs.append(say("{name}: defect {defect} twice", name=c["name"], defect=repr(d["name"])))
            seen.add(d["name"].lower())
    used = {c.get("layer") for c in chars}
    return errs + [say("layer {name} has nothing to check", name=repr(x["name"])) for x in layers
                   if x["name"] not in used]


def units(text, n: int) -> list[int]:
    """The units "1-15, 20" names, each once, from 1 to n."""
    parts = [p for p in re.split(r"[,，、;；\s]+", re.sub(r"\s*[-–—~]\s*", "-", str(text or "").strip())) if p]
    if not parts:
        raise S.SamplingError(say("say which units, for example 1-15, 20"))
    out = set()
    for p in parts:
        m = re.fullmatch(r"(\d{1,6})(?:-(\d{1,6}))?", p)
        a, b = (int(m[1]), int(m[2] or m[1])) if m else (0, 0)
        if not 1 <= a <= b:
            raise S.SamplingError(say("{part} is not a unit or a range of units, such as 1-15", part=repr(p)))
        if b > n:
            raise S.SamplingError(say("{part}: this layer has units 1 to {n}", part=p, n=n))
        out.update(range(a, b + 1))
    return sorted(out)


def allowed(accept: dict, layer: dict) -> dict[str, int]:
    """How many units may fail, by severity. The table's Ac belongs to the table's sample: with a smaller one, 0."""
    ac = layer["table_ac"] if layer.get("table_ac") is not None and layer["n"] >= (layer["planned_n"] or 0) else 0
    return {s: ac if accept[s] == "table" else accept[s] for s in SEVERITIES}


def judge(plan: dict, layers: list[dict], defects: list[dict], readings: list[dict], skipped=()) -> dict:
    """The lot, from every layer. ``layers``: {no, name, n, planned_n, table_ac, checked}; ``defects``: {layer_no,
    sample, severity}; ``readings`` of measured characteristics. A unit counts once per severity. A layer nobody says
    is checked, or a reading not entered, is an error: never a pass."""
    chars = [c for c in plan["characteristics"] if c["name"] not in skipped]
    got = {(r["sample"], r["characteristic"]): r.get("value") for r in readings}
    out, bad_any, accept = [], 0, True
    for y in sorted(layers, key=lambda x: x["no"]):
        mine = [c for c in chars if c["layer"] == y["name"]]
        if not y["n"]:
            raise S.SamplingError(say("{layer}: say how many were sampled", layer=y["name"]))
        bad = {s: set() for s in SEVERITIES}
        missing = []
        for c in mine:
            if c["kind"] != "measured":
                continue
            for i in range(1, y["n"] + 1):
                ok = S.conforms(c, got.get((i, c["name"])))
                if ok is None:
                    missing.append(say("sample {sample}, {characteristic}", sample=i, characteristic=c["name"]))
                elif not ok:
                    bad[c["severity"]].add(i)
        if missing:
            raise S.SamplingError(say("{layer}: {missing} readings not entered yet, first: {first}", layer=y["name"],
                                      missing=len(missing), first=missing[0]))
        if not y["checked"]:
            raise S.SamplingError(say("{layer}: nobody has said yet that all {n} were checked", layer=y["name"],
                                      n=y["n"]))
        for d in defects:
            if d["layer_no"] == y["no"]:
                bad[d["severity"]].add(d["sample"])
        ac = allowed(plan["accept"], y)
        res = {s: {"failed": len(bad[s]), "allowed": ac[s]} for s in SEVERITIES}
        any_bad = len(set().union(*bad.values()))
        bad_any += any_bad
        ok = all(r["failed"] <= r["allowed"] for r in res.values())
        accept = accept and ok
        out.append({"no": y["no"], "name": y["name"], "n": y["n"], "failed": any_bad, "by": res, "ok": ok})
    return {"result": "accept" if accept else "reject", "defectives": bad_any, "layers": out}


def rates(plan: dict, layers: list[dict], defects: list[dict], readings: list[dict]) -> list[dict]:
    """Units with each defect out of the units looked at, by layer: what a nonconformance report states."""
    chars, out = {c["name"]: c for c in plan["characteristics"]}, {}
    at = {y["name"]: y for y in layers}
    by_no = {y["no"]: y for y in layers}
    for d in defects:
        y = by_no[d["layer_no"]]
        k = (y["no"], d["characteristic"], d["defect"], d["severity"])
        out.setdefault(k, set()).add(d["sample"])
    for r in readings:
        c = chars.get(r["characteristic"])
        if c and c["kind"] == "measured" and S.conforms(c, r.get("value")) is False:
            y = at[c["layer"]]
            if r["sample"] <= (y["n"] or 0):
                out.setdefault((y["no"], c["name"], "", c["severity"]), set()).add(r["sample"])
    rows = [{"layer_no": k[0], "layer": by_no[k[0]]["name"], "characteristic": k[1], "defect": k[2], "severity": k[3],
             "failed": len(v), "n": by_no[k[0]]["n"], "percent": round(100 * len(v) / by_no[k[0]]["n"], 1),
             "units": sorted(v)} for k, v in out.items()]
    return sorted(rows, key=lambda r: (r["layer_no"], SEVERITIES.index(r["severity"]), -r["failed"], r["defect"]))
