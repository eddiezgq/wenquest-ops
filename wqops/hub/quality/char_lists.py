"""Characteristic lists and inspection specifications, step 38a (ADR-0038).

A list arrives from Excel, QIF or WenQuest CAD as a draft; a quality engineer looks it over and accepts it (frozen
from then on; a new drawing revision is a new list). Items an AI read from a PDF stay "ai_unchecked" and a list with
any of them cannot be accepted until a person has checked each one (ADR-0038 §4). An inspection specification says,
per characteristic, the method, gauge, sampling, frequency and how it is recorded; special characteristics (CC / SC)
are marked by a person, never by AI. It is released with the releaser's password, frozen, and changed by a new
version; releasing retires the one before.

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import hashlib
import json

from psycopg.types.json import Jsonb

from wqops.hub.quality import cam_ops as CO
from wqops.hub.quality import char_import as IM
from wqops.hub.quality import char_rules as R
from wqops.hub.quality import records as Q
from wqops.hub.quality import revision_gate as RG
from wqops.i18n import say

SPEC_FIELDS = ("method", "gauge", "sampling", "frequency", "record")
SPECIAL = ("", "CC", "SC")


class CharListError(ValueError):
    pass


def _iso(row: dict | None) -> dict | None:
    if row is None:
        return None
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}


def log(conn, kind: str, ref_id: int, email: str | None, action: str, note: str = "") -> None:  # noqa: PLR0917
    conn.execute("insert into char_log (kind, ref_id, email, action, note) values (%s, %s, %s, %s, %s)",
                 (kind, ref_id, email, action, (note or "")[:2000]))


def history(conn, kind: str, ref_id: int) -> list[dict]:
    return [_iso(r) for r in conn.execute("select at, email, action, note from char_log where kind = %s and "
                                          "ref_id = %s order by id", (kind, ref_id)).fetchall()]


def _fp(body) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                          .encode()).hexdigest()


# ---- lists

def parse(source: str, data: bytes | dict, part: dict | None = None) -> dict:
    """The JSON list from an upload: Excel, QIF, or the JSON itself (WenQuest CAD sends JSON)."""
    try:
        if source == "excel":
            return IM.from_excel(data, part)
        if source == "qif":
            return IM.from_qif(data, part)
        if source in ("json", "wqcad"):
            doc = data if isinstance(data, dict) else json.loads(data)
            if part and isinstance(doc, dict):
                doc.setdefault("part", {})
                for k, v in part.items():
                    if v and not doc["part"].get(k):
                        doc["part"][k] = v
            return doc
    except IM.ImportError_ as exc:
        raise CharListError(str(exc)) from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise CharListError(say("not a readable JSON characteristic list")) from exc
    raise CharListError(say("source is excel, qif, json or wqcad"))


def create(conn, email: str, source: str, data, *, part: dict | None = None, file_name: str = "") -> dict:
    doc, errs = R.check(parse(source, data, part))
    if errs:
        raise CharListError(Q.join(errs[:20], "; ") + (say(" (and {n} more)", n=len(errs) - 20)
                                                      if len(errs) > 20 else ""))
    p = doc["part"]
    with conn.transaction():
        row = conn.execute("insert into char_lists (part_code, drawing_no, drawing_rev, source, file_name, doc, "
                           "created_by) values (%s, %s, %s, %s, %s, %s, %s) returning *",
                           (p["code"], p["drawing_no"], p["drawing_rev"], source, file_name[:200], Jsonb(doc),
                            email)).fetchone()
        log(conn, "list", row["id"], email, "imported",
            say("{n} characteristics from {source}", n=len(doc["characteristics"]), source=source))
    return row


def get(conn, list_id: int) -> dict:
    row = conn.execute("select * from char_lists where id = %s", (list_id,)).fetchone()
    if row is None:
        raise KeyError(list_id)
    return row


def lists(conn, part_code: str | None = None) -> list[dict]:
    rows = conn.execute("select id, part_code, drawing_no, drawing_rev, source, file_name, status, created_by, "
                        "created_at, accepted_by, accepted_at, jsonb_array_length(doc->'characteristics') as n "
                        "from char_lists where %s::text is null or part_code = %s order by part_code, id desc",
                        (part_code, part_code)).fetchall()
    return [_iso(r) for r in rows]


def view(conn, list_id: int) -> dict:
    row = get(conn, list_id)
    return {**_iso(row), "unknown": R.unknown(row["doc"]),
            "unchecked": [c["no"] for c in row["doc"]["characteristics"] if c.get("source") == "ai_unchecked"],
            "history": history(conn, "list", list_id),
            "made_by": CO.by_no(conn, row["part_code"]),
            "specs": [_iso(r) for r in conn.execute("select id, version, status from inspection_specs where "
                                                    "char_list_id = %s order by version", (list_id,)).fetchall()]}


def update(conn, email: str, list_id: int, doc: dict) -> dict:
    """A draft list changed (e.g. criticality set, AI-read items checked); checked again as a whole."""
    old = get(conn, list_id)
    if old["status"] != "draft":
        raise CharListError(say("the list is {status}: import the new drawing revision as a new list",
                                status=Q.word(old["status"])))
    new, errs = R.check(doc)
    if errs:
        raise CharListError(Q.join(errs[:20], "; "))
    p = new["part"]
    with conn.transaction():
        row = conn.execute("update char_lists set doc = %s, part_code = %s, drawing_no = %s, drawing_rev = %s, "
                           "updated_at = now() where id = %s and status = 'draft' and updated_at = %s returning *",
                           (Jsonb(new), p["code"], p["drawing_no"], p["drawing_rev"], list_id,
                            old["updated_at"])).fetchone()
        if row is None:
            raise CharListError(say("the list changed meanwhile: open it again"))
        log(conn, "list", list_id, email, "changed")
    return row


def accept(conn, email: str, list_id: int, seen: str | None = None) -> dict:
    """A person looked the list over: it is the drawing's list from now on (frozen)."""
    row = get(conn, list_id)
    if row["status"] != "draft":
        raise CharListError(say("the list is {status}", status=Q.word(row["status"])))
    unchecked = [c["no"] for c in row["doc"]["characteristics"] if c.get("source") == "ai_unchecked"]
    if unchecked:
        raise CharListError(say("AI read these and no one has checked them yet: {nos}", nos=Q.join(unchecked)))
    with conn.transaction():
        if seen and seen != row["updated_at"].isoformat():
            raise CharListError(say("the list changed since you opened it: look at it again before accepting"))
        if conn.execute("select 1 from char_lists where part_code = %s and drawing_no = %s and drawing_rev = %s "
                        "and status = 'accepted'", (row["part_code"], row["drawing_no"], row["drawing_rev"])
                        ).fetchone():
            raise CharListError(say("{part} drawing {no} revision {rev} already has an accepted list",
                                    part=row["part_code"], no=row["drawing_no"] or "-", rev=row["drawing_rev"] or "-"))
        out = conn.execute("update char_lists set status = 'accepted', accepted_by = %s, accepted_at = now(), "
                           "fingerprint = %s where id = %s and status = 'draft' returning *",
                           (email, _fp(row["doc"]), list_id)).fetchone()
        log(conn, "list", list_id, email, "accepted")
    return out


