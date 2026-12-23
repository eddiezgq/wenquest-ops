"""Temperature and humidity of the warehouse (ADR-0050): the company's settings, readings from the monitoring system's
export, one report a day, its signature, and what happens when a reading is out of limits.

The judgement is ``env_rules``; here is only what is kept. Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import math
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from wqops.hub import notices as N
from wqops.hub.quality import env_rules as R
from wqops.hub.quality import records as Q
from wqops.i18n import say

EnvError = R.EnvError
WAIT_DAYS = 2                                          # days after the week in which its export may still come
MAX_LINES = 200_000
COLUMNS = {"message": "DataMessageGUID", "code": "SensorID", "name": "Sensor Name", "at": "Date", "value": "Value"}
FORMATS = ("%m/%d/%Y %I:%M %p", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M")
WORD = {"pass": "PASSED", "warning": "PASSED with Warning", "incomplete": "Incomplete data", "fail": "FAILED",
        "unknown": "Not judged"}


# ---------------------------------------------------------------- settings

def config(conn) -> dict | None:
    r = conn.execute("select config from env_settings order by id desc limit 1").fetchone()
    return r["config"] if r else None


def by(cfg: dict | None) -> str:
    """How often the reports are signed: day, week or month."""
    return (cfg or {}).get("sign") or "day"


def set_config(conn, email: str, raw: dict, reason: str) -> dict:
    why = R.check_config(raw)
    if why:
        raise EnvError(say(why))
    if not reason.strip():
        raise EnvError(say("give the reason"))
    known = {r["email"] for r in conn.execute("select email from users where active")}
    people = {}
    for key in ("signers", "alert"):
        v = raw.get(key) or []
        if not isinstance(v, list) or not all(isinstance(p, str) for p in v):
            raise EnvError(say("signers and people to alert are lists"))
        people[key] = sorted({p.strip().lower() for p in v if p.strip()})
        bad = [p for p in people[key] if p not in known]
        if bad:
            raise EnvError(say("not a person in the company: {bad}", bad=", ".join(bad)))
    if not people["signers"]:
        raise EnvError(say("name who signs the daily report"))
    kinds = [{x: (k[x].strip() if isinstance(k.get(x), str) else k.get(x)) for x in
              ("name", "match", "unit", *R.NUMBERS, "limit_fails")} for k in raw["kinds"]]
    c = {"kinds": kinds, "max_gap_minutes": raw["max_gap_minutes"], "daily": raw.get("daily", False),
         "report_hour": raw.get("report_hour", 7), "sign": raw.get("sign", "day"),
         "expected_minutes": raw.get("expected_minutes"), **people}
    conn.execute("insert into env_settings (email, reason, config) values (%s, %s, %s)",
                 (email, reason.strip()[:1000], Jsonb(c)))
    return c


def set_active(conn, sensor_id: int, active: bool, reason: str) -> None:
    if not reason.strip():
        raise EnvError(say("give the reason"))
    if conn.execute("update env_sensors set active = %s, changed = %s where id = %s returning id",
                    (active, reason.strip()[:500], sensor_id)).fetchone() is None:
        raise KeyError(sensor_id)


# ---------------------------------------------------------------- readings

def _when(s: str, tz: ZoneInfo) -> dt.datetime:
    for f in FORMATS:
        try:
            return dt.datetime.strptime(s.strip(), f).replace(tzinfo=tz)
        except ValueError:
            continue
    raise ValueError(s)


def read_csv(data: bytes, tz: ZoneInfo) -> tuple[list[dict], list[dict]]:
    """(readings, lines that could not be read). The columns are the ones of a Monnit export."""
    text = data.decode("utf-8-sig", errors="replace")
    rd = csv.DictReader(io.StringIO(text))
    missing = [c for c in COLUMNS.values() if c not in (rd.fieldnames or [])]
    if missing:
        raise EnvError(say("this is not an export of the monitoring system: the columns {names} are missing",
                           names=", ".join(missing)))
    out, bad = [], []
    for n, row in enumerate(rd, 2):
        if n > MAX_LINES:
            raise EnvError(say("more than {n} lines in one file", n=MAX_LINES))
        try:
            r = {k: (row[c] or "").strip() for k, c in COLUMNS.items()}
            v = float(r["value"])
            if not math.isfinite(v) or not r["message"] or not r["code"] or not r["name"]:
                raise ValueError("empty")
            out.append({**r, "value": v, "at": _when(r["at"], tz)})
        except ValueError:
            bad.append({"line": n, "text": ",".join(str(x) for x in row.values())[:200]})
    if not out:
        raise EnvError(say("the file holds no readings"))
    return out, bad


def _base(name: str, code: str) -> str:
    """A sensor's name without its number: the export writes "TEMP A (1)", a push may write "TEMP A"."""
    return name.removesuffix(f"({code})").strip() or name


