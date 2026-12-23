"""Temperature and humidity (ADR-0050): the judgement, readings kept once, a report a day signed by the named person,
an investigation when a reading is out of limits, and the week as people file it. Fictional data only."""

import datetime as dt
import email.policy
import io
import smtplib
import socket
import ssl
import zipfile
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_doc_control import DANA, JORDAN, LEE, SAM, u, world  # noqa: F401 - fixtures
from tests.test_documents import DEMO, PW
from wqops import mailin as MI
from wqops.hub.app import create_app
from wqops.hub.forms import center as FC
from wqops.hub.ont import overview as OV
from wqops.hub.quality import env_mail as EM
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
    assert [w["day"].day for w in E.waiting(ready, SAM, TODAY)] == [4, 5] and not E.waiting(ready, JORDAN, TODAY)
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


# ---------------------------------------------------------------- readings that arrive by themselves

def message(*rows):
    """A message like iMonnit's webhook: every value is text, times are UTC."""
    return {"gatewayMessage": {"gatewayID": "9"}, "sensorMessages": [
        {"sensorID": c, "sensorName": n, "dataMessageGUID": g, "messageDate": at, "state": "0", "rawData": "x",
         "dataValue": "x", "plotValues": v, "plotLabels": lab} for c, n, g, at, v, lab in rows]}


NOW = dt.datetime(2026, 5, 4, 18, 0, tzinfo=dt.UTC)                       # 2 PM in New York


def test_a_pushed_message_is_read_in_the_unit_of_the_limits(ready):
    m = message(("1", "TEMP A", "g1", "2026-05-04 16:05:00", "24", "Celsius"),
                ("1", "TEMP A", "g2", "2026-05-04 16:35:00", "75.2", "Fahrenheit"),
                ("2", "HUM A", "g3", "2026-05-04 16:35:00", "47.02|21.41", "Humidity|Celsius"),
                ("2", "HUM A", "g4", "2026-05-04 17:35:00", "47", "Volts"),
                ("1", "TEMP A", "g5", "not a time", "24", "Celsius"))
    assert E.receive(ready, m, tz=TZ, now=NOW) == {"received": 3, "known": 0, "left_out": 2}
    assert E.receive(ready, m, tz=TZ, now=NOW)["known"] == 3
    got = ready.execute("select s.name, r.value, r.at from env_readings r join env_sensors s on s.id = r.sensor_id "
                        "order by r.id").fetchall()
    assert [(x["name"], float(x["value"])) for x in got] == [("TEMP A", 75.2), ("TEMP A", 75.2), ("HUM A", 47.02)]
    assert got[0]["at"].astimezone(TZ).hour == 12
    with pytest.raises(E.EnvError, match="sensorMessages"):
        E.receive(ready, {"x": 1}, tz=TZ, now=NOW)


def test_people_are_told_at_once_and_only_once(ready):
    def push(n, hour, v):
        m = message(("1", "TEMP A", f"p{n}", f"2026-05-04 {hour}:05:00", str(v), "Fahrenheit"))
        E.receive(ready, m, tz=TZ, now=NOW)

    push(1, 15, 84)
    push(2, 16, 84.5)
    told = ready.execute("select email, title from notices where kind = 'alert'").fetchall()
    assert [t["email"] for t in told] == [SAM] and "TEMP A (1): 84 °F" in told[0]["title"]
    push(3, 17, 88)
    push(4, 18, 89)
    assert ready.execute("select count(*) as n from notices where kind = 'alert'").fetchone()["n"] == 3
    n = ready.execute("select id from ncr_records").fetchall()
    assert len(n) == 1
    E.sweep(ready, TZ, dt.datetime(2026, 5, 5, 12, 0, tzinfo=dt.UTC))      # 8 AM the next day: the report is made
    assert E.latest(ready, dt.date(2026, 5, 4))["ncr_id"] == n[0]["id"]
    assert ready.execute("select count(*) as n from ncr_records").fetchone()["n"] == 1
    old = message(("1", "TEMP A", "old", "2026-05-01 10:00:00", "99", "Fahrenheit"))
    E.receive(ready, old, tz=TZ, now=NOW)                                   # days old: no alarm, but its report fails
    assert ready.execute("select count(*) as n from env_alarms").fetchone()["n"] == 2