def discard(conn, email: str, list_id: int) -> dict:
    with conn.transaction():
        row = conn.execute("update char_lists set status = 'discarded' where id = %s and status = 'draft' "
                           "returning *", (list_id,)).fetchone()
        if row is None:
            raise CharListError(say("only a draft list can be discarded"))
        log(conn, "list", list_id, email, "discarded")
    return row


# ---- inspection specifications

def spec(conn, spec_id: int) -> dict:
    row = conn.execute("select * from inspection_specs where id = %s", (spec_id,)).fetchone()
    if row is None:
        raise KeyError(spec_id)
    return row


def specs(conn, part_code: str | None = None) -> list[dict]:
    return [_iso(r) for r in conn.execute(
        "select id, part_code, version, char_list_id, status, created_by, created_at, released_by, released_at "
        "from inspection_specs where %s::text is null or part_code = %s order by part_code, version desc",
        (part_code, part_code)).fetchall()]


def _rows(raw, chars: list[dict]) -> list[dict]:
    if not isinstance(raw, list):
        raise CharListError(say("the specification rows are a list"))
    nos = {c["no"] for c in chars}
    out, seen = [], set()
    for r in raw:
        if not isinstance(r, dict):
            raise CharListError(say("each row is described by its fields"))
        no = str(r.get("no") or "").strip()
        if no not in nos:
            raise CharListError(say("characteristic {no} is not in the list", no=no or "?"))
        if no in seen:
            raise CharListError(say("characteristic {no} twice", no=no))
        seen.add(no)
        x = {"no": no, **{k: str(r.get(k) or "").strip()[:300] for k in SPEC_FIELDS}}
        sp = str(r.get("special") or "").strip().upper()
        if sp not in SPECIAL:
            raise CharListError(say("{no}: special characteristic is CC, SC or empty", no=no))
        x["special"] = sp
        out.append(x)
    order = {c["no"]: i for i, c in enumerate(chars)}
    return sorted(out, key=lambda x: order[x["no"]])


