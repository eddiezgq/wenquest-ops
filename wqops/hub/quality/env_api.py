"""Temperature and humidity endpoints (ADR-0050): the export goes in, a report a day comes out for a named person."""

from __future__ import annotations

import datetime as dt
import json
import os
import secrets
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.datastructures import UploadFile

from wqops import i18n as I18N
from wqops.hub import integration as IG
from wqops.hub import permissions as P
from wqops.hub.ont import api as OA
from wqops.hub.quality import env_mail as ENV_MAIL
from wqops.hub.quality import env_pdf as PDF
from wqops.hub.quality import env_rules as R
from wqops.hub.quality import environment as E
from wqops.hub.quality import records as Q
from wqops.i18n import say

MAX_BYTES = 30 * 1024 * 1024
PUSH, MAIL = "Temperature and humidity sensors", "Temperature and humidity weekly mail"


def mail_domain() -> str:
    """Where this installation receives mail (ADR-0062), or "": it does not."""
    return os.environ.get("WQO_MAIL_DOMAIN", "").strip().lower()


def _iso(x):
    if isinstance(x, dict):
        return {k: _iso(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_iso(v) for v in x]
    return x.isoformat() if isinstance(x, dt.date | dt.datetime) else x


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:  # noqa: PLR0915
    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def run(fn):
        try:
            return fn()
        except (E.EnvError, Q.QualityError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("no report for this day")) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    def zone() -> ZoneInfo:
        m = company()[0]
        return ZoneInfo(m["company"]["timezone"] if m else "UTC")

    def today() -> dt.date:
        return OA.today(company()[0])

    def date(s: str) -> dt.date:
        try:
            return dt.date.fromisoformat(s)
        except ValueError as exc:
            raise HTTPException(400, say("{key} is a date like 2026-11-02", key="day")) from exc

    async def body(request: Request) -> dict:
        try:
            d = json.loads(await request.body() or b"{}")
        except ValueError as exc:
            raise HTTPException(400, say("the request is not JSON")) from exc
        if not isinstance(d, dict):
            raise HTTPException(400, say("the request is not JSON"))
        return d

    def words(r: dict) -> dict:
        return _iso(r) | {"word": say(E.WORD[r["result"]])}

    def sender(c, name: str):
        return _iso(c.execute("select id, name, created_at, last_used_at from integration_tokens where name = %s and "
                              "revoked_at is null", (name,)).fetchone())

    def renew(c, u, name: str, secret: str | None = None) -> str:
        def work():
            with c.transaction():
                for t in c.execute("select id from integration_tokens where name = %s and revoked_at is null",
                                   (name,)).fetchall():
                    IG.revoke(c, u["email"], t["id"], "replaced")
                return IG.new_token(c, u["email"], name, ["readings:send"], secret=secret)[1]
        return run(work)

    def overview(c, u, days: int = 35) -> dict:
        E.refresh(c, zone(), E.over(c, dt.datetime.now(zone())))
        cfg = E.config(c)
        end = today()
        rows = [{k: v for k, v in words(r).items() if k != "content"} | {
                    "events": len(r["content"]["events"]), "gaps": len(r["content"]["gaps"])}
                for r in E.days(c, end - dt.timedelta(days=days), end)]
        return {"config": cfg, "days": rows[::-1], "waiting": _iso(E.waiting(c, u["email"], today())),
                "can_sign": bool(cfg and u["email"] in cfg["signers"]),
                "can_import": P.allows(u["roles"], "quality:edit"),
                "can_configure": P.allows(u["roles"], "qms:configure")}

    @app.get("/api/quality/environment")
    def home(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return overview(c, u, 400) | {
            "sensors": c.execute("select id, code, name, active, changed from env_sensors order by name").fetchall(),
            "imports": _iso(c.execute("select id, at, email, file_name, readings, new, refused from env_imports "
                                      "order by id desc limit 10").fetchall()),
            "sender": sender(c, PUSH), "mailbox": sender(c, MAIL), "mail_domain": mail_domain(),
            "mails": _iso(c.execute("select at, sender, subject, files, new, note from env_mails order by id desc "
                                    "limit 5").fetchall()),
            "last_reading": _iso(c.execute("select max(at) as at from env_readings").fetchone()["at"]),
            "can_connect": P.allows(u["roles"], "integrations:manage"),
            "people": [r["email"] for r in c.execute("select email from users where active order by email")],
            "changes": _iso(c.execute("select at, email, reason from env_settings order by id desc "
                                      "limit 10").fetchall())}

    @app.get("/api/quality/environment/card")
    def card(u=Depends(user_dep), c=Depends(conn_dep)):
        """For the dashboard: the last days and what waits for this person; nothing where it is not in use."""
        if not P.allows(u["roles"], "quality:view") or E.config(c) is None:
            return None
        o = overview(c, u, 60)
        return {"days": o["days"][:7][::-1], "waiting": o["waiting"], "can_sign": o["can_sign"]} if o["days"] else None

    @app.post("/api/quality/environment/readings", status_code=201)
    async def readings(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        up = (await request.form()).get("file")
        if not isinstance(up, UploadFile):
            raise HTTPException(400, say("choose some files"))
        data = await up.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, say("too large"))
        r = run(lambda: E.take(c, u["email"], up.filename or "readings.csv", data, tz=zone(), today=today()))
        return _iso(r)

    @app.post("/api/quality/environment/address", status_code=201)
    def address(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """The address the monitoring system sends its readings to. Shown once; a new one replaces the old."""
        need(u, "integrations:manage")
        token = renew(c, u, PUSH)
        base = os.environ.get("WQO_PUBLIC_URL", "").rstrip("/") or str(request.base_url).rstrip("/")
        return {"address": f"{base}/api/integration/v1/environment/monnit/{token}"}

    @app.post("/api/quality/environment/mailbox", status_code=201)
    def mailbox(u=Depends(user_dep), c=Depends(conn_dep)):
        """The email address the weekly report is sent to (ADR-0062). Shown once; a new one replaces the old."""
        need(u, "integrations:manage")
        if not mail_domain():
            raise HTTPException(409, say("this installation does not receive email"))
        token = renew(c, u, MAIL, secrets.token_hex(16))       # mail systems may change the case of an address
        return {"address": f"readings-{token.removeprefix(IG.PREFIX)}@{mail_domain()}"}

    @app.post("/api/integration/v1/environment/mail/{token}")
    async def mail_in(token: str, request: Request, c=Depends(conn_dep)):
        """A mail to that address, handed over by the mail receiver as it came."""
        tok = IG.authenticate(c, IG.PREFIX + token.lower())
        path = "/api/integration/v1/environment/mail/…"
        if tok is None or tok["name"] != MAIL:
            IG.called(c, None, "POST", path, 401)
            return JSONResponse({"detail": say("this address is not valid (any more)")}, 401)
        data = await request.body()
        if len(data) > ENV_MAIL.MAX_BYTES:
            return JSONResponse({"detail": say("too large")}, 413)
        out = ENV_MAIL.receive(c, data, tz=zone(), today=E.over(c, dt.datetime.now(zone())))
        IG.called(c, tok["id"], "POST", path, 200)
        return out

    @app.put("/api/quality/environment/settings")
    async def settings(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)

        def work():
            with c.transaction():
                E.set_config(c, u["email"], d.get("config"), str(d.get("reason") or ""))
                E.refresh(c, zone(), today(), everything=True)

        run(work)
        return home(u, c)

    @app.post("/api/quality/environment/sensors/{sid}")
    async def sensor(sid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        if type(d.get("active")) is not bool:
            raise HTTPException(400, say("active is yes or no"))

        def work():
            with c.transaction():
                E.set_active(c, sid, d["active"], str(d.get("reason") or ""))
                E.refresh(c, zone(), today(), everything=True)

        run(work)
        return home(u, c)

    @app.get("/api/quality/environment/week/{start}")
    def week(start: str, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        w = E.week(c, date(start))
        cfg = E.config(c)
        mine = next((p for p in E.due(c, today()) if w["start"] in p["weeks"]), None)
        return _iso(w) | {"word": say(E.WORD[w["result"]]), "mail": E.mail(w), "sign": E.by(cfg),
                          "due": _iso(mine), "can_sign": bool(mine and cfg and u["email"] in cfg["signers"]),
                          "slow": [E.slow_line(s) for s in w["slow"]],
                          "events": [_iso(e) | {"line": E.line(e)} for e in w["events"]],
                          "reports": [{k: v for k, v in words(r).items() if k != "content"} for r in w["reports"]]}

    @app.post("/api/quality/environment/week/{start}/sign")
    async def sign_week(start: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        d = await body(request)
        run(lambda: E.sign_period(c, u, date(start), str(d.get("password") or ""), str(d.get("note") or ""),
                                  today=today()))
        return week(start, u, c)

    @app.get("/api/quality/environment/week/{start}/pdf")
    def week_pdf(start: str, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        w, m = E.week(c, date(start)), company()[0]
        name = f"Temp and Humidity {w['start'].isoformat()} to {w['end'].isoformat()}.pdf"
        return Response(PDF.week(w, m["company"]["name"] if m else ""), media_type="application/pdf",
                        headers={"content-disposition": f'attachment; filename="{name}"', "cache-control": "private"})

    def day_view(c, u, d: dt.date) -> dict:
        r = E.latest(c, d)
        near = c.execute("select max(day) filter (where day < %s) as before, min(day) filter (where day > %s) as after "
                         "from env_days", (d, d)).fetchone()
        cfg = E.config(c)
        earlier = c.execute("select revision, result, note, signed_by, signed_at from env_days where day = %s and "
                            "id <> %s order by revision", (d, r["id"])).fetchall()
        return words(r) | {"lines": [{"result": e["result"], "text": E.line(e)} for e in r["content"]["events"]],
                           "can_sign": bool(cfg and u["email"] in cfg["signers"]) and not r["signed_at"] and
                           E.by(cfg) == "day",
                           "week": R.sunday(d).isoformat() if E.by(cfg) != "day" else None,
                           "slow": [E.slow_line(s) for s in r["content"].get("slow", [])],
                           "near": _iso(near), "signatures": Q.signatures(c, "env_day", r["id"]), "config": cfg,
                           "earlier": _iso(earlier)}

    @app.get("/api/quality/environment/{day}")
    def one(day: str, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return run(lambda: day_view(c, u, date(day)))

    @app.post("/api/quality/environment/{day}/sign")
    async def sign(day: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        d = await body(request)
        run(lambda: E.sign(c, u, date(day), str(d.get("password") or ""), str(d.get("note") or "")))
        return day_view(c, u, date(day))
