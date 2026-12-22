"""A company's own document numbers (ADR-0045): the shapes its numbers take, what kind of document each shape is, and
where the version stands. From them the number, version and type are read from the file name, the title block and the
page footers, and the three places are compared.

A shape is written the way people write it: # is a digit, @ a letter, * any run of letters, digits and dashes.
"####-F##" with the version ".##" reads "0100-F02.03 Periodic review log.pdf" as form 0100-F02, version 03.

Plain code: no AI, no network, no database (tests/test_isolation.py).
"""

from __future__ import annotations

import re
from collections import Counter

from wqops.i18n import say

SHAPE = re.compile(r"[A-Z0-9#@*._/-]{2,60}")
VERSION = re.compile(r"[.\-_ A-Z]{0,8}#{1,3}")
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—−"), "-")
_FOOTER = r"\bpage\s+\d+\s*(?:of|/)\s*\d+[ \t|]*"
_LABEL = re.compile(r"\bdoc(?:ument)?\.?\s*(?:no|number|#)\.?\s*[:#]?[ \t|]*(?=[A-Za-z0-9])", re.IGNORECASE)
_NUMBER = r"([A-Za-z0-9][A-Za-z0-9._/-]{2,40})((?:(?<=-) [A-Za-z0-9._/]+| ?- ?[A-Za-z0-9._/-]+){0,6})"
_VERSION_LABEL = re.compile(r"\b(?:version(?:\s+(?:no|number)\b\.?)?|rev(?:ision)?\.?(?:\s+(?:no|number)\b\.?)?)"
                            r"\s*[:#]?[ \t|]*(\d{1,3})(?![\w.])", re.IGNORECASE)


def _rx(shape: str) -> str:
    out = []
    for run in re.findall(r"#+|@+|\*|[^#@*]+", shape):
        out.append(rf"\d{{{len(run)}}}" if run[0] == "#" else rf"[A-Z]{{{len(run)}}}" if run[0] == "@"
                   else r"[A-Z0-9]+(?:-[A-Z0-9]+)*" if run == "*" else re.escape(run))
    return "".join(out)


def problem(shape: str, version: str, sample: str = "") -> str | None:
    """Why a format cannot be saved, or None."""
    if not SHAPE.fullmatch(shape) or not re.search(r"[#@*]", shape):
        return say("a number is written with # for a digit, @ for a letter and * for the rest, for example ####-F##")
    if shape.replace("*", "") in ("", "-"):
        return say("a number needs something fixed besides *, for example RS-*")
    if version and not VERSION.fullmatch(version):
        return say("the version is written as it follows the number, for example .## or -V##")
    if sample and read(sample, [{"shape": shape, "version": version, "doc_type": "other"}]) is None:
        return say("the example does not fit this format")
    return None


def clean(s: str) -> str:
    return re.sub(r"\s*-\s*", "-", (s or "").translate(_DASHES)).strip().upper()


def _ordered(formats: list[dict]) -> list[dict]:
    """The most exact shape first: ####-F## before ####, and anything before one with *."""
    return sorted(formats, key=lambda f: ("*" in f["shape"], -len(f["shape"])))


def read(name: str, formats: list[dict]) -> dict | None:
    """Number, version and type from the start of a file name, and the words after them: {number, revision, doc_type,
    rest}."""
    plain = re.sub(r"\.[A-Za-z][A-Za-z0-9]{1,4}$", "", name.rsplit("/", 1)[-1]).translate(_DASHES)
    raw = plain
    raw = re.sub(r"\s*-\s*", "-", re.sub(r"_(?=\d)", "-", raw)).strip()
    stem = raw.upper()
    for f in _ordered(formats):
        v = f.get("version") or ""
        ver = re.escape(v).replace(r"\#", "#")
        ver = re.sub(r"#+", lambda m: rf"(\d{{1,{len(m.group(0))}}})", ver)
        if v and (m := re.match(rf"({_rx(f['shape'])}){ver}(?![A-Z0-9])", stem)):
            return {"number": m.group(1), "revision": m.group(2), "doc_type": f["doc_type"],
                    "rest": _as_written(plain, raw[m.end():])}
        if m := re.match(rf"({_rx(f['shape'])})(?![A-Z0-9-])", stem):
            return {"number": m.group(1), "revision": None, "doc_type": f["doc_type"],
                    "rest": _as_written(plain, raw[m.end():])}
    return None


