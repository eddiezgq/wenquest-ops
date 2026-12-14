"""The scheduling board, ADR-0036. Hand-worked: three jobs on two work centres, the conflicts when everything is put
at 8:00 and the forward schedule; a job from a won estimate; moves snap to 15 minutes and are logged; progress from
the work reports. Fictional jobs and parts.
"""

import datetime as dt

import psycopg
import pytest

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import quotes as QT
from wqops.hub import schedule as SC
from wqops.hub import schedule_rules as SR

T0 = dt.datetime(2026, 12, 15, 8, 0, tzinfo=dt.UTC)
SAM = "sam@demo.example"
JOBS = {1: {"name": "A", "due": dt.date(2026, 12, 15)}, 2: {"name": "B", "due": dt.date(2026, 12, 16)},
        3: {"name": "C", "due": None}}


def _ops(starts=None):
    rows = [(1, 1, 1, "Lathe", 120), (2, 1, 2, "Mill", 60), (3, 2, 1, "Mill", 90), (4, 2, 2, "Lathe", 30),
            (5, 3, 1, "Lathe", 60)]
    return [{"id": i, "job": j, "seq": s, "work_center": wc, "minutes": m, "start": (starts or {}).get(i)}
            for i, j, s, wc, m in rows]


def _at(h, m=0, day=15):
    return dt.datetime(2026, 12, day, h, m, tzinfo=dt.UTC)


def test_plan_and_conflicts_by_hand():
    # by due date A, B, then C: A1 lathe 8-10, A2 mill 10-11; B1 mill 11-12:30, B2 lathe 12:30-13; C1 lathe 13-14
    assert SR.plan(_ops(), JOBS, T0) == {1: _at(8), 2: _at(10), 3: _at(11), 4: _at(12, 30), 5: _at(13)}
    planned = SR.plan(_ops(), JOBS, T0)
    assert SR.conflicts(_ops(planned), JOBS) == []
    # everything at 8:00: lathe A1 with B2 and with C1, mill A2 with B1, and both jobs' second steps too early
    found = SR.conflicts(_ops(dict.fromkeys(range(1, 6), T0)), JOBS)
    assert sorted((f["kind"], tuple(f["ops"])) for f in found) == [
        ("overlap", (1, 4)), ("overlap", (1, 5)), ("overlap", (2, 3)), ("sequence", (1, 2)), ("sequence", (3, 4))]
    # A's last step on the 16th is after its due date; an operation with no time is listed
    late = SR.conflicts(_ops({**planned, 2: _at(9, day=16), 5: None}), JOBS)
    assert {f["kind"] for f in late} == {"late", "unscheduled"}


def test_jobs_moves_and_progress(conn):
    Acc.sync(conn, C.load(C.DEMO_FILE))
    QT.set_rate(conn, SAM, "Lathe", 60)
    e = QT.create(conn, SAM, {"part": "Shaft 12 mm", "item_code": "SHAFT-12", "quantities": [10]})
    QT.update(conn, SAM, e["id"], {"operations": [
        {"name": "Turn", "work_center": "Lathe", "setup_min": 30, "run_min": 2, "basis": "history"}]})
    with pytest.raises(SC.ScheduleError, match="won first"):
        SC.from_estimate(conn, SAM, e["id"], 10)
    for k in ("material_markup", "outside_markup", "price_markup"):
        QT.set_setting(conn, SAM, k, 10)
    QT.confirm(conn, Acc.get(conn, SAM), e["id"])
    QT.mark(conn, SAM, e["id"], "won")
    j = SC.from_estimate(conn, SAM, e["id"], 10, "2026-12-18")
    op = conn.execute("select * from sched_ops where job_id = %s", (j["id"],)).fetchone()
    assert (op["operation"], op["work_center"], float(op["minutes"])) == ("Turn", "Lathe", 50.0)   # 30 + 2 x 10
    SC.move(conn, SAM, op["id"], "2026-12-15T09:07:00Z")
    b = SC.board(conn, T0)
    bar = b["rows"]["Lathe"][0]
    assert (bar["start"], bar["end"]) == ("2026-12-15T09:00:00+00:00", "2026-12-15T09:50:00+00:00")
    assert b["conflicts"] == [] and b["log"][0]["action"] == "moved"
    conn.execute("insert into work_reports (item_code, lot_no, operation, qty_good, minutes, scanned, email) "
                 "values ('SHAFT-12', 'L9', 'Turn', 4, 25, true, %s)", (SAM,))
    assert SC.board(conn, T0)["rows"]["Lathe"][0]["pct"] == 40.0
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("delete from sched_ops where id = %s", (op["id"],))
    with pytest.raises(SC.ScheduleError, match="say why"):
        SC.mark(conn, SAM, j["id"], "void")


def test_schedule_endpoints(db_url):
    from fastapi.testclient import TestClient

    from wqops.hub import db as DB
    from wqops.hub.ai import llm as L
    from wqops.hub.app import create_app

    app = create_app(None, lambda: (C.load(C.DEMO_FILE), "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    sam, lee = TestClient(app), TestClient(app)
    sam.__enter__()
    lee.__enter__()
    with DB.connect(db_url) as conn:
        for e in (SAM, "lee@demo.example"):
            Acc.set_password(conn, e, "Pass word 2026x")
    assert sam.post("/api/login", json={"email": SAM, "password": "Pass word 2026x"}).status_code == 200
    assert lee.post("/api/login", json={"email": "lee@demo.example", "password": "Pass word 2026x"}).status_code == 200
    body = {"part": "Bracket", "qty": 20, "due": "2026-12-16", "operations": [
        {"operation": "Saw", "work_center": "Saw", "minutes": 40}, {"operation": "Drill", "work_center": "Drill",
                                                                      "minutes": 30}]}
    assert lee.post("/api/schedule/jobs", json=body).status_code == 403      # warehouse may see, not plan
    assert sam.post("/api/schedule/jobs", json=body).status_code == 201
    b = lee.get("/api/schedule", params={"start": "2026-12-15T08:00:00Z"}).json()
    assert {c["kind"] for c in b["conflicts"]} == {"unscheduled"} and b["can_edit"] is False
    b = sam.post("/api/schedule/apply", json={"start": "2026-12-15T08:00:00Z"}).json()
    assert [(x["operation"], x["start"]) for wc in b["work_centers"] for x in b["rows"][wc]] == [
        ("Drill", "2026-12-15T08:40:00+00:00"), ("Saw", "2026-12-15T08:00:00+00:00")]
    assert b["conflicts"] == []
