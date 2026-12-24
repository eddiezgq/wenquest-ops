"""First articles of deliveries (ADR-0070). Seeing needs quality:view; opening and filling in need quality:edit; the
verdict, voiding and the setting need qms:configure."""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request, Response

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.quality import first_lot as F
from wqops.hub.quality import records as Q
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

    def number(v) -> int:
        if type(v) is int and 0 < v < 2**63:
            return v
        raise HTTPException(400, say("that is not a record number"))

    def page(c, u, fid: int) -> dict:
        return {**run(lambda: F.view(c, fid)), "can_edit": P.allows(u["roles"], "quality:edit"),
                "can_decide": P.allows(u["roles"], "qms:configure"), "me": u["email"]}

    @app.get("/api/first-lots")
    def listing(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {"records": F.listing(c), "restart_months": F.restart_months(c),
                "verdicts": {k: say(v) for k, v in F.VERDICTS.items()},
                "can_decide": P.allows(u["roles"], "qms:configure")}

    @app.post("/api/first-lots", status_code=201)
    async def create(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return F._iso(run(lambda: F.create(c, u["email"], number(d.get("inspection_id")), d)))

    @app.put("/api/first-lot-settings")
    async def settings(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        return {"restart_months": run(lambda: F.set_restart_months(c, u["email"], d.get("restart_months")))}

    @app.get("/api/first-lots/{fid}")
    def show(fid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return page(c, u, number(fid))

    @app.get("/api/first-lots/{fid}/report.pdf", response_class=Response)
    def pdf(fid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        name = run(lambda: F.get(c, number(fid)))["name"]
        return Response(F.pdf(c, fid, company()[0]["company"]["name"]), media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{name}.pdf"'})

    @app.put("/api/first-lots/{fid}")
    async def update(fid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: F.update(c, u["email"], number(fid), d))
        return page(c, u, fid)

    @app.post("/api/first-lots/{fid}/{action}")
    async def act(fid: int, action: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        number(fid)
        steps = {"add": lambda: F.add(c, u["email"], fid),
                 "decide": lambda: F.decide(c, u, fid, str(d.get("password") or ""), verdict=d.get("verdict"),
                                            comments=str(d.get("comments") or "")),
                 "void": lambda: F.void(c, u["email"], fid, str(d.get("reason") or ""))}
        if action not in steps:
            raise HTTPException(404, say("not found"))
        need(u, "quality:edit" if action == "add" else "qms:configure")
        run(steps[action])
        return page(c, u, fid)
