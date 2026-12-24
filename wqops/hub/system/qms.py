"""The company's quality system against a standard (ADR-0016, step 16a): enabling a process pack with a signature,
declaring what does not apply, linking documents as evidence, reading the facts the checks need and keeping every
evaluation of the control points.

Plain code: no AI, no network (tests/test_isolation.py). Nothing here changes a quality record; an evaluation only
reads them.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from psycopg.types.json import Json, Jsonb

from wqops import i18n as I18N
from wqops.hub.docs import control as CTL
from wqops.hub.docs import library as LIB
from wqops.hub.ont import metrics as M
from wqops.hub.quality import calibration as CAL
from wqops.hub.quality import complaints as CMP
from wqops.hub.quality import records as Q
from wqops.hub.quality import review as MR
from wqops.hub.quality import risk as RK
from wqops.hub.system import rules as R
from wqops.i18n import say

PACKS = Path(__file__).resolve().parent / "packs"
STANDARDS = ("iso9001", "iso13485")


class QmsError(ValueError):
    pass


def shared_registers() -> dict:
    """The quality registers every pack reads (packs/registers.yaml): one set of records for the company."""
    return yaml.safe_load((PACKS / "registers.yaml").read_text(encoding="utf-8"))["registers"]


def load(standard: str) -> dict:
    """A standard's pack as it is adopted: the pack file with the shared registers."""
    if standard not in STANDARDS:
        raise KeyError(standard)
    pack = yaml.safe_load((PACKS / f"{standard}.yaml").read_text(encoding="utf-8"))
    return {**pack, "registers": shared_registers()}


def standards(conn) -> list[dict]:
    """Every standard there is a pack for, and whether the company uses it."""
    out = []
    for s in STANDARDS:
        p, row = load(s), enabled(conn, s)
        out.append({"standard": s, "name": p.get("name") or s, "label": p["label"], "adopted": row is not None,
                    "edition": row["edition"] if row else None})
    return out


def name_of(standard: str) -> str:
    return load(standard).get("name") or standard


SHOWN_KEYS = I18N.LABEL_KEYS | {"our_rule", "short"}


def shown(v: dict) -> dict:
    """The page in the reader's language: the pack's names, labels, summaries and hints translated on the way out
    (ADR-0023). The pack as adopted, its fingerprint and the results of the checks stay as they are."""
    if I18N.current() == "en":
        return v
    out = {**v, "name": I18N.label(v.get("name")), "label": I18N.label(v.get("label"))}
    if "editions" in v:
        out["editions"] = I18N.localize(v["editions"])
    if v.get("edition_label"):
        out["edition_label"] = I18N.label(v["edition_label"])
    if "setting_specs" in v:
        out["setting_specs"] = I18N.localize(v["setting_specs"])
    if "processes" in v:
        out["processes"] = [{**p, "label": I18N.label(p["label"]), "controls": [
            {**I18N.localize({k: x for k, x in c.items() if k != "result"}, SHOWN_KEYS), "result": c.get("result")}
            for c in p["controls"]]} for p in v["processes"]]
    return out


