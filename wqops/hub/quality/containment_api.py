"""Structured containment and the floor's quick report, step 42c (ADR-0042 §3). Seeing needs quality:view; holds,
their entries and voids need quality:edit; the quick report and adding a photo need quality:report (the floor) or
quality:edit.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from starlette.datastructures import UploadFile

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.quality import containment as CT
from wqops.hub.quality import records as Q
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:  # noqa: PLR0915 - one closure per route
    def need(u: dict, *perms: str) -> None:
        if not any(P.allows(u["roles"], p) for p in perms):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perms[0]])))

    def run(fn):
        try:
            return fn()
        except Q.QualityError as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        d = (await request.json()) if raw else {}
        return d if isinstance(d, dict) else {}

    def can(u: dict) -> dict:
        return {"can_edit": P.allows(u["roles"], "quality:edit"),
                "can_report": P.allows(u["roles"], "quality:report") or P.allows(u["roles"], "quality:edit")}

    @app.get("/api/quality/ncrs/{nid}/containment")
    def containment(nid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        run(lambda: Q.ncr(c, nid))
        return CT.view(c, nid) | can(u)

    @app.post("/api/quality/ncrs/{nid}/holds", status_code=201)
    async def hold(nid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: CT.add_hold(c, nid, u["email"], location=str(d.get("location", "")), qty=d.get("qty"),
                                lot_no=str(d.get("lot_no", ""))))
        return CT.view(c, nid) | can(u)

    @app.post("/api/quality/holds/{hid}/entries", status_code=201)
    async def entry(hid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        h = run(lambda: CT.add_entry(c, hid, u["email"], kind=str(d.get("kind", "")), qty=d.get("qty"),
                                     route=str(d.get("route", "")), note=str(d.get("note", ""))))
        nid = c.execute("select ncr_id from ncr_holds where id = %s", (h["hold_id"],)).fetchone()["ncr_id"]
        return CT.view(c, nid) | can(u)

    @app.post("/api/quality/hold-entries/{eid}/void")
    async def void(eid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        v = run(lambda: CT.void_entry(c, eid, u["email"], str(d.get("reason", ""))))
        nid = c.execute("select ncr_id from ncr_holds where id = %s", (v["hold_id"],)).fetchone()["ncr_id"]
        return CT.view(c, nid) | can(u)

    async def photos_of(request: Request) -> tuple[dict, list[tuple[bytes, str]]]:
        form = await request.form()
        ups = [f for f in form.getlist("photos") if isinstance(f, UploadFile)]
        if len(ups) > 5:
            raise HTTPException(409, say("at most {n} photos", n=5))
        out = []
        for f in ups:
            data = await f.read(CT.MAX_PHOTO + 1)
            out.append((data, f.content_type or ""))
        return {k: v for k, v in form.items() if isinstance(v, str)}, out

    @app.post("/api/quality/ncrs/{nid}/photos", status_code=201)
    async def add_photo(nid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:report", "quality:edit")
        _, photos = await photos_of(request)
        if not photos:
            raise HTTPException(409, say("choose a photo"))
        for data, ctype in photos:
            run(lambda data=data, ctype=ctype: CT.add_photo(c, nid, u["email"], data, ctype))
        return CT.view(c, nid) | can(u)

    @app.get("/api/quality/ncrs/{nid}/photos/{pid}")
    def get_photo(nid: int, pid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        data, ctype = run(lambda: CT.photo(c, nid, pid))
        return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/api/quality/quick-report", status_code=201)
    async def quick(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """The floor's report: item, quantity, where, optional lot, note and photos (multipart form)."""
        need(u, "quality:report", "quality:edit")
        f, photos = await photos_of(request)
        row = run(lambda: CT.quick_report(c, u["email"], item_code=f.get("item_code", ""), qty=f.get("qty"),
                                          location=f.get("location", ""), note=f.get("note", ""),
                                          lot_no=f.get("lot_no", ""), photos=photos))
        return {"id": row["id"], "name": row["name"]}
