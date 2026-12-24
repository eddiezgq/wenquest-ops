"""Several nonconformities in one report (ADR-0059): each with the share of units by item, its own disposition and
risk score, and a review board that signs. The report's states and steps stay those of records.py and its workflow.

Plain code: no AI, no network (tests/test_isolation.py). The board and the risk scale are the company's configuration;
no number here is taken from a standard or a customer."""

from __future__ import annotations

from psycopg.types.json import Jsonb

from wqops import i18n as I18N
from wqops.hub import accounts as A
from wqops.hub.quality import layer_rules as LR
from wqops.hub.quality import records as Q
from wqops.hub.quality import workflow as W
from wqops.i18n import say

EDITABLE = ("open", "contained")
TEXTS = {"external_no": 60, "product": 200, "requirement": 1000, "description": 2000, "scope": 200,
         "instructions": 4000, "pieces": 2000, "lot_reason": 2000, "risk": 2000, "rationale": 4000}
SCORES = ("sev", "occ", "det")


# ---------------------------------------------------------------- the company's board and risk scale

def settings(conn) -> dict:
    r = conn.execute("select board, scale, set_by, set_at from ncr_settings").fetchone()
    return {"board": r["board"], "scale": r["scale"], "set_by": r["set_by"], "set_at": r["set_at"].isoformat()} if r \
        else {"board": [], "scale": None, "set_by": None, "set_at": None}


def check_scale(s) -> list[str]:
    """What is wrong with a risk scale: scores 1 to max, bands rising to the highest product there is."""
    if not isinstance(s, dict) or type(s.get("max")) is not int or not 2 <= s["max"] <= 10:
        return [say("scores go from 1 to a highest score, 2 to 10")]
    bands = s.get("bands")
    if not isinstance(bands, list) or not bands or not all(
            isinstance(b, dict) and type(b.get("to")) is int and str(b.get("text") or "").strip() for b in bands):
        return [say("each band has the highest RPN in it and what to do")]
    tos = [b["to"] for b in bands]
    if tos != sorted(set(tos)) or tos[0] < 1:
        return [say("the bands go up, each once")]
    if tos[-1] != s["max"] ** 3:
        return [say("the last band goes to {top}, the highest RPN there is", top=s["max"] ** 3)]
    return []


def band(scale: dict, rpn: int) -> dict:
    return next(b for b in scale["bands"] if rpn <= b["to"])


def set_settings(conn, email: str, board, scale) -> dict:
    if not isinstance(board, list) or not all(isinstance(b, dict) for b in board):
        raise Q.QualityError(say("the board is a list of people"))
    people = {r["email"] for r in conn.execute("select email from users where active")}
    clean = [{"email": str(b.get("email") or "").strip().lower(),
              "function": str(b.get("function") or "").strip()[:100],
              **({"optional": True} if b.get("optional") is True else {})} for b in board]
    if [b for b in clean if b["email"] not in people]:
        raise Q.QualityError(say("everyone on the board has an account in use"))
    if len({b["email"] for b in clean}) != len(clean):
        raise Q.QualityError(say("someone is on the board twice"))
    if len(clean) == 1:
        raise Q.QualityError(say("a board has at least two people: the one who submits does not sign"))
    if clean and all(b.get("optional") for b in clean):
        raise Q.QualityError(say("at least one person on the board always signs"))
    if scale is not None:
        errs = check_scale(scale)
        if errs:
            raise Q.QualityError(errs[0])
        scale = {"max": scale["max"], "bands": [{"to": b["to"], "text": str(b["text"]).strip()[:300],
                                                 "block": b.get("block") is True, "capa": b.get("capa") is True}
                                                for b in scale["bands"]]}
    with conn.transaction():
        conn.execute("insert into ncr_settings (board, scale, set_by) values (%s, %s, %s) on conflict (only_one) do "
                     "update set board = excluded.board, scale = excluded.scale, set_by = excluded.set_by, "
                     "set_at = now()", (Jsonb(clean), Jsonb(scale) if scale else None, email))
        A.event(conn, email, "ncr_settings_saved", f"{len(clean)} on the board, {len(scale['bands']) if scale else 0} "
                                                   "risk bands")
    return settings(conn)