def _store(conn, rows: list[dict], import_id: int | None) -> tuple[list[dict], dict[str, int]]:
    """Each reading once, by the message number. Returns the new ones and the sensors' ids."""
    ids: dict[str, int] = {}
    for r in rows:
        if r["code"] not in ids:
            ids[r["code"]] = conn.execute(
                "insert into env_sensors (code, name) values (%s, %s) on conflict (code) do update set name = "
                "excluded.name returning id", (r["code"], _base(r["name"], r["code"]))).fetchone()["id"]
    have = {x["message"] for x in conn.execute("select message from env_readings where message = any(%s)",
                                               ([r["message"] for r in rows],))}
    fresh = list({r["message"]: r for r in rows if r["message"] not in have}.values())
    with conn.cursor() as cur:
        cur.executemany("insert into env_readings (sensor_id, at, value, message, import_id) values "
                        "(%s, %s, %s, %s, %s)",
                        [(ids[r["code"]], r["at"], r["value"], r["message"], import_id) for r in fresh])
    return fresh, ids


def take(conn, email: str, name: str, data: bytes, *, tz: ZoneInfo, today: dt.date) -> dict:
    """Store the readings of one file, each once, and bring the reports of its days up to date."""
    rows, bad = read_csv(data, tz)
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext('wqo-environment'))")
        new = {r["message"] for r in rows} - {x["message"] for x in conn.execute(
            "select message from env_readings where message = any(%s)", ([r["message"] for r in rows],))}
        imp = conn.execute("insert into env_imports (email, file_name, sha256, readings, new, refused) values "
                           "(%s, %s, %s, %s, %s, %s) returning *",
                           (email, name[:255], hashlib.sha256(data).hexdigest(), len(rows), len(new),
                            Jsonb(bad[:200]))).fetchone()
        fresh, _ids = _store(conn, rows, imp["id"])
        report(conn, sorted({r["at"].astimezone(tz).date() for r in fresh}), tz, today)
        _announce(conn, today)
    return {"import": imp, "days": sorted({r["at"].astimezone(tz).date() for r in rows})}


def refresh(conn, tz: ZoneInfo, today: dt.date, everything: bool = False) -> None:
    """Days that are over by now and have readings but no report; ``everything``: also the ones not yet signed, after
    the limits or the sensors in use changed."""
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext('wqo-environment'))")
        rows = conn.execute(
            "select x.day, d.signed_at, d.id from (select distinct (at at time zone %s)::date as day from "
            "env_readings) x left join lateral (select id, signed_at from env_days where day = x.day order by revision "
            "desc limit 1) d "
            "on true where x.day < %s and (d.id is null or (%s and d.signed_at is null)) order by x.day",
            (tz.key, today, everything)).fetchall()
        due = {r["day"] for r in rows}
        cfg = config(conn)
        if cfg and cfg.get("daily"):                 # readings come by themselves: a day without any is a finding too
            due |= {r["day"] for r in conn.execute(
                "select g::date as day from generate_series((select min(day) from env_days), %s::date - 1, '1 day') g "
                "where not exists (select 1 from env_days d where d.day = g::date)", (today,))}
        elif cfg and by(cfg) != "day":               # the week's export did not come, or not all of it
            until = R.sunday(today - dt.timedelta(days=WAIT_DAYS)) - dt.timedelta(days=1)
            due |= {r["day"] for r in conn.execute(
                "select g::date as day from generate_series((select min(day) from env_days), %s::date, '1 day') g "
                "where not exists (select 1 from env_days d where d.day = g::date)", (until,))}
        report(conn, sorted(due), tz, today)
        _announce(conn, today)


