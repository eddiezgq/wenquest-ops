"""8D write-back, ADR-0042 step 42d (§4): D7 "prevent recurrence" says, for each controlled document that keeps the
problem from coming back, what changed.

For each of the six kinds - PFMEA, control plan, error proofing, inspection frequency, work instruction, CAM process
template - either

- a link to the issued new version: a PFMEA or control plan version that revises an earlier one and was approved after
  the nonconformance was raised; for inspection frequency, such a control plan version or an incoming inspection plan
  version enabled after it; for error proofing, the work instruction and the CAM template, a controlled document
  revision that took effect on or after the day the nonconformance was raised; for the CAM template also a CAM
  program version approved after it that replaced an earlier approved one (ADR-0043 43e); or
- the reason it is not changed, signed by someone other than the person who wrote the reason.

Checked by code when the 8D is completed (``problems``): the link exists and is new; the new control plan checks
something more or less often than the version before it (``control_plan_rules.frequency_changes``); the new PFMEA
re-rated occurrence or detection on at least one row; the new incoming plan changed its AQL. A missing kind or a failed
check stops completion. Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

from wqops.hub.quality import control_plan_rules as CPR
from wqops.hub.quality import records as Q
from wqops.i18n import say

KINDS = ("pfmea", "control_plan", "error_proofing", "inspection_frequency", "work_instruction", "cam_template")
LABELS = {"pfmea": "PFMEA", "control_plan": "Control plan", "error_proofing": "Error proofing",
          "inspection_frequency": "Inspection frequency", "work_instruction": "Work instruction",
          "cam_template": "CAM process template"}
REF_TYPES = {"pfmea": ("pfmea",), "control_plan": ("control_plan",),
             "inspection_frequency": ("control_plan", "iqc_plan"), "error_proofing": ("document",),
             "work_instruction": ("document",), "cam_template": ("document", "cam_program")}


class WritebackError(ValueError):
    pass


def _open(conn, ncr_id: int) -> dict:
    n = Q.ncr(conn, ncr_id)
    if conn.execute("select 1 from eightd where ncr_id = %s and complete", (ncr_id,)).fetchone():
        raise WritebackError(say("the 8D is complete: its write-back is fixed"))
    return n


def _kind(kind: str) -> str:
    if kind not in KINDS:
        raise WritebackError(say("the write-back is one of: {kinds}", kinds=", ".join(KINDS)))
    return kind


def _find(conn, ref_type: str, ref: str, version) -> tuple[int, str]:
    """The version a link names: (id, label). PFMEA and control plan by number and version, an incoming plan by item
    and version, a document by number and revision."""
    ref = (ref or "").strip()
    v = str(version or "").strip()
    if not ref or not v:
        raise WritebackError(say("give the document and its version"))
    if ref_type == "cam_program":           # ADR-0043 43e: "ITEM/PROGRAM_NO" and the start of the new hash
        item, _, no = ref.partition("/")
        h = v.lower()
        if not item.strip() or not no.strip() or len(h) < 8 or not all(ch in "0123456789abcdef" for ch in h):
            raise WritebackError(say("a CAM program is item/program number, and at least 8 characters of its hash"))
        rows = conn.execute("select id, program_sha256 from cam_programs where item_code = %s and program_no = %s "
                            "and program_sha256 like %s", (item.strip(), no.strip(), h + "%")).fetchall()
        label = f"{item.strip()}/{no.strip()} {h[:16]}"
        if len(rows) != 1:
            raise WritebackError(say("{label} is not found", label=label))
        return rows[0]["id"], label
    if ref_type in ("pfmea", "control_plan", "iqc_plan"):
        try:
            n = int(v.lstrip("vV"))
        except ValueError as exc:
            raise WritebackError(say("the version is a number")) from exc
        table, col = {"pfmea": ("fmea_files", "name"), "control_plan": ("control_plans", "name"),
                      "iqc_plan": ("iqc_plans", "item_code")}[ref_type]
        row = conn.execute(f"select id from {table} where {col} = %s and version = %s", (ref, n)).fetchone()  # noqa: S608
        label = f"{ref} v{n}"
    else:
        row = conn.execute("select id from documents where number = %s and revision = %s order by id desc limit 1",
                           (ref, v)).fetchone()
        label = f"{ref} {say('rev.')} {v}"
    if row is None:
        raise WritebackError(say("{label} is not found", label=label))
    return row["id"], label


def link(conn, ncr_id: int, email: str, *, kind: str, ref_type: str, ref: str, version) -> dict:
    """D7 names the new version of a controlled document for ``kind``."""
    _open(conn, ncr_id)
    _kind(kind)
    if ref_type not in REF_TYPES[kind]:
        raise WritebackError(say("{kind} links to: {types}", kind=say(LABELS[kind]),
                                 types=", ".join(REF_TYPES[kind])))
    rid, label = _find(conn, ref_type, ref, version)
    with conn.transaction():
        row = conn.execute(
            "insert into eightd_writebacks (ncr_id, kind, ref_type, ref_id, ref_label, email) values "
            "(%s, %s, %s, %s, %s, %s) on conflict (ncr_id, kind) do update set ref_type = excluded.ref_type, "
            "ref_id = excluded.ref_id, ref_label = excluded.ref_label, reason = null, email = excluded.email, "
            "at = now(), confirmed_by = null, confirmed_at = null returning *",
            (ncr_id, kind, ref_type, rid, label, email)).fetchone()
        Q.log(conn, "ncr", ncr_id, email, "8d write-back", f"{say(LABELS[kind])}: {label}")
    return row


def not_changed(conn, ncr_id: int, email: str, *, kind: str, reason: str) -> dict:
    """D7 says why ``kind`` is not changed; someone else confirms it with a signature."""
    _open(conn, ncr_id)
    _kind(kind)
    reason = (reason or "").strip()
    if not reason:
        raise WritebackError(say("say why it is not changed"))
    with conn.transaction():
        row = conn.execute(
            "insert into eightd_writebacks (ncr_id, kind, reason, email) values (%s, %s, %s, %s) "
            "on conflict (ncr_id, kind) do update set ref_type = null, ref_id = null, ref_label = '', "
            "reason = excluded.reason, email = excluded.email, at = now(), confirmed_by = null, confirmed_at = null "
            "returning *", (ncr_id, kind, reason[:2000], email)).fetchone()
        Q.log(conn, "ncr", ncr_id, email, "8d write-back", f"{say(LABELS[kind])}: {say('not changed')} - {reason}")
    return row


def confirm(conn, ncr_id: int, kind: str, user: dict, password: str) -> dict:
    n = _open(conn, ncr_id)
    w = conn.execute("select * from eightd_writebacks where ncr_id = %s and kind = %s",
                     (ncr_id, _kind(kind))).fetchone()
    if w is None or w["reason"] is None:
        raise WritebackError(say("there is no reason to confirm"))
    if w["confirmed_by"]:
        raise WritebackError(say("already confirmed"))
    if user["email"] == w["email"]:
        raise PermissionError(say("someone other than who wrote the reason confirms it"))
    Q.check_signer(conn, user, password)
    with conn.transaction():
        Q._sign(conn, user, say("Not changed by the 8D: {kind}", kind=say(LABELS[kind])), "ncr", ncr_id, n["name"])
        row = conn.execute("update eightd_writebacks set confirmed_by = %s, confirmed_at = now() where id = %s "
                           "returning *", (user["email"], w["id"])).fetchone()
        Q.log(conn, "ncr", ncr_id, user["email"], "8d write-back confirmed", say(LABELS[kind]))
    return row


# ---------------------------------------------------------------- the checks

def _versioned(conn, table: str, rid: int, since, *, approved_col: str, ok: tuple) -> tuple[dict | None, str]:
    row = conn.execute(f"select * from {table} where id = %s", (rid,)).fetchone()  # noqa: S608
    if row is None:
        return None, say("the linked version is gone")
    if row["status"] not in ok:
        return None, say("{label} is {status}, not issued", label=f"{row.get('name') or row.get('item_code')} "
                         f"v{row['version']}", status=Q.word(row["status"]))
    if row[approved_col] is None or row[approved_col] < since:
        return None, say("{label} was issued before the nonconformance was raised",
                         label=f"{row.get('name') or row.get('item_code')} v{row['version']}")
    return row, ""


def _cp_check(conn, rid: int, since) -> str:
    p, why = _versioned(conn, "control_plans", rid, since, approved_col="approved_at", ok=("approved", "superseded"))
    if p is None:
        return why
    if not p["previous_id"]:
        return say("{label} is a first version, not a change", label=f"{p['name']} v{p['version']}")
    old = conn.execute("select * from control_plan_rows where plan_id = %s", (p["previous_id"],)).fetchall()
    new = conn.execute("select * from control_plan_rows where plan_id = %s", (rid,)).fetchall()
    if not CPR.frequency_changes([dict(r) for r in old], [dict(r) for r in new]):
        return say("{label} checks nothing more or less often than the version before it",
                   label=f"{p['name']} v{p['version']}")
    return ""


def _fmea_check(conn, rid: int, since) -> str:
    f, why = _versioned(conn, "fmea_files", rid, since, approved_col="approved_at", ok=("approved", "superseded"))
    if f is None:
        return why
    if not f["previous_id"]:
        return say("{label} is a first version, not a change", label=f"{f['name']} v{f['version']}")

    def key(r):
        return tuple(str(r[k] or "").strip().lower() for k in ("step", "failure_mode", "cause"))

    old = {key(r): r for r in conn.execute("select * from fmea_rows where file_id = %s", (f["previous_id"],))}
    for r in conn.execute("select * from fmea_rows where file_id = %s", (rid,)):
        o = old.get(key(r))
        if o is None or (o["occurrence"], o["detection"]) != (r["occurrence"], r["detection"]):
            return ""
    return say("{label} re-rated no occurrence or detection", label=f"{f['name']} v{f['version']}")


def _iqc_check(conn, rid: int, since) -> str:
    p, why = _versioned(conn, "iqc_plans", rid, since, approved_col="enabled_at", ok=("enabled", "retired"))
    if p is None:
        return why
    prev = conn.execute("select * from iqc_plans where item_code = %s and version < %s and enabled_at is not null "
                        "order by version desc limit 1", (p["item_code"], p["version"])).fetchone()
    if prev is None:
        return say("{label} is a first version, not a change", label=f"{p['item_code']} v{p['version']}")
    if prev["aql"] == p["aql"]:
        return say("{label} keeps AQL {aql}: the sampling did not change", label=f"{p['item_code']} v{p['version']}",
                   aql=f"{float(p['aql']):g}")
    return ""


def _doc_check(conn, rid: int, since) -> str:
    d = conn.execute("select * from documents where id = %s", (rid,)).fetchone()
    if d is None:
        return say("the linked version is gone")
    label = f"{d['number']} {say('rev.')} {d['revision']}"
    if d["status"] not in ("effective", "obsolete") or d["effective_date"] is None:
        return say("{label} is not in effect", label=label)
    if d["effective_date"] < since.date():
        return say("{label} took effect before the nonconformance was raised", label=label)
    return ""


def _cam_check(conn, rid: int, since) -> str:
    """A CAM program version approved after the nonconformance was raised that replaced an earlier approved one."""
    p = conn.execute("select * from cam_programs where id = %s", (rid,)).fetchone()
    if p is None:
        return say("the linked version is gone")
    label = f"{p['item_code']}/{p['program_no']} {p['program_sha256'][:16]}"
    if p["status"] not in ("approved", "superseded") or p["decided_at"] is None:
        return say("{label} is not approved", label=label)
    if p["decided_at"] < since:
        return say("{label} was approved before the nonconformance was raised", label=label)
    if conn.execute("select 1 from cam_programs where item_code = %s and program_no = %s and id <> %s and "
                    "status in ('approved', 'superseded') and decided_at < %s",
                    (p["item_code"], p["program_no"], rid, p["decided_at"])).fetchone() is None:
        return say("{label} is a first version, not a revision", label=label)
    return ""


CHECKS = {"control_plan": _cp_check, "pfmea": _fmea_check, "iqc_plan": _iqc_check, "document": _doc_check,
          "cam_program": _cam_check}


def view(conn, ncr_id: int) -> list[dict]:
    """Each of the six kinds with what D7 says and whether it passes the check."""
    n = Q.ncr(conn, ncr_id)
    have = {w["kind"]: w for w in conn.execute("select * from eightd_writebacks where ncr_id = %s", (ncr_id,))}
    out = []
    for k in KINDS:
        w = have.get(k)
        if w is None:
            status, why = "missing", say("not written")
        elif w["reason"] is not None:
            status, why = ("ok", "") if w["confirmed_by"] else ("to_confirm", say("the reason waits for someone "
                                                                                    "else's signature"))
        else:
            why = CHECKS[w["ref_type"]](conn, w["ref_id"], n["created_at"])
            status = "failed" if why else "ok"
        out.append({"kind": k, "label": LABELS[k], "ref_types": list(REF_TYPES[k]), "status": status, "why": why,
                    **({"ref_type": w["ref_type"], "ref_label": w["ref_label"], "reason": w["reason"],
                        "email": w["email"], "confirmed_by": w["confirmed_by"]} if w else {})})
    return out


def problems(conn, ncr_id: int) -> list[str]:
    return [f"{say(x['label'])}: {x['why']}" for x in view(conn, ncr_id) if x["status"] != "ok"]