def fingerprint(pack: dict) -> str:
    return hashlib.sha256(json.dumps(pack, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def controls(pack: dict) -> dict[str, dict]:
    return {c["id"]: c for p in pack["processes"].values() for c in p["controls"]}


def enabled(conn, standard: str) -> dict | None:
    return conn.execute("select * from qms_packs where standard = %s and status = 'enabled'", (standard,)).fetchone()


def enable(conn, user: dict, standard: str, edition: str, password: str, today: dt.date,  # noqa: PLR0917
           tz: str = "UTC") -> dict:
    """Use a standard's pack in its current version for one edition; signed. The pack as enabled is kept."""
    pack = load(standard)
    bad = R.check_pack(pack)
    if bad:
        raise QmsError(say("the pack is wrong: {problems}", problems="; ".join(bad)))
    ed = (pack.get("editions") or {}).get(edition)
    if not ed:
        raise QmsError(say("{label} has no edition {edition}", label=I18N.label(pack['label']), edition=repr(edition)))
    if not ed.get("ready"):
        if ed.get("note"):
            raise QmsError(say("{edition} is not ready yet: {note}", edition=I18N.label(ed["label"]),
                               note=I18N.label(ed["note"])))
        raise QmsError(say("{edition} is not ready yet", edition=I18N.label(ed["label"])))
    fp = fingerprint(pack)
    Q.check_signer(conn, user, password)
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"wqo-qms:{standard}",))
        old = enabled(conn, standard)
        if old and old["fingerprint"] == fp and old["edition"] == edition:
            raise QmsError(say("{label} is already in use with this version of the pack",
                               label=I18N.label(ed['label'])))
        if old:
            conn.execute("update qms_packs set status = 'retired', retired_at = now() where id = %s", (old["id"],))
        row = conn.execute("insert into qms_packs (standard, edition, version, content, fingerprint, enabled_by) "
                           "values (%s, %s, %s, %s, %s, %s) returning *",
                           (standard, edition, pack["version"], Json(pack), fp, user["email"])).fetchone()
        Q._sign(conn, user, say("{edition} adopted", edition=I18N.label(ed["label"])), "qms", row["id"],
                f"{I18N.label(pack['label'])} v{pack['version']}")
    evaluate(conn, standard, today, "enabled", user["email"], tz=tz)
    return row


def applicability(conn, standard: str) -> dict[str, dict]:
    rows = conn.execute("select distinct on (control) control, applies, reason, email, at from qms_applicability "
                        "where standard = %s order by control, id desc", (standard,)).fetchall()
    return {r["control"]: dict(r, at=r["at"].isoformat()) for r in rows}


def declare(conn, user: dict, standard: str, control: str, applies: bool, reason: str, password: str,  # noqa: PLR0917
            today: dt.date, tz: str = "UTC", *, check: bool = True) -> dict:
    """Say, with a signature and a reason, whether a control point that may be excluded applies."""
    row = enabled(conn, standard)
    if row is None:
        raise QmsError(say("adopt the standard first"))
    c = controls(row["content"]).get(control)
    if c is None:
        raise KeyError(control)
    if not c.get("may_exclude"):
        raise QmsError(say("this requirement always applies"))
    if not reason.strip():
        raise QmsError(say("give the reason"))
    Q.check_signer(conn, user, password)
    with conn.transaction():
        out = conn.execute("insert into qms_applicability (standard, control, applies, reason, email) values "
                           "(%s, %s, %s, %s, %s) returning *",
                           (standard, control, applies, reason.strip()[:1000], user["email"])).fetchone()
        Q._sign(conn, user, say("Applies") if applies else say("Does not apply"), "qms_applicability", out["id"],
                f"{standard} {control}")
    if check:
        evaluate(conn, standard, today, "changed", user["email"], tz=tz)
    return out


def settings(conn, standard: str, pack: dict) -> dict:
    """The pack's settings with the company's values: {key: value}."""
    rows = conn.execute("select distinct on (key) key, value from qms_settings where standard = %s "
                        "order by key, id desc", (standard,)).fetchall()
    mine = {r["key"]: r["value"] for r in rows if r["key"] in (pack.get("settings") or {})}
    return {**R.defaults(pack), **mine}


