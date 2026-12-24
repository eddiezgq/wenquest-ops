"""Rules of retained samples (ADR-0069): how long one is kept, how many a product needs, what is left and its state.
What is not known stays unknown. Pure functions: no database, no AI, no network."""

from __future__ import annotations

import datetime as dt
import fnmatch
import re

CONDITIONS = {"ambient": "Ambient", "room": "Controlled room temperature", "cold": "Refrigerated", "frozen": "Frozen",
              "other": "condition::Other"}


def add_months(day: dt.date, n: int) -> dt.date:
    """n months later; 29 February and the 31st fall on the last day of a shorter month."""
    y, m = divmod(day.year * 12 + day.month - 1 + n, 12)
    for d in range(day.day, 27, -1):
        try:
            return dt.date(y, m + 1, d)
        except ValueError:
            continue
    return dt.date(y, m + 1, day.day)


def keep_until(retained_on: dt.date, expires_on: dt.date | None, no_expiry: bool, *, min_years: int | None,
               after_expiry: int | None) -> dt.date | None:
    """The later of the two periods. None when the company set no periods or the expiry date is not known."""
    if min_years is None or after_expiry is None or (expires_on is None and not no_expiry):
        return None
    least = add_months(retained_on, 12 * min_years)
    return least if expires_on is None else max(least, add_months(expires_on, 12 * after_expiry))


def required(quantities: list[dict], item: str) -> dict | None:
    """How many the company keeps of an item: the first row that names it, or its pattern."""
    code = str(item or "").strip().lower()
    for q in quantities:
        if any(fnmatch.fnmatchcase(code, p.lower()) for p in re.split(r"[,;\s]+", q["items"]) if p):
            return {"name": q["name"], "qty": q["qty"]}
    return None


def left(qty: int, moves: list[dict]) -> int:
    """What is on the shelf: approved removals are out until what came back is written."""
    return qty - sum(m["qty"] - (m["back"] or 0) for m in moves if m["decision"] == "approved")


def state(qty: int, moves: list[dict]) -> str:
    live = [m for m in moves if m["decision"] == "approved"]
    if any(m["done_on"] is None and m["kind"] == "use" for m in live):
        return "in use"
    if left(qty, moves) > 0:
        return "retained"
    return "disposed" if any(m["kind"] == "dispose" for m in live) else "depleted"


def check_due(retained_on: dt.date, last: dt.date | None, months: int | None) -> dt.date | None:
    return add_months(last or retained_on, months) if months else None
