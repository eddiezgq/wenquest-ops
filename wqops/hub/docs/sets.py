"""Specifications written chapter by chapter, seen as one product (ADR-0053): "RS-SS-C01" to "RS-SS-C14" are one set.

The chapter is read from the document number by the company's own shape. The item numbers, the product family, the
supplier and the chapter's name are read from the cover, where a line starts with one of ``LABELS``; what is not there
stays empty, and chapters that name other items than the rest are shown, not corrected. Plain code: no AI, no network.
"""

from __future__ import annotations

import re

from wqops.hub.docs import control as CTL
from wqops.hub.docs import formats as NF
from wqops.i18n import say

LABELS = {"items": r"SKUs?|Item (?:Nos?|Numbers?)|Part (?:Nos?|Numbers?)|货号|料号",
          "family": r"Product Family|产品系列",
          "supplier": r"Manufacturer ?/ ?Supplier|(?:Supplier|Manufacturer)(?=\s*:)|供应商",
          "customer": r"Brand(?:ing)? ?/ ?Customer(?:\(s\)|s)?|Customer(?:\(s\)|s)?|客户", "chapter": r"Chapter|章节",
          "other": r"Title|Document (?:No\.?|Number)|Version(?: Number)?|Revision|Effective Date|Table of Contents|"
                   r"标题|文件编号|版本|生效日期|目录"}
_LINE = re.compile("|".join(rf"(?P<{k}>^\s*(?:{v})\s*[:：.]?(?=\s|$))" for k, v in LABELS.items()), re.IGNORECASE)
_ITEM = re.compile(r"(?<![\w-])(?:[A-Z]{1,6}-?)?\d{3,8}(?:-[A-Z0-9]{1,8})*(?![\w-])")
COVER = 3000
COPY = re.compile(r"(?:^|[\s_(-])redacted(?:\s+copy)?(?:\s+for\s+([^._()]{1,60}))?(?=[\s_).-]|$)", re.IGNORECASE)
SHAPE = re.compile(r"([A-Z0-9@#._/-]*\*)([A-Z._/-]+)(#{1,3})")
SHOWN = ("draft", "in_review", "approved", "effective")


def copy_for(name: str) -> str | None:
    """For whom a shortened copy was made, from the file name; '' when it does not say; None: not a copy."""
    m = COPY.search(name)
    return None if m is None else (m.group(1) or "").strip()


def cover(text: str) -> dict:
    """What the cover says: {items, family, supplier, customer, chapter}."""
    got: dict[str, list[str]] = {}
    at = None
    for line in (text or "")[:COVER].splitlines():
        m = _LINE.match(line)
        if m:
            at = m.lastgroup
            if at in got or (at == "other" and re.match(r"\s*table of contents|\s*目录", line, re.IGNORECASE)):
                at = None                                    # said already: the running header of the next page
                continue
            line = line[m.end():]                            # noqa: PLW2901 - the value after the label
        if at and at != "other" and line.strip():
            got.setdefault(at, []).append(" ".join(line.split()))
    out = {k: " ".join(got.get(k, []))[:200] for k in ("family", "supplier", "customer")}
    out["chapter"] = re.sub(r"^\d{1,3}\s*[:：.-]?\s*", "", " ".join(got.get("chapter", [])))[:200]
    out["items"] = sorted(set(_ITEM.findall(" ".join(got.get("items", [])).upper())))
    return out


def shape(conn) -> str:
    return conn.execute("select shape from doc_set_settings").fetchone()["shape"]


def set_shape(conn, email: str, new: str) -> str:
    new = NF.clean(new)
    if not SHAPE.fullmatch(new):
        raise CTL.ControlError(say("write * for the product and # for the chapter's digits, for example *-C##"))
    conn.execute("update doc_set_settings set shape = %s, set_by = %s, set_at = now()", (new, email))
    return new


def split(number: str, by: str) -> tuple[str, str] | None:
    """The set and the chapter a document number names: "RS-SS-C01" by "*-C##" is ("RS-SS", "01")."""
    head, tail, digits = SHAPE.fullmatch(by).groups()
    m = re.fullmatch(rf"({NF._rx(head)}){re.escape(tail)}(\d{{{len(digits)}}})", NF.clean(number))
    return (m.group(1), m.group(2)) if m else None


def sets(conn) -> list[dict]:
    """Every set with its chapters: the revision in effect, or the one on its way when there is none."""
    by, out = shape(conn), {}
    rows = conn.execute(
        "select d.id, d.number, d.title, d.revision, d.status, d.effective_date, d.copy_for, d.original_name, "
        "left(t.body, %s) as body from documents d left join doc_text t on t.document_id = d.id where "
        "d.number is not null and (d.status = any(%s) or (d.copy_for is not null and d.status = 'confirmed')) "
        "order by (d.status = 'effective') desc, d.id desc", (COVER, list(SHOWN))).fetchall()
    copies = []
    for d in rows:
        key = split(d["number"], by)
        if key is None:
            continue
        if d["copy_for"] is not None:
            copies.append((key, d))
            continue
        s = out.setdefault(key[0], {"key": key[0], "chapters": {}})
        if key[1] in s["chapters"]:                          # one is there: this one is a new revision on its way
            s["chapters"][key[1]]["coming"].append({"id": d["id"], "revision": d["revision"], "status": d["status"]})
            continue
        s["chapters"][key[1]] = {
            "no": key[1], "id": d["id"], "number": d["number"], "revision": d["revision"], "status": d["status"],
            "effective_date": d["effective_date"].isoformat() if d["effective_date"] else None, "title": d["title"],
            **{f"cover_{k}": v for k, v in cover(d["body"] or "").items()}, "coming": [], "copies": []}
    for key, d in reversed(copies):
        ch = out.get(key[0], {"chapters": {}})["chapters"].get(key[1])
        if ch:
            ch["copies"].append({"id": d["id"], "for": d["copy_for"], "revision": d["revision"],
                                 "outdated": bool(ch["status"] == "effective" and d["revision"] != ch["revision"])})
    return sorted((_whole(s) for s in out.values()), key=lambda s: (s["family"] or s["key"]).lower())


def _most(values) -> str:
    v = [x for x in values if x]
    return max(v, key=lambda x: (v.count(x), -v.index(x))) if v else ""


def _whole(s: dict) -> dict:
    ch = [s["chapters"][k] for k in sorted(s["chapters"])]
    items = sorted({i for c in ch for i in c["cover_items"]})
    first = next((c for c in ch if c["cover_items"]), None)
    for c in ch:                                             # against the first chapter that names items
        c["items_differ"] = bool(first and c["cover_items"] and c["cover_items"] != first["cover_items"])
    return {"key": s["key"], "family": _most(c["cover_family"] for c in ch),
            "supplier": _most(c["cover_supplier"] for c in ch), "customer": _most(c["cover_customer"] for c in ch),
            "items": items, "chapters": ch, "in_effect": sum(c["status"] == "effective" for c in ch),
            "differ": sum(c["items_differ"] for c in ch),
            "outdated": sum(x["outdated"] for c in ch for x in c["copies"])}


def of_item(rows: list[dict], q: str) -> list[dict]:
    """The sets an item number belongs to, or whose name, number or supplier holds the words."""
    q = " ".join(q.lower().split())
    exact = [s for s in rows if q.upper() in s["items"]]
    return exact or [s for s in rows if q in f"{s['key']} {s['family']} {s['supplier']} {s['customer']}".lower()
                     or any(q in i.lower() for i in s["items"])]
