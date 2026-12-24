"""Evidence proposed from the company's own quality manual (ADR-0066). Many manuals follow the numbering of the
standard and name a procedure in each section. Where the manual in force does, each requirement still without evidence
gets what its section says: the documents it names, and whether the requirement applies, each with the sentence it
rests on. Nothing is linked until a person ticks it and signs.

Plain code: no AI, no network (tests/test_isolation.py)."""

from __future__ import annotations

import datetime as dt
import re

from wqops import i18n as I18N
from wqops.hub.docs import access as ACC
from wqops.hub.quality import records as Q
from wqops.hub.system import qms as QMS
from wqops.hub.system import rules as R
from wqops.i18n import say

HEAD = re.compile(r"(?m)^[ \t]*(\d{1,2}(?:\.\d{1,2}){0,3})\.?[ \t]+([A-Z][^\n]*)$")
LEADER = re.compile(r"\.{4,}")                      # a line of the table of contents
OUT = re.compile(r"\b(?:is|are) (?:excluded|exempt) from (?:this |the )?(?:section|clause|requirement|\d+\.)|"
                 r"\bthis (?:section|clause|requirement) (?:is not applicable|does not apply)\b|"
                 r"^(?:not applicable\b|[^,;.]{0,60}\bdoes not (?:design|manufacture|install|service|sterili[sz]e|"
                 r"rework)\b)", re.I)
KEEPS = re.compile(r"^(?:the )?records\b", re.I)    # "Records are kept per ...": said everywhere, shows little
SHARE = 0.5                                        # of the standard's clauses a manual must have as headings
TYPES = ("procedure", "work_instruction")


def sections(body: str) -> dict[str, str]:
    """{number: text} of a document with numbered headings. When a number stands more than once (a table of exclusions
    before the section itself), the later text comes first."""
    heads = [m for m in HEAD.finditer(body) if not LEADER.search(m[2])]
    out: dict[str, str] = {}
    for i, m in enumerate(heads):
        text = body[m.end():heads[i + 1].start() if i + 1 < len(heads) else len(body)].strip()
        out[m[1]] = "\n".join(x for x in (text, out.get(m[1])) if x)
    return out


def sentences(text: str) -> list[str]:
    """Sentences on one line each, without page breaks and running titles between them."""
    text = re.sub(r"\n\s*\n[^\n]{0,80}\n\s*\n(?:Page \d+ of \d+[^\n]*\n)?", " ", text)
    text = re.sub(r"Page \d+ of \d+[^\n]*", " ", text)
    flat = re.sub(r"[ \t\n\uf0b7•]+", " ", text)
    return [s.strip() for s in re.split(r"(?<=[.;:!?])\s+(?=[A-Z])", flat) if s.strip()]


def under(found: dict[str, str], clauses: list[str]) -> str:
    """What the manual says about these clauses and the parts below them."""
    return "\n".join(t for n, t in found.items() if any(n == c or n.startswith(c + ".") for c in clauses) and t)


def named(text: str, docs: list[dict]) -> list[dict]:
    """The documents a text names by number and title ("1300 Purchasing"), with the sentence. A number alone may be a
    year or a quantity: the first word of the title has to follow it."""
    out, said = [], sentences(text)
    for d in docs:
        first = re.match(r"\w+", d["title"] or "")
        if not d["number"] or not first:
            continue
        rx = re.compile(rf"(?<![\w.-]){re.escape(d['number'])}\s+{re.escape(first[0])}", re.I)
        hit = next((s for s in said if rx.search(s)), None)
        if hit:
            out.append({**d, "quote": hit[:400]})
    return out


def absent(text: str, known: set[str]) -> list[str]:
    """Documents a text names in the same way whose number the library does not have."""
    shapes = {re.sub(r"\d", "9", n) for n in known if re.fullmatch(r"\d{3,6}", n)}
    out = {}
    name = r"((?:[A-Z][\w&/-]+)(?:(?: | and | of | for )[A-Z][\w&/-]+)*)"
    for n, title in re.findall(r"(?<![\w.:-])(?!(?:19|20)\d\d\b)(\d{3,6})\s+" + name, re.sub(r"\s+", " ", text)):
        if n not in known and re.sub(r"\d", "9", n) in shapes:
            out.setdefault(n, f"{n} {title}"[:120])
    return [out[n] for n in sorted(out)]


