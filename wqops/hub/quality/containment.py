"""Structured containment and quantity balance, step 42c (ADR-0042 §3).

Each place where suspect parts of a nonconformance are held is a hold with the quantity held there. What happens to
the parts is appended to the hold (nothing is edited; a wrong entry is voided with the reason):

- from the hold: ``good`` (sorted good), ``scrap``, ``return`` (to the supplier), ``rework`` (sent to rework, with the
  route);
- from rework: ``rework_good`` and ``rework_scrap`` (the result of inspecting the rework again);
- physical counts: ``count_held`` (still in the hold) and ``count_rework`` (still in rework); the latest count holds.

The books balance when

    held      = good + rework + scrap + return + still held
    rework    = rework good + rework scrap + still in rework

A hold with no count of what is still held is unknown, not balanced (a count of 0 says the hold area is empty); with
nothing sent to rework the second line needs no count. A report with holds closes only when every hold balances.
The arithmetic is ``balance``, a pure function; the rest records and reads.

Quick report from the floor: item, quantity, where, an optional photo and note; it opens the report (marked as reported
on the floor) and its first hold. Description and cause are written later by Quality.
"""

from __future__ import annotations

from decimal import Decimal

from wqops.hub.docs import store as F
from wqops.hub.quality import records as Q
from wqops.i18n import say

OUT_OF_HOLD = ("good", "rework", "scrap", "return")
OUT_OF_REWORK = ("rework_good", "rework_scrap")
COUNTS = ("count_held", "count_rework")
KINDS = (*OUT_OF_HOLD, *OUT_OF_REWORK, *COUNTS)
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic"}
MAX_PHOTO = 15 * 1024 * 1024


def _d(x) -> Decimal:
    return Decimal(str(x))


def _num(x: Decimal):
    return int(x) if x == x.to_integral_value() else float(x)


def balance(qty_held, entries: list[dict]) -> dict:
    """The quantity books of one hold from its entries (dicts with id, kind, qty, voids), voided ones left out.
    ``status`` is balanced, unbalanced or unknown; ``why`` says what is off or missing."""
    voided = {e["voids"] for e in entries if e["kind"] == "void"}
    live = [e for e in entries if e["kind"] != "void" and e["id"] not in voided]
    sums = {k: sum((_d(e["qty"]) for e in live if e["kind"] == k), Decimal(0)) for k in (*OUT_OF_HOLD, *OUT_OF_REWORK)}
    last = {k: None for k in COUNTS}
    for e in sorted((e for e in live if e["kind"] in COUNTS), key=lambda e: e["id"]):
        last[e["kind"]] = _d(e["qty"])
    held = _d(qty_held)
    why: list[str] = []
    unknown = False
    out = sum((sums[k] for k in OUT_OF_HOLD), Decimal(0))
    diff_held = diff_rework = None
    if last["count_held"] is None:
        unknown = True
        why.append(say("no count of what is still held (count it; 0 if the hold area is empty)"))
    else:
        diff_held = held - out - last["count_held"]
        if diff_held:
            why.append(say("held {held} but good + rework + scrap + return + still held = {n}",
                           held=_num(held), n=_num(out + last["count_held"])))
    if sums["rework"] or sums["rework_good"] or sums["rework_scrap"] or last["count_rework"] is not None:
        back = sums["rework_good"] + sums["rework_scrap"]
        if last["count_rework"] is None:
            if back != sums["rework"]:
                unknown = True
                why.append(say("no count of what is still in rework"))
            else:
                diff_rework = Decimal(0)
        else:
            diff_rework = sums["rework"] - back - last["count_rework"]
        if diff_rework:
            why.append(say("sent to rework {sent} but rework good + rework scrap + still in rework = {n}",
                           sent=_num(sums["rework"]), n=_num(back + (last["count_rework"] or 0))))
    status = "unbalanced" if (diff_held or diff_rework) else ("unknown" if unknown else "balanced")
    return {"held": _num(held), **{k: _num(v) for k, v in sums.items()},
            "still_held": None if last["count_held"] is None else _num(last["count_held"]),
            "in_rework": None if last["count_rework"] is None else _num(last["count_rework"]),
            "status": status, "why": why}


# ---------------------------------------------------------------- records

