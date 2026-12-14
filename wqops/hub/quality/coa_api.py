"""Certificates of analysis and skip-lot, step 42f (ADR-0042 §6). Seeing needs quality:view; adding, reading, checking
and voiding a certificate, the skip-lot rule and switches need quality:edit. The AI reads only for people allowed to
use it (ai:use); what it reads is checked by a person before it counts.
"""

from __future__ import annotations

import datetime as dt

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from starlette.datastructures import UploadFile

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.docs import extract as X
from wqops.hub.docs import store as ST
from wqops.hub.ont import api as OA
from wqops.hub.quality import coa as CO
from wqops.hub.quality import iqc as IQ
from wqops.hub.quality import records as Q
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company, model=None) -> None:  # noqa: PLR0915 - one route per action
    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def run(fn):
        from wqops.hub.ai import agent as AG  # noqa: PLC0415
        from wqops.hub.ai import llm as L  # noqa: PLC0415
        from wqops.hub.quality import coa_ai as CAI  # noqa: PLC0415

        try:
            return fn()
        except (CO.CoaError, IQ.IqcError, Q.QualityError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc
        except CAI.NoModel as exc:
            raise HTTPException(409, str(exc)) from exc
        except AG.DailyLimit as exc:
            raise HTTPException(429, str(exc)) from exc
        except L.LlmError as exc:
            raise HTTPException(502, str(exc)) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        d = (await request.json()) if raw else {}
        return d if isinstance(d, dict) else {}

    def today() -> dt.date:
        return OA.today(company()[0])

    def page(c, u, ins_id: int) -> dict:
        ins = run(lambda: IQ.get(c, ins_id))
        return {"coas": CO.for_inspection(c, ins_id), "can_edit": P.allows(u["roles"], "quality:edit"),
                "can_ai": P.allows(u["roles"], "ai:use") and bool(model and model.configured()),
                "skip": IQ.skip_suggestion(c, ins["supplier"], ins["item_code"]) if ins["supplier"] else None,
                "skipped": list(ins["skipped"] or [])}

    @app.get("/api/iqc/inspections/{ins_id}/coas")
    def coas(ins_id: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return page(c, u, ins_id)

    @app.post("/api/iqc/inspections/{ins_id}/coas", status_code=201)
    async def add(ins_id: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        form = await request.form()
        up = form.get("file")
        if not isinstance(up, UploadFile):
            raise HTTPException(422, say("choose a file"))
        data = await up.read()
        run(lambda: CO.add(c, u["email"], ins_id, up.filename or "certificate", data))
        return page(c, u, ins_id)

    @app.get("/api/iqc/coas/{cid}/file")
    def file(cid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        co = run(lambda: CO.get(c, cid))
        return Response(ST.path(co["file_sha"]).read_bytes(), media_type=X.mime(co["file_name"]),
                        headers={"content-disposition": f'inline; filename="coa-{cid}{X.suffix(co["file_name"])}"'})

    @app.post("/api/iqc/coas/{cid}/read")
    def read(cid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        from wqops.hub.quality import coa_ai as CAI  # noqa: PLC0415

        need(u, "quality:edit")
        need(u, "ai:use")
        run(lambda: CAI.read(c, u, cid, model, today=today()))
        return page(c, u, CO.get(c, cid)["inspection_id"])

    @app.post("/api/iqc/coas/{cid}/values")
    async def values(cid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: CO.set_values(c, u["email"], cid, d.get("values")))
        return page(c, u, CO.get(c, cid)["inspection_id"])

    @app.post("/api/iqc/coas/{cid}/check")
    async def check(cid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: CO.check(c, u, cid, d.get("values")))
        return page(c, u, CO.get(c, cid)["inspection_id"])

    @app.post("/api/iqc/coas/{cid}/void")
    async def void(cid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: CO.void(c, u["email"], cid, str(d.get("reason") or "")))
        return page(c, u, CO.get(c, cid)["inspection_id"])

    @app.get("/api/iqc/skip-lot")
    def skip(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {"rule": IQ.skip_rule(c), "can_edit": P.allows(u["roles"], "quality:edit"),
                "coa_facts": CO.supplier_facts(c)}

    @app.post("/api/iqc/skip-lot")
    async def skip_set(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: IQ.set_skip_rule(c, u["email"], d.get("qualify"), d.get("every")))
        return skip(u, c)

    @app.post("/api/iqc/skip-lot/switch")
    async def skip_switch(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: IQ.skip_switch(c, u["email"], str(d.get("supplier") or ""), str(d.get("item_code") or ""),
                                          every=d.get("every"), reason=str(d.get("reason") or "")))
