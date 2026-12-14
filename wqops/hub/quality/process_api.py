"""Curves, process parameters and signals, ADR-0042 step 42e. Seeing needs quality:view; setting windows and
baselines needs quality:edit; deciding on a signal (stop the line or go on) needs quality:edit or quality:report.
Machines send with a token that has process:send (POST /api/integration/v1/process-data, in integration_api).
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.quality import process_data as PD
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:
    _ = company

    def need(u: dict, *perms: str) -> None:
        if not any(P.allows(u["roles"], p) for p in perms):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perms[0]])))

    def run(fn):
        try:
            return fn()
        except PD.ProcessError as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        try:
            d = (await request.json()) if raw else {}
        except ValueError as exc:
            raise HTTPException(400, say("the request is not JSON")) from exc
        return d if isinstance(d, dict) else {}

    def flags(u):
        return {"can_edit": P.allows(u["roles"], "quality:edit"),
                "can_decide": P.allows(u["roles"], "quality:edit") or P.allows(u["roles"], "quality:report")}

    @app.get("/api/process")
    def home(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return PD.home(c) | flags(u)

    @app.get("/api/process/curves/{cid}")
    def curve(cid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return run(lambda: PD.curve(c, cid))

    @app.get("/api/process/series")
    def series(item: str, operation: str, name: str, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return PD.series(c, item, operation, name) | flags(u)

    @app.post("/api/process/windows", status_code=201)
    async def windows(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: PD.set_windows(c, u["email"], item_code=d.get("item_code"), operation=d.get("operation"),
                                   kind=d.get("kind"), windows=d.get("windows"), x_name=d.get("x_name") or "",
                                   y_name=d.get("y_name") or ""))
        return PD.home(c) | flags(u)

    @app.post("/api/process/baseline")
    async def baseline(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: PD.set_baseline(c, u["email"], str(d.get("item_code", "")), str(d.get("operation", "")),
                                    str(d.get("name", "")), center=d.get("center"), sigma=d.get("sigma")))
        return PD.series(c, str(d.get("item_code", "")), str(d.get("operation", "")), str(d.get("name", ""))) | flags(u)

    @app.post("/api/process/signals/{sid}/decide")
    async def decide(sid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit", "quality:report")
        d = await body(request)
        run(lambda: PD.decide(c, u["email"], sid, str(d.get("decision", "")), str(d.get("note") or "")))
        return PD.home(c) | flags(u)