# ---------------------------------------------------------------- the lines

def of(conn, ncr_id: int, withdrawn: bool = False) -> list[dict]:
    return conn.execute("select * from ncr_lines where ncr_id = %s and (withdrawn is null or %s) order by no",
                        (ncr_id, withdrawn)).fetchall()


def view(conn, row: dict) -> dict:
    st = settings(conn)
    lines, types, clean = [], Q.disposition_types(conn, False), _others(conn, row)
    for x in of(conn, row["id"], True):
        if x["source"]:
            layer = x["source"].split("|")[0]
            have = {r.get("inspection_id") for r in x["rates"]}
            x["rates"] = sorted(x["rates"] + [
                {"item_code": o["item_code"], "layer": layer, "failed": 0, "n": o["n"], "inspection_id": o["id"]}
                for o in clean if o["layer"] == layer and o["id"] not in have], key=lambda r: r["item_code"])
        rpn = x["sev"] * x["occ"] * x["det"] if all(x[k] for k in SCORES) else None
        b = band(st["scale"], rpn) if rpn and st["scale"] and rpn <= st["scale"]["bands"][-1]["to"] else None
        lines.append({**{k: v for k, v in x.items() if k not in ("updated_at", "ncr_id")}, "rpn": rpn, "band": b,
                      "missing": missing(x, types, st["scale"])})
    return {"lines": lines, "nc": {"board": st["board"], "scale": st["scale"], "signed": signed(conn, row["id"]),
                                   "waiting_for": waiting_for(conn, row) if row["status"] == "pending_approval"
                                   else None}}


def _others(conn, row: dict) -> list[dict]:
    """The layers of the decided inspections of the same delivery: items without a defect are in its rates with 0."""
    if not row["po_no"] or not row["supplier"]:
        return []
    return conn.execute("select i.id, i.item_code, y.name as layer, y.n from iqc_inspections i join iqc_layers y on "
                        "y.inspection_id = i.id where i.supplier = %s and i.po_no = %s and i.status in ('released', "
                        "'rejected') and (i.ncr_id is null or i.ncr_id = %s)",
                        (row["supplier"], row["po_no"], row["id"])).fetchall()


def _open(conn, ncr_id: int) -> dict:
    row = conn.execute("select * from ncr_records where id = %s for update", (ncr_id,)).fetchone()
    if row is None:
        raise KeyError(ncr_id)
    Q._need(row, *EDITABLE)
    return row


def _rates(v) -> list[dict]:
    """Items with how many of how many units failed, as typed."""
    out = []
    if not isinstance(v, list) or not all(isinstance(r, dict) for r in v):
        raise Q.QualityError(say("the shares are a list: item, failed, out of"))
    for r in v:
        code, a, b = str(r.get("item_code") or "").strip()[:140], r.get("failed"), r.get("n")
        if not code or type(a) is not int or type(b) is not int or not 0 <= a <= b or b < 1:
            raise Q.QualityError(say("each share has an item, and failed units out of the units looked at"))
        out.append({"item_code": code, "layer": str(r.get("layer") or "").strip()[:100], "failed": a, "n": b})
    return out


def _typed(conn, d: dict, old: dict | None) -> dict:
    """What was typed about a nonconformity, checked."""
    cols = {k: str(d[k] or "").strip()[:n] for k, n in TEXTS.items() if k in d}
    if "severity" in d:
        if d["severity"] not in LR.SEVERITIES:
            raise Q.QualityError(say("a defect is critical, major or minor"))
        cols["severity"] = d["severity"]
    if "rates" in d and not (old and old["source"]):
        cols["rates"] = Jsonb(_rates(d["rates"]))
    if old and old["source"] and cols.get("severity", old["severity"]) != old["severity"]:
        raise Q.QualityError(say("the inspection says how severe it is; it is not changed here"))
    if "disposition" in d:
        code = d["disposition"] or None
        if code is not None and code not in Q.disposition_types(conn):
            raise Q.QualityError(say("choose a disposition from the list"))
        cols["disposition"] = code
    top = (settings(conn)["scale"] or {"max": 10})["max"]
    for k in SCORES:
        if k in d:
            if d[k] is not None and (type(d[k]) is not int or not 1 <= d[k] <= top):
                raise Q.QualityError(say("a score is 1 to {max}", max=top))
            cols[k] = d[k]
    return cols


