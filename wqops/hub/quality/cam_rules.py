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