def test_the_report_waits_for_its_hour_and_a_silent_day_is_a_finding(world):  # noqa: F811
    E.set_config(world, DANA, {**CFG, "daily": True, "report_hour": 7}, "Procedure")
    take(world, export([4]), today=dt.date(2026, 5, 4))
    E.sweep(world, TZ, dt.datetime(2026, 5, 5, 10, 30, tzinfo=dt.UTC))     # 6:30 AM
    assert not E.waiting(world, SAM, TODAY)
    E.sweep(world, TZ, dt.datetime(2026, 5, 5, 11, 30, tzinfo=dt.UTC))     # 7:30 AM
    assert [w["day"].day for w in E.waiting(world, SAM, TODAY)] == [4]
    E.sweep(world, TZ, dt.datetime(2026, 5, 7, 12, 0, tzinfo=dt.UTC))      # nothing came on the 5th and 6th
    assert [(w["day"].day, w["result"]) for w in E.waiting(world, SAM, TODAY)] == [(4, "pass"), (5, "incomplete"),
                                                                           (6, "incomplete")]


def test_one_more_ordinary_reading_needs_no_second_signature(ready):
    day = dt.date(2026, 5, 4)
    take(ready, export([4]))
    E.sign(ready, u(ready, SAM), day, PW, "")
    E.receive(ready, message(("1", "TEMP A", "late", "2026-05-04 16:20:00", "72", "Fahrenheit")), tz=TZ,
              now=dt.datetime(2026, 5, 5, 14, 0, tzinfo=dt.UTC))
    r = E.latest(ready, day)
    assert (r["revision"], r["signed_by"]) == (1, SAM)


def test_the_address_for_the_monitoring_system(world, db_url):  # noqa: F811
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))

    def login(e):
        assert c.post("/api/login", json={"email": e, "password": PW}).status_code == 200

    login(SAM)
    assert c.post("/api/quality/environment/address").status_code == 403
    login(DANA)
    c.put("/api/quality/environment/settings", json={"config": CFG, "reason": "Procedure"})
    first = c.post("/api/quality/environment/address").json()["address"]
    path = first[first.index("/api/"):]
    msg = message(("1", "TEMP A", "g1", "2026-05-04 16:05:00", "24", "Celsius"))
    other = TestClient(c.app)
    assert other.post(path, json=msg).json() == {"received": 1, "known": 0, "left_out": 0}
    assert other.post(path, json={"x": 1}).status_code == 422
    second = c.post("/api/quality/environment/address").json()["address"]
    assert other.post(path, json=msg).status_code == 401                    # the new address replaced it
    assert other.post(second[second.index("/api/"):], json=msg).json()["known"] == 1
    assert world.execute("select count(*) as n from integration_calls where path like '%%wqo_%%'").fetchone()["n"] == 0
    v = c.get("/api/quality/environment").json()
    assert v["sender"]["last_used_at"] and v["last_reading"].startswith("2026-05-04")
    wide = {"name": "x", "scopes": ["readings:send", "events:read"]}
    t = c.post("/api/integrations/tokens", json=wide).json()["token"]
    assert other.post(f"/api/integration/v1/environment/monnit/{t}", json=msg).status_code == 401    # it may do more
    r = other.post("/api/integration/v1/environment/monnit", json=msg, headers={"authorization": f"Bearer {t}"})
    assert r.status_code == 200


# ---------------------------------------------------------------- by the week, by the month, by mail (ADR-0062)

WEEKLY = {**CFG, "sign": "week"}
SUN = dt.date(2026, 5, 3)


@pytest.fixture
def weekly(world):  # noqa: F811
    E.set_config(world, DANA, WEEKLY, "One review a week")
    return world


def notices(conn, who=SAM):
    return [x["title"] for x in conn.execute("select title from notices where email = %s and kind = 'alert' order by "
                                             "id", (who,))]


def test_a_week_is_signed_once(weekly):
    take(weekly, export(range(3, 10), {("HUM A (2)", 5, 10): 71.5}))
    assert [(w["start"], w["result"]) for w in E.waiting(weekly, SAM, TODAY)] == [(SUN, "warning")]
    assert [x["link"] for x in FC.todo(weekly, SAM, TODAY) if x["source"] == "environment"] == [
        "/quality/environment?tab=week&week=2026-05-03"]
    assert len(notices(weekly)) == 1 and "ready to sign" in notices(weekly)[0]              # one notice, not one a day
    sam = u(weekly, SAM)
    with pytest.raises(E.EnvError, match="by the week"):
        E.sign(weekly, sam, SUN, PW, "")
    with pytest.raises(E.EnvError, match="what was done"):
        E.sign_period(weekly, sam, SUN, PW, " ", today=TODAY)
    with pytest.raises(PermissionError, match="not named"):
        E.sign_period(weekly, u(weekly, JORDAN), SUN, PW, "x", today=TODAY)
    E.sign_period(weekly, sam, SUN, PW, "Dehumidifier was off; on again", today=TODAY)
    rows = E.days(weekly, SUN, SUN + dt.timedelta(days=6))
    assert {r["signed_by"] for r in rows} == {SAM} and [r["day"].day for r in rows if r["note"]] == [5]
    assert not E.waiting(weekly, SAM, TODAY)
    with pytest.raises(E.EnvError, match="nothing to sign"):
        E.sign_period(weekly, sam, SUN, PW, "again", today=TODAY)
    take(weekly, export([4], {("HUM A (2)", 4, 10): 75}, sensors=("HUM A (2)",), tag="late"))
    assert E.waiting(weekly, SAM, TODAY)[0]["start"] == SUN                                 # late data ask again
    E.sign_period(weekly, sam, SUN, PW, "Seen", today=TODAY)
    assert E.latest(weekly, dt.date(2026, 5, 5))["note"].startswith("Dehum")                # the first stays


