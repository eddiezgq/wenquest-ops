"""Temperature and humidity (ADR-0050): the judgement, readings kept once, a report a day signed by the named person,
an investigation when a reading is out of limits, and the week as people file it. Fictional data only."""

import datetime as dt
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_doc_control import DANA, JORDAN, LEE, SAM, u, world  # noqa: F401 - fixtures
from tests.test_documents import DEMO, PW
from wqops.hub.app import create_app
from wqops.hub.forms import center as FC
from wqops.hub.ont import overview as OV
from wqops.hub.quality import env_rules as R
from wqops.hub.quality import environment as E

TZ = ZoneInfo("America/New_York")
TODAY = dt.date(2026, 5, 12)
TEMP = {"name": "Temperature", "match": "TEMP", "unit": "°F", "min": 50, "warn_low": 60, "warn_high": 83, "max": 86,
        "limit_fails": True}
HUM = {"name": "Humidity", "match": "HUM", "unit": "%", "min": None, "warn_low": None, "warn_high": 70, "max": 80,
       "limit_fails": True}
CFG = {"kinds": [TEMP, HUM], "max_gap_minutes": 150, "signers": [SAM], "alert": [JORDAN]}
HEAD = '"DataMessageGUID","SensorID","Sensor Name","Date","Value","Formatted Value"\n'


@pytest.mark.parametrize(("value", "want"), [
    (49.9, "fail"), (50, "fail"), (50.1, "warning"), (60, "warning"), (60.1, "pass"), (82.9, "pass"), (83, "warning"),
    (86, "fail"), (90, "fail")])
def test_one_temperature(value, want):
    assert R.judge(value, TEMP) == want


def test_a_limit_that_may_be_reached():
    k = {**HUM, "limit_fails": False}
    assert [R.judge(v, k) for v in (69.9, 70, 80, 80.1)] == ["pass", "warning", "warning", "fail"]


def test_settings_are_checked():
    assert R.check_config(CFG) is None
    for bad in ({}, {"kinds": []}, {**CFG, "max_gap_minutes": 2}, {**CFG, "kinds": [{**TEMP, "min": 90}]},
                {**CFG, "kinds": [TEMP, TEMP]}, {**CFG, "kinds": [{**TEMP, "max": "86"}]},
                {**CFG, "kinds": [{**HUM, "max": None}]}, {**CFG, "kinds": [{**TEMP, "limit_fails": None}]}):
        assert R.check_config(bad), bad


def hours(day, values, step=2):
    return [(dt.datetime(2026, 5, day, i * step, 5, tzinfo=TZ), v) for i, v in enumerate(values)]


def judged(readings, sensors=None, cfg=CFG):
    a = dt.datetime(2026, 5, 4, tzinfo=TZ)
    return R.day(sensors or list(readings), readings, a, a + dt.timedelta(days=1), cfg)


def test_a_day_and_its_events():
    ok = hours(4, [70] * 12)
    assert judged({"TEMP 1": ok})["result"] == "pass"
    d = judged({"TEMP 1": ok, "HUM 1": hours(4, [60, 71, 73, 72, 60, 60, 60, 70, 60, 60, 60, 60])})
    assert d["result"] == "warning"
    assert [(e["readings"], e["worst"], e["from"].hour, e["to"].hour) for e in d["events"]] == [
        (3, 73, 2, 6), (1, 70, 14, 14)]
    d = judged({"TEMP 1": hours(4, [70, 84, 87, 84, *[70] * 8])})
    assert d["result"] == "fail" and [(e["result"], e["worst"]) for e in d["events"]] == [("fail", 87)]
    assert judged({"TEMP 1": hours(4, [70, 58, 55, 57, *[70] * 8])})["events"][0]["worst"] == 55      # the cold side


def test_missing_data_are_never_a_pass():
    ok = hours(4, [70] * 12)
    d = judged({"TEMP 1": ok}, ["TEMP 1", "TEMP 2"])
    assert d["result"] == "incomplete" and d["gaps"][0]["sensor"] == "TEMP 2"
    assert judged({"TEMP 1": ok[:5] + ok[8:]})["result"] == "incomplete"
    assert judged({"TEMP 1": ok[:9]})["gaps"][0]["to"].day == 5                                  # silent until midnight
    assert judged({"TEMP 1": hours(4, [90, *[70] * 6])})["result"] == "fail"                      # a failure stays one
    assert judged({"TEMP 1": ok}, cfg=None)["result"] == "unknown"
    assert judged({"TEMP 1": ok, "DOOR 1": ok})["result"] == "unknown"                            # no limits for it
    assert judged({})["result"] == "unknown"