def set_setting(conn, email: str, standard: str, key: str, value, today: dt.date, tz: str = "UTC") -> dict:  # noqa: PLR0917
    """Change one setting; the next check uses it."""
    row = enabled(conn, standard)
    if row is None:
        raise QmsError(say("adopt the standard first"))
    spec = (row["content"].get("settings") or {}).get(key)
    if spec is None:
        raise KeyError(key)
    if type(spec["value"]) is bool:
        if type(value) is not bool:
            raise QmsError(say("{label}: yes or no", label=I18N.label(spec['label'])))
    elif type(value) is not int or not spec.get("min", 0) <= value <= spec.get("max", 3650):
        raise QmsError(say("{label}: a whole number from {spec} to {spec2}",
                           label=I18N.label(spec['label']), spec=spec.get('min', 0), spec2=spec.get('max', 3650)))
    out = conn.execute("insert into qms_settings (standard, key, value, email) values (%s, %s, %s, %s) returning *",
                       (standard, key, Jsonb(value), email)).fetchone()
    evaluate(conn, standard, today, "changed", email, tz=tz)
    return out


def evidence(conn, standard: str) -> dict[str, list[dict]]:
    rows = conn.execute(
        "select distinct on (e.control, e.document_id) e.control, e.document_id, e.linked, e.email, e.at, d.status, "
        "d.number, d.title, d.revision, d.original_name, d.doc_type from qms_evidence e join documents d on "
        "d.id = e.document_id where e.standard = %s order by e.control, e.document_id, e.id desc",
        (standard,)).fetchall()
    out: dict[str, list[dict]] = {}
    for r in rows:
        if r["linked"]:
            name = " ".join(x for x in (r["number"], r["title"]) if x) or r["original_name"]
            out.setdefault(r["control"], []).append({"id": r["document_id"], "name": name, "status": r["status"],
                                                     "doc_type": r["doc_type"],
                                                     "revision": r["revision"], "email": r["email"],
                                                     "at": r["at"].isoformat()})
    return out


def link(conn, email: str, standard: str, control: str, document_id: int, linked: bool, today: dt.date,  # noqa: PLR0917
         note: str = "", tz: str = "UTC", *, check: bool = True) -> dict:
    row = enabled(conn, standard)
    if row is None:
        raise QmsError(say("adopt the standard first"))
    c = controls(row["content"]).get(control)
    if c is None:
        raise KeyError(control)
    if c["rule"] not in R.LINKED and not c.get("switch"):
        raise QmsError(say("this requirement is judged from the records, not from a linked document"))
    doc = LIB.get(conn, document_id)
    if linked and doc["status"] in ("rejected", "to_classify", "to_review"):
        raise QmsError(say("link a document that is confirmed in the library"))
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"wqo-qms-evidence:{standard}:{control}",))
        current = {d["id"] for d in evidence(conn, standard).get(control, [])}
        if linked == (document_id in current):
            raise QmsError(say("it is already linked") if linked else say("it is not linked"))
        out = conn.execute("insert into qms_evidence (standard, control, document_id, linked, email, note) values "
                           "(%s, %s, %s, %s, %s, %s) returning *",
                           (standard, control, document_id, linked, email, note.strip()[:1000])).fetchone()
    if check:
        evaluate(conn, standard, today, "changed", email, tz=tz)
    return out


# ---------------------------------------------------------------- facts and evaluations