def save(conn, email: str, ncr_id: int, line_id: int | None, d: dict) -> dict:
    """Add a nonconformity, or change what is said about one: nothing the inspection counted can be changed."""
    with conn.transaction():
        row = _open(conn, ncr_id)
        old = None
        if line_id is not None:
            old = conn.execute("select * from ncr_lines where id = %s and ncr_id = %s and withdrawn is null",
                               (line_id, ncr_id)).fetchone()
            if old is None:
                raise KeyError(line_id)
        cols = _typed(conn, d, old)
        if old is None:
            if not cols.get("description") or "severity" not in cols:
                raise Q.QualityError(say("say what is wrong and how severe it is"))
            no = conn.execute("select coalesce(max(no), 0) + 1 as n from ncr_lines where ncr_id = %s",
                              (ncr_id,)).fetchone()["n"]
            cols |= {"ncr_id": ncr_id, "no": no, "updated_by": email}
            line = conn.execute(f"insert into ncr_lines ({', '.join(cols)}) values "  # noqa: S608 - fixed names
                                f"({', '.join(['%s'] * len(cols))}) returning *", tuple(cols.values())).fetchone()
        else:
            if cols.get("description") == "":
                raise Q.QualityError(say("say what is wrong and how severe it is"))
            cols["updated_by"] = email
            line = conn.execute(f"update ncr_lines set {', '.join(f'{k} = %s' for k in cols)}, "  # noqa: S608
                                "updated_at = now() where id = %s returning *",
                                (*cols.values(), old["id"])).fetchone()
        _raise(conn, row, line["severity"])
        Q.log(conn, "ncr", ncr_id, email, "nonconformity added" if old is None else "nonconformity changed",
              f"{line['no']}: {line['description']}")
    return line


def withdraw(conn, email: str, ncr_id: int, line_id: int, reason: str) -> None:
    if not reason.strip():
        raise Q.QualityError(say("give the reason"))
    with conn.transaction():
        _open(conn, ncr_id)
        x = conn.execute("update ncr_lines set withdrawn = %s, updated_by = %s, updated_at = now() where id = %s and "
                         "ncr_id = %s and withdrawn is null returning no, description",
                         (reason.strip()[:1000], email, line_id, ncr_id)).fetchone()
        if x is None:
            raise KeyError(line_id)
        Q.log(conn, "ncr", ncr_id, email, "nonconformity withdrawn", f"{x['no']}: {reason.strip()}")


def _raise(conn, row: dict, severity: str) -> None:
    """A critical or major nonconformity makes the report a major one; it is never lowered here."""
    if severity != "minor" and row["severity"] != "major":
        conn.execute("update ncr_records set severity = 'major', updated_at = now() where id = %s", (row["id"],))


# ---------------------------------------------------------------- from an inspection in layers

