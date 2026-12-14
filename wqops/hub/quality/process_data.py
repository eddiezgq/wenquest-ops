"""Curves and process parameters from machines, with real-time special-cause signals, ADR-0042 step 42e (§5).

- Quality sets the windows a kind of curve is judged by, per item and operation (``set_windows``); new windows
  replace the old for curves to come, curves already judged keep the windows they were judged by.
- A machine sends a curve (sample points) and / or process parameters (``receive``). Curves are judged at once by
  ``curve_rules``; no windows set means unknown. Raw points and values are kept and never edited; they change no
  record and release nothing.
- Each parameter series (item, operation, name) is judged against its baseline: the first 25 values (centre and the
  sigma from the average moving range, as for an individuals chart) unless a person sets centre and sigma. Until
  there is a baseline nothing is judged. A new value that starts a Western Electric run (``spc.special_causes``) is a
  signal: recorded, sent as an ``spc.signal`` event (so to registered receivers too), naming the machine and tool.
  A person decides whether the line stops; the decision is recorded with the signal.

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
import math
import statistics as st

from wqops.hub.quality import curve_rules as CR
from wqops.hub.quality import spc as SPC
from wqops.i18n import say

BASELINE_N = 25
LOOKBACK = 15
MAX_PARAMS = 500


class ProcessError(ValueError):
    pass


def _iso(row):
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(row).items()}


def _s(v, what: str, limit: int = 140, required: bool = True) -> str:
    t = str(v or "").strip()
    if required and not t:
        raise ProcessError(say("{what} is needed", what=what))
    if len(t) > limit or any(ord(c) < 32 for c in t):
        raise ProcessError(say("{what} is too long or has control characters", what=what))
    return t


def _when(v) -> dt.datetime:
    if v in (None, ""):
        return dt.datetime.now(dt.UTC)
    try:
        t = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProcessError(say("the time is ISO 8601, e.g. 2026-12-14T09:30:00Z")) from exc
    return t if t.tzinfo else t.replace(tzinfo=dt.UTC)


# ---------------------------------------------------------------- windows

def set_windows(conn, email: str, *, item_code: str, operation: str, kind: str, windows, x_name: str = "",
                y_name: str = "") -> dict:
    key = (_s(item_code, "item_code"), _s(operation, "operation"), _s(kind, "kind", 60))
    try:
        ws = CR.check_windows(windows)
    except CR.CurveError as exc:
        raise ProcessError(str(exc)) from exc
    with conn.transaction():
        conn.execute("update curve_windows set retired_at = now(), retired_by = %s where item_code = %s and "
                     "operation = %s and kind = %s and retired_at is null", (email, *key))
        return conn.execute("insert into curve_windows (item_code, operation, kind, x_name, y_name, windows, email) "
                            "values (%s, %s, %s, %s, %s, %s, %s) returning *",
                            (*key, _s(x_name, "x_name", 60, False), _s(y_name, "y_name", 60, False), json.dumps(ws),
                             email)).fetchone()


def windows_for(conn, item: str, operation: str, kind: str) -> dict | None:
    return conn.execute("select * from curve_windows where item_code = %s and operation = %s and kind = %s and "
                        "retired_at is null", (item, operation, kind)).fetchone()


# ---------------------------------------------------------------- receiving

def receive(conn, token_id: int | None, d: dict) -> dict:
    """{item_code, lot_no, serial, operation, machine, tool, measured_at, curves: [{kind, x_name, y_name, points}],
    params: [{name, value, unit, measured_at}]}. Returns the curve results and any signals."""
    if not isinstance(d, dict):
        raise ProcessError(say("send a JSON object"))
    head = {"item_code": _s(d.get("item_code"), "item_code"), "lot_no": _s(d.get("lot_no"), "lot_no", required=False),
            "serial": _s(d.get("serial"), "serial", required=False),
            "operation": _s(d.get("operation"), "operation"),
            "machine": _s(d.get("machine"), "machine", required=False),
            "tool": _s(d.get("tool"), "tool", required=False)}
    when = _when(d.get("measured_at"))
    curves, params = d.get("curves") or [], d.get("params") or []
    if not isinstance(curves, list) or not isinstance(params, list) or not (curves or params):
        raise ProcessError(say("send curves and / or params"))
    if len(params) > MAX_PARAMS:
        raise ProcessError(say("at most {n} parameters at once", n=MAX_PARAMS))
    prepared = []
    for c in curves:
        if not isinstance(c, dict):
            raise ProcessError(say("each curve is an object"))
        try:
            pts = CR.check_points(c.get("points"))
        except CR.CurveError as exc:
            raise ProcessError(str(exc)) from exc
        prepared.append((_s(c.get("kind"), "kind", 60), _s(c.get("x_name"), "x_name", 60, False),
                         _s(c.get("y_name"), "y_name", 60, False), pts))
    vals = []
    for p in params:
        if not isinstance(p, dict):
            raise ProcessError(say("each parameter is an object"))
        try:
            v = float(p.get("value"))
        except (TypeError, ValueError) as exc:
            raise ProcessError(say("{name}: the value is a number", name=p.get("name"))) from exc
        if not math.isfinite(v):
            raise ProcessError(say("{name}: the value is a number", name=p.get("name")))
        vals.append((_s(p.get("name"), "name", 80), v, _s(p.get("unit"), "unit", 20, False),
                     _when(p.get("measured_at")) if p.get("measured_at") else when))
    out = {"curves": [], "signals": []}
    with conn.transaction():
        for kind, xn, yn, pts in prepared:
            w = windows_for(conn, head["item_code"], head["operation"], kind)
            j = CR.judge([list(p) for p in pts], w["windows"] if w else None)
            row = conn.execute(
                "insert into process_curves (item_code, lot_no, serial, operation, machine, tool, kind, x_name, "
                "y_name, points, window_id, result, details, token_id, measured_at) values "
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
                (*head.values(), kind, xn or (w or {}).get("x_name", ""), yn or (w or {}).get("y_name", ""),
                 json.dumps([list(p) for p in pts]), w["id"] if w else None, j["result"], json.dumps(j["windows"]),
                 token_id, when)).fetchone()
            out["curves"].append({"id": row["id"], "kind": kind, **j})
        for name, v, unit, t in vals:
            row = conn.execute(
                "insert into process_params (item_code, lot_no, serial, operation, machine, tool, name, value, unit, "
                "token_id, measured_at) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning *",
                (*head.values(), name, v, unit, token_id, t)).fetchone()
            out["signals"] += _check(conn, row)
    return out


# ---------------------------------------------------------------- SPC on parameter series

def _series(conn, item: str, op: str, name: str, *, upto: int | None = None, last: int | None = None) -> list[dict]:
    sql = "select * from process_params where item_code = %s and operation = %s and name = %s"
    args: list = [item, op, name]
    if upto is not None:
        sql += " and (measured_at, id) <= (select measured_at, id from process_params where id = %s)"
        args.append(upto)
    if last:
        rows = conn.execute(sql + " order by measured_at desc, id desc limit %s", [*args, last]).fetchall()
        return rows[::-1]
    return conn.execute(sql + " order by measured_at, id", args).fetchall()


def baseline(conn, item: str, op: str, name: str) -> dict | None:
    """The current baseline; made from the first 25 values once there are 25."""
    b = conn.execute("select * from spc_baselines where item_code = %s and operation = %s and name = %s and "
                     "retired_at is null", (item, op, name)).fetchone()
    if b:
        return b
    vals = [r["value"] for r in conn.execute(
        "select value from process_params where item_code = %s and operation = %s and name = %s "
        "order by measured_at, id limit %s", (item, op, name, BASELINE_N))]
    if len(vals) < BASELINE_N:
        return None
    mr = st.fmean(abs(b - a) for a, b in itertools.pairwise(vals))
    sigma = mr / SPC.D2[2]
    if sigma <= 0:
        return None
    return conn.execute("insert into spc_baselines (item_code, operation, name, center, sigma, n, source) values "
                        "(%s, %s, %s, %s, %s, %s, 'auto') returning *",
                        (item, op, name, st.fmean(vals), sigma, len(vals))).fetchone()


def set_baseline(conn, email: str, item: str, op: str, name: str, *, center, sigma) -> dict:
    try:
        c, s = float(center), float(sigma)
    except (TypeError, ValueError) as exc:
        raise ProcessError(say("centre and sigma are numbers")) from exc
    if not s > 0:
        raise ProcessError(say("sigma is above 0"))
    with conn.transaction():
        conn.execute("update spc_baselines set retired_at = now() where item_code = %s and operation = %s and "
                     "name = %s and retired_at is null", (item, op, name))
        return conn.execute("insert into spc_baselines (item_code, operation, name, center, sigma, n, source, email) "
                            "values (%s, %s, %s, %s, %s, 0, 'person', %s) returning *",
                            (item, op, name, c, s, email)).fetchone()


def _check(conn, row: dict) -> list[dict]:
    """Signals that the new value ``row`` starts, against the baseline of its series."""
    b = baseline(conn, row["item_code"], row["operation"], row["name"])
    if b is None:
        return []
    if b["source"] == "auto":
        first = conn.execute("select id from process_params where item_code = %s and operation = %s and name = %s "
                             "order by measured_at, id limit %s",
                             (row["item_code"], row["operation"], row["name"], BASELINE_N)).fetchall()
        if row["id"] in {r["id"] for r in first}:
            return []                                     # the baseline's own values are not judged against it
    recent = _series(conn, row["item_code"], row["operation"], row["name"], upto=row["id"], last=LOOKBACK)
    n = conn.execute("select count(*) as n from process_params where item_code = %s and operation = %s and "
                     "name = %s and (measured_at, id) <= (%s, %s)",
                     (row["item_code"], row["operation"], row["name"], row["measured_at"], row["id"])).fetchone()["n"]
    causes = [c for c in SPC.special_causes([r["value"] for r in recent], b["center"], b["sigma"],
                                            first=n - len(recent) + 1)       # points numbered in the whole series
              if c["index"] == len(recent) - 1]
    out = []
    for c in causes:
        s = conn.execute("insert into spc_signals (item_code, operation, name, param_id, rule, text, center, sigma, "
                         "machine, tool, lot_no) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning *",
                         (row["item_code"], row["operation"], row["name"], row["id"], c["rule"], c["text"], b["center"],
                          b["sigma"], row["machine"], row["tool"], row["lot_no"])).fetchone()
        conn.execute("insert into hub_events (kind, ref_kind, ref_id, ref_name, data) values "
                     "('spc.signal', 'spc_signal', %s, %s, %s)",
                     (s["id"], f"{row['item_code']} {row['operation']} {row['name']}",
                      json.dumps({"item_code": row["item_code"], "operation": row["operation"], "name": row["name"],
                                  "value": row["value"], "unit": row["unit"], "rule": c["rule"], "text": c["text"],
                                  "machine": row["machine"], "tool": row["tool"], "lot_no": row["lot_no"]})))
        out.append({"id": s["id"], "name": row["name"], "rule": c["rule"], "text": c["text"]})
    return out


def decide(conn, email: str, sid: int, decision: str, note: str) -> dict:
    if decision not in ("stopped", "continued"):
        raise ProcessError(say("the decision is stopped or continued"))
    if decision == "continued" and not (note or "").strip():
        raise ProcessError(say("say why the line goes on"))
    with conn.transaction():
        s = conn.execute("select * from spc_signals where id = %s for update", (sid,)).fetchone()
        if s is None:
            raise KeyError(sid)
        if s["decision"]:
            raise ProcessError(say("already decided"))
        return conn.execute("update spc_signals set decision = %s, decided_by = %s, decided_at = now(), note = %s "
                            "where id = %s returning *", (decision, email, (note or "").strip()[:1000], sid)).fetchone()


# ---------------------------------------------------------------- reading

def home(conn) -> dict:
    return {"windows": [_iso(r) for r in conn.execute("select * from curve_windows where retired_at is null "
                                                      "order by item_code, operation, kind")],
            "curves": [_iso(r) for r in conn.execute(
                "select id, item_code, lot_no, serial, operation, machine, tool, kind, result, measured_at "
                "from process_curves order by id desc limit 50")],
            "signals": [_iso(r) for r in conn.execute(
                "select * from spc_signals order by decision is not null, id desc limit 50")],
            "series": [dict(r) for r in conn.execute(
                "select item_code, operation, name, count(*) as n, max(unit) as unit from process_params "
                "group by item_code, operation, name order by item_code, operation, name")]}


def curve(conn, cid: int) -> dict:
    r = conn.execute("select c.*, w.windows from process_curves c left join curve_windows w on w.id = c.window_id "
                     "where c.id = %s", (cid,)).fetchone()
    if r is None:
        raise KeyError(cid)
    return _iso(r)


def series(conn, item: str, op: str, name: str, limit: int = 200) -> dict:
    rows = _series(conn, item, op, name, last=limit)
    b = baseline(conn, item, op, name)
    sig = {s["param_id"]: s for s in conn.execute("select * from spc_signals where item_code = %s and operation = %s "
                                                  "and name = %s", (item, op, name))}
    return {"item_code": item, "operation": op, "name": name,
            "baseline": _iso(b) if b else None,
            "points": [{"id": r["id"], "value": r["value"], "at": r["measured_at"].isoformat(), "lot_no": r["lot_no"],
                        "machine": r["machine"], "signal": sig[r["id"]]["rule"] if r["id"] in sig else None}
                       for r in rows],
            "unknown": None if b else say("no baseline yet: {n} values are needed", n=BASELINE_N)}
