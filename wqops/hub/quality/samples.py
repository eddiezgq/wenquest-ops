"""Retained samples (ADR-0069): put away, looked at from time to time, taken out only when Quality approves it, and
disposed of only when their time is over and nothing about the lot is open. Nothing is deleted.

Plain code: no AI, no network (tests/test_isolation.py)."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from wqops.hub import accounts as A
from wqops.hub.docs import lists as DL
from wqops.hub.quality import records as Q
from wqops.hub.quality import sample_rules as R
from wqops.i18n import say

TEXTS = {"item_code": 140, "description": 300, "lot_no": 100, "po_no": 100, "supplier": 200, "place": 200, "note": 2000,
         "few_reason": 1000}
FIXED = {"item_code", "lot_no", "qty", "retained_on", "few_reason"}


class SampleError(Q.QualityError):
    pass


def _iso(row: dict) -> dict:
    return {k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in row.items()}


def log(conn, sid: int, email: str | None, action: str, note: str = "") -> None:
    conn.execute("insert into sample_log (sample_id, email, action, note) values (%s, %s, %s, %s)",
                 (sid, email, action, (note or "")[:2000]))


def settings(conn) -> dict:
    r = conn.execute("select min_years, after_expiry, check_months, quantities, set_by, set_at from sample_settings"
                     ).fetchone()
    return _iso(r) if r else {"min_years": None, "after_expiry": None, "check_months": None, "quantities": [],
                              "set_by": None, "set_at": None}


def _whole(v, low: int, high: int, what: str) -> int | None:
    if v in (None, ""):
        return None
    if type(v) is not int or not low <= v <= high:
        raise SampleError(say("{what}: a whole number from {low} to {high}", what=what, low=low, high=high))
    return v


def set_settings(conn, email: str, d: dict) -> dict:
    """The company's periods, how often samples are looked at, and how many of each product are kept."""
    years = _whole(d.get("min_years"), 0, 50, say("years kept at least"))
    after = _whole(d.get("after_expiry"), 0, 50, say("years after expiry"))
    months = _whole(d.get("check_months"), 1, 60, say("months between checks"))
    if (years is None) != (after is None):
        raise SampleError(say("give both periods or neither"))
    rows = d.get("quantities") or []
    if not isinstance(rows, list) or len(rows) > 200 or not all(isinstance(x, dict) for x in rows):
        raise SampleError(say("the quantities are a list"))
    clean = []
    for x in rows:
        name, items = str(x.get("name") or "").strip()[:120], str(x.get("items") or "").strip()[:4000]
        qty = _whole(x.get("qty"), 1, 100000, name or say("quantity"))
        if not name or not items or qty is None:
            raise SampleError(say("each product has a name, its items and a quantity"))
        clean.append({"name": name, "items": items, "qty": qty})
    with conn.transaction():
        conn.execute("insert into sample_settings (min_years, after_expiry, check_months, quantities, set_by) values "
                     "(%s, %s, %s, %s, %s) on conflict (only_one) do update set min_years = excluded.min_years, "
                     "after_expiry = excluded.after_expiry, check_months = excluded.check_months, quantities = "
                     "excluded.quantities, set_by = excluded.set_by, set_at = now()",
                     (years, after, months, Jsonb(clean), email))
        A.event(conn, email, "sample_settings_saved", f"{years} years, {after} after expiry, {len(clean)} products")
    return settings(conn)


def get(conn, sid: int) -> dict:
    row = conn.execute("select * from samples where id = %s", (sid,)).fetchone()
    if row is None:
        raise KeyError(sid)
    return row


def moves(conn, sid: int) -> list[dict]:
    return conn.execute("select * from sample_moves where sample_id = %s order by id", (sid,)).fetchall()


def _day(v) -> dt.date | None:
    if v in (None, ""):
        return None
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError as exc:
        raise SampleError(say("a date looks like 2026-10-31")) from exc