def over(conn, now: dt.datetime) -> dt.date:
    """The first day that is not reported yet at this moment (``now`` in the company's zone): today, or yesterday until
    the hour of the report has come, so that readings on their way still count."""
    hour = (config(conn) or {}).get("report_hour", 7)
    return now.date() if now.hour >= hour else now.date() - dt.timedelta(days=1)


# ---------------------------------------------------------------- readings that arrive by themselves

UNITS = {"fahrenheit": "°F", "celsius": "°C", "humidity": "%", "percentage": "%"}


def pushed(d: dict) -> tuple[list[dict], int]:
    """(readings, how many were left out) of one Monnit webhook message. Times are UTC. The first plotted value is the
    reading, in the unit its label names; a value without a unit we know is left out, never guessed."""
    out, left = [], 0
    items = d.get("sensorMessages")
    if not isinstance(items, list):
        raise EnvError(say("this is not a message of the monitoring system: sensorMessages is missing"))
    for m in items[:2000]:
        try:
            unit = UNITS[str(m["plotLabels"]).split("|")[0].split("_")[-1].strip().lower()]
            v = float(str(m["plotValues"]).split("|")[0])
            at = dt.datetime.fromisoformat(str(m["messageDate"])[:19].replace("T", " "))
            r = {"message": str(m["dataMessageGUID"]).strip(), "code": str(m["sensorID"]).strip(),
                 "name": str(m["sensorName"]).strip(), "value": v, "unit": unit, "at": at.replace(tzinfo=dt.UTC)}
            if not math.isfinite(v) or not (r["message"] and r["code"] and r["name"]):
                raise ValueError("empty")
            out.append(r)
        except (KeyError, TypeError, ValueError, AttributeError):
            left += 1
    return out, left


def _in_unit(r: dict, k: dict | None) -> bool:
    """Bring the reading into the unit of its limits; False when that is not possible."""
    if k is None:
        return True                                   # kept; its day says that there are no limits for it
    want = k["unit"].strip()
    if r["unit"] == want:
        return True
    if (r["unit"], want) == ("°C", "°F"):
        r["value"] = round(r["value"] * 9 / 5 + 32, 2)
        return True
    if (r["unit"], want) == ("°F", "°C"):
        r["value"] = round((r["value"] - 32) * 5 / 9, 2)
        return True
    return False


def receive(conn, d: dict, *, tz: ZoneInfo, now: dt.datetime) -> dict:
    """One message pushed by the monitoring system: store it, tell people at once when a limit is passed."""
    rows, left = pushed(d)
    cfg = config(conn)
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext('wqo-environment'))")
        kinds = {r["code"]: R.kind_of(r["name"], cfg) if cfg else None for r in rows}
        good = [r for r in rows if _in_unit(r, kinds[r["code"]])]
        left += len(rows) - len(good)
        fresh, ids = _store(conn, good, None)
        for r in sorted(fresh, key=lambda x: x["at"]):
            k = kinds[r["code"]]
            if k and now - dt.timedelta(hours=24) <= r["at"] <= now + dt.timedelta(hours=1):
                _alarm(conn, r, k, ids[r["code"]], tz=tz, cfg=cfg)
        report(conn, sorted({r["at"].astimezone(tz).date() for r in fresh}), tz, over(conn, now.astimezone(tz)))
    return {"received": len(fresh), "known": len(good) - len(fresh), "left_out": left}