def export(days, special=None, sensors=("TEMP A (1)", "HUM A (2)"), tag="m"):
    """A file like the monitoring system's: 12 readings a day; ``special``: {(sensor, day, hour): value}."""
    out = HEAD
    for s in sensors:
        for d in days:
            for h in range(0, 24, 2):
                v = (special or {}).get((s, d, h), 72 if s.startswith("TEMP") else 55)
                at = f"{dt.datetime(2026, 5, d, h, 5, tzinfo=TZ):%m/%d/%Y %I:%M %p}"
                out += f'"{tag}-{s}-{d}-{h}","{s[-2]}","{s}","{at}","{v}","{v}?"\n'
    return out.encode("cp1252")


def take(conn, data, **kw):
    return E.take(conn, DANA, "week.csv", data, **({"tz": TZ, "today": TODAY} | kw))


@pytest.fixture
def ready(world):  # noqa: F811
    E.set_config(world, DANA, CFG, "Procedure on environmental controls")
    return world


def test_readings_are_kept_once_and_a_day_is_reported_when_it_is_over(ready):
    r = take(ready, export([4, 5]))
    assert (r["import"]["readings"], r["import"]["new"]) == (48, 48)
    assert take(ready, export([4, 5]))["import"]["new"] == 0
    assert [x["result"] for x in E.days(ready, dt.date(2026, 5, 1), TODAY)] == ["pass", "pass"]
    take(ready, export([12]))                                                # today is not over yet
    assert len(E.days(ready, dt.date(2026, 5, 1), TODAY)) == 2
    E.refresh(ready, TZ, TODAY + dt.timedelta(days=1))
    assert len(E.days(ready, dt.date(2026, 5, 1), TODAY)) == 3
    with pytest.raises(E.EnvError, match="columns"):
        take(ready, b"a,b\n1,2\n")
    bad = export([6]) + b'"x","1","TEMP A (1)","yesterday","70",""\n'
    bad += b'"y","1","TEMP A (1)","05/06/2026 1:00 AM","n/a",""\n'
    assert [x["line"] for x in take(ready, bad)["import"]["refused"]] == [26, 27]
    with pytest.raises(psycopg.Error):
        ready.execute("update env_readings set value = 1")


def test_the_named_person_signs_and_a_warning_needs_words(ready):
    take(ready, export([4, 5], {("HUM A (2)", 5, 10): 71.5}))
    assert [w["day"].day for w in E.waiting(ready, SAM)] == [4, 5] and not E.waiting(ready, JORDAN)
    assert any(x["source"] == "environment" for x in FC.todo(ready, SAM, TODAY))
    assert any(x["kind"] == "environment" and x["count"] == 2 for x in OV.waiting(ready, u(ready, SAM), TODAY))
    d4, d5 = dt.date(2026, 5, 4), dt.date(2026, 5, 5)
    with pytest.raises(PermissionError, match="not named"):
        E.sign(ready, u(ready, JORDAN), d4, PW, "")
    assert E.sign(ready, u(ready, SAM), d4, PW, "")["signed_by"] == SAM
    with pytest.raises(E.EnvError, match="what was done"):
        E.sign(ready, u(ready, SAM), d5, PW, " ")
    assert E.sign(ready, u(ready, SAM), d5, PW, "Dehumidifier was off; on again")["note"].startswith("Dehum")
    with pytest.raises(E.EnvError, match="signed already"):
        E.sign(ready, u(ready, SAM), d5, PW, "again")
    with pytest.raises(psycopg.Error):
        ready.execute("update env_days set note = 'x' where day = %s", (d5,))


def test_out_of_limits_opens_an_investigation_and_tells_people(ready):
    take(ready, export([4], {("TEMP A (1)", 4, 14): 87.2, ("TEMP A (1)", 4, 16): 88}))
    r = E.latest(ready, dt.date(2026, 5, 4))
    n = ready.execute("select * from ncr_records where id = %s", (r["ncr_id"],)).fetchone()
    assert r["result"] == "fail" and n["owner"] == SAM and n["severity"] == "major" and "88 °F" in n["description"]
    told = {x["email"] for x in ready.execute("select email from notices where kind = 'alert'")}
    assert told == {SAM, JORDAN}
    take(ready, export([4], {("TEMP A (1)", 4, 14): 87.2}))                   # the same file: no second investigation
    assert ready.execute("select count(*) as n from ncr_records").fetchone()["n"] == 1
    with pytest.raises(E.EnvError, match="what was done"):
        E.sign(ready, u(ready, SAM), r["day"], PW, "")


def test_late_data_that_change_a_signed_day_open_a_new_revision(ready):
    day = dt.date(2026, 5, 4)
    take(ready, export([4]))
    E.sign(ready, u(ready, SAM), day, PW, "")
    take(ready, export([4], {("HUM A (2)", 4, 10): 75}, sensors=("HUM A (2)",), tag="late"))
    r = E.latest(ready, day)
    assert (r["revision"], r["result"], r["signed_by"]) == (2, "warning", None)
    old = ready.execute("select signed_by, result from env_days where day = %s and revision = 1", (day,)).fetchone()
    assert (old["signed_by"], old["result"]) == (SAM, "pass")