def _clean(d: dict, today: dt.date) -> dict:
    out = {k: str(d[k] or "").strip()[:n] for k, n in TEXTS.items() if k in d}
    for k in ("received_on", "retained_on", "expires_on"):
        if k in d:
            out[k] = _day(d[k])
    if any(out.get(k) and out[k] > today for k in ("received_on", "retained_on")):
        raise SampleError(say("a sample is received and put away today or before"))
    if "qty" in d:
        out["qty"] = _whole(d["qty"], 1, 100000, say("quantity"))
    if "conditions" in d:
        if d["conditions"] not in ("", None, *R.CONDITIONS):
            raise SampleError(say("choose how it is stored from the list"))
        out["conditions"] = d["conditions"] or ""
    for k in ("conditions_ok", "no_expiry"):
        if k in d:
            if d[k] is not None and type(d[k]) is not bool:
                raise SampleError(say("answer yes or no"))
            out[k] = d[k] if k == "conditions_ok" else bool(d[k])
    return out


def _until(conn, s: dict) -> dt.date | None:
    st = settings(conn)
    return R.keep_until(s["retained_on"], s.get("expires_on"), bool(s.get("no_expiry")), min_years=st["min_years"],
                        after_expiry=st["after_expiry"])


def create(conn, email: str, d: dict, today: dt.date) -> dict:
    f = _clean(d, today)
    if d.get("inspection_id"):
        i = conn.execute("select * from iqc_inspections where id = %s and status <> 'void'",
                         (d["inspection_id"],)).fetchone()
        if i is None:
            raise KeyError(d["inspection_id"])
        f["inspection_id"] = i["id"]
        for k, v in (("item_code", i["item_code"]), ("lot_no", i["lot_no"]), ("po_no", i["po_no"]),
                     ("supplier", i["supplier"]), ("expires_on", i["exp_date"])):
            if not f.get(k) and v:
                f[k] = v
    f["retained_on"] = f.get("retained_on") or today
    lacks = [say(w) for k, w in (("item_code", "the item"), ("lot_no", "the lot number"), ("qty", "how many"),
                                 ("place", "where they are")) if not f.get(k)]
    if lacks:
        raise SampleError(say("still needed: {list}", list=Q.join(lacks)))
    if f.get("no_expiry") and f.get("expires_on"):
        raise SampleError(say("it has an expiry date or it has none, not both"))
    need = R.required(settings(conn)["quantities"], f["item_code"])
    if need and f["qty"] < need["qty"] and not f.get("few_reason"):
        raise SampleError(say("{n} are kept of {product}: say why there are fewer", n=need["qty"],
                              product=need["name"]))
    f["keep_until"] = _until(conn, f)
    with conn.transaction():
        f |= {"name": Q._next_name(conn, "samples", "SMP"), "created_by": email}
        row = conn.execute(f"insert into samples ({', '.join(f)}) values ({', '.join(['%s'] * len(f))}) "  # noqa: S608
                           "returning *", list(f.values())).fetchone()
        log(conn, row["id"], email, "put away", f"{row['qty']}, {row['place']}" + (
            f"; {row['few_reason']}" if row["few_reason"] else ""))
    return row


def update(conn, email: str, sid: int, d: dict, today: dt.date) -> dict:
    """Where it is, how it is stored, its dates; not what it is, how many or since when."""
    s = get(conn, sid)
    f = {k: v for k, v in _clean(d, today).items() if v != s[k]}
    if set(f) & FIXED:
        raise SampleError(say("the item, lot, quantity and day of a sample are fixed"))
    if f.get("place") == "":
        raise SampleError(say("still needed: {list}", list=say("where they are")))
    if not f:
        return s
    new = {**s, **f}
    if new["no_expiry"] and new["expires_on"]:
        raise SampleError(say("it has an expiry date or it has none, not both"))
    if {"expires_on", "no_expiry"} & set(f):
        until = _until(conn, new)
        # a period made longer for a reason is not made shorter by this
        f["keep_until"] = max(until, s["keep_until"]) if until and s["extended"] and s["keep_until"] else until
        if until is None and s["extended"]:
            f["keep_until"] = s["keep_until"]
    with conn.transaction():
        row = Q._set(conn, "samples", sid, **f)
        log(conn, sid, email, "changed", "; ".join(f"{k}: {s[k] if s[k] not in (None, '') else '-'} -> "
                                                   f"{v if v not in (None, '') else '-'}" for k, v in f.items()))
    return row