def manual(conn, user: dict, clauses: set[str]) -> tuple[dict, dict[str, str]] | None:
    """The document in force whose headings follow the standard best, when it has at least half of its clauses."""
    best = None
    for d in conn.execute(
            "select d.*, t.body from documents d join doc_text t on t.document_id = d.id where d.status = 'effective' "
            "and d.copy_for is null and (d.doc_type = any(%s) or d.title ilike '%%manual%%') order by d.id",
            (list(TYPES),)).fetchall():
        found = sections(d["body"])
        n = len(clauses & set(found))
        if n >= SHARE * len(clauses) and (best is None or n > best[2]) and ACC.may_open(conn, user, d):
            best = (d, found, n)
    return best and best[:2]


def suggest(conn, user: dict, standard: str) -> dict:
    row = QMS.enabled(conn, standard)
    if row is None:
        raise QMS.QmsError(say("adopt the standard first"))
    cs = QMS.controls(row["content"])
    at = {k: (c.get("clauses") or {}).get(row["edition"], []) for k, c in cs.items()}
    m = manual(conn, user, {x for v in at.values() for x in v})
    if m is None:
        return {"manual": None, "links": [], "applies": []}
    doc, found = m
    have, said = QMS.evidence(conn, standard), QMS.applicability(conn, standard)
    docs = [dict(r) for r in conn.execute(
        "select id, number, title, revision from documents where status = 'effective' and copy_for is null and "
        "id <> %s and doc_type = any(%s) order by number", (doc["id"], list(TYPES))).fetchall()]
    known = {r["number"] for r in conn.execute("select distinct number from documents where number is not null and "
                                               "status not in ('rejected', 'obsolete')")}
    me = {k: doc[k] for k in ("id", "number", "title", "revision")}
    links, applies = [], []
    for k, c in cs.items():
        text = under(found, at[k])
        lines = [s for s in sentences(text) if len(s) > 20]
        if not lines:
            continue
        out = next((s for s in lines if OUT.search(s)), None) if c.get("may_exclude") else None
        head = {"control": k, "summary": I18N.label(c["summary"]), "clauses": at[k]}
        if c.get("may_exclude") and k not in said:
            applies.append({**head, "applies": out is None, "quote": (out or lines[0])[:400]})
        if out is None and c["rule"] in R.LINKED and not have.get(k):
            gone, more = absent(text, known), named(text, docs)
            only = len(more) == 1 and not gone
            more = [{**d, "tick": only or not KEEPS.match(d["quote"])} for d in more]
            # the manual only points at a procedure that is not here: that is a gap, not evidence
            alone = bool(gone) and not any(d["tick"] for d in more)
            links.append({**head, "missing": gone, "documents": [
                {**me, "quote": lines[0][:400], "manual": True, "tick": not alone}, *more]})
    return {"manual": me, "links": links, "applies": applies}


def accept(conn, user: dict, standard: str, links, applies, password: str, *, today: dt.date,  # noqa: PLR0917
           tz: str = "UTC") -> dict:
    """Link what a person ticked and record what applies, signed once, then check once. Only what is proposed now can
    be ticked; its sentence is kept with it."""
    now = suggest(conn, user, standard)
    can = {(x["control"], d["id"]): d["quote"] for x in now["links"] for d in x["documents"]}
    say_ = {x["control"]: x for x in now["applies"]}
    try:
        ticked = list(dict.fromkeys((str(x["control"]), int(x["document_id"])) for x in links or []))
        declared = list(dict.fromkeys(str(x) for x in applies or []))
    except (TypeError, KeyError, ValueError) as exc:
        raise QMS.QmsError(say("tick what is proposed")) from exc
    if not ticked and not declared:
        raise QMS.QmsError(say("tick what is proposed"))
    if any(x not in can for x in ticked) or any(x not in say_ for x in declared):
        raise QMS.QmsError(say("the proposals changed meanwhile: load them again"))
    Q.check_signer(conn, user, password)
    where = " ".join(x for x in (now["manual"]["number"], now["manual"]["revision"]) if x)
    with conn.transaction():
        for control, doc in ticked:
            QMS.link(conn, user["email"], standard, control, doc, True, today, f"{where}: {can[control, doc]}", tz,
                     check=False)
        for control in declared:
            x = say_[control]
            QMS.declare(conn, user, standard, control, x["applies"], f"{where}: {x['quote']}", password, today, tz,
                        check=False)
        Q._sign(conn, user, say("Evidence from the quality manual confirmed"), "qms",
                QMS.enabled(conn, standard)["id"], say("{n} documents, {m} statements", n=len(ticked), m=len(declared)))
    QMS.evaluate(conn, standard, today, "changed", user["email"], tz=tz)
    return {"linked": len(ticked), "declared": len(declared)}