def _alarm(conn, r: dict, k: dict, sensor_id: int, *, tz: ZoneInfo, cfg: dict) -> None:
    """The first reading of a sensor at a warning level, and the first out of limits, each day."""
    level = R.judge(r["value"], k)
    if level == "pass" or not conn.execute("select 1 from env_sensors where id = %s and active",
                                           (sensor_id,)).fetchone():
        return
    at = r["at"].astimezone(tz)
    if conn.execute("select 1 from env_alarms where day = %s and sensor_id = %s and level = %s",
                    (at.date(), sensor_id, level)).fetchone():
        return
    fact = say("{sensor}: {value} {unit} on {at}", sensor=f"{_base(r['name'], r['code'])} ({r['code']})",
               value=f"{r['value']:g}", unit=k["unit"], at=clock(at.isoformat()))
    ncr = None
    if level == "fail":
        same = conn.execute("select ncr_id from env_alarms where day = %s and ncr_id is not null limit 1",
                            (at.date(),)).fetchone()
        ncr = same["ncr_id"] if same else _open(conn, at.date(), [fact], cfg)
    conn.execute("insert into env_alarms (day, sensor_id, level, at, value, ncr_id) values (%s, %s, %s, %s, %s, %s)",
                 (at.date(), sensor_id, level, r["at"], r["value"], ncr))
    for p in sorted({*cfg["signers"], *cfg["alert"]}) if level == "fail" else cfg["signers"]:
        N.notify(conn, p, "alert", fact, say(WORD[level]), f"/quality/ncr/{ncr}" if ncr else "/quality/environment")


def sweep(conn, tz: ZoneInfo, now: dt.datetime) -> None:
    """The regular job: once the hour of the report has come, yesterday's report is made and its signer is told."""
    if config(conn):
        refresh(conn, tz, over(conn, now.astimezone(tz)))


# ---------------------------------------------------------------- the day's report

def _plain(x):
    """For JSON: times as text in the company's zone."""
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_plain(v) for v in x]
    return x.isoformat(timespec="minutes") if isinstance(x, dt.datetime) else x


def compute(conn, day: dt.date, tz: ZoneInfo, cfg: dict | None) -> dict:
    start = dt.datetime.combine(day, dt.time(), tz)
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), tz)
    readings: dict[str, list] = {}
    for r in conn.execute("select s.name || ' (' || s.code || ')' as name, r.at, r.value from env_readings r "
                          "join env_sensors s on s.id = r.sensor_id "
                          "where r.at >= %s and r.at < %s order by r.at, r.id", (start, end)):
        readings.setdefault(r["name"], []).append((r["at"].astimezone(tz), float(r["value"])))
    sensors = [r["name"] for r in conn.execute("select name || ' (' || code || ')' as name from env_sensors where "
                                               "active")]
    return _plain(R.day(sorted(set(sensors) | set(readings)), readings, start, end, cfg))


def _essence(c: dict) -> list:
    """What a signature stands for. One more ordinary reading that came late does not ask for a second signature."""
    return [c["result"], c["events"], c["gaps"], c["unread"],
            [[s["sensor"], s["low"], s["high"], s["result"]] for s in c["sensors"]]]


def report(conn, days: list[dt.date], tz: ZoneInfo, today: dt.date) -> None:
    """Make or refresh the reports of the days that are over. A signed report is never touched: when data that came
    later change what it says, the next revision is opened."""
    cfg = config(conn)
    for d in days:
        if d >= today:
            continue
        new = compute(conn, d, tz, cfg)
        old = conn.execute("select * from env_days where day = %s order by revision desc limit 1", (d,)).fetchone()
        if old and (old["content"] == new or (old["signed_at"] and _essence(old["content"]) == _essence(new))):
            continue
        if old and old["signed_at"] is None:
            row = conn.execute("update env_days set result = %s, content = %s, made_at = now() where id = %s "
                               "returning *", (new["result"], Jsonb(new), old["id"])).fetchone()
        else:
            row = conn.execute("insert into env_days (day, revision, result, content, ncr_id) values "
                               "(%s, %s, %s, %s, %s) returning *",
                               (d, old["revision"] + 1 if old else 1, new["result"], Jsonb(new),
                                old["ncr_id"] if old else None)).fetchone()
        if row["result"] == "fail" and row["ncr_id"] is None:
            _investigate(conn, row, cfg)
        elif by(cfg) == "day" and (old is None or old["result"] != row["result"]) and \
                row["result"] in ("warning", "incomplete"):
            for p in cfg["signers"]:
                N.notify(conn, p, "alert", say("Temperature and humidity: {result}", result=say(WORD[row["result"]])),
                         d.isoformat(), f"/quality/environment/{d.isoformat()}")


