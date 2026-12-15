"""Controlled CAM programs and the check at the machine (ADR-0043 43a). Seeing needs quality:view; uploading,
approving and sending back need quality:edit; the check at the machine needs quality:report (the floor) or
quality:edit.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.quality import cam_offsets as CF
from wqops.hub.quality import cam_ops as CO
from wqops.hub.quality import cam_programs as CP
from wqops.hub.quality import first_piece as FP
from wqops.hub.quality import probe as PB
from wqops.hub.quality import records as Q
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:  # noqa: PLR0915
    def need(u: dict, *perms: str) -> None:
        if not any(P.allows(u["roles"], p) for p in perms):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perms[0]])))

    def run(fn):
        try:
            return fn()
        except (CP.ProgramError, CO.OpsError, CF.OffsetError, FP.FirstPieceError, PB.ProbeError,
                Q.SignatureError) as exc:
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

    @app.get("/api/quality/offsets")
    def offsets(status: str | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {"offsets": CF.listing(c, status or None), "can_edit": P.allows(u["roles"], "quality:edit")}

    @app.get("/api/quality/offsets/{oid}")
    def offset(oid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return run(lambda: CF.get(c, oid))

    @app.post("/api/quality/offsets/{oid}/approve")
    async def approve_offset(oid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: CF.approve(c, u, oid, str(d.get("password") or ""), str(d.get("note") or "")))

    @app.post("/api/quality/offsets/{oid}/reject")
    async def reject_offset(oid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: CF.reject(c, u["email"], oid, str(d.get("note") or "")))

    @app.get("/api/quality/first-piece")
    def first_pieces(status: str = "open", u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {"first_pieces": FP.listing(c, status if status in ("open", "released") else None),
                "can_edit": P.allows(u["roles"], "quality:edit"),
                "can_report": P.allows(u["roles"], "quality:report") or P.allows(u["roles"], "quality:edit")}

    @app.post("/api/quality/first-piece", status_code=201)
    async def open_first_piece(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """A change entered by hand (tool, program or fixture)."""
        need(u, "quality:report", "quality:edit")
        d = await body(request)
        return run(lambda: FP.raise_trigger(c, u["email"], d))

    @app.post("/api/quality/first-piece/{tid}/result")
    async def first_piece_result(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: FP.record(c, u["email"], tid, str(d.get("result") or ""), str(d.get("note") or "")))

    @app.get("/api/quality/probe")
    def probes(status: str = "pending", u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {"results": PB.listing(c, status if status in ("pending", "confirmed", "rejected") else None),
                "can_edit": P.allows(u["roles"], "quality:edit")}

    @app.get("/api/quality/probe/{pid}")
    def probe(pid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return run(lambda: PB.get(c, pid))

    @app.post("/api/quality/probe/{pid}/decide")
    async def decide_probe(pid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: PB.decide(c, u["email"], pid, d.get("confirm") is True, str(d.get("note") or "")))

    _ = company