def from_inspection(conn, email: str, ins: dict, found: list[dict], description: str) -> dict:
    """The report of a rejected lot: the open one of the same supplier and purchase order, or a new one. The same
    defect on the same layer is one nonconformity, with each item's share."""
    po = ins["po_no"]
    row = None
    if po:
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"wqo-ncr-po:{ins['supplier']}:{po}",))
        row = conn.execute("select * from ncr_records where supplier = %s and po_no = %s and status = 'open' order by "
                           "id limit 1 for update", (ins["supplier"], po)).fetchone()
    if row is None:
        title = say("Rejected items of purchase order {po}", po=po) if po else \
            say("Rejected {item_code} ({name})", item_code=ins["item_code"], name=ins["name"])
        row = Q.create_ncr(conn, email, title=title, description=description, item_code=ins["item_code"],
                           receipt=ins["receipt"], supplier=ins["supplier"], quantity=ins["lot_qty"],
                           severity="major" if any(r["severity"] != "minor" for r in found) else "minor")
        conn.execute("update ncr_records set po_no = %s where id = %s", (po, row["id"]))
    else:
        conn.execute("update ncr_records set item_code = case when item_code = %s then item_code end, quantity = "
                     "coalesce(quantity, 0) + %s, description = left(description || E'\\n' || %s, 20000), updated_at = "
                     "now() where id = %s",
                     (ins["item_code"], ins["lot_qty"], description, row["id"]))
        Q.log(conn, "ncr", row["id"], email, "updated", say("{item} added from {name}", item=ins["item_code"],
                                                            name=ins["name"]))
    for r in found:
        key = "|".join((r["layer"], r["characteristic"], r["defect"], r["severity"]))
        share = {"item_code": ins["item_code"], "layer": r["layer"], "failed": r["failed"], "n": r["n"],
                 "inspection_id": ins["id"]}
        line = conn.execute("select id from ncr_lines where ncr_id = %s and source = %s and withdrawn is null",
                            (row["id"], key)).fetchone()
        if line:
            conn.execute("update ncr_lines set rates = rates || %s, updated_by = %s, updated_at = now() where id = %s",
                         (Jsonb([share]), email, line["id"]))
        else:
            conn.execute("insert into ncr_lines (ncr_id, no, requirement, description, severity, source, rates, "
                         "updated_by) values (%s, (select coalesce(max(no), 0) + 1 from ncr_lines where ncr_id = %s), "
                         "%s, %s, %s, %s, %s, %s)",
                         (row["id"], row["id"], r["characteristic"],
                          f"{r['layer']}: {r['defect'] or r['characteristic']}", r["severity"], key, Jsonb([share]),
                          email))
        _raise(conn, row, r["severity"])
    return Q.ncr(conn, row["id"])


# ---------------------------------------------------------------- disposition, risk and signing

def missing(x: dict, types: dict, scale: dict | None) -> list[str]:  # noqa: PLR0912
    """What a nonconformity still needs before its disposition can be submitted."""
    if x["withdrawn"]:
        return []
    t = types.get(x["disposition"] or "")
    if t is None:
        return [say("a disposition")]
    out = []
    if t["instructions"] and not x["instructions"]:
        out.append(say("the work instructions"))
    if t["deviation"] and not x["scope"]:
        out.append(say("what the deviation is for (a purchase order, or how long)"))
    if t["as_is"] and x["severity"] == "critical":
        if not x["pieces"]:
            out.append(say("what happens with each nonconforming piece"))
        if not x["lot_reason"]:
            out.append(say("why the rest of the lot may be released"))
    if t["deviation"] and scale:
        if not all(x[k] for k in SCORES):
            out.append(say("the risk scores"))
        elif max(x[k] for k in SCORES) > scale["max"]:
            out.append(say("risk scores from 1 to {max}", max=scale["max"]))
        else:
            b = band(scale, x["sev"] * x["occ"] * x["det"])
            if b["block"]:
                out.append(say("another disposition: with RPN {rpn} a deviation is not permitted",
                               rpn=x["sev"] * x["occ"] * x["det"]))
        if not x["risk"] or not x["rationale"]:
            out.append(say("the risk and why it is scored so"))
    return out


