"""Lots sold as they were bought (ADR-0064): everything the records say about an item and lot number, who received it,
and the lots a recall of bought goods names. Read only.

Sources: incoming inspections and the old log brought in, nonconformance reports, retained and scrapped pieces,
ERPNext delivery notes and the register of goods sent to customers, complaints and recalls. Lots match by number,
ignoring case and spaces at the ends. A delivery line without a lot number may hold the lot: it is listed as such when
it left after the lot was first seen.

Plain code: no AI, no network (tests/test_isolation.py)."""

from __future__ import annotations

from wqops import i18n as I18N
from wqops.hub.quality import samples as SMP
from wqops.hub.quality import trace as TRC
from wqops.hub.quality import trace_rules as TR
from wqops.hub.system import registers as RG
from wqops.i18n import say

BOOKS = ("past_inspections", "retained_samples", "scrap", "shipments")
FOUND = 60
MAX_LOTS = 200


def _book(conn, name: str) -> list[dict]:
    rows = [{**e["values"], "id": e["id"]} for e in RG.entries(conn, name, with_void=False)]
    return rows + SMP.for_lots(conn) if name == "retained_samples" else rows      # the old book and the records


def _s(v) -> str:
    return str(v if v is not None else "").strip()


def _is(r: dict, lot: str, item: str | None) -> bool:
    return TR.lot_key(r.get("lot")) == lot and (item is None or TR.lot_key(r.get("item")) == TR.lot_key(item))


def _day(v) -> str:
    return _s(v)[:10]


def _inspections(conn, lot: str, item: str | None) -> list[dict]:
    rows = conn.execute(
        "select i.id, i.name, i.item_code, i.lot_no, i.supplier, i.lot_qty, i.n, i.status, i.result, i.defectives, "
        "i.po_no, i.mfg_date, i.exp_date, coalesce(i.signed_at, i.created_at)::date as seen_on, i.ncr_id, "
        "n.name as ncr from iqc_inspections i left join ncr_records n on n.id = i.ncr_id where "
        "lower(btrim(i.lot_no)) = %s and "
        "i.status <> 'void' and (%s::text is null or lower(i.item_code) = lower(%s)) order by i.id",
        (lot, item, item)).fetchall()
    out = [{"id": r["id"], "name": r["name"], "item": r["item_code"], "supplier": _s(r["supplier"]), "po": r["po_no"],
            "lot_qty": r["lot_qty"], "sample": r["n"], "defective": r["defectives"], "on": _day(r["seen_on"]),
            "made_on": _day(r["mfg_date"]), "expires_on": _day(r["exp_date"]), "result": r["status"],
            "ncr_id": r["ncr_id"], "ncr": _s(r["ncr"]), "link": f"/quality/iqc/{r['id']}"} for r in rows]
    out += [{"id": None, "name": say("old log"), "item": _s(r.get("item")), "supplier": _s(r.get("supplier")),
             "po": _s(r.get("po")), "lot_qty": None, "sample": _s(r.get("sample")), "defective": _s(r.get("defective")),
             "on": _day(r.get("inspected_on")), "made_on": _day(r.get("made_on")),
             "expires_on": _day(r.get("expires_on")), "result": "", "ncr_id": None, "ncr": _s(r.get("ncr")),
             "link": f"/system/registers/past_inspections?entry={r['id']}"}
            for r in reversed(_book(conn, "past_inspections")) if _is(r, lot, item)]
    return out


def _sent(conn, lot: str, items: set[str], since: str, *, dns: list[dict] | None = None,
          book: list[dict] | None = None) -> list[dict]:
    """The delivery lines of these items that hold the lot, or may hold it."""
    dns = TRC.notes(conn) if dns is None else dns
    book = _book(conn, "shipments") if book is None else book
    held = TRC.bundles(conn)
    out = []
    for item in sorted(items):
        out += [{**d, "record": None, "source": "erpnext"} for d in TR.deliveries(dns, item, lot, since or None, held)]
    keys = {TR.lot_key(i): i for i in items}
    for r in book:
        item, on = keys.get(TR.lot_key(r.get("item"))), _day(r.get("sent_on"))
        if item is None or not (qty := _number(r.get("qty"))):
            continue
        if TR.lot_key(r.get("lot")) not in ("", lot) or (not _s(r.get("lot")) and since and on < since):
            continue
        out.append({"delivery_note": _s(r.get("document")) or say("line {n}", n=r["id"]), "posting_date": on or None,
                    "customer": None, "customer_name": _s(r.get("customer")), "item_code": item, "lot_no": lot,
                    "qty": qty, "line": -r["id"], "batch_match": "batch" if _s(r.get("lot")) else "item only",
                    "record": None, "source": "register"})
    return TR.merge(out)


def _number(v) -> float:
    """A quantity sent; one that is missing or not a number counts as one line of 1, so nobody is left out."""
    try:
        q = float(_s(v).replace(",", "") or 1)
    except ValueError:
        return 1.0
    return q if q > 0 else 0.0                                 # a return is not a delivery