def new_spec(conn, email: str, list_id: int) -> dict:
    """A draft specification for an accepted list: a row per characteristic, its method copied from the list."""
    lst = get(conn, list_id)
    if lst["status"] != "accepted":
        raise CharListError(say("accept the characteristic list first"))
    rows = [{"no": c["no"], "method": c.get("method", ""), "gauge": "", "sampling": "", "frequency": "",
             "record": "", "special": ""} for c in lst["doc"]["characteristics"]]
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"wqo-spec:{lst['part_code']}",))
        if conn.execute("select 1 from inspection_specs where part_code = %s and status = 'draft'",
                        (lst["part_code"],)).fetchone():
            raise CharListError(say("{part} already has a draft specification: change that one",
                                    part=lst["part_code"]))
        v = conn.execute("select coalesce(max(version), 0) + 1 as v from inspection_specs where part_code = %s",
                         (lst["part_code"],)).fetchone()["v"]
        row = conn.execute("insert into inspection_specs (part_code, version, char_list_id, rows, created_by) "
                           "values (%s, %s, %s, %s, %s) returning *",
                           (lst["part_code"], v, list_id, Jsonb(rows), email)).fetchone()
        log(conn, "spec", row["id"], email, "drafted", say("version {v}", v=v))
    return row


def update_spec(conn, email: str, spec_id: int, rows=None, note: str | None = None) -> dict:
    s = spec(conn, spec_id)
    if s["status"] != "draft":
        raise CharListError(say("the specification is {status}: make a new version to change it",
                                status=Q.word(s["status"])))
    chars = get(conn, s["char_list_id"])["doc"]["characteristics"]
    new_rows = s["rows"] if rows is None else _rows(rows, chars)
    with conn.transaction():
        row = conn.execute("update inspection_specs set rows = %s, note = %s, updated_at = now() where id = %s and "
                           "status = 'draft' and updated_at = %s returning *",
                           (Jsonb(new_rows), s["note"] if note is None else note.strip()[:2000], spec_id,
                            s["updated_at"])).fetchone()
        if row is None:
            raise CharListError(say("the specification changed meanwhile: open it again"))
        log(conn, "spec", spec_id, email, "changed")
    return row


def problems(conn, s: dict) -> list[str]:
    """What keeps a draft from being released: every characteristic has a full row, and no limit is unknown."""
    lst = get(conn, s["char_list_id"])
    out = []
    if lst["status"] != "accepted":
        out.append(say("its characteristic list is not accepted"))
    have = {r["no"]: r for r in s["rows"]}
    for c in lst["doc"]["characteristics"]:
        r = have.get(c["no"])
        if r is None:
            out.append(say("{no}: no row", no=c["no"]))
            continue
        empty = [k for k in SPEC_FIELDS if not r.get(k)]
        if empty:
            out.append(say("{no}: {fields} missing", no=c["no"], fields=Q.join(empty)))
        if c["limits"]["basis"] == "unknown":
            out.append(say("{no}: limits unknown ({why}); fix the list", no=c["no"], why=c["limits"].get("reason")))
    return out


def release(conn, user: dict, spec_id: int, password: str, seen: str | None = None) -> dict:
    """Released with the releaser's password; the one released before is retired."""
    s = spec(conn, spec_id)
    if s["status"] != "draft":
        raise CharListError(say("the specification is {status}", status=Q.word(s["status"])))
    errs = problems(conn, s)
    if errs:
        raise CharListError(Q.join(errs[:15], "; ") + (say(" (and {n} more)", n=len(errs) - 15)
                                                      if len(errs) > 15 else ""))
    Q.check_signer(conn, user, password)
    lst = get(conn, s["char_list_id"])
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"wqo-spec:{s['part_code']}",))
        now = conn.execute("select * from inspection_specs where id = %s for update", (spec_id,)).fetchone()
        if now["status"] != "draft" or now["updated_at"] != s["updated_at"] or (
                seen and seen != now["updated_at"].isoformat()):
            raise CharListError(say("the specification changed since you opened it: look at it again"))
        old = conn.execute("select id, version from inspection_specs where part_code = %s and status = 'released'",
                           (s["part_code"],)).fetchone()
        if old:
            conn.execute("update inspection_specs set status = 'retired', retired_at = now() where id = %s",
                         (old["id"],))
            log(conn, "spec", old["id"], user["email"], "retired", say("replaced by version {v}", v=s["version"]))
        body = {"part_code": s["part_code"], "version": s["version"], "list": lst["fingerprint"], "rows": s["rows"]}
        row = conn.execute("update inspection_specs set status = 'released', released_by = %s, released_at = now(), "
                           "fingerprint = %s where id = %s returning *", (user["email"], _fp(body), spec_id)
                           ).fetchone()
        Q._sign(conn, user, say("Inspection specification released"), "inspection_spec", spec_id,
                f"{s['part_code']} v{s['version']}")
        RG.on_spec_released(conn, row)
        log(conn, "spec", spec_id, user["email"], "released")
    return row


