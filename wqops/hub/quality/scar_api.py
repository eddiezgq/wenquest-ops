"""Requests to suppliers, and the approvals of a corrective action's plan (ADR-0068). Seeing needs quality:view;
writing, sending and entering answers need quality:edit; accepting, returning, closing, approving a plan and the
settings need qms:configure."""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request, Response

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.ont import api as OA
from wqops.hub.quality import capa_plan as CPL
from wqops.hub.quality import records as Q
from wqops.hub.quality import scars as S
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:  # noqa: PLR0915 - one route per action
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

    def page(c, u, sid: int) -> dict:
        return {**run(lambda: S.view(c, sid, today())), "can_edit": P.allows(u["roles"], "quality:edit"),
                "can_decide": P.allows(u["roles"], "qms:configure"), "me": u["email"]}

    @app.get("/api/quality-capa-settings")
    def settings(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {**CPL.settings(c), "can_configure": P.allows(u["roles"], "qms:configure")}

    @app.put("/api/quality-capa-settings")
    async def set_settings(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        run(lambda: CPL.set_settings(c, u["email"], d.get("approve_plan"), d.get("contain_days")))
        return settings(u, c)

    @app.put("/api/quality-capa-plan/{cid}")
    async def plan(cid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        if d.get("action_id") is not None:
            run(lambda: CPL.update_action(c, u["email"], number(cid), number(d["action_id"]), d))
        else:
            run(lambda: CPL.update(c, u["email"], number(cid), d))
        return {"ok": True}

    @app.post("/api/quality-capa-plan/{cid}/approve/{what}")
    async def approve(cid: int, what: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        run(lambda: CPL.approve(c, u, number(cid), what, str(d.get("password") or "")))
        return {"ok": True}

    @app.get("/api/scars")
    def listing(status: str = "active", u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return S.listing(c, status, today())

    @app.post("/api/scars", status_code=201)
    async def create(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        number(d.get("ncr_id")), number(d.get("capa_id"))
        return S._iso(run(lambda: S.create(c, u["email"], d)))

    @app.get("/api/scars/{sid}")
    def show(sid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return page(c, u, number(sid))

    @app.get("/api/scars/{sid}/request.pdf", response_class=Response)
    def pdf(sid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        name = run(lambda: S.get(c, number(sid)))["name"]
        return Response(S.pdf(c, sid, company()[0]["company"]["name"]), media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{name}.pdf"'})

    @app.put("/api/scars/{sid}")
    async def update(sid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: S.update(c, u["email"], number(sid), d))
        return page(c, u, sid)

    @app.post("/api/scars/{sid}/{action}")
    async def act(sid: int, action: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d, me, day = await body(request), u["email"], today()
        number(sid)
        pw, text = str(d.get("password") or ""), str(d.get("note") or "")
        edit = {"send": lambda: S.send(c, me, sid, day, d.get("on")),
                "contained": lambda: S.contained(c, me, sid, d.get("on"), day),
                "answer": lambda: S.answer(c, me, sid, d.get("data"), on=d.get("on"), today=day),
                "cancel": lambda: S.cancel(c, me, sid, text)}
        decide = {"accept": lambda: S.decide(c, u, sid, pw, accept=True, note=text, today=day),
                  "return": lambda: S.decide(c, u, sid, pw, accept=False, note=text, due=d.get("due"), today=day),
                  "close": lambda: S.close(c, u, sid, pw, text)}
        if action not in {**edit, **decide}:
            raise HTTPException(404, say("not found"))
        need(u, "quality:edit" if action in edit else "qms:configure")
        run({**edit, **decide}[action])
        return page(c, u, sid)
