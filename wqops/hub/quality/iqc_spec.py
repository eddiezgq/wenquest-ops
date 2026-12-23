"""An inspection plan drafted from the product's specification (ADR-0060): which chapters, and the checks every value
passes before it is put in the draft. The model proposes (iqc_spec_ai.py); here a quote must stand in the document, and
a limit must be a number of the quotes or their nominal and tolerance. Other items of the product take their numbers
from the same column of the same table, by code.

Plain code: no AI, no network (tests/test_isolation.py)."""

from __future__ import annotations

import re
from decimal import Decimal

from wqops.hub.docs import access as ACC
from wqops.hub.docs import sets as SETS
from wqops.hub.quality import layer_rules as LR
from wqops.i18n import say

USUAL = re.compile(r"test|inspect|dimension|drawing|sampling|检验|测试|尺寸|图", re.I)
NUM = re.compile(r"(?<![\w.])[-−]?\d+(?:[.,]\d+)?(?![\w]|\.\d)")
MAX_TEXT = 110_000


class SpecError(ValueError):
    pass


def chapters(conn, user: dict, item_code: str) -> dict:
    """The product specification this item belongs to: its chapters in effect that this person may open."""
    s = next((x for x in SETS.sets(conn) if item_code in x["items"]), None)
    if s is None:
        raise SpecError(say("no specification in the document library names item {item}", item=item_code or "?"))
    rules = ACC.rules(conn)
    ids = [c["id"] for c in s["chapters"] if c["status"] == "effective"]
    docs = {d["id"]: d for d in conn.execute("select * from documents where id = any(%s)", (ids,)).fetchall()
            if ACC.may_open(conn, user, d, rules)}
    out = [{"id": c["id"], "number": c["number"], "revision": c["revision"],
            "title": c["cover_chapter"] or c["title"],
            "usual": bool(USUAL.search(c["cover_chapter"] or c["title"] or ""))}
           for c in s["chapters"] if c["id"] in docs]
    if not out:
        raise SpecError(say("the specification of {item} has no chapter in effect yet", item=item_code))
    return {"set": s["key"], "family": s["family"], "supplier": s["supplier"], "items": s["items"], "chapters": out}


def flat(text: str) -> str:
    """The text as the model reads it: one space between words, no empty lines, no table of contents dots."""
    lines = (re.sub(r"\s+", " ", re.sub(r"\.{4,}", " ", x)).strip() for x in (text or "").splitlines())
    return "\n".join(x for x in lines if x)


def texts(conn, spec: dict, ids) -> list[dict]:
    chosen = [c for c in spec["chapters"] if c["id"] in ids] if ids else [c for c in spec["chapters"] if c["usual"]]
    if not chosen:
        raise SpecError(say("choose the chapters to read"))
    out = []
    for c in chosen:
        r = conn.execute("select body from doc_text where document_id = %s", (c["id"],)).fetchone()
        body = flat(r["body"] if r else "")
        if not body:
            raise SpecError(say("{number} has no text to read", number=c["number"]))
        out.append({**c, "text": body})
    if sum(len(x["text"]) for x in out) > MAX_TEXT:
        raise SpecError(say("that is too much text at once: choose fewer chapters"))
    return out


# ---------------------------------------------------------------- checking what the model says

def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").replace("−", "-")).strip().lower()


def numbers(s: str) -> list[Decimal]:
    return [Decimal(x.replace("−", "-").replace(",", ".")) for x in NUM.findall(str(s or ""))]


def _dec(v) -> Decimal | None:
    return Decimal(str(v)) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def find(docs: list[dict], quote: str) -> dict | None:
    """The document the quote stands in, whatever its line breaks; a few letters are no quote."""
    q = _norm(quote)
    return next((d for d in docs if q in _norm(d["text"])), None) if len(q) >= 8 else None


def _codes(items) -> re.Pattern:
    names = "|".join(re.escape(i) for i in sorted(items, key=len, reverse=True))
    return re.compile(rf"(?<![\w.-])(?:{names})(?![\w-])", re.I)


