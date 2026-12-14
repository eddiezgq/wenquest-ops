"""Skip-lot for general characteristics, step 42f (ADR-0042 §6). Plain code: no AI, no network, no database.

A characteristic of an inspection plan marked ``skip_lot`` (a general one) may be tested on one lot in every ``every``
lots once a supplier's item has earned it; the others — critical and major ones — are tested on every lot. The company
sets the rule (no default: until it is set, every characteristic is tested on every lot):

    qualify  how many lots in a row must be accepted, with the skip-lot characteristics tested and conforming
    every    then those characteristics are tested on one lot in this many

Code suggests the switch and a person confirms it, as for tightened and reduced inspection. Any rejected lot, or a
skip-lot characteristic that does not conform when tested, suggests going back to every lot.
"""

from __future__ import annotations

from wqops.i18n import say

MAX_EVERY = 20


class SkipError(ValueError):
    pass


def check_rule(qualify, every) -> list[str]:
    errs = []
    if type(qualify) is not int or qualify < 2:
        errs.append(say("lots in a row to qualify: a whole number, at least 2"))
    if type(every) is not int or not 2 <= every <= MAX_EVERY:
        errs.append(say("test one lot in every: a whole number from 2 to {n}", n=MAX_EVERY))
    return errs


def due(every: int, since_tested: int) -> bool:
    """Whether the skip-lot characteristics are tested on this lot: every lot at 1; otherwise when ``every - 1`` lots
    have gone by without them since they were last tested."""
    return every <= 1 or since_tested >= every - 1


def suggest(rule: dict | None, every: int, lots: list[dict]) -> dict | None:
    """What to switch to, given the lots decided since the last switch (oldest first), each
    ``{"result": "accept" | "reject", "skip_ok": True | False | None}`` (None: the skip-lot characteristics were not
    tested on that lot). A suggestion only."""
    if every > 1:
        bad = [i for i, x in enumerate(lots, start=1) if x["result"] == "reject" or x["skip_ok"] is False]
        if bad:
            return {"to": 1, "reason": say("back to every lot: lot {i} since the switch was rejected or a skip-lot "
                                           "characteristic did not conform", i=bad[0])}
        return None
    if not rule:
        return None
    tail = lots[-rule["qualify"]:]
    if len(tail) == rule["qualify"] and all(x["result"] == "accept" and x["skip_ok"] is True for x in tail):
        return {"to": rule["every"], "reason": say("the last {n} lots accepted with every skip-lot characteristic "
                                                   "conforming: test them on one lot in {every}",
                                                   n=rule["qualify"], every=rule["every"])}
    return None