def test_new_limits_judge_unsigned_days_again_and_leave_signed_ones(ready):
    take(ready, export([4, 5], {("HUM A (2)", 4, 10): 65, ("HUM A (2)", 5, 10): 65}))
    E.sign(ready, u(ready, SAM), dt.date(2026, 5, 4), PW, "")
    E.set_config(ready, DANA, {**CFG, "kinds": [TEMP, {**HUM, "warn_high": 60}]}, "Tighter")
    E.refresh(ready, TZ, TODAY, everything=True)
    assert [(x["revision"], x["result"]) for x in E.days(ready, dt.date(2026, 5, 1), TODAY)] == [
        (1, "pass"), (1, "warning")]
    with pytest.raises(E.EnvError, match="who signs"):
        E.set_config(ready, DANA, {**CFG, "signers": []}, "x")


def test_without_limits_nothing_passes(world):  # noqa: F811
    take(world, export([4]))
    assert E.latest(world, dt.date(2026, 5, 4))["result"] == "unknown"
    E.set_config(world, DANA, CFG, "Procedure")
    E.refresh(world, TZ, TODAY, everything=True)
    assert E.latest(world, dt.date(2026, 5, 4))["result"] == "pass"


def test_the_week_and_its_email(ready):
    take(ready, export(range(3, 10), {("HUM A (2)", 5, 10): 71.5, ("TEMP A (1)", 6, 8): 49}))
    w = E.week(ready, dt.date(2026, 5, 3))
    assert w["result"] == "fail" and not w["missing"]
    hum = next(k for k in w["kinds"] if k["name"] == "Humidity")["sensors"][0]
    assert hum["high"] == [55, 55, 71.5, 55, 55, 55, 55] and hum["low"] == [55] * 7
    m = E.mail(w)
    assert m["subject"].startswith("FAILED") and "TEMP A (1): 49 °F on 2026-05-06 08:05" in m["body"]
    assert "HUM A (2): 71.5 % on 2026-05-05 10:05" in m["body"]
    assert E.week(ready, dt.date(2026, 5, 5))["result"] == "fail"
    late = E.week(ready, dt.date(2026, 5, 8))
    assert late["result"] == "incomplete" and len(late["missing"]) == 5 and "No data for" in E.mail(late)["body"]


def test_the_api(world, db_url):  # noqa: F811
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))

    def login(e):
        assert c.post("/api/login", json={"email": e, "password": PW}).status_code == 200

    base = "/api/quality/environment"
    login(LEE)
    assert c.get(f"{base}/card").json() is None
    assert c.put(f"{base}/settings", json={"config": CFG, "reason": "x"}).status_code == 403
    login(JORDAN)
    assert c.put(f"{base}/settings", json={"config": CFG, "reason": ""}).status_code == 409
    r = c.put(f"{base}/settings", json={"config": CFG, "reason": "Procedure"}).json()
    assert r["config"]["max_gap_minutes"] == 150
    data = export([4, 5], {("HUM A (2)", 5, 10): 71.5})
    r = c.post(f"{base}/readings", files={"file": ("w.csv", data)})
    assert r.status_code == 201 and r.json()["days"] == ["2026-05-04", "2026-05-05"]
    assert c.post(f"{base}/readings", files={"file": ("w.csv", b"x")}).status_code == 409
    assert c.post(f"{base}/2026-05-05/sign", json={"password": PW, "note": "x"}).status_code == 403
    login(SAM)
    v = c.get(f"{base}/2026-05-05").json()
    assert v["word"] == "PASSED with Warning" and v["can_sign"] and "71.5 %" in v["lines"][0]["text"]
    assert c.post(f"{base}/2026-05-05/sign", json={"password": PW, "note": "Door closed"}).json()["signed_by"] == SAM
    assert c.get(f"{base}/2026-05-09").status_code == 404 and c.get(f"{base}/nope").status_code == 400
    pdf = c.get(f"{base}/week/2026-05-03/pdf")
    assert pdf.content[:4] == b"%PDF" and "Temp and Humidity 2026-05-03" in pdf.headers["content-disposition"]
    assert c.get(f"{base}/week/2026-05-03").json()["mail"]["subject"].startswith("Incomplete")
    login(JORDAN)
    sid = c.get(base).json()["sensors"][0]["id"]
    assert c.post(f"{base}/sensors/{sid}", json={"active": False, "reason": ""}).status_code == 409
    v = c.post(f"{base}/sensors/{sid}", json={"active": False, "reason": "Replaced"}).json()
    assert not v["sensors"][0]["active"]