def extend(conn, email: str, sid: int, until, *, reason: str, today: dt.date) -> dict:
    s, new = get(conn, sid), _day(until)
    if new is None or new <= max(s["keep_until"] or today, today):
        raise SampleError(say("give a later day than now"))
    if not reason.strip():
        raise SampleError(say("give the reason"))
    with conn.transaction():
        row = Q._set(conn, "samples", sid, keep_until=new, extended=reason.strip()[:1000])
        log(conn, sid, email, "kept longer", f"{new.isoformat()}: {reason.strip()}")
    return row


def open_matters(conn, s: dict) -> list[str]:
    """Complaints and nonconformance reports about the same lot that are not closed."""
    lot, item = s["lot_no"].strip().lower(), s["item_code"].lower()
    return [r["name"] for r in conn.execute(
        "select name from complaints where lower(btrim(lot_no)) = %(l)s and status not in ('closed', 'cancelled') and "
        "(item_code is null or lower(item_code) = %(i)s) union select n.name from ncr_records n join iqc_inspections q "
        "on q.ncr_id = n.id where lower(btrim(q.lot_no)) = %(l)s and lower(q.item_code) = %(i)s and n.status not in "
        "('closed', 'cancelled') order by 1", {"l": lot, "i": item})]


def _may_dispose(conn, s: dict, today: dt.date) -> None:
    if s["keep_until"] is None:
        raise SampleError(say("it is not known how long this sample is kept: enter its expiry date first"))
    if s["keep_until"] >= today:
        raise SampleError(say("this sample is kept until {day}", day=s["keep_until"].isoformat()))
    held = open_matters(conn, s)
    if held:
        raise SampleError(say("not while this is open: {list}", list=Q.join(held)))


def ask(conn, email: str, sid: int, d: dict, today: dt.date) -> dict:
    """Someone wants to take pieces out, to use them or to dispose of them."""
    s, ms = get(conn, sid), moves(conn, sid)
    if d.get("kind") not in ("use", "dispose"):
        raise SampleError(say("say whether the pieces are used or disposed of"))
    qty = _whole(d.get("qty"), 1, 100000, say("quantity"))
    if any(m["decision"] is None for m in ms):
        raise SampleError(say("another request about this sample waits for a decision"))
    if qty is None or qty > R.left(s["qty"], ms):
        raise SampleError(say("{n} are left", n=R.left(s["qty"], ms)))
    if not str(d.get("reason") or "").strip():
        raise SampleError(say("give the reason"))
    if d["kind"] == "dispose":
        _may_dispose(conn, s, today)
    with conn.transaction():
        conn.execute("insert into sample_moves (sample_id, kind, qty, reason, ref, asked_by) values (%s, %s, %s, %s, "
                     "%s, %s)", (sid, d["kind"], qty, str(d["reason"]).strip()[:1000],
                                 str(d.get("ref") or "").strip()[:200], email))
        log(conn, sid, email, "asked to use" if d["kind"] == "use" else "asked to dispose",
            f"{qty}: {str(d['reason']).strip()}")
    return s


