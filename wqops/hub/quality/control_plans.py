"""Control plans, ADR-0042 step 42d (§4).

Operation by operation: the product and process characteristics checked, the specification, the method and gauge,
how many pieces how often, how the result is recorded, and the reaction plan when a check fails. The skeleton comes
from an approved process flow chart (operations and inspections), the PFMEA rows its steps link to (process
characteristics, with the detection controls as the method) and a released inspection spec (product characteristics
with their limits, CC / SC marks, method and gauge); a person places and completes the rows. Approval is signed by
someone who did not own or edit the plan; then it is fixed with a fingerprint and revised as a new version.

The plan drives process inspection: for a lot, what each row asks for is worked out from the work reports (pieces,
running time, shifts) by ``control_plan_rules.due``, set against the checks recorded under the row. A failed check
shows the row's reaction plan and can open a nonconformance.

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

from wqops.hub.quality import cam_ops as CO
from wqops.hub.quality import cam_rules as CAMR
from wqops.hub.quality import char_lists as CL
from wqops.hub.quality import char_rules as CR
from wqops.hub.quality import control_plan_rules as R
from wqops.hub.quality import records as Q
from wqops.i18n import say

FIELDS = {"title", "phase", "owner"}
ROW_FIELDS = set(R.ROW_KEYS) - {"seq"}
TEXT = ("op_code", "op_name", "machine", "char_no", "characteristic", "spec", "method", "gauge", "record", "reaction")


class PlanError(ValueError):
    pass


def _iso(row: dict) -> dict:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(row).items()}


def log(conn, pid: int, email: str | None, action: str, note: str = "") -> None:
    conn.execute("insert into control_plan_log (plan_id, email, action, note) values (%s, %s, %s, %s)",
                 (pid, email, action, (note or "")[:2000]))


def get(conn, pid: int, lock: bool = False) -> dict:
    sql = ("select * from control_plans where id = %s for update" if lock
           else "select * from control_plans where id = %s")
    row = conn.execute(sql, (pid,)).fetchone()
    if row is None:
        raise KeyError(pid)
    return row


def rows(conn, pid: int) -> list[dict]:
    return [dict(r) for r in conn.execute("select * from control_plan_rows where plan_id = %s order by seq", (pid,))]


def _owner(conn, v) -> str | None:
    o = str(v or "").strip().lower() or None
    if o and not conn.execute("select 1 from users where email = %s and active", (o,)).fetchone():
        raise PlanError(say("{o} is not a person in the company", o=o))
    return o


def _draft(conn, pid: int) -> dict:
    p = get(conn, pid, lock=True)
    if p["status"] != "draft":
        raise PlanError(say("the control plan is {status}: start a new version to change it",
                            status=Q.word(p["status"])))
    return p


def _touch(conn, p: dict, email: str) -> None:
    if email not in p["editors"]:
        conn.execute("update control_plans set editors = array_append(editors, %s), updated_at = now() where id = %s",
                     (email, p["id"]))
    else:
        conn.execute("update control_plans set updated_at = now() where id = %s", (p["id"],))


# ---------------------------------------------------------------- the skeleton

def _flow_rows(conn, name: str) -> tuple[list[dict], str | None]:
    """Rows from the approved flow chart ``name``: one per PFMEA row its operations and inspections link to, or one
    bare row for a step with no PFMEA link. Returns the rows and the PFMEA name they came from."""
    c = conn.execute("select * from flow_charts where name = %s and status = 'approved'", (name,)).fetchone()
    if c is None:
        raise PlanError(say("{name} has no approved version", name=name))
    out, fmea_name = [], None
    for s in conn.execute("select * from flow_steps where chart_id = %s and kind in ('operation', 'inspection') "
                          "order by seq", (c["id"],)):
        op = {"op_code": s["code"] or str(s["seq"]), "op_name": s["name"]}
        links = (s["links"] or {}).get("fmea") or []
        found = False
        for ln in links:
            f = conn.execute("select f.name, r.* from fmea_rows r join fmea_files f on f.id = r.file_id where "
                             "f.name = %s and f.status = 'approved' and r.seq = %s", (ln["name"], ln["seq"])).fetchone()
            if f is None:
                continue
            fmea_name = fmea_name or f["name"]
            found = True
            out.append({**op, "char_kind": "process", "characteristic": f["requirement"] or f["failure_mode"],
                        "method": f["detection_controls"], "fmea_seqs": [f["seq"]], "origin": "fmea"})
        if not found:
            out.append({**op, "char_kind": "process" if s["kind"] == "operation" else "product", "origin": "flow"})
    return out, fmea_name


def _spec_text(c: dict, general: str | None) -> str:
    lim = CR.limits(c, general)
    unit = c.get("unit") or ""
    if lim["lsl"] is not None and lim["usl"] is not None:
        return f"{lim['lsl']:g} – {lim['usl']:g} {unit}".strip()
    if lim["usl"] is not None:
        return f"≤ {lim['usl']:g} {unit}".strip()
    return str(c.get("description") or "")


def _spec_rows(conn, spec_id: int) -> tuple[list[dict], str]:
    s = CL.spec(conn, spec_id)
    if s["status"] != "released":
        raise PlanError(say("use a released inspection spec"))
    v = CL.spec_view(conn, spec_id)
    general = (v["part"] or {}).get("general_tolerance")
    out = []
    for ln in v["lines"]:
        c = ln["characteristic"] or {}
        out.append({"char_no": ln["no"], "char_kind": "product",
                    "characteristic": c.get("description") or _kind_word(c.get("kind")),
                    "special": ln.get("special") or "", "spec": _spec_text(c, general),
                    "method": ln.get("method") or c.get("method") or "", "gauge": ln.get("gauge") or "",
                    "record": ln.get("record") or "", "origin": "spec"})
    return out, s["part_code"]


def _cam_rows(conn, item: str) -> tuple[list[dict], int]:
    """Rows from 问渠 CAM's operations table for the item (ADR-0043 43e): per machining operation, a process row for
    its program when it has one, and a product row for each characteristic the operation finishes, with the machine
    and the tools in the machine column; characteristics on the accepted list that are not tied come last, without
    an operation, for a person to place. Method, frequency and reaction are left for a person."""
    cur = CO.current(conn, item)
    if cur is None:
        raise PlanError(say("问渠 CAM has sent no operations table for {item}", item=item))
    lst = conn.execute("select doc from char_lists where part_code = %s and status = 'accepted' "
                       "order by accepted_at desc, id desc limit 1", (item,)).fetchone()
    chars = {str(c["no"]): c for c in (lst["doc"].get("characteristics", []) if lst else [])}
    general = ((lst["doc"].get("part") or {}).get("general_tolerance") if lst else None)
    out = []
    for op in sorted(cur["operations"], key=lambda o: CAMR.op_order(o["operation"])):
        tied = [m for m in cur["characteristics"] if m["finish"] and m["finish"]["operation"] == op["operation"]]
        base = {"op_code": op["operation"], "op_name": op["name"], "origin": "cam",
                "machine": "; ".join(x for x in (op["machine"], ", ".join(op["tools"])) if x)}
        if op["program_no"]:
            out.append({**base, "char_kind": "process",
                        "characteristic": say("program {no} same as the approved version", no=op["program_no"])})
        for m in tied:
            c = chars.get(m["no"])
            out.append({**base, "char_no": m["no"], "char_kind": "product",
                        "characteristic": (c or {}).get("description") or f"#{m['no']}",
                        "spec": _spec_text(c, general) if c else ""})
    placed = {r.get("char_no") for r in out}
    for no, c in chars.items():
        if no not in placed:
            out.append({"char_no": no, "char_kind": "product", "origin": "cam",
                        "characteristic": c.get("description") or _kind_word(c.get("kind")),
                        "spec": _spec_text(c, general)})
    return out, cur["table_id"]


def _kind_word(kind) -> str:
    return str(kind or "").replace("_", " ")


def create(conn, email: str, data: dict) -> dict:
    """A new draft; with ``flow_chart`` (name) and / or ``spec_id`` its rows are drafted from them."""
    title = str(data.get("title") or "").strip()
    item = str(data.get("item_code") or "").strip()
    phase = str(data.get("phase") or "production")
    if not title:
        raise PlanError(say("name the control plan"))
    if phase not in R.PHASES:
        raise PlanError(say("the phase is prototype, pre-launch or production"))
    draft: list[dict] = []
    fmea = None
    flow = str(data.get("flow_chart") or "").strip() or None
    spec_id = int(data["spec_id"]) if data.get("spec_id") else None
    if flow:
        got, fmea = _flow_rows(conn, flow)
        draft += got
    spec_got: list[dict] = []
    if spec_id:
        spec_got, part = _spec_rows(conn, spec_id)
        item = item or part
    cam_table = None
    if data.get("cam_operations"):
        if not item:
            raise PlanError(say("say which item the plan is for"))
        got, cam_table = _cam_rows(conn, item)
        by_no = {r["char_no"]: r for r in spec_got}       # the released spec fills what it knows into CAM's rows
        for r in got:
            sp = by_no.pop(r.get("char_no"), None) if r.get("char_no") else None
            if sp:
                r.update({k: sp[k] for k in ("special", "method", "gauge", "record") if sp.get(k)})
                r["spec"] = r["spec"] or sp["spec"]
        draft += got
        spec_got = list(by_no.values())
    draft += spec_got
    if not item:
        raise PlanError(say("say which item the plan is for"))
    owner = _owner(conn, data.get("owner"))
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext('wqo-number:control_plans'))")
        n = conn.execute("select count(*) + 1 as n from control_plans where previous_id is null").fetchone()["n"]
        p = conn.execute("insert into control_plans (name, title, item_code, phase, flow_chart, fmea, spec_id, owner, "
                         "editors, created_by, cam_table_id) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                         "returning *", (f"CP-{n:05d}", title[:300], item[:140], phase, flow, fmea, spec_id, owner,
                                         [email], email, cam_table)).fetchone()
        for i, r in enumerate(draft, 1):
            _insert(conn, p["id"], i, r)
        log(conn, p["id"], email, say("started"),
            say("{n} rows drafted from the flow chart, PFMEA, inspection spec and CAM operations", n=len(draft))
            if draft else title)
    return p


def _clean(data: dict) -> dict:  # noqa: PLR0912 - one branch a field
    bad = set(data) - ROW_FIELDS
    if bad:
        raise PlanError(say("{bad} cannot be changed here", bad=sorted(bad)[0].replace("_", " ")))
    d: dict = {}
    for k, v in data.items():
        if k in TEXT:
            d[k] = str(v or "").strip()[:2000]
        elif k == "char_kind":
            if v not in R.CHAR_KINDS:
                raise PlanError(say("a characteristic is of the product or of the process"))
            d[k] = v
        elif k == "special":
            sp = str(v or "").strip().upper()
            if sp not in R.SPECIAL:
                raise PlanError(say("special characteristic is CC, SC or empty"))
            d[k] = sp
        elif k == "sample_size":
            d[k] = _int(v, say("sample size"))
        elif k == "freq_kind":
            if v not in (None, "", *R.FREQ):
                raise PlanError(say("how often is one of: {kinds}", kinds=", ".join(R.FREQ)))
            d[k] = v or None
        elif k == "freq_n":
            d[k] = _pos(v, say("the every-N number"))
        elif k == "fmea_seqs":
            try:
                d[k] = sorted({int(x) for x in (v or [])})
            except (TypeError, ValueError) as exc:
                raise PlanError(say("PFMEA rows are numbers")) from exc
    return d


def _int(v, what):
    if v in (None, ""):
        return None
    try:
        n = int(v)
    except (TypeError, ValueError) as exc:
        raise PlanError(say("{what} is a whole number", what=what)) from exc
    if n < 1:
        raise PlanError(say("{what} is at least 1", what=what))
    return n


def _pos(v, what):
    if v in (None, ""):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError) as exc:
        raise PlanError(say("{what} is a number", what=what)) from exc
    if not x > 0:
        raise PlanError(say("{what} is above 0", what=what))
    return x


def _fit_freq(d: dict) -> dict:
    """Every-N belongs with pieces and hours only."""
    if d.get("freq_kind") in ("pieces", "hours"):
        if d.get("freq_n") is None:
            raise PlanError(say("say every how many pieces or hours"))
    else:
        d["freq_n"] = None
    return d


def _insert(conn, pid: int, seq: int, r: dict) -> dict:
    d = _fit_freq({"char_kind": "product", "special": "", **_clean({k: v for k, v in r.items() if k != "origin"})})
    cols = ["plan_id", "seq", "origin", *d]
    return conn.execute(f"insert into control_plan_rows ({', '.join(cols)}) values "  # noqa: S608
                        f"({', '.join(['%s'] * len(cols))}) returning *",
                        (pid, seq, r.get("origin", "person"), *d.values())).fetchone()


def update(conn, email: str, pid: int, data: dict) -> dict:
    bad = set(data) - FIELDS
    if bad:
        raise PlanError(say("{bad} cannot be changed here", bad=sorted(bad)[0].replace("_", " ")))
    with conn.transaction():
        p = _draft(conn, pid)
        d = {}
        for k, v in data.items():
            if k == "owner":
                d[k] = _owner(conn, v)
            elif k == "phase":
                if v not in R.PHASES:
                    raise PlanError(say("the phase is prototype, pre-launch or production"))
                d[k] = v
            else:
                if not str(v or "").strip():
                    raise PlanError(say("name the control plan"))
                d[k] = str(v).strip()[:300]
        d = {k: v for k, v in d.items() if v != p[k]}
        if d:
            conn.execute("update control_plans set " + ", ".join(f"{k} = %({k})s" for k in d)  # noqa: S608
                         + " where id = %(id)s", {**d, "id": pid})
            _touch(conn, p, email)
            log(conn, pid, email, say("changed"), ", ".join(k.replace("_", " ") for k in sorted(d)))
    return get(conn, pid)


def add_row(conn, email: str, pid: int, data: dict) -> dict:
    with conn.transaction():
        p = _draft(conn, pid)
        seq = conn.execute("select coalesce(max(seq), 0) + 1 as s from control_plan_rows where plan_id = %s",
                           (pid,)).fetchone()["s"]
        r = _insert(conn, pid, seq, {**data, "origin": "person"})
        _touch(conn, p, email)
        log(conn, pid, email, say("row added"), f"{r['op_code']} {r['characteristic']}".strip())
    return r


def update_row(conn, email: str, pid: int, seq: int, data: dict) -> dict:
    with conn.transaction():
        p = _draft(conn, pid)
        cur = conn.execute("select * from control_plan_rows where plan_id = %s and seq = %s", (pid, seq)).fetchone()
        if cur is None:
            raise KeyError(seq)
        d = _clean(data)
        if "freq_kind" in d or "freq_n" in d:
            merged = _fit_freq({"freq_kind": cur["freq_kind"], "freq_n": cur["freq_n"], **d})
            d["freq_kind"], d["freq_n"] = merged["freq_kind"], merged["freq_n"]
        d = {k: v for k, v in d.items() if v != cur[k]}
        if not d:
            return cur
        r = conn.execute("update control_plan_rows set " + ", ".join(f"{k} = %({k})s" for k in d)  # noqa: S608
                         + " where id = %(id)s returning *", {**d, "id": cur["id"]}).fetchone()
        _touch(conn, p, email)
        log(conn, pid, email, say("row changed"), f"{r['op_code']} {r['characteristic']}: "
            + ", ".join(k.replace("_", " ") for k in sorted(d)))
    return r


def remove_row(conn, email: str, pid: int, seq: int) -> None:
    with conn.transaction():
        p = _draft(conn, pid)
        r = conn.execute("delete from control_plan_rows where plan_id = %s and seq = %s returning *",
                         (pid, seq)).fetchone()
        if r is None:
            raise KeyError(seq)
        _touch(conn, p, email)
        log(conn, pid, email, say("row removed"), f"{r['op_code']} {r['characteristic']}".strip())


# ---------------------------------------------------------------- approval, versions

def _not_involved(user: dict, p: dict) -> None:
    if user["email"] == p["owner"] or user["email"] in p["editors"] or user["email"] == p["created_by"]:
        raise PermissionError(say("someone who does not own and did not edit the control plan approves it"))


def approve(conn, user: dict, pid: int, password: str) -> dict:
    p = get(conn, pid)
    if p["status"] != "draft":
        raise PlanError(say("approve a draft control plan"))
    _not_involved(user, p)
    Q.check_signer(conn, user, password)
    with conn.transaction():
        p = _draft(conn, pid)
        _not_involved(user, p)
        rs = rows(conn, pid)
        missing = R.to_approve(rs)
        if missing:
            raise PlanError(say("still needed: {list}", list="; ".join(missing)))
        other = conn.execute("select name from control_plans where item_code = %s and phase = %s and "
                             "status = 'approved' and name <> %s", (p["item_code"], p["phase"], p["name"])).fetchone()
        if other:
            raise PlanError(say("{name} is already the approved control plan of {item} ({phase}): revise it instead",
                                name=other["name"], item=p["item_code"], phase=Q.word(p["phase"])))
        fp = R.fingerprint(p, rs)
        if p["previous_id"]:
            conn.execute("update control_plans set status = 'superseded', updated_at = now() where id = %s and "
                         "status = 'approved'", (p["previous_id"],))
            log(conn, p["previous_id"], user["email"], say("superseded"),
                say("by version {version}", version=p["version"]))
        Q._sign(conn, user, say("Control plan approved"), "control_plan", pid, f"{p['name']} v{p['version']}")
        row = conn.execute("update control_plans set status = 'approved', approved_by = %s, approved_at = now(), "
                           "fingerprint = %s, updated_at = now() where id = %s returning *",
                           (user["email"], fp, pid)).fetchone()
        log(conn, pid, user["email"], say("approved"), fp)
    return row


def revise(conn, email: str, pid: int) -> dict:
    with conn.transaction():
        p = get(conn, pid, lock=True)
        if p["status"] != "approved":
            raise PlanError(say("start a new version from the approved one"))
        if conn.execute("select 1 from control_plans where name = %s and status = 'draft'", (p["name"],)).fetchone():
            raise PlanError(say("a new version is already being drafted"))
        version = conn.execute("select max(version) + 1 as v from control_plans where name = %s",
                               (p["name"],)).fetchone()["v"]
        new = conn.execute("insert into control_plans (name, version, previous_id, title, item_code, phase, "
                           "flow_chart, fmea, spec_id, owner, editors, created_by) values "
                           "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning *",
                           (p["name"], version, pid, p["title"], p["item_code"], p["phase"], p["flow_chart"],
                            p["fmea"], p["spec_id"], p["owner"], [email], email)).fetchone()
        for r in rows(conn, pid):
            cols = ["plan_id", "seq", "origin", *R.ROW_KEYS[1:]]
            conn.execute(f"insert into control_plan_rows ({', '.join(cols)}) values "  # noqa: S608
                         f"({', '.join(['%s'] * len(cols))})",
                         (new["id"], r["seq"], r["origin"], *(r[k] for k in R.ROW_KEYS[1:])))
        log(conn, new["id"], email, say("new version"), say("from version {version}", version=p["version"]))
    return new


def withdraw(conn, email: str, pid: int, reason: str) -> dict:
    if not (reason or "").strip():
        raise PlanError(say("give the reason"))
    with conn.transaction():
        _draft(conn, pid)
        row = conn.execute("update control_plans set status = 'withdrawn', withdraw_reason = %s, updated_at = now() "
                           "where id = %s returning *", (reason.strip()[:1000], pid)).fetchone()
        log(conn, pid, email, say("withdrawn"), reason.strip())
    return row


def intact(conn, p: dict) -> bool | None:
    return None if not p["fingerprint"] else R.fingerprint(p, rows(conn, p["id"])) == p["fingerprint"]


def listing(conn, status: str = "current") -> list[dict]:
    where = {"current": "status in ('draft', 'approved')", "approved": "status = 'approved'",
             "draft": "status = 'draft'", "all": "true"}.get(status, "true")
    return [_iso(r) for r in conn.execute(
        f"select p.*, (select count(*) from control_plan_rows r where r.plan_id = p.id) as rows "  # noqa: S608
        f"from control_plans p where {where} order by name, version desc limit 500")]


def view(conn, pid: int) -> dict:
    p = get(conn, pid)
    rs = rows(conn, pid)
    prev = rows(conn, p["previous_id"]) if p["previous_id"] else None
    return {**_iso(p), "rows": [{**_iso(r), "freq_text": R.freq_text(r)} for r in rs],
            "to_approve": R.to_approve(rs) if p["status"] == "draft" else [],
            "frequency_changes": R.frequency_changes(prev, rs) if prev is not None else [],
            "intact": intact(conn, p), "freq_kinds": list(R.FREQ), "phases": list(R.PHASES),
            "versions": [_iso(r) for r in conn.execute("select id, version, status, approved_by, approved_at from "
                                                       "control_plans where name = %s order by version", (p["name"],))],
            "history": [_iso(r) for r in conn.execute("select at, email, action, note from control_plan_log where "
                                                      "plan_id = %s order by id", (pid,))],
            "signatures": Q.signatures(conn, "control_plan", pid)}


def options(conn) -> dict:
    return {"flow_charts": [dict(r) for r in conn.execute(
                "select name, title, item_code from flow_charts where status = 'approved' order by name")],
            "specs": [dict(r) for r in conn.execute(
                "select id, part_code, version from inspection_specs where status = 'released' order by part_code")]}


# ---------------------------------------------------------------- driving process inspection

def approved_for(conn, item: str, phase: str = "production") -> dict | None:
    return conn.execute("select * from control_plans where item_code = %s and phase = %s and status = 'approved'",
                        (item.strip(), phase)).fetchone()


def _made(conn, item: str, lot: str) -> dict[str, dict]:
    """What the work reports say was made, per operation: pieces, hours (None if a report has no time), shifts
    (None if a report names none), setups (unknown: work reports do not record them)."""
    out: dict[str, dict] = {}
    rs = conn.execute("select * from work_reports where item_code = %s and lower(lot_no) = lower(%s) order by id",
                      (item, lot)).fetchall()
    voided = {r["voids"] for r in rs if r["voids"] is not None}
    for r in rs:
        if r["voids"] is not None or r["id"] in voided:
            continue
        o = out.setdefault(r["operation"].strip(), {"pieces": 0.0, "minutes": 0.0, "no_time": False,
                                                    "shifts": set(), "no_shift": False})
        o["pieces"] += float(r["qty_good"] + r["qty_scrap"])
        if r["minutes"] is None:
            o["no_time"] = True
        else:
            o["minutes"] += float(r["minutes"])
        if r["shift"]:
            o["shifts"].add(r["shift"])
        else:
            o["no_shift"] = True
    return {k: {"pieces": v["pieces"], "hours": None if v["no_time"] else v["minutes"] / 60,
                "shifts": None if v["no_shift"] else len(v["shifts"]), "setups": None} for k, v in out.items()}


def lot_status(conn, pid: int, lot: str) -> dict:
    """For one lot: per row, checks and pieces due (from the work reports of the row's operation, matched by its
    operation number or name), done (checks recorded) and what is behind; a row whose operation has no work report
    is unknown."""
    p = get(conn, pid)
    lot = lot.strip()
    made = _made(conn, p["item_code"], lot)
    checks = conn.execute("select * from cp_checks where plan_id = %s and lower(lot_no) = lower(%s) order by id",
                          (pid, lot)).fetchall()
    out = []
    for r in rows(conn, pid):
        m = made.get(r["op_code"].strip()) or made.get(r["op_name"].strip())
        d = R.due(r, **m) if m else {"checks": None, "samples": None, "why": say("no work reported at this operation")}
        mine = [c for c in checks if c["row_seq"] == r["seq"]]
        done_checks, done_samples = len(mine), sum(c["samples"] for c in mine)
        behind = None if d["samples"] is None else max(0, d["samples"] - done_samples)
        out.append({"seq": r["seq"], "op_code": r["op_code"], "characteristic": r["characteristic"],
                    "special": r["special"], "freq_text": R.freq_text(r), "sample_size": r["sample_size"],
                    "due_checks": d["checks"], "due_samples": d["samples"], "why": d["why"],
                    "done_checks": done_checks, "done_samples": done_samples, "behind": behind,
                    "not_ok": sum(1 for c in mine if c["result"] == "not_ok"), "reaction": r["reaction"]})
    return {"plan": {"id": p["id"], "name": p["name"], "version": p["version"], "item_code": p["item_code"]},
            "lot_no": lot, "rows": out,
            "checks": [_iso(c) for c in checks]}


def record_check(conn, email: str, pid: int, data: dict) -> dict:
    """A process check under an approved plan row. A check that is not OK can open a nonconformance at once."""
    p = get(conn, pid)
    if p["status"] != "approved":
        raise PlanError(say("record checks under the approved control plan"))
    seq = _int(data.get("row_seq"), say("the row"))
    r = conn.execute("select * from control_plan_rows where plan_id = %s and seq = %s", (pid, seq)).fetchone()
    if r is None:
        raise KeyError(seq)
    lot = str(data.get("lot_no") or "").strip()
    if not lot:
        raise PlanError(say("give the lot"))
    samples = _int(data.get("samples") or (1 if r["freq_kind"] == "all" else r["sample_size"]), say("pieces checked"))
    result = data.get("result")
    if result not in ("ok", "not_ok"):
        raise PlanError(say("say whether the check is OK"))
    with conn.transaction():
        ncr_id = None
        if result == "not_ok" and data.get("open_ncr"):
            n = Q.create_ncr(conn, email, title=say("Process check failed: {item} {op} {char}", item=p["item_code"],
                                                    op=r["op_code"], char=r["characteristic"]),
                             description=say("Lot {lot}; {readings}; reaction plan: {reaction}", lot=lot,
                                             readings=str(data.get("readings") or "").strip() or "-",
                                             reaction=r["reaction"]),
                             item_code=p["item_code"], severity="major" if r["special"] else "minor")
            ncr_id = n["id"]
        c = conn.execute("insert into cp_checks (plan_id, row_seq, lot_no, samples, result, readings, note, ncr_id, "
                         "email) values (%s, %s, %s, %s, %s, %s, %s, %s, %s) returning *",
                         (pid, seq, lot, samples, result, str(data.get("readings") or "").strip()[:2000],
                          str(data.get("note") or "").strip()[:2000], ncr_id, email)).fetchone()
    return c
