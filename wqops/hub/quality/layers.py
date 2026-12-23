"""The records of an inspection in layers (ADR-0058): each layer's sample, the defects found, and who says a whole
layer was checked. The judgement is in layer_rules.py; iqc.py starts, signs and decides the inspection.

Plain code: no AI, no network (tests/test_isolation.py)."""

from __future__ import annotations

import datetime as dt

from psycopg.types.json import Jsonb

from wqops.hub.quality import layer_rules as LR
from wqops.hub.quality import sampling as S
from wqops.i18n import say


def clean(layers, accept) -> tuple[list | None, dict | None]:
    """A draft plan's layers as typed, checked. An empty list turns layers off."""
    if not layers:
        return None, None
    if not isinstance(layers, list):
        raise S.SamplingError(say("layers are a list"))
    out = [{"name": str(x.get("name") or "").strip()[:100], "how": x.get("how"),
            "n": x.get("n") if x.get("how") == "fixed" else None,
            "aql": x.get("aql") if x.get("how") == "table" and x.get("aql") not in ("", None) else None}
           if isinstance(x, dict) else {} for x in layers]
    acc = {**LR.ACCEPT, **(accept if isinstance(accept, dict) else {})}
    errs = LR.check_layers(out, acc)
    if errs:
        raise S.SamplingError("; ".join(errs))
    return out, acc


def aqls(p: dict) -> list[float]:
    """The AQLs a plan looks up in the sampling table."""
    if not p["layers"]:
        return [float(p["aql"])]
    return sorted({float(x["aql"] or p["aql"]) for x in p["layers"] if x["how"] == "table"})


def propose(rows: list[dict], p: dict, level: str, lot_qty: int) -> list[dict]:
    """Each layer's sample for a lot: from the table, the plan's number, or None for the inspector to say."""
    out = []
    for no, x in enumerate(p["layers"], start=1):
        y = {"no": no, "name": x["name"], "how": x["how"], "row": None, "planned_n": x["n"], "table_ac": None}
        if x["how"] == "table":
            y["row"] = S.lookup(rows, float(x["aql"] or p["aql"]), level, lot_qty)
            sp = S.plan_for(y["row"], lot_qty)
            y["planned_n"], y["table_ac"] = sp["n"], sp["ac"]
        out.append(y)
    return out


def _unit_rows(conn, ins: dict, p: dict, name: str, n: int) -> None:
    """A place for each reading of the layer's measured characteristics."""
    measured = [c["name"] for c in p["characteristics"] if c["layer"] == name and c["kind"] == "measured" and
                c["name"] not in (ins["skipped"] or [])]
    with conn.cursor() as cur:
        cur.executemany("insert into iqc_readings (inspection_id, sample, characteristic) values (%s, %s, %s) on "
                        "conflict do nothing", [(ins["id"], i, c) for i in range(1, n + 1) for c in measured])


def make(conn, ins: dict, p: dict, proposed: list[dict]) -> None:
    for y in proposed:
        conn.execute("insert into iqc_layers (inspection_id, no, name, how, sampling_row_id, planned_n, table_ac, n) "
                     "values (%s, %s, %s, %s, %s, %s, %s, %s)",
                     (ins["id"], y["no"], y["name"], y["how"], y["row"]["id"] if y["row"] else None, y["planned_n"],
                      y["table_ac"], y["planned_n"]))
        if y["planned_n"]:
            _unit_rows(conn, ins, p, y["name"], y["planned_n"])


def of(conn, ins_id: int) -> list[dict]:
    return [{**r, "checked": r["checked_by"] is not None} for r in conn.execute(
        "select * from iqc_layers where inspection_id = %s order by no", (ins_id,)).fetchall()]


def defects(conn, ins_id: int, struck: bool = False) -> list[dict]:
    return conn.execute("select * from iqc_defects where inspection_id = %s and (struck_by is null or %s) order by "
                        "layer_no, sample, id", (ins_id, struck)).fetchall()


def sampled(conn, ins: dict, characteristic: str | None = None) -> int:
    """Samples with a place for a reading: of this characteristic, or the most of any."""
    if not ins.get("layered"):
        return ins["n"]
    return conn.execute(
        "select coalesce(max(y.n), 0) as n from iqc_layers y join iqc_inspections i on i.id = y.inspection_id join "
        "iqc_plans p on p.id = i.plan_id, jsonb_array_elements(p.characteristics) c where y.inspection_id = %s and "
        "c ->> 'layer' = y.name and c ->> 'kind' = 'measured' and (%s::text is null or c ->> 'name' = %s)",
        (ins["id"], characteristic, characteristic)).fetchone()["n"]


