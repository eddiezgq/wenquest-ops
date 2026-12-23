"""The first page of a company whose ERP is not connected (ADR-0063): its quality at a glance, every number counted
from the records and with a link to them.

The lots come from the inspections made here and the old log brought in. The old log has no verdict, so a lot is
counted as "with defects" when defects were written down, and nothing is called accepted. What has no date, or a date
still to come, is left out of the months and counted apart. No records: None, never 0 % or 100 %.

Plain code: no AI, no network (tests/test_isolation.py)."""

from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.ont import overview as OV
from wqops.hub.quality import environment as ENV
from wqops.hub.quality import logs as LG

MONTHS = 12
TOP = 8


def _month(d: dt.date, back: int = 0) -> str:
    y, m = divmod(d.year * 12 + d.month - 1 - back, 12)
    return f"{y:04d}-{m + 1:02d}"


def share(bad: int, n: int) -> float | None:
    """The share of lots without a defect, in percent."""
    return round(100 * (n - bad) / n, 1) if n else None


def defects(v) -> int | None:
    """The number of defects as people write it: 3, "3", "3/125". Excel shows an empty time as 00:00:00, which is 0.
    None: nothing written, or nothing that is a number."""
    s = str(v if v is not None else "").strip()
    if re.fullmatch(r"0+:0+(:0+)?", s):
        return 0
    m = re.fullmatch(r"(\d{1,9})(\s*/\s*\d{1,9})?", s)
    return int(m.group(1)) if m else None


def _once(rows: list[dict]) -> list[dict]:
    """A lot inspected twice, or in the old log and here, is one lot: its first day, with defects if any were found."""
    out: dict = {}
    for i, r in enumerate(rows):
        lot, item = (str(r.get(k) or "").strip().lower() for k in ("lot", "item"))
        r = {**r, "on": LG._day(r.get("inspected_on")), "bad": defects(r.get("defective"))}  # noqa: PLW2901
        e = out.setdefault((item, lot) if lot else i, r)
        if e is not r:
            e["bad"] = max((x for x in (e["bad"], r["bad"]) if x is not None), default=None)
            e["on"] = min((x for x in (e["on"], r["on"]) if x is not None), default=None)
    return list(out.values())


def lots(rows: list[dict], today: dt.date) -> dict:
    """``rows``: the inspection log. A lot whose number of defects is missing or cannot be read is not counted."""
    rows = _once(rows)
    span = [_month(today, i) for i in range(MONTHS - 1, -1, -1)]
    before = {_month(today, i) for i in range(2 * MONTHS - 1, MONTHS - 1, -1)}
    months = {m: {"month": m, "lots": 0, "bad": 0} for m in span}
    by: dict[str, dict[str, dict]] = {"supplier": {}, "item": {}}
    old, undated, unread = {"lots": 0, "bad": 0}, 0, 0
    for r in rows:
        on, bad = r["on"], r["bad"]
        if on is None or on > today:
            undated += 1
            continue
        if bad is None:
            unread += f"{on:%Y-%m}" in months
            continue
        m = f"{on:%Y-%m}"
        if m in before:
            old["lots"] += 1
            old["bad"] += bad > 0
        if m not in months:
            continue
        months[m]["lots"] += 1
        months[m]["bad"] += bad > 0
        for k, d in by.items():
            name = str(r.get(k) or "").strip()
            if name:
                e = d.setdefault(name.lower(), {"name": name, "lots": 0, "bad": 0, "last": ""})
                e["lots"] += 1
                e["bad"] += bad > 0
                e["last"] = max(e["last"], on.isoformat())
    n, b = sum(x["lots"] for x in months.values()), sum(x["bad"] for x in months.values())
    sup = [{**e, "share": share(e["bad"], e["lots"])} for e in by["supplier"].values()]
    item = [{**e, "share": share(e["bad"], e["lots"])} for e in by["item"].values() if e["bad"]]
    return {"months": list(months.values()), "lots": n, "bad": b, "share": share(b, n),
            "share_before": share(old["bad"], old["lots"]), "total": len(rows), "undated": undated, "unread": unread,
            "suppliers": sorted(sup, key=lambda e: (-e["lots"], e["name"]))[:TOP],
            "items": sorted(item, key=lambda e: (-e["bad"], e["name"]))[:TOP]}


def _count(conn, sql: str, args=()) -> int:
    return conn.execute(sql, args).fetchone()["n"]


def build(conn, user: dict, today: dt.date, *, tz: str) -> dict:
    zone = ZoneInfo(tz)
    late = OV._overdue_quality(conn, today)
    out = {"as_of": today.isoformat(), "lots": lots(LG.inspections(conn, today, zone), today),
           "open": {"ncrs": _count(conn, "select count(*) as n from ncr_records where status not in ('closed', "
                                         "'cancelled')"),
                    "capas": _count(conn, "select count(*) as n from capas where status not in ('closed', "
                                          "'cancelled')"),
                    "complaints": _count(conn, "select count(*) as n from complaints where status not in ('closed', "
                                               "'cancelled')"),
                    "recalls": _count(conn, "select count(*) as n from recalls where status = 'open'")},
           "late": {"count": len(late), "first": late[:5]},
           "defects": [dict(r) for r in conn.execute(
               "select coalesce(nullif(defect, ''), characteristic) as name, count(*) as pieces, count(distinct "
               "inspection_id) as lots from iqc_defects where struck_by is null and entered_at > %s::date - 365 "
               "group by 1 order by 2 desc, 1 limit %s", (today, TOP))],
           "standards": OV.standards(conn), "waiting": OV.waiting(conn, user, today), "docs": None, "week": None}
    if P.allows(user["roles"], "documents:view"):
        out["docs"] = {
            "in_force": _count(conn, "select count(*) as n from documents where status = 'effective'"),
            "to_review": _count(conn, "select count(*) as n from documents where status = 'to_review'"),
            "reading": _count(conn, "select count(*) as n from doc_training where status = 'pending'"),
            "reading_late": _count(conn, "select count(*) as n from doc_training where status = 'pending' and due < %s",
                                   (today,))}
    if ENV.config(conn):
        last = conn.execute("select max(day) as d from env_days").fetchone()["d"]
        if last:
            w = ENV.week(conn, ENV.R.sunday(last))
            out["week"] = {"start": w["start"].isoformat(), "end": w["end"].isoformat(), "result": w["result"],
                           "word": I18N.label(ENV.WORD[w["result"]])}
    return out
