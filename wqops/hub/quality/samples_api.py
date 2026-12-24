"""Retained samples (ADR-0069). Seeing needs quality:view; putting away, asking, results and checks need quality:edit;
deciding on a removal and the company's periods need qms:configure."""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.ont import api as OA
from wqops.hub.quality import records as Q
from wqops.hub.quality import samples as S
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:
    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def run(fn):
        try:
            return fn()
        except Q.QualityError as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    async def body(request: Request) -> dict:
        d = (await request.json()) if await request.body() else {}
        return d if isinstance(d, dict) else {}

    def number(v):
        if v is None or (type(v) is int and 0 < v < 2**63):
            return v
        raise HTTPException(400, say("that is not a record number"))

    def today():
        return OA.today(company()[0])

    def rights(u: dict) -> dict:
        return {"can_edit": P.allows(u["roles"], "quality:edit"), "can_decide": P.allows(u["roles"], "qms:configure"),
                "me": u["email"]}

    @app.get("/api/samples")
    def listing(show: str = "live", q: str = "", u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {**S.listing(c, show, q, today()), "settings": S.settings(c), "today": today().isoformat(),
                "condition_names": {k: say(v) for k, v in S.R.CONDITIONS.items()}, **rights(u)}

    @app.post("/api/samples", status_code=201)
    async def create(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        number(d.get("inspection_id"))
        return S._iso(run(lambda: S.create(c, u["email"], d, today())))

    @app.put("/api/sample-settings")
    async def set_settings(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        return run(lambda: S.set_settings(c, u["email"], d))

    @app.get("/api/samples/{sid}")
    def show_one(sid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {**run(lambda: S.view(c, number(sid), today())), **rights(u)}

    @app.put("/api/samples/{sid}")
    async def update(sid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: S.update(c, u["email"], number(sid), d, today()))
        return show_one(sid, u, c)

    @app.post("/api/samples/{sid}/{action}")
    async def act(sid: int, action: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d, me, day = await body(request), u["email"], today()
        number(sid)
        note = str(d.get("note") or "")
        steps = {"ask": lambda: S.ask(c, me, sid, d, day),
                 "result": lambda: S.result(c, me, sid, d.get("back"), finding=note, today=day),
                 "check": lambda: S.check(c, me, sid, d, day),
                 "extend": lambda: S.extend(c, me, sid, d.get("until"), reason=note, today=day),
                 "decide": lambda: S.decide(c, u, sid, str(d.get("password") or ""), d.get("approve"), note, day)}
        if action not in steps:
            raise HTTPException(404, say("not found"))
        need(u, "qms:configure" if action in ("decide", "extend") else "quality:edit")
        run(steps[action])
        return show_one(sid, u, c)
