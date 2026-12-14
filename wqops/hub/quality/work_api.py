"""Work reports from the floor (ADR-0042 §2). Seeing needs quality:view; reporting and voiding need quality:report
(the floor) or quality:edit.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.quality import cam_programs as CP
from wqops.hub.quality import work_reports as WR
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:
    def need(u: dict, *perms: str) -> None:
        if not any(P.allows(u["roles"], p) for p in perms):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perms[0]])))

    def run(fn):
        try:
            return fn()
        except WR.WorkError as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        d = (await request.json()) if raw else {}
        return d if isinstance(d, dict) else {}

    @app.get("/api/work")
    def home(item: str | None = None, lot: str | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        """Recent work reports (of one lot with ?item=&lot=, then with its summary per operation)."""
        need(u, "quality:view")
        out = {"reports": WR.recent(c, item, lot),
               "can_report": P.allows(u["roles"], "quality:report") or P.allows(u["roles"], "quality:edit")}
        if item and lot:
            out["summary"] = WR.summary(c, item, lot)
            out["programs"] = CP.of_lot(c, item, lot)
        return out

    @app.post("/api/work", status_code=201)
    async def report(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:report", "quality:edit")
        d = await body(request)
        r = run(lambda: WR.record(c, u["email"], d))
        return {"id": r["id"]}

    @app.post("/api/work/{rid}/void")
    async def void(rid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:report", "quality:edit")
        d = await body(request)
        r = run(lambda: WR.void(c, rid, u["email"], str(d.get("reason", ""))))
        return {"id": r["id"]}

    _ = company