def facts(conn, pack: dict, standard: str, today: dt.date, tz: str = "UTC",  # noqa: PLR0917
          window_days: int | None = None) -> dict:
    """Everything the checks read, in one place, with times turned into the company's days."""
    zone = ZoneInfo(tz)

    def day(v):
        return v.astimezone(zone).date() if isinstance(v, dt.datetime) else v

    since = today - dt.timedelta(days=int(window_days or R.defaults(pack)["window_days"]))
    state = LIB.check(conn)
    sig: dict[tuple[str, int], set[str]] = {}
    for s in conn.execute("select kind, ref_id, email from signatures where kind in ('ncr', 'capa', 'document')"):
        sig.setdefault((s["kind"], s["ref_id"]), set()).add(s["email"])
    contained = {r["ref_id"]: r["at"] for r in conn.execute(
        "select ref_id, min(at) as at from quality_log where kind = 'ncr' and action = 'contained' group by ref_id")}
    ncrs = [dict(n, opened=day(n["created_at"]), closed_on=day(n["closed_at"]),
                 contained_on=day(contained.get(n["id"])), when=n["reported_on"] or day(n["created_at"]),
                 imported=n["source_doc"] is not None)
            for n in conn.execute("select id, name, status, severity, description, disposition, disposition_reason, "
                                  "disposition_by, approved_by, closed_by, closed_at, inspection, created_at, "
                                  "reported_on, source_doc from ncr_records order by id")]
    capas = [dict(c, opened=day(c["created_at"]), closed_on=day(c["closed_at"]),
                  when=c["reported_on"] or day(c["created_at"]), imported=c["source_doc"] is not None)
             for c in conn.execute("select id, name, status, owner, verification_result, verification_method, "
                                   "closed_by, closed_at, created_at, reported_on, source_doc from capas order by id")]
    linked = {r["ncr_id"] for r in conn.execute(
        "select l.ncr_id from capa_ncrs l join capas c on c.id = l.capa_id where c.status <> 'cancelled'")}
    lots = []
    for q in M._objs(conn, "QualityInspection"):
        p = q["props"]
        d = M._d(p.get("report_date"))
        if M._submitted(p) and p.get("inspection_type") == "Incoming" and d and since <= d <= today:
            lots.append({"key": q["key"], "item_code": p.get("item_code"), "rejected": p.get("status") == "Rejected"})
    own_ncr = set()                      # decided here and not sent to ERPNext, where it would be read a second time
    for q in conn.execute("select id, name, item_code, status, ncr_id, decided_at from iqc_inspections where draft_id "
                          "is null and status in ('released', 'rejected') order by id").fetchall():
        if since <= day(q["decided_at"]) <= today:
            lots.append({"key": q["name"], "id": q["id"], "item_code": q["item_code"],
                         "rejected": q["status"] == "rejected"})
            own_ncr |= {q["name"]} if q["ncr_id"] in {n["id"] for n in ncrs if n["status"] != "cancelled"} else set()
    sup_of = {r["src_key"]: r["dst_key"] for r in conn.execute(
        "select src_key, dst_key from ont_links where src_type = 'PurchaseReceipt' and type = 'supplier'")}
    names = {o["key"]: o["props"].get("supplier_name") or o["key"] for o in M._objs(conn, "Supplier")}
    used, used_items = {}, {}
    for r in M._objs(conn, "PurchaseReceipt"):
        d = M._d(r["props"].get("posting_date"))
        if M._submitted(r["props"]) and d and since <= d <= today and r["key"] in sup_of:
            used[sup_of[r["key"]]] = names.get(sup_of[r["key"]], sup_of[r["key"]])
            used_items.setdefault(sup_of[r["key"]], set()).update(
                ln["item_code"] for ln in r["props"].get("lines", []) if ln.get("item_code"))
    regs: dict[str, list[dict]] = {}
    for r in conn.execute("select id, register, \"values\", status, source_doc from qms_register_entries "
                          "where status <> 'void' order by id"):
        regs.setdefault(r["register"], []).append({"id": r["id"], "values": r["values"], "signed": r["status"] ==
                                                   "signed", "imported": r["source_doc"] is not None})
    regs.setdefault("complaints", []).extend(CMP.register_view(conn))     # the complaints module (17e) counts too
    regs.setdefault("calibration", []).extend(CAL.register_view(conn))   # the equipment list (17f) counts too
    regs.setdefault("management_reviews", []).extend(MR.register_view(conn))  # signed reviews (17j) count too
    return {
        "today": today, "since": since, "registers": regs, "suppliers_used": used,
        "supplier_items_used": {k: sorted(v) for k, v in used_items.items()},
        "documents": [dict(d, name=LIB.name_of(d)) for d in state["docs"]], "document_issues": state["issues"],
        "document_approvals": {k[1] for k in sig if k[0] == "document"},
        "document_adoptions": {d["id"] for d in conn.execute(          # signed (ADR-0046)
            "select id from documents where adoption is not null")},
        "ncrs": ncrs, "capas": capas, "ncr_capas": linked,
        "capa_actions": [dict(a, done_on=day(a["done_at"])) for a in conn.execute(
            "select capa_id, text, due, done, done_at from capa_actions order by id")],
        "signatures": sig,
        "approval_dispositions": {k for k, t in Q.disposition_types(conn, active_only=False).items()
                                  if t["requires_approval"]},
        "incoming_inspections": lots,
        "doc_training": CTL.training_facts(conn),
        "asl": [{"id": r["id"], "supplier": r["supplier"], "item_code": r["item_code"], "status": r["status"],
                 "review_due": r["review_due"]} for r in conn.execute("select * from asl_entries order by id")],
        "ncr_inspections": own_ncr | {n["inspection"] for n in ncrs if n["inspection"] and n["status"] != "cancelled"},
        "applicability": applicability(conn, standard),
        "excludable": {c: x.get("short", c) for c, x in controls(pack).items() if x.get("may_exclude")},
        "evidence": evidence(conn, standard),
        # the regulated modules' own records (17k)
        "risk_files": [{"id": f["id"], "name": f["name"], "product": f["product"], "status": f["status"],
                        "intact": RK.intact(conn, f)} for f in conn.execute(
            "select * from risk_files where status in ('approved', 'draft') order by id").fetchall()],
        "production": [dict(p, decided_on=day(p.pop("decided_at")), materials_needed=list(p["materials_needed"] or []),
                            materials_used=list(p["materials_used"] or [])) for p in conn.execute(
            "select r.id, r.name, r.lot_no, r.status, r.decided_by, r.decided_at, r.involved, "
            "t.materials as materials_needed, array(select distinct m.item_code from prod_materials m where "
            "m.record_id = r.id) as materials_used from prod_records r join prod_templates t on t.id = r.template_id "
            "where r.status in ('released', 'rejected') order by r.id")],
        "iqc_decided": [dict(i, decided_on=day(i.pop("decided_at"))) for i in conn.execute(
            "select id, name, status, signed_by, decided_by, decided_at from iqc_inspections where status in "
            "('released', 'rejected') order by id")],
        "doc_reviews_overdue": [d for d in CTL.review_list(conn, today) if d["overdue"]],
    }


