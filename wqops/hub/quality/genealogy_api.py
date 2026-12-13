"""Lot genealogy, step 42b (ADR-0042 §2). Seeing needs quality:view; recording a move needs quality:edit; approving
a substitute needs quality:edit and the person's password.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.ont import api as OA
from wqops.hub.quality import genealogy as G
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
        except (G.LotError, Q.QualityError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        d = (await request.json()) if raw else {}
        return d if isinstance(d, dict) else {}

    @app.get("/api/lots")
    def home(item: str | None = None, lot: str | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        """Recent moves (of one lot with ?item=&lot=), the approved substitutes."""
        need(u, "quality:view")
        return {"moves": G.moves(c, item, lot), "substitutes": G.substitutes(c), "kinds": list(G.KINDS),
                "can_edit": P.allows(u["roles"], "quality:edit")}

    @app.post("/api/lots/moves", status_code=201)
    async def move(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: G.record(c, u["email"], d, today=OA.today(company()[0])))

    @app.get("/api/lots/trace")
    def trace(item: str, lot: str, direction: str = "forward", u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        if direction not in ("forward", "backward"):
            raise HTTPException(404, say("not found"))
        return G.trace(c, item, lot, direction)

    @app.get("/api/lots/recall")
    def recall(item: str, lot: str, u=Depends(user_dep), c=Depends(conn_dep)):
        """The smallest set of lots to contain when this lot is suspect; unknown ones with the reason."""
        need(u, "quality:view")
        return G.recall(c, item, lot)

    @app.post("/api/lots/substitutes", status_code=201)
    async def substitute(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: G.approve_substitute(c, u, d, str(d.get("password") or "")))