def _ncr_open(conn, ncr_id: int) -> dict:
    row = Q.ncr(conn, ncr_id)
    if row["status"] in ("closed", "cancelled"):
        raise Q.QualityError(say("{name} is {status}; its containment cannot change",
                                 name=row["name"], status=Q.word(row["status"])))
    return row


def _qty(x, *, zero: bool = False) -> Decimal:
    try:
        q = _d(x)
    except Exception as exc:
        raise Q.QualityError(say("give the quantity as a number")) from exc
    if not q.is_finite() or q < 0 or (q == 0 and not zero):
        raise Q.QualityError(say("quantity must be above 0") if not zero else say("quantity cannot be below 0"))
    return q


def add_hold(conn, ncr_id: int, email: str, *, location: str, qty, lot_no: str = "") -> dict:
    _ncr_open(conn, ncr_id)
    if not (location or "").strip():
        raise Q.QualityError(say("say where the parts are held"))
    q = _qty(qty)
    with conn.transaction():
        h = conn.execute("insert into ncr_holds (ncr_id, location, lot_no, qty_held, email) values (%s, %s, %s, %s, %s)"
                         " returning *", (ncr_id, location.strip(), (lot_no or "").strip(), q, email)).fetchone()
        Q.log(conn, "ncr", ncr_id, email, "held",
              say("{qty} at {location}", qty=_num(q), location=location.strip())
              + (f" ({lot_no.strip()})" if (lot_no or "").strip() else ""))
    return h


def _hold(conn, hold_id: int) -> dict:
    h = conn.execute("select * from ncr_holds where id = %s", (hold_id,)).fetchone()
    if h is None:
        raise KeyError(hold_id)
    return h


def add_entry(conn, hold_id: int, email: str, *, kind: str, qty, route: str = "", note: str = "") -> dict:
    h = _hold(conn, hold_id)
    _ncr_open(conn, h["ncr_id"])
    if kind not in KINDS:
        raise Q.QualityError(say("what happened is one of: {kinds}", kinds=", ".join(KINDS)))
    q = _qty(qty, zero=kind in COUNTS)
    if kind == "rework" and not (route or "").strip():
        raise Q.QualityError(say("say the rework route"))
    with conn.transaction():
        e = conn.execute("insert into ncr_hold_entries (hold_id, kind, qty, route, note, email) values "
                         "(%s, %s, %s, %s, %s, %s) returning *",
                         (hold_id, kind, q, (route or "").strip(), (note or "").strip(), email)).fetchone()
        Q.log(conn, "ncr", h["ncr_id"], email, "containment",
              f"{h['location']}: {Q.word(kind)} {_num(q)}" + (f" ({route.strip()})" if (route or "").strip() else ""))
    return e


def void_entry(conn, entry_id: int, email: str, reason: str) -> dict:
    e = conn.execute("select * from ncr_hold_entries where id = %s", (entry_id,)).fetchone()
    if e is None:
        raise KeyError(entry_id)
    h = _hold(conn, e["hold_id"])
    _ncr_open(conn, h["ncr_id"])
    if e["kind"] == "void":
        raise Q.QualityError(say("a void cannot be voided"))
    if conn.execute("select 1 from ncr_hold_entries where voids = %s", (entry_id,)).fetchone():
        raise Q.QualityError(say("already voided"))
    if not (reason or "").strip():
        raise Q.QualityError(say("say why the entry is voided"))
    with conn.transaction():
        v = conn.execute("insert into ncr_hold_entries (hold_id, kind, voids, note, email) values "
                         "(%s, 'void', %s, %s, %s) returning *", (h["id"], entry_id, reason.strip(), email)).fetchone()
        Q.log(conn, "ncr", h["ncr_id"], email, "containment entry voided",
              f"{Q.word(e['kind'])} {_num(_d(e['qty']))}: {reason.strip()}")
    return v


