"""8D write-back endpoints, ADR-0042 step 42d. Seeing needs quality:view; writing D7's links and reasons and signing
someone else's reason need quality:edit.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.quality import records as Q
from wqops.hub.quality import writeback as WB
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:
    _ = company

    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def run(fn):
        try:
            return fn()
        except (WB.WritebackError, Q.QualityError) as exc:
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

    def page(c, u, nid: int) -> dict:
        done = c.execute("select complete from eightd where ncr_id = %s", (nid,)).fetchone()
        return {"items": run(lambda: WB.view(c, nid)), "complete": bool(done and done["complete"]),
                "can_edit": P.allows(u["roles"], "quality:edit"), "me": u["email"]}

    @app.get("/api/quality/ncrs/{nid}/writeback")
    def view(nid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return page(c, u, nid)

    @app.post("/api/quality/ncrs/{nid}/writeback/{kind}")
    async def write(nid: int, kind: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """{ref_type, ref, version} links the new version; {reason} says why it is not changed."""
        need(u, "quality:edit")
        d = await body(request)
        if d.get("reason") is not None:
            run(lambda: WB.not_changed(c, nid, u["email"], kind=kind, reason=str(d["reason"])))
        else:
            run(lambda: WB.link(c, nid, u["email"], kind=kind, ref_type=str(d.get("ref_type", "")),
                                ref=str(d.get("ref", "")), version=d.get("version")))
        return page(c, u, nid)

    @app.post("/api/quality/ncrs/{nid}/writeback/{kind}/confirm")
    async def confirm(nid: int, kind: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: WB.confirm(c, nid, kind, u, str(d.get("password", ""))))
        return page(c, u, nid)