def clock(x: str) -> str:
    return x.replace("T", " ")[:16]


def line(e: dict) -> str:
    """One event in words, for the investigation, the email and the page."""
    return say("{sensor}: {worst} {unit} on {at}; {n} readings from {start} to {end}", sensor=e["sensor"],
               worst=f"{e['worst']:g}", unit=e["unit"], at=clock(e["worst_at"]), n=e["readings"],
               start=clock(e["from"]), end=clock(e["to"]))


def _investigate(conn, row: dict, cfg: dict) -> None:
    """A reading out of limits: a nonconformance report with the facts filled in, and the people are told."""
    day = row["day"].isoformat()
    facts = [line(e) for e in row["content"]["events"] if e["result"] == "fail"]
    early = conn.execute("select ncr_id from env_alarms where day = %s and ncr_id is not null limit 1",
                         (row["day"],)).fetchone()
    ncr = early["ncr_id"] if early else _open(conn, row["day"], facts, cfg)
    conn.execute("update env_days set ncr_id = %s where id = %s", (ncr, row["id"]))
    for p in sorted({*cfg["signers"], *cfg["alert"]}):
        N.notify(conn, p, "alert", say("Temperature and humidity: {result}", result=say(WORD["fail"])), day,
                 f"/quality/environment/{day}")


def _open(conn, d: dt.date, facts: list[str], cfg: dict) -> int:
    """The investigation of a day: a nonconformance report with the facts and what to do."""
    day = d.isoformat()
    n = Q.create_ncr(conn, Q.SYSTEM, title=say("Temperature or humidity out of limits on {day}", day=day),
                     description="\n".join([*facts, "", say(
                         "To do: put product that may be affected on hold; ask the manufacturer about the impact; "
                         "record the root cause, the containment and the preventive action.")]),
                     severity="major", owner=cfg["signers"][0])
    return n["id"]


def latest(conn, day: dt.date) -> dict:
    r = conn.execute("select d.*, n.name as ncr, n.status as ncr_status from env_days d left join ncr_records n on "
                     "n.id = d.ncr_id where d.day = %s order by d.revision desc limit 1", (day,)).fetchone()
    if r is None:
        raise KeyError(day)
    return r


def due(conn, today: dt.date) -> list[dict]:
    """What is to be signed now, oldest first, by the day, the week or the month as the company chose."""
    rows = conn.execute("select distinct on (day) day, result, signed_at is null as open from env_days "
                        "order by day, revision desc").fetchall()
    return R.periods(rows, by(config(conn)), today)


def link(p: dict) -> str:
    return f"/quality/environment/{p['start'].isoformat()}" if not p["weeks"] else \
        f"/quality/environment?tab=week&week={p['start'].isoformat()}"


def span(p: dict) -> str:
    return p["start"].isoformat() if p["start"] == p["end"] else f"{p['start'].isoformat()} – {p['end'].isoformat()}"


def _announce(conn, today: dt.date) -> None:
    """By the week or the month: one notice when a report can be signed, and one more when its result changed."""
    cfg = config(conn)
    if by(cfg) == "day":
        return
    for p in due(conn, today):
        title = say("Temperature and humidity: {result}, ready to sign", result=say(WORD[p["result"]]))
        for who in cfg["signers"]:
            if not conn.execute("select 1 from notices where email = %s and link = %s and title = %s",
                                (who, link(p), title)).fetchone():
                N.notify(conn, who, "alert", title, span(p), link(p))