def story(conn, lot_no: str, item_code: str | None = None) -> dict:
    lot, item = TR.lot_key(lot_no), _s(item_code) or None
    ins = _inspections(conn, lot, item) if lot else []
    keep = [r for r in _book(conn, "retained_samples") if lot and _is(r, lot, item)]
    gone = [r for r in _book(conn, "scrap") if lot and _is(r, lot, item)]
    book = _book(conn, "shipments")
    comps = [dict(r) for r in conn.execute(
        "select id, name, received_on, customer, status, description, item_code, ncr_id from complaints where "
        "lower(btrim(lot_no)) = %s and lot_no <> '' and status <> 'cancelled' and (%s::text is null or "
        "lower(item_code) = lower(%s)) order by id", (lot, item, item))] if lot else []
    items = {x["item"] for x in ins} | {_s(r.get("item")) for r in [*keep, *gone, *(b for b in book if lot and
                                                                                   _is(b, lot, item))]}
    items |= {c["item_code"] for c in comps if c["item_code"]} | ({item} if item else set())
    items = set({TR.lot_key(i): i for i in sorted(items - {""}, reverse=True)}.values())      # one spelling of each
    known = bool(ins or keep or gone or comps or any(_is(b, lot, item) for b in book if lot))
    first = min((d for d in [*(x["received"] for x in _received(conn, lot, item)), *(x["on"] for x in ins)] if d),
                default="")
    ships = _sent(conn, lot, items, first, book=book) if lot and known else []
    ids = sorted({x["ncr_id"] for x in [*ins, *comps] if x["ncr_id"]})
    ncrs = [dict(r) for r in conn.execute(
        "select n.id, n.name, n.title, n.status, n.severity, n.disposition, n.created_at::date as opened_on, "
        "(select string_agg(c.name || ' (' || c.status || ')', ', ' order by c.id) from capa_ncrs l join capas c on "
        "c.id = l.capa_id where l.ncr_id = n.id) as capas from ncr_records n where n.id = any(%s) order by n.id",
        (ids,))] if ids else []
    recalls = [dict(r) for r in conn.execute(
        "select id, name, status, title, coalesce(opened_on, created_at::date) as on_day from recalls where status <> "
        "'cancelled' and exists (select 1 from jsonb_array_elements(lots) x where lower(btrim(x->>'lot_no')) = %s and "
        "(%s::text is null or lower(x->>'item_code') = lower(%s))) order by id", (lot, item, item))] if lot else []
    return {"start": {"kind": "lot", "lot_no": _s(lot_no), "item_code": item}, "found": known,
            "items": sorted(items), "suppliers": sorted({x["supplier"] for x in ins} - {""}),
            "bought": [{"item_code": i, "lot_no": _s(lot_no)} for i in sorted(items)],
            "inspections": ins,
            "ncrs": [TRC._iso(n) | {"disposition": I18N.label((n["disposition"] or "").replace("_", " "))}
                     for n in ncrs],
            "retained": [{"item": _s(r.get("item")), "qty": r.get("qty"), "place": _s(r.get("place")),
                          "on": _day(r.get("put_on"))} for r in keep],
            "scrapped": [{"item": _s(r.get("item")), "qty": r.get("qty"), "on": _day(r.get("scrapped_on"))}
                         for r in gone],
            "shipments": ships, "sent_until": max((_day(b.get("sent_on")) for b in book), default="") or None,
            "customers": sorted({s["customer_name"] or s["customer"] or "" for s in ships} - {""}),
            "item_only": sum(1 for s in ships if s["batch_match"] != "batch"),
            "complaints": [TRC._iso(c) for c in comps], "recalls": [TRC._iso(r) for r in recalls], "lots": [],
            "events": _events(ins, ncrs, keep, gone, ships, comps, recalls)}


def _received(conn, lot: str, item: str | None) -> list[dict]:
    return [{"received": _day(r.get("received_on"))} for r in _book(conn, "past_inspections") if lot and
            _is(r, lot, item)]