def rows_of(doc: dict, item_code: str, items: list[str]) -> list[tuple[str, list[Decimal]]]:
    """The lines of a table that name the item, with their numbers other than item numbers (a list of items is no
    table)."""
    mine, every, out = _codes([item_code]), _codes({item_code, *items}), []
    for x in doc["text"].splitlines():
        if mine.search(x) and len(ns := numbers(every.sub(" ", x))) >= 2:
            out.append((x, ns))
    return out


def limits(docs: list[dict], item_code: str, items: list[str], m: dict) -> dict:
    """Check a measured characteristic: ``m`` has nominal, minus, plus or lsl, usl, and its quotes. Returns the limits
    that hold, where they stand, and what is wrong."""
    quotes = [str(q) for q in (m.get("quote"), m.get("tolerance_quote")) if q]
    where = [find(docs, q) for q in quotes]
    out = {"lsl": None, "usl": None, "table": None, "problem": None}
    if not quotes or None in where:
        out["problem"] = say("the words given for it are not in the specification")
        return out
    said = {n for q in quotes for n in numbers(q)}
    nominal, minus, plus = (_dec(m.get(k)) for k in ("nominal", "minus", "plus"))
    if nominal is not None:
        table = None
        rows = rows_of(where[0], item_code, items)
        others = any(rows_of(where[0], i, items) for i in items if i != item_code)
        # a number of a table by item stands in this item's row
        if rows and others:
            if not any(nominal in ns for _, ns in rows):
                out["problem"] = say("{value} is not in the row of {item}", value=str(nominal), item=item_code)
                return out
            table = {"document_id": where[0]["id"], "nominal": float(nominal)}
        elif nominal not in said:
            out["problem"] = say("{value} is not in the words given", value=str(nominal))
            return out
        if (minus is None and plus is None) or any(t is not None and abs(t) not in {abs(n) for n in said}
                                                   for t in (minus, plus)):
            out["problem"] = say("the specification gives no tolerance for it here")
            return out
        out["table"] = table
        out["lsl"] = float(nominal - abs(minus)) if minus is not None else None
        out["usl"] = float(nominal + abs(plus)) if plus is not None else None
        return out
    lo, hi = _dec(m.get("lsl")), _dec(m.get("usl"))
    if lo is None and hi is None:
        out["problem"] = say("the specification gives no limit for it here")
    elif any(v is not None and v not in said for v in (lo, hi)):
        out["problem"] = say("the limits are not in the words given")
    else:
        out["lsl"], out["usl"] = (float(v) if v is not None else None for v in (lo, hi))
    return out


def same_column(doc: dict, item_code: str, other: str, value: float, items: list[str]) -> Decimal | None:
    """The number ``other`` has where ``item_code`` has ``value``: the same table, with as many numbers in the row, and
    the same column. None when that is not certain."""
    got = set()
    for mine, ns in rows_of(doc, item_code, items):
        at = [i for i, n in enumerate(ns) if n == Decimal(str(value))]
        for theirs, no in rows_of(doc, other, items):
            if at and len(no) == len(ns) and _near(doc, mine, theirs):
                got |= {no[i] for i in at}
    return got.pop() if len(got) == 1 else None


def _near(doc: dict, a: str, b: str) -> bool:
    lines = doc["text"].splitlines()
    return any(abs(i - j) <= 40 for i, x in enumerate(lines) if x == a for j, y in enumerate(lines) if y == b)