def sign_period(conn, user: dict, start: dt.date, password: str, note: str, *, today: dt.date) -> dict:
    """One password and one note for every day of the period that is not signed yet (ADR-0062)."""
    note = note.strip()[:2000]

    def ready() -> dict:
        cfg = config(conn)
        if not cfg or user["email"] not in cfg["signers"]:
            raise PermissionError(say("you are not named to sign this report"))
        p = next((x for x in due(conn, today) if x["weeks"] and x["start"] == start), None)
        if p is None:
            raise EnvError(say("there is nothing to sign for this week"))
        if p["result"] != "pass" and not note:
            raise EnvError(say("write what was found and what was done"))
        return p

    ready()
    Q.check_signer(conn, user, password)             # outside the transaction: a failed attempt stays recorded
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext('wqo-environment'))")
        p = ready()
        rows = [r for w in p["weeks"] for r in days(conn, w, w + dt.timedelta(days=6)) if r["signed_at"] is None]
        about = [r for r in rows if r["result"] != "pass"] or rows[-1:]             # the days the note speaks of
        for r in rows:
            conn.execute("update env_days set note = %s, signed_by = %s, signed_at = now() where id = %s",
                         (note if r in about else "", user["email"], r["id"]))
            Q._sign(conn, user, say("Temperature and humidity reviewed"), "env_day", r["id"],
                    f"{r['day'].isoformat()} {say(WORD[r['result']])} ({span(p)})")
    return p


def sign(conn, user: dict, day: dt.date, password: str, note: str) -> dict:
    cfg = config(conn)
    if by(cfg) != "day":
        raise EnvError(say("the reports are signed by the week: open the week"))

    def allowed(r: dict) -> None:
        if not cfg or user["email"] not in cfg["signers"]:
            raise PermissionError(say("you are not named to sign this report"))
        if r["signed_at"]:
            raise EnvError(say("this report is signed already"))
        if r["result"] == "unknown":
            raise EnvError(say("this day could not be judged: set the limits first"))
        if r["result"] != "pass" and not note.strip():
            raise EnvError(say("write what was found and what was done"))

    allowed(latest(conn, day))
    Q.check_signer(conn, user, password)             # outside the transaction: a failed attempt stays recorded
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext('wqo-environment'))")
        r = latest(conn, day)
        allowed(r)
        conn.execute("update env_days set note = %s, signed_by = %s, signed_at = now() where id = %s",
                     (note.strip()[:2000], user["email"], r["id"]))
        Q._sign(conn, user, say("Temperature and humidity reviewed"), "env_day", r["id"],
                f"{day.isoformat()} {say(WORD[r['result']])}")
    return latest(conn, day)


def waiting(conn, email: str, today: dt.date) -> list[dict]:
    """Reports this person has to sign, oldest first."""
    cfg = config(conn)
    if not cfg or email not in cfg["signers"]:
        return []
    return [p | {"day": p["end"], "link": link(p), "span": span(p)} for p in due(conn, today)]


def days(conn, start: dt.date, end: dt.date) -> list[dict]:
    return conn.execute("select d.id, d.day, d.revision, d.result, d.note, d.signed_by, d.signed_at, d.ncr_id, "
                        "d.content from env_days d where d.day between %s and %s and "
                        "d.revision = (select max(revision) from env_days x where x.day = d.day) order by d.day",
                        (start, end)).fetchall()


# ---------------------------------------------------------------- the week