def discard_spec(conn, email: str, spec_id: int) -> dict:
    with conn.transaction():
        row = conn.execute("update inspection_specs set status = 'discarded' where id = %s and status = 'draft' "
                           "returning *", (spec_id,)).fetchone()
        if row is None:
            raise CharListError(say("only a draft specification can be discarded"))
        log(conn, "spec", spec_id, email, "discarded")
    return row


def new_version(conn, email: str, spec_id: int, list_id: int | None = None) -> dict:
    """A draft copied from a released or retired specification, optionally on a newer accepted list (rows whose
    characteristic is gone are dropped; new characteristics get empty rows)."""
    s = spec(conn, spec_id)
    if s["status"] not in ("released", "retired"):
        raise CharListError(say("only a released or retired specification has a new version"))
    lst = get(conn, list_id or s["char_list_id"])
    if lst["status"] != "accepted" or lst["part_code"] != s["part_code"]:
        raise CharListError(say("the new version needs an accepted list of the same part"))
    have = {r["no"]: r for r in s["rows"]}
    rows = [have.get(c["no"]) or {"no": c["no"], "method": c.get("method", ""), "gauge": "", "sampling": "",
                                  "frequency": "", "record": "", "special": ""}
            for c in lst["doc"]["characteristics"]]
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"wqo-spec:{s['part_code']}",))
        if conn.execute("select 1 from inspection_specs where part_code = %s and status = 'draft'",
                        (s["part_code"],)).fetchone():
            raise CharListError(say("{part} already has a draft specification: change that one", part=s["part_code"]))
        v = conn.execute("select max(version) + 1 as v from inspection_specs where part_code = %s",
                         (s["part_code"],)).fetchone()["v"]
        row = conn.execute("insert into inspection_specs (part_code, version, char_list_id, rows, note, created_by) "
                           "values (%s, %s, %s, %s, %s, %s) returning *",
                           (s["part_code"], v, lst["id"], Jsonb(rows), s["note"], email)).fetchone()
        log(conn, "spec", row["id"], email, "drafted", say("version {v} from version {old}", v=v, old=s["version"]))
    return row


def spec_view(conn, spec_id: int) -> dict:
    s = spec(conn, spec_id)
    lst = get(conn, s["char_list_id"])
    chars = {c["no"]: c for c in lst["doc"]["characteristics"]}
    return {**_iso(s), "part": lst["doc"]["part"], "list_status": lst["status"],
            "earlier": earlier_lists(conn, lst["id"]),
            "held": RG.why_held(conn, s["part_code"], "spec") if s["status"] == "released" else None,
            "lines": [{**r, "characteristic": chars.get(r["no"])} for r in s["rows"]],
            "problems": problems(conn, s) if s["status"] == "draft" else [],
            "history": history(conn, "spec", spec_id), "signatures": Q.signatures(conn, "inspection_spec", spec_id)}


def compare(conn, old_id: int, new_id: int) -> dict:
    """Two accepted lists of one part (an earlier drawing revision and a later one): what changed, and what the
    released specification of the earlier one needs (rows to drop, rows to add, rows to look at again)."""
    a, b = get(conn, old_id), get(conn, new_id)
    if a["part_code"] != b["part_code"]:
        raise CharListError(say("the two lists are for different parts"))
    d = R.diff(a["doc"], b["doc"])
    rel = conn.execute("select id, version from inspection_specs where char_list_id = %s and status = 'released'",
                       (old_id,)).fetchone()
    return {"old": {"id": a["id"], "drawing_rev": a["drawing_rev"], "status": a["status"]},
            "new": {"id": b["id"], "drawing_rev": b["drawing_rev"], "status": b["status"]}, **d,
            "inspect_again": R.to_inspect_again(d),
            "spec": None if rel is None else {**rel, "drop": d["removed"], "add": d["added"],
                                              "review": [c["no"] for c in d["changed"]]}}


def earlier_lists(conn, list_id: int) -> list[dict]:
    """Accepted lists of the same part made before this one (to compare with, or to base a delta first article on)."""
    row = get(conn, list_id)
    return [_iso(r) for r in conn.execute(
        "select id, drawing_no, drawing_rev, accepted_at from char_lists where part_code = %s and status = 'accepted' "
        "and id < %s order by id desc", (row["part_code"], list_id))]
