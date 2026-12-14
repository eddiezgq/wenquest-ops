"""Form and approval endpoints, ADR-0040 step 40a. Everyone signed in may start forms and decide the tasks given to
them; drafting form types needs workflows:configure, and enabling one (signed) needs it too and not having edited it.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops import company as C
from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.forms import engine as E
from wqops.hub.forms import service as S
from wqops.hub.ont import api as OA
from wqops.hub.quality import records as Q
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:  # noqa: PLR0915 - one route after another
    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def run(fn):
        try:
            return fn()
        except (S.FormError, E.RouteError, Q.QualityError) as exc:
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

    def org(c) -> dict:
        return S.org(c, company()[0])

    def today():
        return OA.today(company()[0])

    def doc_page(c, u, did: int) -> dict:
        v = run(lambda: S.view(c, did))
        mine = [t for t in v["tasks"] if t["assignee"] == u["email"] and t["state"] == "open"]
        if v["applicant"] != u["email"] and not any(t["assignee"] == u["email"] for t in v["tasks"]) \
                and not P.allows(u["roles"], "workflows:configure"):
            raise HTTPException(403, say("this form is not yours to see"))
        return v | {"my_tasks": mine, "me": u["email"],
                    "people": sorted(e for e, p in org(c)["people"].items() if p.get("active", True))}

    @app.get("/api/forms")
    def home(u=Depends(user_dep), c=Depends(conn_dep)):
        return {"types": S.types(c), **S.mine(c, u["email"]),
                "can_configure": P.allows(u["roles"], "workflows:configure")}

    @app.get("/api/forms/types/{tid}")
    def type_one(tid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        t = run(lambda: S.type_get(c, tid))
        return S._iso(t) | {"problems": E.validate(t["config"], set(C.ROLES)), "me": u["email"],
                            "can_configure": P.allows(u["roles"], "workflows:configure")}

    @app.post("/api/forms/types", status_code=201)
    async def type_new(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "workflows:configure")
        d = await body(request)
        return {"id": run(lambda: S.type_create(c, u["email"], d.get("config") or {}))["id"]}

    @app.patch("/api/forms/types/{tid}")
    async def type_change(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "workflows:configure")
        d = await body(request)
        run(lambda: S.type_update(c, u["email"], tid, d.get("config") or {}))
        return type_one(tid, u, c)

    @app.post("/api/forms/types/{tid}/enable")
    async def type_enable(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "workflows:configure")
        d = await body(request)
        run(lambda: S.type_enable(c, u, tid, str(d.get("password") or ""), set(C.ROLES)))
        return type_one(tid, u, c)

    @app.post("/api/forms/docs", status_code=201)
    async def doc_new(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        return {"id": run(lambda: S.start(c, u["email"], str(d.get("code") or ""), d.get("values")))["id"]}

    @app.get("/api/forms/docs/{did}")
    def doc_one(did: int, u=Depends(user_dep), c=Depends(conn_dep)):
        return doc_page(c, u, did)

    @app.patch("/api/forms/docs/{did}")
    async def doc_save(did: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        run(lambda: S.save(c, u["email"], did, d.get("values") or {}))
        return doc_page(c, u, did)

    @app.post("/api/forms/docs/{did}/submit")
    def doc_submit(did: int, u=Depends(user_dep), c=Depends(conn_dep)):
        run(lambda: S.submit(c, u["email"], did, org(c), today=today()))
        return doc_page(c, u, did)

    @app.post("/api/forms/docs/{did}/withdraw")
    async def doc_withdraw(did: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        run(lambda: S.withdraw(c, u["email"], did, str(d.get("note") or "")))
        return doc_page(c, u, did)

    def task_doc(c, tid: int) -> int:
        r = c.execute("select doc_id from form_tasks where id = %s", (tid,)).fetchone()
        if r is None:
            raise HTTPException(404, say("not found"))
        return r["doc_id"]

    @app.post("/api/forms/tasks/{tid}/decide")
    async def decide(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        run(lambda: S.decide(c, u, tid, str(d.get("action") or ""), note=str(d.get("note") or ""),
                             password=str(d.get("password") or ""), back_to=d.get("back_to") or None,
                             today=today()))
        return doc_page(c, u, task_doc(c, tid))

    @app.post("/api/forms/tasks/{tid}/transfer")
    async def transfer(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        did = task_doc(c, tid)
        run(lambda: S.transfer(c, u["email"], tid, str(d.get("to") or ""), org(c), note=str(d.get("note") or "")))
        return {"ok": True, "doc_id": did}

    @app.post("/api/forms/tasks/{tid}/add")
    async def add(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        run(lambda: S.add_approver(c, u["email"], tid, d.get("people") or [], org(c), before=bool(d.get("before")),
                                   today=today()))
        return doc_page(c, u, task_doc(c, tid))

    @app.post("/api/forms/tasks/{tid}/read")
    def read(tid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        run(lambda: S.read(c, u["email"], tid))
        return {"ok": True}

    @app.post("/api/forms/delegations", status_code=201)
    async def delegation(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        r = run(lambda: S.delegate(c, u["email"], str(d.get("to") or ""), org(c),
                                   starts_on=str(d.get("starts_on") or ""), ends_on=str(d.get("ends_on") or "")))
        return S._iso(r)