def evaluate(conn, standard: str, today: dt.date, trigger: str, email: str | None = None, *,
             tz: str = "UTC") -> dict | None:
    """Judge every control point of the enabled pack now and keep the result."""
    row = enabled(conn, standard)
    if row is None:
        return None
    pack = row["content"]
    values = settings(conn, standard, pack)
    results = R.evaluate(pack, row["edition"], facts(conn, pack, standard, today, tz, values["window_days"]), values)
    ev = conn.execute("insert into qms_evaluations (pack_id, day, trigger, email, results, counts) values "
                      "(%s, %s, %s, %s, %s, %s) returning *",
                      (row["id"], today, trigger, email, Jsonb(results), Jsonb(R.counts(results)))).fetchone()
    # a to-do whose control point is now met (or declared not to apply) is done by the check itself
    ok = [c for c, r in results.items() if r["status"] in (R.MET, R.NA)]
    for t in conn.execute("update qms_todos set status = 'done', closed_by = 'WenQuest Ops', closed_at = now() "
                          "where standard = %s and status = 'open' and control = any(%s) returning id",
                          (standard, ok)).fetchall():
        conn.execute("insert into qms_todo_log (todo_id, email, action, note) values (%s, 'WenQuest Ops', 'done', "
                     "%s)", (t["id"], say("met in the check of {day}", day=today)))
    return ev


def evaluate_changed(conn, today: dt.date, email: str, tz: str = "UTC") -> None:
    """A register changed: check again every standard in use, so the page shows it at once."""
    for s in STANDARDS:
        evaluate(conn, s, today, "changed", email, tz=tz)