def build(docs: list[dict], item_code: str, items: list[str], raw: dict) -> dict:
    """The model's proposal as a draft plan: layers, characteristics, and for each where it comes from."""
    layers, chars, src = [], [], {}
    for x in raw.get("layers") or []:
        name = str(x.get("name") or "").strip()[:100] if isinstance(x, dict) else ""
        if not name or name.lower() in {y["name"].lower() for y in layers}:
            continue
        n, how = x.get("n"), x.get("how") if x.get("how") in LR.HOW else "ask"
        if how == "fixed" and not (type(n) is int and n > 0 and find(docs, x.get("quote")) and
                                   Decimal(n) in numbers(x["quote"])):
            how = "ask"                                    # a number nobody wrote down is not a sample size
        layers.append({"name": name, "how": how, "n": n if how == "fixed" else None, "aql": None})
    for c in raw.get("characteristics") or []:
        name = str(c.get("name") or "").strip()[:100] if isinstance(c, dict) else ""
        if not name or name.lower() in {y["name"].lower() for y in chars}:
            continue
        kind = c.get("kind") if c.get("kind") in ("measured", "attribute") else "attribute"
        doc = find(docs, c.get("quote"))
        said = str(c.get("layer") or "").strip().lower()
        layer = next((y["name"] for y in layers if y["name"].lower() == said), None)
        y = {"name": name, "kind": kind, "unit": str(c.get("unit") or "").strip()[:30] if kind == "measured" else "",
             "method": str(c.get("method") or "").strip()[:300], "lsl": None, "usl": None, "layer": layer,
             "severity": c.get("severity") if c.get("severity") in LR.SEVERITIES else None}
        s = {"quote": str(c.get("quote") or "")[:400], "tolerance_quote": str(c.get("tolerance_quote") or "")[:400],
             "document_id": doc["id"] if doc else None, "number": doc["number"] if doc else None,
             "problem": None if doc else say("the words given for it are not in the specification")}
        if kind == "measured":
            got = limits(docs, item_code, items, c)
            y["lsl"], y["usl"], s["problem"], s["table"] = got["lsl"], got["usl"], got["problem"], got["table"]
            if s["table"]:
                s["minus"], s["plus"] = c.get("minus"), c.get("plus")
        else:
            ds = [{"name": str(d.get("name") or "").strip()[:200], "severity": d.get("severity")}
                  for d in c.get("defects") or [] if isinstance(d, dict) and d.get("severity") in LR.SEVERITIES]
            ds = [d for d in ds if d["name"] and _norm(d["name"]) in " ".join(_norm(t["text"]) for t in docs)]
            if ds:
                y["defects"] = list({d["name"].lower(): d for d in ds}.values())[:40]
        chars.append(y)
        src[name] = s
    if not chars:
        raise SpecError(say("nothing to inspect was found in those chapters"))
    return {"layers": layers, "characteristics": chars,
            "sources": {"docs": [{k: d[k] for k in ("id", "number", "revision")} for d in docs], "chars": src}}


def for_other(docs: list[dict], draft: dict, item_code: str, other: str, items: list[str]) -> dict:
    """The same plan for another item of the product: numbers from its own row; without one, left open."""
    by_id, chars, src = {d["id"]: d for d in docs}, [], {}
    for was in draft["characteristics"]:
        c, s = dict(was), dict(draft["sources"]["chars"][was["name"]])
        if s.get("table"):
            v = same_column(by_id[s["table"]["document_id"]], item_code, other, s["table"]["nominal"], items)
            minus, plus = _dec(s.get("minus")), _dec(s.get("plus"))
            c["lsl"] = float(v - abs(minus)) if v is not None and minus is not None else None
            c["usl"] = float(v + abs(plus)) if v is not None and plus is not None else None
            s["table"] = s["table"] | {"nominal": float(v)} if v is not None else None
            s["quote"] = next((x for x, _ in rows_of(by_id[s["document_id"]], other, items)), "")[:400]
            s["problem"] = None if v is not None else say("its value for {item} could not be read from the table: look "
                                                         "it up", item=other)
        chars.append(c)
        src[c["name"]] = s
    return {"layers": draft["layers"], "characteristics": chars, "sources": draft["sources"] | {"chars": src}}


def outdated(conn, sources: dict | None) -> list[dict]:
    """The specification chapters a plan was drafted from that have another revision in effect now."""
    if not sources:
        return []
    return [{"number": d["number"], "from": d["revision"], "to": r["revision"], "id": r["id"]}
            for d in sources["docs"] for r in conn.execute(
                "select id, revision from documents where number = %s and status = 'effective' and copy_for is null "
                "and id <> %s", (d["number"], d["id"])).fetchall()]
