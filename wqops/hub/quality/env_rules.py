"""Temperature and humidity: the judgement (ADR-0050). Pure functions: readings and the company's limits in, a result
out. No AI, no network, no database, no clock (tests/test_isolation.py).

A day is ``fail`` when a reading is outside its limits, else ``incomplete`` when a sensor in use has no reading or was
silent for too long, else ``warning`` when a reading reached a warning level, else ``pass``. Without limits a day is
``unknown``, never ``pass``.
"""

from __future__ import annotations

import datetime as dt
from itertools import pairwise
from statistics import median

RESULTS = ("unknown", "pass", "warning", "incomplete", "fail")
NUMBERS = ("min", "warn_low", "warn_high", "max")
SIGN = ("day", "week", "month")                        # how often the reports are signed (ADR-0062)
SLOW = 1.25                                             # this much longer than asked is a setting to correct


class EnvError(ValueError):
    pass


def check_config(c) -> str | None:  # noqa: PLR0911, PLR0912 - one reason after another
    """Why the settings cannot be used, as a message key, or None."""
    if not isinstance(c, dict) or not isinstance(c.get("kinds"), list) or not c["kinds"]:
        return "name at least one kind of sensor with its limits"
    seen = set()
    for k in c["kinds"]:
        if not isinstance(k, dict) or not all(isinstance(k.get(x), str) and k[x].strip()
                                              for x in ("name", "match", "unit")):
            return "each kind has a name, the word in the sensor's name and a unit"
        if k["match"].upper() in seen:
            return "two kinds look for the same word"
        seen.add(k["match"].upper())
        v = [k.get(x) for x in NUMBERS]
        if any(x is not None and (isinstance(x, bool) or not isinstance(x, int | float)) for x in v):
            return "limits are numbers"
        have = [x for x in v if x is not None]
        if v[0] is None and v[3] is None:
            return "each kind needs a lowest or a highest limit"
        if have != sorted(have):
            return "the limits are not in order: lowest, low warning, high warning, highest"
        if type(k.get("limit_fails")) is not bool:
            return "say whether a reading exactly at the limit fails"
    gap = c.get("max_gap_minutes")
    if type(gap) is not int or not 5 <= gap <= 1440:
        return "the longest time without a reading is 5 to 1440 minutes"
    if type(c.get("daily", False)) is not bool:
        return "say whether readings arrive every day by themselves"
    hour = c.get("report_hour", 7)
    if type(hour) is not int or not 0 <= hour <= 23:
        return "the hour of the daily report is 0 to 23"
    if c.get("sign", "day") not in SIGN:
        return "the reports are signed by the day, the week or the month"
    every = c.get("expected_minutes")
    if every is not None and (type(every) is not int or not 1 <= every <= 1440):
        return "how often a sensor should report is 1 to 1440 minutes, or empty"
    return None


def kind_of(name: str, config: dict) -> dict | None:
    """The kind a sensor belongs to: the first whose word is in its name."""
    return next((k for k in config["kinds"] if k["match"].upper() in name.upper()), None)


def judge(value: float, k: dict) -> str:
    """One reading. A warning level counts from the level itself."""
    lo, hi, at = k.get("min"), k.get("max"), k["limit_fails"]
    if (lo is not None and (value < lo or (at and value == lo))) or \
            (hi is not None and (value > hi or (at and value == hi))):
        return "fail"
    wl, wh = k.get("warn_low"), k.get("warn_high")
    if (wl is not None and value <= wl) or (wh is not None and value >= wh) or value in (lo, hi):
        return "warning"
    return "pass"


def worse(value: float, than: float, k: dict) -> bool:
    """Further out than the other reading, on the side it is on."""
    lo = k.get("warn_low") if k.get("warn_low") is not None else k.get("min")
    hi = k.get("warn_high") if k.get("warn_high") is not None else k.get("max")

    def out(x: float) -> float:
        return max(x - hi if hi is not None else float("-inf"), lo - x if lo is not None else float("-inf"))

    return out(value) > out(than)


def events(name: str, readings: list[tuple[dt.datetime, float]], k: dict) -> list[dict]:
    """Readings in a row that are not a pass: from, to, how many, the worst one."""
    out: list[dict] = []
    cur = None
    for at, value in readings:
        j = judge(value, k)
        if j == "pass":
            cur = None
            continue
        if cur is None:
            cur = {"sensor": name, "kind": k["name"], "unit": k["unit"], "result": j, "from": at, "to": at,
                   "readings": 0, "worst": value, "worst_at": at}
            out.append(cur)
        cur["to"], cur["readings"] = at, cur["readings"] + 1
        if j == "fail":
            cur["result"] = "fail"
        if worse(value, cur["worst"], k):
            cur["worst"], cur["worst_at"] = value, at
    return out