def evaluate_if_due(conn, today: dt.date, tz: str = "UTC") -> list[str]:
    """The daily evaluation of every standard in use, once per company day."""
    done = []
    for s in STANDARDS:
        row = enabled(conn, s)
        if row is None:
            continue
        last = conn.execute("select max(day) as d from qms_evaluations where pack_id = %s and trigger = 'daily'",
                            (row["id"],)).fetchone()["d"]
        if last is None or last < today:
            evaluate(conn, s, today, "daily", tz=tz)
            done.append(s)
    return done


def pick(conn, standard: str, eval_id: int | None = None, day: dt.date | None = None) -> dict | None:
    """An evaluation of this standard: the one asked for, the last one of a day, or the latest."""
    if eval_id:
        ev = conn.execute("select e.* from qms_evaluations e join qms_packs p on p.id = e.pack_id where e.id = %s and "
                          "p.standard = %s", (eval_id, standard)).fetchone()
    elif day:
        ev = conn.execute("select e.* from qms_evaluations e join qms_packs p on p.id = e.pack_id where e.day = %s "
                          "and p.standard = %s order by e.id desc limit 1", (day, standard)).fetchone()
    else:
        ev = conn.execute("select e.* from qms_evaluations e join qms_packs p on p.id = e.pack_id where "
                          "p.standard = %s and p.status = 'enabled' order by e.id desc limit 1", (standard,)).fetchone()
        return ev
    if ev is None:
        raise KeyError(eval_id or day)
    return ev


def latest(conn, standard: str) -> dict | None:
    return pick(conn, standard)


def _iso(row: dict) -> dict:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}


def view(conn, standard: str, eval_id: int | None = None, day: dt.date | None = None) -> dict:
    """The page: the pack in use, an evaluation (latest unless one or a day is asked for) shown with the pack it was
    made under, declarations, linked documents, and the days that have checks."""
    pack_file = load(standard)
    row = enabled(conn, standard)
    out = {"standard": standard, "name": pack_file.get("name") or standard, "label": pack_file["label"],
           "editions": {k: {"label": v["label"], "ready": bool(v.get("ready")), "note": v.get("note", "")}
                        for k, v in pack_file["editions"].items()},
           "pack_version": pack_file["version"], "enabled": None}
    if row is None:
        return out
    ev = pick(conn, standard, eval_id, day)
    shown = row if ev is None or ev["pack_id"] == row["id"] else \
        conn.execute("select * from qms_packs where id = %s", (ev["pack_id"],)).fetchone()
    pack = shown["content"]
    results = ev["results"] if ev else {}
    procs = []
    for pname, p in pack["processes"].items():
        procs.append({"id": pname, "label": p["label"], "controls": [
            {**c, "clauses": (c.get("clauses") or {}).get(shown["edition"], []), "result": results.get(c["id"])}
            for c in p["controls"]]})
    days = conn.execute(
        "select distinct on (e.day) e.id, e.day, e.at, e.trigger, e.email, e.counts from qms_evaluations e join "
        "qms_packs p on p.id = e.pack_id where p.standard = %s order by e.day desc, e.id desc limit 400",
        (standard,)).fetchall()
    return {**out, "enabled": {k: v for k, v in _iso(row).items() if k != "content"},
            "edition_label": pack["editions"][shown["edition"]]["label"],
            "shown_pack": {"id": shown["id"], "version": shown["version"], "edition": shown["edition"]},
            "newer_pack": pack_file["version"] != row["content"]["version"]
            or fingerprint(pack_file) != row["fingerprint"],
            "settings": settings(conn, standard, pack),
            "setting_specs": pack.get("settings") or {},
            "evaluation": {k: v for k, v in _iso(ev).items() if k != "results"} if ev else None,
            "processes": procs, "applicability": applicability(conn, standard), "evidence": evidence(conn, standard),
            "history": [_iso(h) for h in days]}