def view(conn, ncr_id: int) -> dict:
    """The holds of a report with their entries and books, and whether all of them balance."""
    holds = []
    for h in conn.execute("select * from ncr_holds where ncr_id = %s order by id", (ncr_id,)).fetchall():
        es = conn.execute("select * from ncr_hold_entries where hold_id = %s order by id", (h["id"],)).fetchall()
        voided = {e["voids"] for e in es if e["kind"] == "void"}
        holds.append({"id": h["id"], "location": h["location"], "lot_no": h["lot_no"], "email": h["email"],
                      "at": h["at"].isoformat(), "books": balance(h["qty_held"], es),
                      "entries": [{"id": e["id"], "kind": e["kind"],
                                   "qty": None if e["qty"] is None else _num(_d(e["qty"])),
                                   "route": e["route"], "note": e["note"], "voids": e["voids"],
                                   "voided": e["id"] in voided, "email": e["email"], "at": e["at"].isoformat()}
                                  for e in es]})
    states = {h["books"]["status"] for h in holds}
    status = ("none" if not holds else "unbalanced" if "unbalanced" in states
              else "unknown" if "unknown" in states else "balanced")
    photos = [{"id": p["id"], "content_type": p["content_type"], "email": p["email"], "at": p["at"].isoformat()}
              for p in conn.execute("select * from ncr_photos where ncr_id = %s order by id", (ncr_id,)).fetchall()]
    return {"holds": holds, "status": status, "photos": photos, "kinds": list(KINDS)}


def check_close(conn, ncr_id: int) -> None:
    """Called before a report closes: holds that do not balance, or are not counted, stop it."""
    v = view(conn, ncr_id)
    if v["status"] in ("none", "balanced"):
        return
    bad = [f"{h['location']}: " + "; ".join(h["books"]["why"])
           for h in v["holds"] if h["books"]["status"] != "balanced"]
    raise Q.QualityError(say("the containment quantities do not balance, so the report cannot close: {why}",
                             why=" / ".join(bad)))


# ---------------------------------------------------------------- photos and the quick report

def add_photo(conn, ncr_id: int, email: str, data: bytes, content_type: str) -> dict:
    _ncr_open(conn, ncr_id)
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype not in PHOTO_TYPES:
        raise Q.QualityError(say("a photo is a JPEG, PNG, WebP or HEIC image"))
    if not data or len(data) > MAX_PHOTO:
        raise Q.QualityError(say("a photo is at most {mb} MB", mb=MAX_PHOTO // (1024 * 1024)))
    sha = F.put(data)
    with conn.transaction():
        p = conn.execute("insert into ncr_photos (ncr_id, sha256, content_type, email) values (%s, %s, %s, %s) "
                         "returning *", (ncr_id, sha, ctype, email)).fetchone()
        Q.log(conn, "ncr", ncr_id, email, "photo added", "")
    return p


def photo(conn, ncr_id: int, photo_id: int) -> tuple[bytes, str]:
    p = conn.execute("select * from ncr_photos where id = %s and ncr_id = %s", (photo_id, ncr_id)).fetchone()
    if p is None:
        raise KeyError(photo_id)
    return F.get(p["sha256"]), p["content_type"]


def quick_report(conn, email: str, *, item_code: str, qty, location: str, note: str = "", lot_no: str = "",
                 photos: list[tuple[bytes, str]] | None = None) -> dict:
    """The floor's 30-second report: opens the nonconformance and its first hold. The photos are checked before
    anything is written, so a bad photo does not leave half a report."""
    item_code = (item_code or "").strip()
    location = (location or "").strip()
    if not item_code:
        raise Q.QualityError(say("scan or type the item"))
    if not location:
        raise Q.QualityError(say("say where the parts are held"))
    q = _qty(qty)
    for data, ctype in photos or []:
        if (ctype or "").split(";")[0].strip().lower() not in PHOTO_TYPES or not data or len(data) > MAX_PHOTO:
            raise Q.QualityError(say("a photo is a JPEG, PNG, WebP or HEIC image of at most {mb} MB",
                                     mb=MAX_PHOTO // (1024 * 1024)))
    with conn.transaction():
        row = Q.create_ncr(conn, email, title=say("Reported on the floor: {item} at {location}", item=item_code,
                                                  location=location),
                           description=(note or "").strip()
                           or say("Reported on the floor; Quality writes the description and cause."),
                           item_code=item_code, quantity=float(q))
        conn.execute("update ncr_records set reported_on_floor = true where id = %s", (row["id"],))
        add_hold(conn, row["id"], email, location=location, qty=q, lot_no=lot_no)
        for data, ctype in photos or []:
            add_photo(conn, row["id"], email, data, ctype)
    return Q.ncr(conn, row["id"])