def week(conn, start: dt.date) -> dict:
    """Seven days from ``start``: the highest and lowest reading of each sensor and day, as people file it today."""
    span = [start + dt.timedelta(days=i) for i in range(7)]
    got = {r["day"]: r for r in days(conn, span[0], span[-1])}
    by: dict[tuple[str, str, str], dict] = {}
    for d, r in got.items():
        for s in r["content"]["sensors"]:
            by.setdefault((s["kind"], s["sensor"], s["unit"]), {})[d] = s
    kinds: dict[str, dict] = {}
    for (kind, sensor, unit), cells in sorted(by.items()):
        k = kinds.setdefault(kind, {"name": kind, "unit": unit, "sensors": []})
        k["sensors"].append({"sensor": sensor, "high": [cells[d]["high"] if d in cells else None for d in span],
                             "low": [cells[d]["low"] if d in cells else None for d in span]})
    missing = [d for d in span if d not in got]
    order = [k["name"] for k in (config(conn) or {"kinds": []})["kinds"]]        # as the company lists them
    kinds = dict(sorted(kinds.items(), key=lambda x: order.index(x[0]) if x[0] in order else len(order)))
    res = "incomplete" if missing else "pass"
    for r in got.values():
        res = "unknown" if "unknown" in (res, r["result"]) else max(res, r["result"], key=R.RESULTS.index)
    evs = _join(conn, [e for d in span if d in got for e in got[d]["content"]["events"]], config(conn))
    return {"start": start, "end": span[-1], "days": span, "missing": missing, "result": res,
            "kinds": list(kinds.values()),
            "events": evs, "gaps": [g for d in span if d in got for g in got[d]["content"]["gaps"]],
            "slow": _slow([got[d]["content"] for d in span if d in got]),
            "reports": [got[d] for d in span if d in got], "config": config(conn)}


def _join(conn, evs: list[dict], cfg: dict | None) -> list[dict]:
    """The days cut an event at midnight; for the week it is one again when no reading lies between the parts."""
    out: list[dict] = []
    last: dict[str, dict] = {}
    for e in evs:
        p, k = last.get(e["sensor"]), R.kind_of(e["sensor"], cfg) if cfg else None
        if p and k and p["to"][:10] < e["from"][:10] and not conn.execute(
                "select 1 from env_readings r join env_sensors s on s.id = r.sensor_id where s.name || ' (' || s.code "
                "|| ')' = %s and r.at > %s::timestamptz + interval '1 minute' and r.at < %s::timestamptz limit 1",
                (e["sensor"], p["to"], e["from"])).fetchone():
            p["to"], p["readings"] = e["to"], p["readings"] + e["readings"]
            p["result"] = "fail" if "fail" in (p["result"], e["result"]) else p["result"]
            if R.worse(e["worst"], p["worst"], k):
                p["worst"], p["worst_at"] = e["worst"], e["worst_at"]
            continue
        last[e["sensor"]] = dict(e)
        out.append(last[e["sensor"]])
    return out


def _slow(contents: list[dict]) -> list[dict]:
    """Sensors that report less often than they should, each once with its longest usual time."""
    out: dict[str, dict] = {}
    for c in contents:
        for s in c.get("slow", []):
            if s["sensor"] not in out or s["minutes"] > out[s["sensor"]]["minutes"]:
                out[s["sensor"]] = s
    return [out[k] for k in sorted(out)]


def slow_line(s: dict) -> str:
    return say("{sensor}: a reading every {n} minutes; it should be every {m}", sensor=s["sensor"], n=s["minutes"],
               m=s["expected"])


def mail(w: dict) -> dict:
    """The email people send about the week: the result in the subject; sensor, date and reading in the text."""
    span = f"{w['start'].isoformat()} – {w['end'].isoformat()}"
    subject = say("{result}: temperature and humidity {span}", result=say(WORD[w["result"]]), span=span)
    body = [say("Result: {result}", result=say(WORD[w["result"]]))]
    for r, head in (("fail", "Readings out of limits:"), ("warning", "Readings that reached a warning level:")):
        lines = [line(e) for e in w["events"] if e["result"] == r]
        if lines:
            body += ["", say(head), *(f"- {x}" for x in lines)]
    if w["gaps"]:
        body += ["", say("Without readings:"), *(f"- {g['sensor']}: {clock(g['from'])} – {clock(g['to'])}"
                                               for g in w["gaps"][:50])]
    if w["missing"]:
        body += ["", say("No data for: {days}", days=", ".join(d.isoformat() for d in w["missing"]))]
    if w["slow"]:
        body += ["", say("Sensors that report less often than they should:"), *(f"- {slow_line(s)}" for s in w["slow"])]
    return {"subject": subject, "body": "\n".join(body)}
