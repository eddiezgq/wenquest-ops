"""QuickBooks Online pages and calls (ADR-0035). Seeing the connection needs integrations:manage; connecting,
disconnecting, importing and pushing invoices and bills are the owner's. The client secret never leaves the
environment; the callback is checked against the sign-in this hub started.
"""

from __future__ import annotations

import urllib.parse

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse

from wqops import i18n as I18N
from wqops.hub import drafts as D
from wqops.hub import permissions as P
from wqops.hub import qbo as QB
from wqops.hub import qbo_sync as QS
from wqops.i18n import say

TRANSPORT = None          # tests put a simulated QuickBooks here; in use it stays None (the real network)


def client(cfg: dict) -> QB.Client:
    return QB.Client(cfg, transport=TRANSPORT)


def mount(app: FastAPI, conn_dep, user_dep) -> None:
    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def cfg() -> dict:
        c = QB.settings()
        if c is None:
            raise HTTPException(409, say("QuickBooks is not set up on this server (WQO_QBO_CLIENT_ID and "
                                         "WQO_QBO_CLIENT_SECRET)"))
        return c

    def run(fn):
        try:
            return fn()
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except (QS.SyncError, D.DraftError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except QB.QboError as exc:
            raise HTTPException(502, str(exc)) from exc

    def page(c, u) -> dict:
        out = QS.view(c) | {"configured": QB.settings() is not None, "is_owner": "owner" in u["roles"]}
        if out["has_erp"]:
            out["to_push"] = QS.to_push(c)
        return out

    @app.get("/api/quickbooks")
    def home(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        return page(c, u)

    @app.post("/api/quickbooks/connect")
    def connect(u=Depends(user_dep), c=Depends(conn_dep)):
        return {"url": run(lambda: QS.start(c, u, cfg()))}

    @app.get("/auth/quickbooks/callback")
    def callback(code: str = "", state: str = "", realmId: str = "", error: str = "",
                 c=Depends(conn_dep)):
        if error:
            return RedirectResponse(f"/integrations?quickbooks={urllib.parse.quote(error)}", status_code=303)
        try:
            k = cfg()
            QS.finish(c, k, client(k), state=state, code=code, realm=realmId)
        except (HTTPException, QS.SyncError, QB.QboError) as exc:
            msg = exc.detail if isinstance(exc, HTTPException) else str(exc)
            return RedirectResponse(f"/integrations?quickbooks={urllib.parse.quote(str(msg))}", status_code=303)
        return RedirectResponse("/integrations?quickbooks=connected", status_code=303)

    @app.post("/api/quickbooks/disconnect")
    def disconnect(u=Depends(user_dep), c=Depends(conn_dep)):
        k = QB.settings()
        run(lambda: QS.disconnect(c, u, k, client(k) if k else None))
        return page(c, u)

    @app.post("/api/quickbooks/import")
    def import_(u=Depends(user_dep), c=Depends(conn_dep)):
        if "owner" not in u["roles"]:
            raise HTTPException(403, say("only the owner connects or disconnects QuickBooks"))
        k = cfg()
        return page(c, u) | {"result": run(lambda: QS.import_records(c, u, k, client(k)))}

    @app.post("/api/quickbooks/push")
    async def push(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        if "owner" not in u["roles"]:
            raise HTTPException(403, say("only the owner sends invoices and bills to QuickBooks"))
        d = await request.json()
        items = d.get("items") if isinstance(d, dict) else None
        if not isinstance(items, list) or not items:
            raise HTTPException(422, say("pick what to send"))
        k = cfg()
        return page(c, u) | {"result": run(lambda: QS.push(c, u, k, client(k), items))}

    @app.post("/api/quickbooks/payments")
    def payments(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        k = cfg()
        return page(c, u) | {"result": run(lambda: QS.payments(c, k, client(k)))}
