"""The scheduling board (ADR-0036). Seeing it needs inventory:view; creating jobs, moving operations and applying a
suggestion need production:draft.
"""

from __future__ import annotations

import datetime as dt

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub import quotes as QT
from wqops.hub import schedule as SC
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep) -> None:
    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def run(fn):
        try:
            return fn()
        except (SC.ScheduleError, QT.QuoteError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        d = (await request.json()) if raw else {}
        return d if isinstance(d, dict) else {}

    def when(s: str | None) -> dt.datetime:
        if not s:
            return dt.datetime.now(dt.UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(422, say("the start is a date and time")) from exc
        return t if t.tzinfo else t.replace(tzinfo=dt.UTC)

    def page(c, u, start: str | None = None, days: int = 7) -> dict:
        return SC.board(c, when(start), max(1, min(days, 31))) | {"can_edit": P.allows(u["roles"], "production:draft")}

    @app.get("/api/schedule")
    def board(start: str | None = None, days: int = 7, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "inventory:view")
        return page(c, u, start, days)

    @app.post("/api/schedule/jobs", status_code=201)
    async def job(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "production:draft")
        d = await body(request)
        if d.get("estimate_id"):
            j = run(lambda: SC.from_estimate(c, u["email"], int(d["estimate_id"]), int(d.get("qty") or 0),
                                             d.get("due")))
        else:
            j = run(lambda: SC.create(c, u["email"], d))
        return {"id": j["id"]}

    @app.post("/api/schedule/ops/{op_id}/move")
    async def move(op_id: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "production:draft")
        d = await body(request)
        run(lambda: SC.move(c, u["email"], op_id, d.get("start")))
        return page(c, u, d.get("from"), int(d.get("days") or 7))

    @app.get("/api/schedule/suggestion")
    def suggestion(start: str | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "inventory:view")
        return {str(k): v.isoformat() for k, v in SC.suggestion(c, when(start)).items()}

    @app.post("/api/schedule/apply")
    async def apply(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "production:draft")
        d = await body(request)
        SC.apply(c, u["email"], when(d.get("start")))
        return page(c, u, d.get("start"), int(d.get("days") or 7))

    @app.post("/api/schedule/jobs/{job_id}/mark")
    async def mark(job_id: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "production:draft")
        d = await body(request)
        run(lambda: SC.mark(c, u["email"], job_id, str(d.get("status") or ""), str(d.get("note") or "")))
        return page(c, u)
