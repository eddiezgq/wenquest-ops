"""How an estimate is costed and priced (ADR-0037). Plain code: no AI, no network, no database.

For each quantity Q of an estimate:

    operation  = (setup minutes + minutes per piece x Q) / 60 x the work centre's hourly rate
    material   = quantity per piece x unit cost x Q x (1 + material markup)
    outside    = cost per piece x Q x (1 + outside markup)
    price      = (operations + materials + outside) x (1 + price markup)
    unit price = price / Q

Every rate and markup is the company's own; a missing one makes that line, and the price, unknown — never zero.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

MARKUPS = ("material_markup", "outside_markup", "price_markup")
CENT = Decimal("0.01")


def _d(v) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v))
    except ArithmeticError:
        return None


def money(v: Decimal | None) -> float | None:
    return None if v is None else float(v.quantize(CENT, rounding=ROUND_HALF_UP))


def cost(est: dict, rates: dict, settings: dict, qty: int) -> dict:
    """The cost and price of ``qty`` pieces, line by line; None where something it needs is missing."""
    q = Decimal(qty)
    lines, unknown = [], []
    for op in est.get("operations") or []:
        rate, setup, run = _d(rates.get(op.get("work_center"))), _d(op.get("setup_min")), _d(op.get("run_min"))
        v = None if rate is None or setup is None or run is None else (setup + run * q) / 60 * rate
        if v is None:
            unknown.append(op.get("name") or op.get("work_center") or "?")
        lines.append({"kind": "operation", "name": op.get("name"), "cost": v})
    mm, om, pm = (_d(settings.get(k)) for k in MARKUPS)
    for m in est.get("materials") or []:
        per, unit = _d(m.get("qty_per_piece")), _d(m.get("unit_cost"))
        v = None if per is None or unit is None or mm is None else per * unit * q * (1 + mm / 100)
        if v is None:
            unknown.append(m.get("name") or "?")
        lines.append({"kind": "material", "name": m.get("name"), "cost": v})
    for o in est.get("outside") or []:
        per = _d(o.get("cost_per_piece"))
        v = None if per is None or om is None else per * q * (1 + om / 100)
        if v is None:
            unknown.append(o.get("name") or "?")
        lines.append({"kind": "outside", "name": o.get("name"), "cost": v})
    total = None if unknown or not lines else sum(x["cost"] for x in lines)
    price = None if total is None or pm is None else total * (1 + pm / 100)
    return {"qty": qty, "lines": [{**x, "cost": money(x["cost"])} for x in lines], "cost": money(total),
            "price": money(price), "unit_price": money(price / q) if price is not None else None,
            "unknown": unknown + ([] if pm is not None or not lines else ["price markup"])}


def check(est: dict) -> list[str]:
    """What stops confirming: quantities, and every line with a basis (an AI line without one must be changed)."""
    from wqops.i18n import say  # noqa: PLC0415

    errs = []
    qs = est.get("quantities") or []
    if not qs or any(type(q) is not int or q < 1 for q in qs):
        errs.append(say("quantities: whole numbers, at least 1"))
    if not (est.get("operations") or est.get("materials") or est.get("outside")):
        errs.append(say("add an operation, a material or an outside service"))
    for kind in ("operations", "materials", "outside"):
        for x in est.get(kind) or []:
            if x.get("source") == "ai" and not x.get("basis_ok"):
                errs.append(say("{name}: an AI estimate with no basis; change it or say where it comes from",
                                name=x.get("name") or "?"))
    return errs