def readings_in(rd: list[dict], p: dict, layers: list[dict]) -> list[dict]:
    """The readings of the units sampled (a sample made smaller leaves empty places behind)."""
    layer = {c["name"]: c["layer"] for c in p["characteristics"]}
    n = {y["name"]: y["n"] or 0 for y in layers}
    return [r for r in rd if r["sample"] <= n[layer[r["characteristic"]]]]


def _open(conn, ins: dict, no: int) -> dict:
    """The layer, with the inspection locked: nothing is signed while this changes it."""
    st = conn.execute("select status, layered from iqc_inspections where id = %s for update", (ins["id"],)).fetchone()
    if st["status"] != "in_progress":
        raise S.SamplingError(say("the inspection is signed or void: it cannot change"))
    y = conn.execute("select * from iqc_layers where inspection_id = %s and no = %s", (ins["id"], no)).fetchone()
    if y is None:
        raise KeyError(no)
    return y


def set_n(conn, ins: dict, p: dict, no: int, n, reason: str) -> str:  # noqa: PLR0917
    """How many were sampled. Another number than the table or the plan says needs the reason."""
    with conn.transaction():
        y = _open(conn, ins, no)
        if type(n) is not int or not 1 <= n <= LR.MAX_N:
            raise S.SamplingError(say("the sample is a whole number, 1 to {max}", max=LR.MAX_N))
        if n > ins["lot_qty"]:
            raise S.SamplingError(say("the lot has {qty} pieces: the sample cannot be larger", qty=ins["lot_qty"]))
        reason = str(reason or "").strip()[:500]
        if y["planned_n"] and n != y["planned_n"] and not reason:
            raise S.SamplingError(say("{layer}: the plan asks for {planned}; give the reason for {n}",
                                      layer=y["name"], planned=y["planned_n"], n=n))
        over = conn.execute("select max(sample) as s from iqc_defects where inspection_id = %s and layer_no = %s and "
                            "struck_by is null", (ins["id"], no)).fetchone()["s"] or 0
        names = [c["name"] for c in p["characteristics"] if c["layer"] == y["name"]]
        read = conn.execute("select max(sample) as s from iqc_readings where inspection_id = %s and characteristic = "
                            "any(%s) and value is not null", (ins["id"], names)).fetchone()["s"] or 0
        if n < max(over, read):
            raise S.SamplingError(say("{layer}: unit {unit} already has a defect or a reading", layer=y["name"],
                                      unit=max(over, read)))
        conn.execute("update iqc_layers set n = %s, reason = %s, checked_by = null, checked_at = null where "
                     "inspection_id = %s and no = %s", (n, "" if n == y["planned_n"] else reason, ins["id"], no))
        _unit_rows(conn, ins, p, y["name"], n)
    return say("{layer}: {n} sampled", layer=y["name"], n=n) + (f" ({reason})" if reason else "")


def set_checked(conn, email: str, ins: dict, no: int, checked: bool) -> str:
    """The inspector says every unit of the layer was checked for everything on it (or takes it back)."""
    with conn.transaction():
        y = _open(conn, ins, no)
        if checked and not y["n"]:
            raise S.SamplingError(say("{layer}: say how many were sampled", layer=y["name"]))
        conn.execute("update iqc_layers set checked_by = %s, checked_at = %s where inspection_id = %s and no = %s",
                     (email if checked else None, dt.datetime.now(dt.UTC) if checked else None, ins["id"], no))
    return say("{layer}: all {n} checked", layer=y["name"], n=y["n"]) if checked else \
        say("{layer}: not all checked after all", layer=y["name"])