def test_a_week_waits_for_its_data_and_a_week_without_data_is_a_finding(weekly):
    take(weekly, export(range(3, 8)), today=dt.date(2026, 5, 10))
    E.refresh(weekly, TZ, dt.date(2026, 5, 11))                                             # Monday: it may still come
    assert not E.waiting(weekly, SAM, dt.date(2026, 5, 11))
    E.refresh(weekly, TZ, dt.date(2026, 5, 12))
    assert [w["result"] for w in E.waiting(weekly, SAM, dt.date(2026, 5, 12))] == ["incomplete"]
    take(weekly, export([8, 9], tag="rest"), today=dt.date(2026, 5, 12))
    assert [w["result"] for w in E.waiting(weekly, SAM, dt.date(2026, 5, 12))] == ["pass"]
    E.refresh(weekly, TZ, dt.date(2026, 5, 19))                                             # the next week never came
    assert [(w["start"].day, w["result"]) for w in E.waiting(weekly, SAM, dt.date(2026, 5, 19))] == [
        (3, "pass"), (10, "incomplete")]


def test_an_event_over_midnight_is_one_in_the_week(weekly):
    hum = "HUM A (2)"
    take(weekly, export(range(3, 10), {(hum, 5, 20): 71, (hum, 5, 22): 72, (hum, 6, 0): 74, (hum, 6, 2): 71,
                                       (hum, 6, 22): 70, (hum, 7, 2): 70}))
    got = [(e["from"][5:13], e["to"][5:13], e["readings"], e["worst"]) for e in E.week(weekly, SUN)["events"]]
    assert got == [("05-05T20", "05-06T02", 4, 74), ("05-06T22", "05-06T22", 1, 70), ("05-07T02", "05-07T02", 1, 70)]


def test_out_of_limits_is_still_told_at_once_by_the_week(weekly):
    take(weekly, export([4], {("TEMP A (1)", 4, 14): 88}))
    assert weekly.execute("select count(*) as n from ncr_records").fetchone()["n"] == 1
    assert "FAILED" in notices(weekly, JORDAN)[0]


def test_by_the_month_weeks_without_a_finding_are_signed_together():
    def days(first, n, bad=()):
        return [{"day": first + dt.timedelta(days=i), "result": "warning" if i in bad else "pass", "open": True}
                for i in range(n)]

    may = days(SUN, 28, bad=(8,))                                      # four weeks: 3, 10 (a warning), 17, 24 May
    at = [(p["start"].day, p["end"].day, len(p["weeks"])) for p in R.periods(may, "month", dt.date(2026, 5, 30))]
    assert at == [(10, 16, 1)]                                          # only the week with a finding is due
    at = [(p["start"].day, p["end"].day, len(p["weeks"])) for p in R.periods(may, "month", dt.date(2026, 5, 31))]
    assert at == [(3, 30, 3), (10, 16, 1)]
    assert len(R.periods(may, "week", dt.date(2026, 5, 31))) == 4
    assert R.periods([], "week", TODAY) == []


def test_a_week_that_could_not_be_judged_cannot_be_signed():
    days = [{"day": SUN + dt.timedelta(days=i), "result": "unknown" if i == 3 else "pass", "open": True}
            for i in range(7)]
    assert R.periods(days, "week", TODAY) == [] and R.sunday(dt.date(2026, 5, 9)) == SUN


def test_sensors_that_report_too_seldom_are_listed_and_change_nothing(weekly):
    E.set_config(weekly, DANA, {**WEEKLY, "expected_minutes": 30}, "Procedure")
    take(weekly, export(range(3, 10)))
    w = E.week(weekly, SUN)
    assert w["result"] == "pass" and [(s["sensor"], s["minutes"]) for s in w["slow"]] == [
        ("HUM A (2)", 120), ("TEMP A (1)", 120)]
    assert "every 120 minutes; it should be every 30" in E.mail(w)["body"]
    assert R.check_config({**CFG, "expected_minutes": 0}) and R.check_config({**CFG, "sign": "year"})