def decide(conn, user: dict, sid: int, password: str, approve, note: str, today: dt.date) -> dict:  # noqa: PLR0917
    """Quality approves the removal or refuses it, signed; never the one who asked."""
    s = get(conn, sid)
    m = next((x for x in moves(conn, sid) if x["decision"] is None), None)
    if m is None:
        raise SampleError(say("nothing waits for a decision"))
    if type(approve) is not bool:
        raise SampleError(say("approve it or refuse it"))
    if m["asked_by"] == user["email"]:
        raise PermissionError(say("someone other than the one who asked decides"))
    if not approve and not note.strip():
        raise SampleError(say("give the reason"))
    if approve and m["kind"] == "dispose":
        _may_dispose(conn, s, today)                    # a complaint may have come in since it was asked
    Q.check_signer(conn, user, password)
    with conn.transaction():
        done = {"done_on": today, "done_by": user["email"], "back": 0} if approve and m["kind"] == "dispose" else {}
        cols = {"decision": "approved" if approve else "refused", "decided_by": user["email"],
                "decided_at": dt.datetime.now(dt.UTC), "refused": "" if approve else note.strip()[:1000], **done}
        n = conn.execute("update sample_moves set " + ", ".join(f"{k} = %s" for k in cols)  # noqa: S608 - fixed names
                         + " where id = %s and decision is null returning id", (*cols.values(), m["id"])).fetchone()
        if n is None:
            raise SampleError(say("nothing waits for a decision"))
        Q._sign(conn, user, (say("Disposal approved") if m["kind"] == "dispose" else say("Removal approved"))
                if approve else say("Removal refused"), "sample", sid, s["name"])
        log(conn, sid, user["email"], cols["decision"], f"{m['qty']}. {note.strip()}".strip())
    return s


def result(conn, email: str, sid: int, back, *, finding: str, today: dt.date) -> dict:
    """What came of the pieces taken out: how many are back on the shelf, and what was seen."""
    s = get(conn, sid)
    m = next((x for x in moves(conn, sid) if x["decision"] == "approved" and x["done_on"] is None), None)
    if m is None:
        raise SampleError(say("no pieces are out"))
    n = _whole(back, 0, m["qty"], say("how many came back"))
    if n is None:
        raise SampleError(say("say how many came back, 0 if none"))
    if not finding.strip():
        raise SampleError(say("write what was seen"))
    with conn.transaction():
        conn.execute("update sample_moves set back = %s, finding = %s, done_by = %s, done_on = %s where id = %s",
                     (n, finding.strip()[:4000], email, today, m["id"]))
        log(conn, sid, email, "result written", say("{n} back; {text}", n=n, text=finding.strip()))
    return s


def check(conn, email: str, sid: int, d: dict, today: dt.date) -> dict:
    s = get(conn, sid)
    if R.left(s["qty"], moves(conn, sid)) < 1:
        raise SampleError(say("nothing of this sample is left"))
    keys = ("place_ok", "label_ok", "pack_ok")
    if any(type(d.get(k)) is not bool for k in keys):
        raise SampleError(say("answer yes or no for the place, the label and the packaging"))
    note = str(d.get("note") or "").strip()[:1000]
    if not all(d[k] for k in keys) and not note:
        raise SampleError(say("write what is not in order"))
    with conn.transaction():
        conn.execute("insert into sample_checks (sample_id, on_day, place_ok, label_ok, pack_ok, note, email) values "
                     "(%s, %s, %s, %s, %s, %s, %s)", (sid, today, *(d[k] for k in keys), note, email))
        log(conn, sid, email, "looked at", note)
    return s


def _whole_view(conn, rows: list[dict], today: dt.date) -> list[dict]:
    """The samples with what follows from their removals and checks."""
    st, ids = settings(conn), [s["id"] for s in rows]
    ms: dict[int, list] = {i: [] for i in ids}
    for m in conn.execute("select * from sample_moves where sample_id = any(%s) order by id", (ids,)):
        ms[m["sample_id"]].append(m)
    seen = {r["sample_id"]: r["d"] for r in conn.execute(
        "select sample_id, max(on_day) as d from sample_checks where sample_id = any(%s) group by 1", (ids,))}
    out = []
    for s in rows:
        mine = ms[s["id"]]
        n, due = R.left(s["qty"], mine), R.check_due(s["retained_on"], seen.get(s["id"]), st["check_months"])
        need = R.required(st["quantities"], s["item_code"])
        out.append({**s, "left": n, "state": R.state(s["qty"], mine), "last_check": seen.get(s["id"]),
                    "check_due": due if n else None, "check_late": bool(n and due and due < today),
                    "over": bool(n and s["keep_until"] and s["keep_until"] < today),
                    "waits": any(m["decision"] is None for m in mine), "required": need, "moves": mine})
    return out