def _events(ins, ncrs, keep, gone, ships, comps, recalls) -> list[dict]:  # noqa: PLR0917 - one list per source
    """The lot's life in order of time. Many lines of one kind on one day are one event."""
    out: dict[tuple, dict] = {}

    def add(on: str, kind: str, text: str, link: str | None, n: float = 0) -> None:
        e = out.setdefault((on, kind), {"on": on or None, "kind": kind, "lines": [], "count": 0, "qty": 0.0})
        e["count"] += 1
        e["qty"] += n
        if len(e["lines"]) < 5:
            e["lines"].append({"text": text, "link": link})

    for x in ins:
        bad = _s(x["defective"])
        add(x["on"], "inspected", say("{item}: {bad} defective; samples of {n}", item=x["item"], bad=bad or "–",
                                      n=x["sample"] or "–"), x["link"])
    for n in ncrs:
        add(_day(n["opened_on"]), "nonconformance", f"{n['name']} {n['title']}", f"/quality/ncr/{n['id']}")
    for r in keep:
        add(_day(r.get("put_on")), "retained", f"{_s(r.get('item'))}: {_s(r.get('qty'))}", None)
    for r in gone:
        add(_day(r.get("scrapped_on")), "scrapped", f"{_s(r.get('item'))}: {_s(r.get('qty'))}", None)
    for s in ships:
        add(_day(s["posting_date"]), "sent", f"{s['customer_name'] or s['customer']}: {s['item_code']}, {s['qty']:g}",
            None, float(s["qty"]))
    for c in comps:
        add(_day(c["received_on"]), "complaint", f"{c['name']} {c['customer']}: {c['description'][:120]}",
            f"/quality/complaints/{c['id']}")
    for r in recalls:
        add(_day(r["on_day"]), "recall", f"{r['name']} {r['title']}", f"/quality/recalls/{r['id']}")
    return sorted(out.values(), key=lambda e: (e["on"] or "9999", list(KINDS).index(e["kind"])))


KINDS = ("inspected", "nonconformance", "retained", "scrapped", "sent", "complaint", "recall")


def _all(conn) -> dict[tuple[str, str], dict]:
    """Every item and lot in the records, with where it was seen."""
    out: dict[tuple[str, str], dict] = {}

    def add(item, lot, on, what: str, supplier="") -> None:
        item, lot = _s(item), _s(lot)
        if not lot:
            return
        e = out.setdefault((TR.lot_key(item), TR.lot_key(lot)),
                           {"item_code": item, "lot_no": lot, "supplier": "", "last": "", "seen": []})
        e["last"] = max(e["last"], _day(on))
        e["supplier"] = e["supplier"] or _s(supplier)
        if what not in e["seen"]:
            e["seen"].append(what)

    for r in conn.execute("select item_code, lot_no, supplier, created_at::date as d from iqc_inspections where status "
                          "<> 'void'"):
        add(r["item_code"], r["lot_no"], r["d"], "inspected", r["supplier"])
    for book, what, day in (("past_inspections", "inspected", "inspected_on"), ("shipments", "sent", "sent_on"),
                            ("retained_samples", "retained", "put_on"), ("scrap", "scrapped", "scrapped_on")):
        for r in _book(conn, book):
            add(r.get("item"), r.get("lot"), r.get(day), what, r.get("supplier"))
    for r in conn.execute("select item_code, lot_no, received_on from complaints where status <> 'cancelled'"):
        add(r["item_code"], r["lot_no"], r["received_on"], "complaint")
    return out


def find(conn, q: str) -> list[dict]:
    """Lots whose number or item matches: the same number first, then one that begins with it, newest first."""
    k = TR.lot_key(q)
    if len(k) < 2:
        return []

    def rank(e: dict) -> int | None:
        lot, item = TR.lot_key(e["lot_no"]), TR.lot_key(e["item_code"])
        return 0 if lot == k else 1 if item == k else 2 if lot.startswith(k) else 3 if k in lot else None

    got = [(rank(e), e) for e in _all(conn).values()]
    hit = sorted(((r, e) for r, e in got if r is not None), key=lambda x: x[1]["last"], reverse=True)
    return [e | {"exact": r == 0} for r, e in sorted(hit, key=lambda x: x[0])][:FOUND]


def checked(conn, v) -> list[dict]:
    """The lots a recall names, each once: only lots the records know."""
    from wqops.hub.quality import recall as RC  # noqa: PLC0415 - its error type

    if not isinstance(v, list) or len(v) > MAX_LOTS or not all(
            isinstance(x, dict) and _s(x.get("item_code")) and _s(x.get("lot_no")) for x in v):
        raise RC.RecallError(say("each lot has an item and a lot number"))
    known = _all(conn) if v else {}
    out = {}
    for x in v:
        k = (TR.lot_key(x["item_code"]), TR.lot_key(x["lot_no"]))
        if k not in known:
            raise RC.RecallError(say("nothing is recorded about {item} lot {lot}", item=_s(x["item_code"]),
                                     lot=_s(x["lot_no"])))
        out[k] = {"item_code": known[k]["item_code"], "lot_no": known[k]["lot_no"]}
    return [out[k] for k in sorted(out)]


def shipped(conn, lots: list[dict], dns: list[dict] | None = None) -> list[dict]:
    """Who received these lots; a line that may hold several of them counts once."""
    if not lots:
        return []
    dns, book, out = TRC.notes(conn) if dns is None else dns, _book(conn, "shipments"), []
    for x in lots:
        lot = TR.lot_key(x["lot_no"])
        seen = [d for d in [*(i["on"] for i in _inspections(conn, lot, x["item_code"])),
                            *(r["received"] for r in _received(conn, lot, x["item_code"]))] if d]
        out += [{**s, "lot_no": x["lot_no"]} for s in _sent(conn, lot, {x["item_code"]}, min(seen, default=""),
                                                            dns=dns, book=book)]
    return TR.merge(out)