def mail(*files, body="Your weekly report"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "alerts@sensors.example", "readings-x@co.example", "Weekly summary"
    m.set_content(body)
    for name, data in files:
        m.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return m.as_bytes(policy=email.policy.SMTP)


def test_the_weekly_mail_is_read_like_a_file(weekly):
    data = export(range(3, 10))
    assert EM.receive(weekly, mail(("week.csv", data)), tz=TZ, today=TODAY) == {"files": 1, "new": 168}
    assert EM.receive(weekly, mail(("week.csv", data)), tz=TZ, today=TODAY) == {"files": 1, "new": 0}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("out/week2.csv", export([10]))
    assert EM.receive(weekly, mail(("week.zip", buf.getvalue())), tz=TZ, today=TODAY)["new"] == 24
    assert E.waiting(weekly, SAM, TODAY)[0]["start"] == SUN
    r = EM.receive(weekly, mail(body="Confirm this recipient: https://sensors.example/c/1"), tz=TZ, today=TODAY)
    row = weekly.execute("select * from env_mails order by id desc limit 1").fetchone()
    assert r["files"] == 0 and "no export" in row["note"] and "Confirm this recipient" in row["note"]
    assert "could not be read" in notices(weekly)[-1]
    for bad in (mail(("week.csv", b"a,b\n1,2\n")), mail(("week.zip", b"PK broken")), b"\x00\xff not a mail"):
        assert EM.receive(weekly, bad, tz=TZ, today=TODAY)["files"] == 0


def test_the_address_for_the_mail_and_the_receiver(world, db_url, monkeypatch):  # noqa: F811
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))
    base = "/api/quality/environment"
    assert c.post("/api/login", json={"email": DANA, "password": PW}).status_code == 200
    c.put(f"{base}/settings", json={"config": WEEKLY, "reason": "Procedure"})
    assert c.post(f"{base}/mailbox").status_code == 409                       # it does not receive mail
    monkeypatch.setenv("WQO_MAIL_DOMAIN", "acme.qms.example.com")
    first = c.post(f"{base}/mailbox").json()["address"]
    address = c.post(f"{base}/mailbox").json()["address"]
    assert MI.WHO.match(address) and address.endswith("@acme.qms.example.com")
    push = c.post(f"{base}/address").json()["address"]                         # the other way in stays apart
    out = TestClient(c.app)
    seen = []

    def forward(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        r = out.post(request.url.path, content=request.content)
        return httpx.Response(r.status_code, json=r.json())

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    server = MI.controller("qms.example.com", host="127.0.0.1", port=port,
                           client=httpx.Client(transport=httpx.MockTransport(forward)))
    server.start()
    try:
        with smtplib.SMTP("127.0.0.1", port, timeout=30) as s:
            s.starttls(context=ssl._create_unverified_context())
            s.sendmail("a@b.example", [address.upper()], mail(("week.csv", export(range(3, 10)))))
            for other in ("someone@acme.qms.example.com", address.replace("qms.example.com", "elsewhere.com"), first):
                with pytest.raises((smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError)):
                    s.sendmail("a@b.example", [other], mail(("week.csv", export([4]))))
    finally:
        server.stop()
    assert set(seen) == {"acme.qms.example.com"}
    v = c.get(base).json()
    assert v["mails"][0]["new"] == 168 and v["mailbox"]["last_used_at"] and not v["sender"]["last_used_at"]
    other = push.rsplit("wqo_", 1)[1]
    assert out.post(f"/api/integration/v1/environment/mail/{other}", content=b"x").status_code == 401
    assert world.execute("select count(*) as n from integration_calls where path like %s",
                         (f"%{address[9:20]}%",)).fetchone()["n"] == 0
    down = MI.Handler("qms.example.com", httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(502))))
    assert down.hand_over(address, b"x").startswith("451")                     # try again later: nothing is lost


def test_the_week_in_the_api(world, db_url):  # noqa: F811
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))
    base = "/api/quality/environment"
    E.set_config(world, DANA, WEEKLY, "Procedure")
    take(world, export(range(3, 10), {("HUM A (2)", 5, 10): 71.5}))
    assert c.post("/api/login", json={"email": SAM, "password": PW}).status_code == 200
    v = c.get(f"{base}/week/2026-05-03").json()
    assert v["can_sign"] and v["due"]["result"] == "warning"
    assert c.get(f"{base}/2026-05-05").json()["week"] == "2026-05-03"
    assert c.get(f"{base}/card").json()["waiting"][0]["link"].endswith("week=2026-05-03")
    assert c.post(f"{base}/week/2026-05-03/sign", json={"password": PW}).status_code == 409
    v = c.post(f"{base}/week/2026-05-03/sign", json={"password": PW, "note": "Door closed"}).json()
    assert not v["can_sign"] and all(r["signed_by"] == SAM for r in v["reports"])
    assert c.get(f"{base}/week/2026-05-03/pdf").content[:4] == b"%PDF"
