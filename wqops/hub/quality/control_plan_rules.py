"""Control plan rules, ADR-0042 step 42d: what a row must say before the plan can be approved, the fingerprint, and
how many checks a row asks for given what was made - plain arithmetic the person can redo by hand.

How often (``freq_kind``):

- ``pieces``  every ``freq_n`` pieces: one check per started block, ceil(pieces / N)
- ``hours``   every ``freq_n`` hours of running: ceil(hours / N)
- ``shift``   once a shift: the number of shifts that ran
- ``lot``     once a lot: 1 for a lot
- ``setup``   first piece after each setup: the number of setups
- ``all``     every piece (100 %): as many checks as pieces, one piece each

Each check takes ``sample_size`` pieces (``all``: 1). When the number a row needs (pieces, hours, shifts, setups) is
not known, the checks due are unknown, not zero.

Plain code: no AI, no network, no database (tests/test_isolation.py).
"""

from __future__ import annotations

import hashlib
import json
import math

from wqops.i18n import say

FREQ = ("pieces", "hours", "shift", "lot", "setup", "all")
SPECIAL = ("", "CC", "SC")
CHAR_KINDS = ("product", "process")
PHASES = ("prototype", "pre_launch", "production")
ROW_KEYS = ("seq", "op_code", "op_name", "machine", "char_no", "char_kind", "characteristic", "special", "spec",
            "method", "gauge", "sample_size", "freq_kind", "freq_n", "record", "reaction", "fmea_seqs")
PLAN_KEYS = ("name", "version", "title", "item_code", "phase", "flow_chart", "fmea", "spec_id")


def freq_text(row: dict) -> str:
    """How often, in words."""
    k, n = row.get("freq_kind"), row.get("freq_n")
    if k is None:
        return ""
    n_txt = _num(n) if n is not None else None
    return {"pieces": say("every {n} pieces", n=n_txt), "hours": say("every {n} h", n=n_txt),
            "shift": say("once a shift"), "lot": say("once a lot"), "setup": say("first piece after each setup"),
            "all": say("every piece (100 %)")}[k]


def _num(x):
    f = float(x)
    return int(f) if f.is_integer() else f


def to_approve(rows: list[dict]) -> list[str]:
    """What still stands between the draft and approval."""
    out = []
    if not rows:
        out.append(say("at least one row"))
    for r in rows:
        n = f"{r.get('op_code') or '?'} {r.get('characteristic') or r['seq']}"
        missing = [say(w) for k, w in (("op_code", "operation number"), ("characteristic", "characteristic"),
                                      ("spec", "specification"), ("method", "method"),
                                      ("reaction", "reaction plan")) if not str(r.get(k) or "").strip()]
        if r.get("freq_kind") != "all" and not r.get("sample_size"):
            missing.append(say("sample size"))
        if not r.get("freq_kind"):
            missing.append(say("frequency"))
        if missing:
            out.append(say("row {row}: {what}", row=n, what=", ".join(missing)))
    return out


def fingerprint(plan: dict, rows: list[dict]) -> str:
    body = {"plan": {k: plan.get(k) for k in PLAN_KEYS},
            "rows": [{k: r.get(k) for k in ROW_KEYS} for r in sorted(rows, key=lambda x: x["seq"])]}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def due(row: dict, *, pieces=None, hours=None, shifts=None, setups=None, lots: int = 1) -> dict:
    """Checks and pieces to check that ``row`` asks for. ``checks`` and ``samples`` are None (unknown) when what the
    frequency counts is not known; ``why`` then says what is missing."""
    k = row.get("freq_kind")
    n = float(row["freq_n"]) if row.get("freq_n") is not None else None
    size = int(row.get("sample_size") or 1)
    checks, why = None, ""
    if k == "pieces":
        checks, why = (math.ceil(float(pieces) / n), "") if pieces is not None else (None, say("pieces made unknown"))
    elif k == "hours":
        checks, why = (math.ceil(float(hours) / n), "") if hours is not None else (None, say("running time unknown"))
    elif k == "shift":
        checks, why = (int(shifts), "") if shifts is not None else (None, say("shifts unknown"))
    elif k == "setup":
        checks, why = (int(setups), "") if setups is not None else (None, say("setups unknown"))
    elif k == "lot":
        checks = int(lots)
    elif k == "all":
        checks, why = (math.ceil(float(pieces)), "") if pieces is not None else (None, say("pieces made unknown"))
        size = 1
    else:
        why = say("no frequency")
    return {"checks": checks, "samples": None if checks is None else checks * size, "why": why}


def frequency_changes(old: list[dict], new: list[dict]) -> list[dict]:
    """Rows whose sample size or frequency differ between two versions, matched by operation and characteristic
    (for the 8D write-back check)."""
    def key(r):
        return (str(r.get("op_code") or "").strip(), str(r.get("characteristic") or "").strip().lower())

    was = {key(r): r for r in old}
    out = []
    for r in new:
        o = was.get(key(r))
        before = None if o is None else (o.get("sample_size"), o.get("freq_kind"),
                                         None if o.get("freq_n") is None else float(o["freq_n"]))
        after = (r.get("sample_size"), r.get("freq_kind"), None if r.get("freq_n") is None else float(r["freq_n"]))
        if before != after:
            out.append({"op_code": key(r)[0], "characteristic": r.get("characteristic"),
                        "was": None if o is None else f"{o.get('sample_size') or ''} / {freq_text(o)}",
                        "now": f"{r.get('sample_size') or ''} / {freq_text(r)}"})
    return out