def _as_written(plain: str, rest: str) -> str:
    """The words after the number as the file name has them: spaces around a dash are only taken out of the number."""
    left = sum(c.isalnum() for c in rest)
    for i in range(len(plain), -1, -1):
        if not left:
            return plain[i:]
        left -= plain[i - 1].isalnum()
    return rest


def _said(rx: str, text: str, formats: list[dict]) -> list[str]:
    """The numbers after a label or a page count; written with spaces around the dashes only where that is needed."""
    out = []
    for m in re.finditer(rx + _NUMBER, text, re.IGNORECASE):
        n = clean(m.group(1)).rstrip(".")
        if not kind(n, formats) and m.group(2):
            n = clean(m.group(1) + m.group(2)).rstrip(".")
        if kind(n, formats):
            out.append(n)
    return out


def kind(number: str | None, formats: list[dict]) -> dict | None:
    """The format a number has."""
    n = clean(number or "")
    return next((f for f in _ordered(formats) if re.fullmatch(_rx(f["shape"]), n)), None) if n else None


def marks(name: str, body: str, formats: list[dict]) -> dict:
    """The number as it stands in the file name, in the title block and in the page footers (with how many pages say
    so). Only words shaped like one of the company's numbers count, so reading errors of a scan are left out."""
    out: dict = {}
    if got := read(name, formats):
        out["file"] = got["number"]
        v = version_said(body)                            # the version, only where the two places differ
        if v and (got["revision"] or "").isdigit() and int(v) != int(got["revision"]):
            out["versions"] = {"file": got["revision"], "cover": v}
    m = _LABEL.search(body[:6000].translate(_DASHES))
    if m and (n := _said(_LABEL.pattern, body[m.start():m.start() + 200].translate(_DASHES), formats)):
        out["cover"] = n[0]
    feet = Counter(_said(_FOOTER, body.translate(_DASHES), formats))
    if feet:
        out["footer"] = dict(sorted(feet.items(), key=lambda x: (-x[1], x[0]))[:6])
    return out


def version_said(body: str) -> str | None:
    """The version the title block states."""
    v = _VERSION_LABEL.search(body[:3000])
    return v.group(1) if v else None


_ALIKE = str.maketrans("OQILSB", "001158")                 # letters a scan reads for digits, and back


def _same(other: str, number: str) -> bool:
    """The same number, allowing for a scan's look-alikes (C0L for C01) and for a number cut short at a line break or
    a smudge (RS-ET-CM for RS-ET-CMD-C04)."""
    a, b = other.translate(_ALIKE), number.translate(_ALIKE)
    return a == b or (a.count("-") < b.count("-") and a[:2] == b[:2]) or b.startswith(a)


def agrees(number: str, seen: dict) -> bool:
    """The title block names this number, a scan's look-alikes allowed; cut short there, the footers name it."""
    cover, n = seen.get("cover") or "", number.translate(_ALIKE)
    if cover.translate(_ALIKE) == n:
        return True
    feet = list(seen.get("footer") or {})
    return bool(cover and n.startswith(cover.translate(_ALIKE) + "-") and feet and feet[0].translate(_ALIKE) == n)


def _family(a: str, b: str) -> bool:
    """A form or appendix printed behind the document it belongs to (0100-F01 inside 0100) is no mistake."""
    return a.startswith(b + "-") or b.startswith(a + "-")


def clashes(number: str | None, seen: dict | None, revision: str | None = None) -> list[str]:
    """Where a file says another number than ``number``, or another version than ``revision``."""
    n = clean(number or "")
    if not n or not seen:
        return []
    out = []
    if seen.get("file") and not _same(seen["file"], n):
        out.append(say("the file name says {number}", number=seen["file"]))
    if seen.get("cover") and not _same(seen["cover"], n):
        out.append(say("the title block says {number}", number=seen["cover"]))
    for other, pages in (seen.get("footer") or {}).items():
        if not _same(other, n) and not _family(other, n):
            out.append(say("the footer of {n} pages says {number}", n=pages, number=other) if pages > 1 else
                       say("the footer of one page says {number}", number=other))
    versions = seen.get("versions") or {}
    if versions and (revision or "").isdigit():
        if int(versions["file"]) != int(revision):
            out.append(say("the file name says version {v}", v=versions["file"]))
        if int(versions["cover"]) != int(revision):
            out.append(say("the title block says version {v}", v=versions["cover"]))
    return out
