"""Estimates and quotes (ADR-0037). Everything needs the sales:quote permission; work order drafts need
production:draft as well; the AI drafts lines only for people allowed to use it (ai:use).
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.datastructures import UploadFile

from wqops import i18n as I18N
from wqops.hub import drafts as D
from wqops.hub import modules as MOD
from wqops.hub import permissions as P
from wqops.hub import quotes as QT
from wqops.hub.docs import extract as X
from wqops.hub.docs import store as ST
from wqops.hub.ont import api as OA
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company, model=None) -> None:  # noqa: PLR0915 - one route per action
    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def run(fn):
        from wqops.hub import quote_ai as QA  # noqa: PLC0415
        from wqops.hub.ai import agent as AG  # noqa: PLC0415
        from wqops.hub.ai import llm as L  # noqa: PLC0415

        try:
            return fn()
        except (QT.QuoteError, QA.NoModel) as exc:
            raise HTTPException(409, str(exc)) from exc
        except D.NotAllowed as exc:
            raise HTTPException(403, str(exc)) from exc
        except D.DraftError as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc
        except AG.DailyLimit as exc:
            raise HTTPException(429, str(exc)) from exc
        except L.LlmError as exc:
            raise HTTPException(502, str(exc)) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        d = (await request.json()) if raw else {}
        return d if isinstance(d, dict) else {}

    def page(c, u, eid: int) -> dict:
        return run(lambda: QT.view(c, eid)) | {
            "can_ai": P.allows(u["roles"], "ai:use") and bool(model and model.configured()),
            "has_erp": MOD.has("erp"), "can_work_order": P.allows(u["roles"], "production:draft")}

    @app.get("/api/quotes")
    def home(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "sales:quote")
        return {"estimates": QT.listing(c), "rates": QT.rates(c), "settings": QT.settings(c)}

    @app.post("/api/quotes/rates")
    async def rate(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "sales:quote")
        d = await body(request)
        run(lambda: QT.set_rate(c, u["email"], str(d.get("work_center") or ""), d.get("rate")))
        return home(u, c)

    @app.post("/api/quotes/settings")
    async def setting(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "sales:quote")
        d = await body(request)
        for k, v in d.items():
            run(lambda k=k, v=v: QT.set_setting(c, u["email"], k, v))
        return home(u, c)

    @app.post("/api/quotes", status_code=201)
    async def create(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "sales:quote")
        d = await body(request)
        return {"id": run(lambda: QT.create(c, u["email"], d))["id"]}

    @app.get("/api/quotes/{eid}")
    def one(eid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "sales:quote")
        return page(c, u, eid)

    @app.patch("/api/quotes/{eid}")
    async def change(eid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "sales:quote")
        d = await body(request)
        run(lambda: QT.update(c, u["email"], eid, d))
        return page(c, u, eid)

    @app.post("/api/quotes/{eid}/drawing")
    async def drawing(eid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "sales:quote")
        form = await request.form()
        up = form.get("file")
        if not isinstance(up, UploadFile) or not X.accepted(up.filename or ""):
            raise HTTPException(422, say("a drawing is a PDF or an image"))
        data = await up.read()
        e = run(lambda: QT.get(c, eid))
        if e["status"] != "draft":
            raise HTTPException(409, say("{name} is confirmed: it is kept as it is", name=e["name"]))
        c.execute("update quote_estimates set drawing_sha = %s, drawing_name = %s where id = %s",
                  (ST.put(data), (up.filename or "drawing")[:200], eid))
        return page(c, u, eid)

    @app.post("/api/quotes/{eid}/ai")
    def ai(eid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        from wqops.hub import quote_ai as QA  # noqa: PLC0415

        need(u, "sales:quote")
        need(u, "ai:use")
        run(lambda: QA.draft(c, u, eid, model, today=OA.today(company()[0])))
        return page(c, u, eid)

    @app.post("/api/quotes/{eid}/confirm")
    def confirm(eid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "sales:quote")
        run(lambda: QT.confirm(c, u, eid))
        return page(c, u, eid)

    @app.post("/api/quotes/{eid}/mark")
    async def mark(eid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "sales:quote")
        d = await body(request)
        run(lambda: QT.mark(c, u["email"], eid, str(d.get("status") or ""), str(d.get("note") or "")))
        return page(c, u, eid)

    @app.post("/api/quotes/{eid}/quotation")
    async def quotation(eid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "sales:quote")
        d = await body(request)
        run(lambda: QT.draft_quotation(c, u, eid, int(d.get("qty") or 0)))
        return page(c, u, eid)

    @app.post("/api/quotes/{eid}/work-order")
    async def work_order(eid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "production:draft")
        d = await body(request)
        run(lambda: QT.draft_work_order(c, u, eid, int(d.get("qty") or 0)))
        return page(c, u, eid)
