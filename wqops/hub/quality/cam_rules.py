"""A CAM program's identity and the check at the machine (ADR-0043 43a). Plain code: no AI, no network, no database.

The identity is the SHA-256 of the canonical text, as 问渠 CAM computes it (freecad-ai-parts ADR-0163 §5): UTF-8,
line breaks made ``\\n``, trailing blanks of each line removed, empty lines at the end removed, one ``\\n`` added.
So a file saved with CRLF or with spaces at line ends keeps its identity; changing one F word changes it.
"""

from __future__ import annotations

import hashlib
import re

HEX64 = re.compile(r"^[0-9a-f]{64}$")


def canonical_text(text: str) -> str:
    lines = [ln.rstrip() for ln in str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines) + "\n"


def sha256(text: str) -> str:
    return hashlib.sha256(canonical_text(text).encode("utf-8")).hexdigest()


def is_hash(v) -> bool:
    return isinstance(v, str) and bool(HEX64.match(v))


def check(approved_sha256: str | None, read_sha256: str | None) -> tuple[str, str]:
    """(result, why). No approved version, or nothing read → unknown (not pass); different → fail: do not run."""
    if not approved_sha256:
        return "unknown", "no_approved"
    if not read_sha256:
        return "unknown", "nothing_read"
    if read_sha256 == approved_sha256:
        return "pass", "same"
    return "fail", "differs"


# ---------------------------------------------------------------- 43b: characteristics to operations and tools
# 问渠 CAM knows which step (operation, tool) machines which features; the characteristic list says which features each
# characteristic is on. A characteristic is made by every step that machines one of its features; the last operation
# among them finishes it, and that operation's tools on those features are the ones a drift points to. A
# characteristic with no features, or whose features no step machines, is not tied to any operation: said so, never
# guessed.

OPS_FORMAT = "wqo-cam-operations/1"


def op_order(op: str) -> tuple:
    """Operations by number: 20 before 100; names without a number after them."""
    return (0, int(op), op) if op.isdigit() else (1, 0, op)


def map_chars(operations: list[dict], characteristics: list[dict]) -> list[dict]:
    """``operations``: [{operation, steps: [{step, tool, features}]}] in any order; ``characteristics``:
    [{no, features}]. Per characteristic: the steps that machine it, the finishing operation and its tools, a status:
    ``mapped``, ``no_features`` or ``no_step``."""
    ops = sorted(operations, key=lambda o: op_order(o["operation"]))
    out = []
    for c in characteristics:
        feats = list(dict.fromkeys(c.get("features") or []))
        touches = [{"operation": o["operation"], "step": s.get("step", ""), "tool": s.get("tool", "")}
                   for o in ops for s in o.get("steps", []) if set(feats) & set(s.get("features") or [])]
        row = {"no": c["no"], "features": feats, "touches": touches, "finish": None}
        if not feats:
            row["status"] = "no_features"
        elif not touches:
            row["status"] = "no_step"
        else:
            last = touches[-1]["operation"]
            row["status"] = "mapped"
            row["finish"] = {"operation": last, "tools": list(dict.fromkeys(
                t["tool"] for t in touches if t["operation"] == last and t["tool"]))}
        out.append(row)
    return out


def unused_features(operations: list[dict], characteristics: list[dict]) -> list[str]:
    """Features some step machines that no characteristic is on (fine for roughing; listed for the reader)."""
    used = {f for c in characteristics for f in c.get("features") or []}
    made = [f for o in operations for s in o.get("steps", []) for f in s.get("features") or []]
    return [f for f in dict.fromkeys(made) if f not in used]


# ---------------------------------------------------------------- 43d: judging an on-machine probe reading
def judge_probe(value: float, lsl: float | None, usl: float | None, u_mm: float | None) -> tuple[str, str]:
    """(verdict, why). With the expanded uncertainty U, ISO 14253-1: pass only inside the limits by U, fail only
    outside by U, between → unknown. Without U, the plain limits (said so). A missing limit → unknown."""
    if lsl is None or usl is None:
        return "unknown", "no_limits"
    if u_mm is None:
        return ("pass" if lsl <= value <= usl else "fail"), "no_uncertainty"
    if lsl + u_mm <= value <= usl - u_mm:
        return "pass", "inside_by_u"
    if value < lsl - u_mm or value > usl + u_mm:
        return "fail", "outside_by_u"
    return "unknown", "within_u_of_limit"
