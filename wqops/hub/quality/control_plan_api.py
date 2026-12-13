"""Control plan endpoints, ADR-0042 step 42d. Seeing needs quality:view; starting and editing plans, new versions and
withdrawing a draft need quality:edit; approving (signed) needs qms:configure; recording a process check needs
quality:report (the floor) or quality:edit.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.quality import control_plans as CP
from wqops.hub.quality import records as Q
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:  # noqa: PLR0915 - one route per action
    _ = company

    def need(u: dict, *perms: str) -> None:
        if not any(P.allows(u["roles"], p) for p in perms):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perms[0]])))

    def run(fn):
        try:
            return fn()
        except (CP.PlanError, Q.QualityError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        try:
            d = (await request.json()) if raw else {}
        except ValueError as exc:
            raise HTTPException(400, say("the request is not JSON")) from exc
        return d if isinstance(d, dict) else {}

    def people(c) -> list[str]:
        return [r["email"] for r in c.execute("select email from users where active order by email")]

    def page(c, u, pid: int) -> dict:
        return {**run(lambda: CP.view(c, pid)), "people": people(c),
                "can_edit": P.allows(u["roles"], "quality:edit"),
                "can_configure": P.allows(u["roles"], "qms:configure"),
                "can_check": P.allows(u["roles"], "quality:report") or P.allows(u["roles"], "quality:edit")}

    @app.get("/api/control-plans")
    def home(status: str = "current", u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {"plans": CP.listing(c, status), "options": CP.options(c), "people": people(c),
                "can_edit": P.allows(u["roles"], "quality:edit")}

    @app.post("/api/control-plans", status_code=201)
    async def create(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return {"id": run(lambda: CP.create(c, u["email"], d))["id"]}

    @app.get("/api/control-plans/{pid}")
    def one(pid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return page(c, u, pid)

    @app.patch("/api/control-plans/{pid}")
    async def change(pid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: CP.update(c, u["email"], pid, d))
        return page(c, u, pid)

    @app.post("/api/control-plans/{pid}/rows", status_code=201)
    async def add_row(pid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: CP.add_row(c, u["email"], pid, d))
        return page(c, u, pid)

    @app.patch("/api/control-plans/{pid}/rows/{seq}")
    async def change_row(pid: int, seq: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: CP.update_row(c, u["email"], pid, seq, d))
        return page(c, u, pid)

    @app.delete("/api/control-plans/{pid}/rows/{seq}")
    def remove_row(pid: int, seq: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        run(lambda: CP.remove_row(c, u["email"], pid, seq))
        return page(c, u, pid)

    @app.post("/api/control-plans/{pid}/approve")
    async def approve(pid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        run(lambda: CP.approve(c, u, pid, str(d.get("password", ""))))
        return page(c, u, pid)

    @app.post("/api/control-plans/{pid}/revise", status_code=201)
    def revise(pid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        return {"id": run(lambda: CP.revise(c, u["email"], pid))["id"]}

    @app.post("/api/control-plans/{pid}/withdraw")
    async def withdraw(pid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: CP.withdraw(c, u["email"], pid, str(d.get("reason", ""))))
        return page(c, u, pid)

    @app.get("/api/control-plans/{pid}/lots/{lot}")
    def lot(pid: int, lot: str, u=Depends(user_dep), c=Depends(conn_dep)):
        """What the plan asks for this lot, from the work reports, set against the checks recorded."""
        need(u, "quality:view")
        return run(lambda: CP.lot_status(c, pid, lot)) | {
            "can_check": P.allows(u["roles"], "quality:report") or P.allows(u["roles"], "quality:edit")}

    @app.post("/api/control-plans/{pid}/checks", status_code=201)
    async def check(pid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:report", "quality:edit")
        d = await body(request)
        if d.get("open_ncr"):
            need(u, "quality:edit")
        r = run(lambda: CP.record_check(c, u["email"], pid, d))
        return run(lambda: CP.lot_status(c, pid, r["lot_no"])) | {"ncr_id": r["ncr_id"]}
