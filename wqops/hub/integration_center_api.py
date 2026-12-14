"""The integration centre (ADR-0041, 41a): every connection in one place - access tokens of machines and systems, event
webhooks, the ERPNext link and sign-in providers - and the published interface description (OpenAPI) of the machine
interface. Managing needs integrations:manage.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops.hub import integration as IG
from wqops.hub import modules as MOD
from wqops.hub import oidc as OI
from wqops.hub import permissions as P
from wqops.hub import webhooks as WH
from wqops.i18n import say

PREFIX = "/api/integration/v1/"


def interface(app: FastAPI) -> dict:
    """The OpenAPI description of the machine interface only: the paths under /api/integration/v1/."""
    full = app.openapi()
    paths = {p: v for p, v in full["paths"].items() if p.startswith(PREFIX)}
    return {"openapi": full["openapi"],
            "info": {"title": "WenQuest Ops machine and system interface", "version": full["info"]["version"],
                     "description": "Call with `Authorization: Bearer wqo_...`; see docs/integration-api.md. "
                                    "Events can also be pushed to a registered webhook, signed with HMAC-SHA256."},
            "components": {**full.get("components", {}),
                           "securitySchemes": {"token": {"type": "http", "scheme": "bearer"}}},
            "security": [{"token": []}], "paths": paths}


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:  # noqa: PLR0915 - one route after another
    _ = company

    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}", PERMISSIONS=P.describe(perm)))

    def run(fn):
        try:
            return fn()
        except (WH.WebhookError, IG.IntegrationError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        try:
            d = (await request.json()) if raw else {}
        except ValueError as exc:
            raise HTTPException(400, say("the request is not JSON")) from exc
        return d if isinstance(d, dict) else {}

    @app.get(PREFIX + "openapi.json", include_in_schema=False)
    def openapi_doc():
        """The published description; no token needed to read it."""
        return interface(app)

    @app.get("/api/integrations/center")
    def center(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        tokens = []
        for t in IG.tokens(c):
            s = c.execute("select count(*) filter (where status >= 400) as errors, count(*) as calls from "
                          "integration_calls where token_id = %s and at > now() - interval '7 days'",
                          (t["id"],)).fetchone()
            tokens.append(t | {"calls_7d": s["calls"], "errors_7d": s["errors"]})
        erp = None
        if MOD.has("erp"):
            last = c.execute("select started_at, finished_at, status, error from erp_sync_runs order by id desc "
                             "limit 1").fetchone()
            erp = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(last or {}).items()}
        sso = sorted(OI.providers())                         # sign-in providers configured for this company
        last_event = c.execute("select coalesce(max(id), 0) as m from hub_events").fetchone()["m"]
        return {"tokens": tokens, "webhooks": WH.listing(c), "erp": erp, "sign_in": sso, "last_event": last_event,
                "event_kinds": [r["kind"] for r in c.execute("select distinct kind from hub_events order by kind")],
                "scopes": {k: v for k, v in IG.SCOPES.items()}, "openapi": PREFIX + "openapi.json"}

    @app.post("/api/integrations/webhooks", status_code=201)
    async def register(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        d = await body(request)
        w, secret = run(lambda: WH.register(c, u["email"], name=str(d.get("name", "")), url=str(d.get("url", "")),
                                            kinds=d.get("kinds")))
        return {"id": w["id"], "name": w["name"], "secret": secret}

    @app.post("/api/integrations/webhooks/{wid}/active")
    async def active(wid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        d = await body(request)
        run(lambda: WH.set_active(c, u["email"], wid, bool(d.get("active"))))
        return {"webhooks": WH.listing(c)}

    @app.post("/api/integrations/webhooks/{wid}/revoke")
    async def revoke(wid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        d = await body(request)
        run(lambda: WH.revoke(c, u["email"], wid, str(d.get("note") or "")))
        return {"webhooks": WH.listing(c)}

    @app.post("/api/integrations/webhooks/{wid}/replay")
    async def replay(wid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        d = await body(request)
        try:
            frm = int(d.get("from_event"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, say("from_event is an event id")) from exc
        n = run(lambda: WH.replay(c, u["email"], wid, frm))
        return {"queued": n, "webhooks": WH.listing(c)}

    @app.get("/api/integrations/webhooks/{wid}/attempts")
    def attempts(wid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        run(lambda: WH.get(c, wid))
        return WH.attempts(c, wid)