SHOW = {"live": lambda x: x["state"] in ("retained", "in use"), "waits": lambda x: x["waits"],
        "over": lambda x: x["over"], "check": lambda x: x["check_late"],
        "gone": lambda x: x["state"] in ("depleted", "disposed"), "all": lambda x: True}


def listing(conn, show: str, q: str, today: dt.date) -> dict:
    rows = _whole_view(conn, conn.execute("select * from samples order by id desc").fetchall(), today)
    counts = {k: sum(f(x) for x in rows) for k, f in SHOW.items()}
    k = q.strip().lower()
    got = [x for x in rows if SHOW.get(show, SHOW["live"])(x) and (not k or any(
        k in str(x[f]).lower() for f in ("name", "item_code", "lot_no", "po_no", "supplier", "place", "description")))]
    return {"samples": [_iso({a: b for a, b in x.items() if a != "moves"}) for x in got[:500]], "found": len(got),
            "counts": counts}


def view(conn, sid: int, today: dt.date) -> dict:
    x = _whole_view(conn, [get(conn, sid)], today)[0]
    ins = conn.execute("select id, name from iqc_inspections where id = %s", (x["inspection_id"],)).fetchone() \
        if x["inspection_id"] else None
    return {**_iso(x), "moves": [_iso(m) for m in x["moves"]], "inspection": ins, "open": open_matters(conn, x),
            "condition_names": {k: say(v) for k, v in R.CONDITIONS.items()},
            "checks": [_iso(r) for r in conn.execute("select * from sample_checks where sample_id = %s "
                                                     "order by id desc", (sid,)).fetchall()],
            "history": [_iso(r) for r in conn.execute("select at, email, action, note from sample_log where "
                                                      "sample_id = %s order by id", (sid,)).fetchall()],
            "signatures": Q.signatures(conn, "sample", sid)}


def for_lots(conn) -> list[dict]:
    """As the lot's story reads the old register of retained samples (lots_bought.py)."""
    return [{"id": s["id"], "item": s["item_code"], "lot": s["lot_no"], "qty": s["qty"], "place": s["place"],
             "put_on": s["retained_on"].isoformat(), "supplier": s["supplier"]}
            for s in conn.execute("select * from samples order by id")]


def book(conn, company: str, today: dt.date, tz: ZoneInfo) -> bytes:
    """The retention log, made from the records: one line for a sample and each time pieces were taken out."""
    head = [say(x) for x in ("Number", "Item", "Description", "Lot number", "Purchase order", "Supplier", "Received on",
                             "Put away on", "Quantity", "Left", "Where they are", "Stored", "Storage as required",
                             "Expires on", "Keep until", "Status", "Reason for removal", "Taken out on",
                             "Pieces taken", "Reference", "Approved by", "Put away by", "Result", "Last looked at",
                             "Note")]
    rows = []
    for s in reversed(_whole_view(conn, conn.execute("select * from samples order by id desc").fetchall(), today)):
        ok = None if s["conditions_ok"] is None else say("Y") if s["conditions_ok"] else say("N")
        for m in [x for x in s["moves"] if x["decision"] == "approved"] or [None]:
            rows.append([s["name"], s["item_code"], s["description"], s["lot_no"], s["po_no"], s["supplier"],
                         s["received_on"], s["retained_on"], s["qty"], s["left"], s["place"],
                         say(R.CONDITIONS[s["conditions"]]) if s["conditions"] else None, ok,
                         say("none::no expiry date") if s["no_expiry"] else s["expires_on"], s["keep_until"],
                         Q.word(s["state"]), m and m["reason"], m and m["decided_at"].astimezone(tz).date(),
                         m and m["qty"], m and m["ref"], m and m["decided_by"], s["created_by"], m and m["finding"],
                         s["last_check"], s["note"]])
    return DL.book([(say("Retained samples"), head, rows)], company, today)