def pace(times: list[dt.datetime]) -> float | None:
    """The usual minutes between two readings; None with fewer than three."""
    return median((b - a).total_seconds() / 60 for a, b in pairwise(times)) if len(times) > 2 else None


def sunday(day: dt.date) -> dt.date:
    """The first day of the week people file: Sunday to Saturday."""
    return day - dt.timedelta(days=(day.weekday() + 1) % 7)


def periods(days: list[dict], sign: str, today: dt.date) -> list[dict]:
    """What is to be signed now (ADR-0062). ``days``: every day's latest report with ``day``, ``result``, ``open``
    (not signed yet), in order. By the week: a week whose seven days are all reported. By the month: weeks without a
    finding wait until the last Saturday of their month is over and are signed together; the others are due at once."""
    if sign == "day":
        return [{"start": d["day"], "end": d["day"], "result": d["result"], "weeks": []}
                for d in days if d["open"] and d["result"] != "unknown"]
    weeks: dict[dt.date, list[dict]] = {}
    for d in days:
        weeks.setdefault(sunday(d["day"]), []).append(d)
    first = days[0]["day"] if days else None
    out: list[dict] = []
    months: dict[tuple[int, int], dict] = {}
    for start, got in sorted(weeks.items()):
        end = start + dt.timedelta(days=6)
        result = max((d["result"] for d in got), key=RESULTS.index)
        whole = len(got) == 7 or (start < first and len(got) == (end - first).days + 1)     # the first may begin late
        if not whole or end >= today or not any(d["open"] for d in got) or any(d["result"] == "unknown" for d in got):
            continue
        p = {"start": start, "end": end, "result": result, "weeks": [start]}
        if sign == "week" or result != "pass":
            out.append(p)
            continue
        last = end
        while (last + dt.timedelta(days=7)).month == end.month:
            last += dt.timedelta(days=7)
        if last >= today:
            continue                                                                  # the month is not over yet
        m = months.setdefault((end.year, end.month), p)
        if m is p:
            out.append(p)
        else:
            m["end"] = end
            m["weeks"].append(start)
    return out


def day(sensors: list[str], readings: dict[str, list[tuple[dt.datetime, float]]], start: dt.datetime, end: dt.datetime,
        config: dict | None) -> dict:
    """The report of the day from ``start`` to ``end``. ``sensors``: the ones in use; readings are in order of time."""
    if config is None:
        return {"result": "unknown", "sensors": [], "events": [], "gaps": [], "unread": [], "slow": []}
    rows, evs, gaps, unread, slow, result = [], [], [], [], [], "pass"
    every = config.get("expected_minutes")
    for name in sorted(sensors):
        k = kind_of(name, config)
        if k is None:
            unread.append(name)                       # no limits for it: nothing can be said
            continue
        got = readings.get(name, [])
        if not got:
            gaps.append({"sensor": name, "from": start, "to": end})
            rows.append({"sensor": name, "kind": k["name"], "unit": k["unit"], "readings": 0, "low": None, "high": None,
                         "result": "incomplete"})
            continue
        silent = [(a, b) for a, b in zip([start, *(t for t, _v in got)], [*(t for t, _v in got), end], strict=True)
                  if (b - a).total_seconds() / 60 > config["max_gap_minutes"]]
        gaps += [{"sensor": name, "from": a, "to": b} for a, b in silent]
        usual = pace([t for t, _v in got])
        if every and usual and usual > every * SLOW:
            slow.append({"sensor": name, "minutes": round(usual), "expected": every})
        mine = events(name, got, k)
        evs += mine
        values = [v for _t, v in got]
        worst = "fail" if any(e["result"] == "fail" for e in mine) else "incomplete" if silent else \
            "warning" if mine else "pass"
        rows.append({"sensor": name, "kind": k["name"], "unit": k["unit"], "readings": len(got), "low": min(values),
                     "high": max(values), "result": worst})
    for r in rows:
        result = max(result, r["result"], key=RESULTS.index)
    if not rows or (unread and result != "fail"):
        result = "unknown"
    return {"result": result, "sensors": rows, "events": sorted(evs, key=lambda e: (e["from"], e["sensor"])),
            "gaps": gaps, "unread": unread, "slow": slow}
