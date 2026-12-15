"""Controlled CAM programs and the check at the machine (ADR-0043 43a). Seeing needs quality:view; uploading,
approving and sending back need quality:edit; the check at the machine needs quality:report (the floor) or
quality:edit.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.quality import cam_ops as CO
from wqops.hub.quality import cam_programs as CP
from wqops.hub.quality import records as Q
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:
    def need(u: dict, *perms: str) -> None:
        if not any(P.allows(u["roles"], p) for p in perms):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perms[0]])))

    def run(fn):
        try:
            return fn()
        except (CP.ProgramError, CO.OpsError, Q.SignatureError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        d = (await request.json()) if raw else {}
        return d if isinstance(d, dict) else {}

    @app.get("/api/quality/programs")
    def home(status: str | None = None, item: str | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {"programs": CP.listing(c, status or None, item or None), "checks": CP.checks(c),
                "can_edit": P.allows(u["roles"], "quality:edit"),
                "can_check": P.allows(u["roles"], "quality:report") or P.allows(u["roles"], "quality:edit")}

    @app.get("/api/quality/programs/{pid}")
    def one(pid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return run(lambda: CP.get(c, pid))

    @app.post("/api/quality/programs", status_code=201)
    async def upload(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: CP.add(c, u["email"], u["email"], d, strict_format=False))

    @app.post("/api/quality/programs/{pid}/approve")
    async def approve(pid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: CP.approve(c, u, pid, str(d.get("password") or ""), str(d.get("note") or "")))

    @app.post("/api/quality/programs/{pid}/reject")
    async def reject(pid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: CP.reject(c, u["email"], pid, str(d.get("note") or "")))

    @app.post("/api/quality/programs/check")
    async def check(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:report", "quality:edit")
        d = await body(request)
        return run(lambda: CP.check(c, u["email"], d))

    @app.get("/api/quality/cam-operations")
    def operations(item: str | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        """Without an item: the items with a table; with one: its current table (ADR-0043 43b)."""
        need(u, "quality:view")
        if not item:
            return {"items": CO.items(c), "can_edit": P.allows(u["roles"], "quality:edit")}
        cur = CO.current(c, item)
        if cur is None:
            raise HTTPException(404, say("not found"))
        return cur

    @app.post("/api/quality/cam-operations", status_code=201)
    async def add_operations(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: CO.add(c, u["email"], u["email"], d))

    _ = company