def submit(conn, ncr_id: int, email: str, reason: str) -> dict:
    """Submit the dispositions of every nonconformity in the report at once."""
    row = Q.ncr(conn, ncr_id)
    lines = of(conn, ncr_id)
    cfg, _ = Q._step(conn, "ncr", row, "disposition", email,
                     {"disposition": "-", "disposition_qty": 1, "disposition_reason": "-"})
    if not lines:
        raise Q.QualityError(say("this report has no separate nonconformities"))
    types, scale = Q.disposition_types(conn, False), settings(conn)["scale"]
    gaps = [f"{x['no']}: {Q.join(m)}" for x in lines if (m := missing(x, types, scale))]
    if gaps:
        raise Q.QualityError(say("still needed: {list}", list=Q.join(gaps, "; ")))
    codes = list(dict.fromkeys(x["disposition"] for x in lines))
    code = codes[0] if len(codes) == 1 else "several"
    needs = any(types[c]["requires_approval"] for c in codes) or _two(lines, types)
    qty = row["quantity"] or sum(r["failed"] for x in lines for r in x["rates"])
    if not qty:
        raise Q.QualityError(say("say how many units failed, at least in one nonconformity"))
    reason = reason.strip() or Q.join(f"{x['no']}: {I18N.label(types[x['disposition']]['name'])}" for x in lines)
    Q._step(conn, "ncr", row, "disposition", email,
            {"disposition": code, "disposition_qty": qty, "disposition_reason": reason})
    with conn.transaction():
        row = Q._set(conn, "ncr_records", ncr_id, status=W.target(cfg, "disposition", needs), disposition=code,
                     disposition_qty=qty, disposition_reason=reason, disposition_by=email)
        Q.log(conn, "ncr", ncr_id, email, "disposition submitted", Q.join(
            [f"{x['no']}: {I18N.label(types[x['disposition']]['name'])}" for x in lines], "; "))
    return row


def _two(lines: list[dict], types: dict) -> bool:
    """A critical nonconformity used as it is: two people sign besides the one who submits (never switched off)."""
    return any(x["severity"] == "critical" and x["disposition"] and types[x["disposition"]]["as_is"] for x in lines)


def signed(conn, ncr_id: int) -> list[dict]:
    """Who signed since the disposition was last submitted."""
    rows = conn.execute("select email, function, note, at from ncr_board_signs where ncr_id = %s and at > (select "
                        "max(at) from quality_log where kind = 'ncr' and ref_id = %s and action = 'disposition "
                        "submitted') order by id", (ncr_id, ncr_id)).fetchall()
    return [{**r, "at": r["at"].isoformat()} for r in rows]


def waiting_for(conn, row: dict) -> dict:
    """Who still has to sign: the rest of the board, and how many signatures at least. People who join when needed
    may sign and are not waited for (ADR-0070)."""
    have = {s["email"] for s in signed(conn, row["id"])}
    board = [b for b in settings(conn)["board"] if b["email"] != row["disposition_by"]]
    least = 2 if _two(of(conn, row["id"]), Q.disposition_types(conn, False)) else 1
    left = [b for b in board if b["email"] not in have and not b.get("optional")]
    may = [b for b in board if b["email"] not in have and b.get("optional")]
    return {"people": left, "may": may, "more": max(len(left), least - len(have), 0), "board": bool(board)}


def on_board(conn, email: str) -> bool:
    return any(b["email"] == email for b in settings(conn)["board"])


def sign(conn, row: dict, user: dict, note: str = "") -> bool:
    """One signature under the disposition. True once nobody else has to sign. The caller checked the password."""
    w = waiting_for(conn, row)
    if user["email"] in {s["email"] for s in signed(conn, row["id"])}:
        raise Q.QualityError(say("you signed this already"))
    b = next((x for x in [*w["people"], *w["may"]] if x["email"] == user["email"]), None)
    if w["people"] and b is None:
        raise PermissionError(say("the review board signs this: {people}",
                                  people=Q.join(x["email"] for x in w["people"])))
    for x in of(conn, row["id"]):
        s = settings(conn)["scale"]
        if s and all(x[k] for k in SCORES) and band(s, x["sev"] * x["occ"] * x["det"])["capa"] and not conn.execute(
                "select 1 from capa_ncrs where ncr_id = %s", (row["id"],)).fetchone():
            raise Q.QualityError(say("nonconformity {no}: at this risk a corrective action is linked first",
                                     no=x["no"]))
    conn.execute("insert into ncr_board_signs (ncr_id, email, function, note) values (%s, %s, %s, %s)",
                 (row["id"], user["email"], b["function"] if b else "", note.strip()[:1000]))
    if w["people"] and b["email"] not in {x["email"] for x in w["people"]}:
        return False                                    # someone who joined when needed: the others still sign
    return w["more"] <= 1