def add_defects(conn, email: str, ins: dict, p: dict, d: dict) -> str:
    """The same defect on one or more units of a layer. Its severity comes from the plan; a defect the plan does not
    list is described, and takes the severity of what was checked unless the inspector says worse."""
    if type(d.get("layer")) is not int:
        raise S.SamplingError(say("say which layer"))
    with conn.transaction():
        y = _open(conn, ins, d["layer"])
        if not y["n"]:
            raise S.SamplingError(say("{layer}: say how many were sampled", layer=y["name"]))
        c = next((x for x in p["characteristics"] if x["name"] == d.get("characteristic") and x["layer"] == y["name"]
                  and x["name"] not in (ins["skipped"] or [])), None)
        if c is None:
            raise S.SamplingError(say("choose what was checked on {layer}", layer=y["name"]))
        if c["kind"] == "measured":
            raise S.SamplingError(say("{name} is measured: enter the reading, the limits judge it", name=c["name"]))
        name = str(d.get("defect") or "").strip()[:200]
        known = {x["name"]: x["severity"] for x in c.get("defects") or []}
        if known and not name:
            raise S.SamplingError(say("say which defect"))
        sev = known.get(name)
        if sev is None:
            sev = d.get("severity") or c["severity"]
            if sev not in LR.SEVERITIES:
                raise S.SamplingError(say("a defect is critical, major or minor"))
            if LR.SEVERITIES.index(sev) > LR.SEVERITIES.index(c["severity"]):
                raise S.SamplingError(say("{name} is {severity} in the plan: a defect of it is not less",
                                          name=c["name"], severity=say(LR.WORDS[c["severity"]])))
        us = LR.units(d.get("units"), y["n"])
        there = {r["sample"] for r in conn.execute(
            "select sample from iqc_defects where inspection_id = %s and layer_no = %s and characteristic = %s and "
            "defect = %s and struck_by is null", (ins["id"], y["no"], c["name"], name))}
        new = [i for i in us if i not in there]
        if not new:
            raise S.SamplingError(say("those units already have this defect"))
        with conn.cursor() as cur:
            cur.executemany("insert into iqc_defects (inspection_id, layer_no, sample, characteristic, defect, "
                            "severity, note, entered_by) values (%s, %s, %s, %s, %s, %s, %s, %s)",
                            [(ins["id"], y["no"], i, c["name"], name, sev, str(d.get("note") or "").strip()[:500],
                              email) for i in new])
    return say("{layer}: {what} on {n} units", layer=y["name"], what=name or c["name"], n=len(new))


def strike(conn, email: str, ins: dict, ids) -> str:
    """Defects entered by mistake are struck out; the entry stays."""
    if not isinstance(ids, list) or not ids or any(type(i) is not int for i in ids):
        raise S.SamplingError(say("choose the defects to strike out"))
    with conn.transaction():
        st = conn.execute("select status from iqc_inspections where id = %s for update", (ins["id"],)).fetchone()
        if st["status"] != "in_progress":
            raise S.SamplingError(say("the inspection is signed or void: it cannot change"))
        got = conn.execute("update iqc_defects set struck_by = %s, struck_at = now() where inspection_id = %s and id = "
                           "any(%s) and struck_by is null returning layer_no, sample, characteristic, defect",
                           (email, ins["id"], ids)).fetchall()
        if not got:
            raise S.SamplingError(say("those defects are struck out already"))
    return say("struck out: {what}, {n} units", what=got[0]["defect"] or got[0]["characteristic"], n=len(got))


def judge(conn, ins: dict, p: dict, rd: list[dict]) -> dict:
    """Judge every layer and keep each layer's result."""
    ys = of(conn, ins["id"])
    j = LR.judge(p, ys, defects(conn, ins["id"]), rd, ins["skipped"] or [])
    for y in j["layers"]:
        conn.execute("update iqc_layers set result = %s where inspection_id = %s and no = %s",
                     (Jsonb({"failed": y["failed"], "ok": y["ok"], "by": y["by"]}), ins["id"], y["no"]))
    big = max(ys, key=lambda y: y["n"])
    return {**j, "n": big["n"], "ac": big["table_ac"] or 0}


def rates(conn, ins: dict, p: dict, rd: list[dict]) -> list[dict]:
    ys = [y for y in of(conn, ins["id"]) if y["n"]]
    return LR.rates(p, ys, defects(conn, ins["id"]), readings_in(rd, p, of(conn, ins["id"])))


def words(j_layers: list[dict]) -> str:
    """The result by layer, for the log and the report."""
    return "; ".join(say("{layer}: {failed} of {n} failed", layer=y["name"], failed=y["failed"], n=y["n"])
                     for y in j_layers)


def rate_lines(rows: list[dict]) -> str:
    return "\n".join(say("{layer}: {what} ({severity}), {failed} of {n} ({percent}%)", layer=r["layer"],
                         what=r["defect"] or r["characteristic"], severity=say(LR.WORDS[r["severity"]]),
                         failed=r["failed"], n=r["n"], percent=format(r["percent"], "g")) for r in rows)
