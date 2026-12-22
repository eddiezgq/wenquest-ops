"""The interface for machines and other systems (ADR-0020, 20d). Machines call /api/integration/v1/ with their own
access token (Authorization: Bearer wqo_...); every call is logged. People manage tokens (integrations:manage) and
decide what machines sent (quality:edit, signed)."""

from __future__ import annotations

import json

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from wqops import i18n as I18N
from wqops.hub import integration as IG
from wqops.hub import permissions as P
from wqops.hub.ont import api as OA
from wqops.hub.quality import records as Q
from wqops.i18n import say

MAX_BODY = 1_000_000
MAX_DESIGN = 200_000_000         # a FreeCAD push with the STEP of every part


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:  # noqa: PLR0915 - one route after another
    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}", PERMISSIONS=P.describe(perm)))

    def run(fn):
        try:
            return fn()
        except (IG.IntegrationError, Q.QualityError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    def has_nul(v) -> bool:
        if isinstance(v, str):
            return "\x00" in v
        if isinstance(v, dict):
            return any(has_nul(k) or has_nul(x) for k, x in v.items())
        return isinstance(v, list) and any(has_nul(x) for x in v)

    async def body(request: Request) -> dict:
        """The JSON body, read only up to 1 MB."""
        size = request.headers.get("content-length", "")
        if size.isdigit() and int(size) > MAX_BODY:
            raise HTTPException(413, say("the request is larger than 1 MB"))
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY:
                raise HTTPException(413, say("the request is larger than 1 MB"))
        try:
            d = json.loads(bytes(raw) or b"{}")
        except (ValueError, RecursionError) as exc:
            raise HTTPException(400, say("the request is not JSON")) from exc
        if has_nul(d):
            raise HTTPException(400, say("the request holds a NUL character"))
        return d if isinstance(d, dict) else {}

    # ---------------------------------------------------------------- machines

    async def machine(request: Request, scope: str, c, fn, ok: int | None = None):
        """Check the token and its scope, run the call, log it with its status."""
        auth = request.headers.get("authorization", "")
        tok = IG.authenticate(c, auth[7:].strip() if auth[:7].lower() == "bearer " else None)
        path = request.url.path
        if tok is None:
            IG.called(c, None, request.method, path, 401)
            return JSONResponse({"detail": say("a valid access token is needed (Authorization: Bearer wqo_...)")},
                                401)
        if scope and scope not in tok["scopes"]:
            IG.called(c, tok["id"], request.method, path, 403)
            return JSONResponse({"detail": say("this token may not: {scope}", scope=I18N.label(IG.SCOPES[scope]))},
                                403)
        try:
            out = await fn(tok)
            status = ok or (202 if request.method == "POST" else 200)
        except HTTPException as exc:
            IG.called(c, tok["id"], request.method, path, exc.status_code)
            return JSONResponse({"detail": exc.detail}, exc.status_code)
        except IG.IntegrationError as exc:
            IG.called(c, tok["id"], request.method, path, 422)
            return JSONResponse({"detail": str(exc)}, 422)
        except Exception:
            IG.called(c, tok["id"], request.method, path, 500)
            raise
        IG.called(c, tok["id"], request.method, path, status)
        return JSONResponse(out, status)

    @app.get("/api/integration/v1/whoami")
    async def whoami(request: Request, c=Depends(conn_dep)):
        async def go(tok):
            return {"name": tok["name"], "scopes": tok["scopes"]}
        return await machine(request, "", c, go)

    @app.post("/api/integration/v1/measurements")
    async def send_measurements(request: Request, c=Depends(conn_dep)):
        async def go(tok):
            return IG.receive_measurements(c, tok, await body(request))
        return await machine(request, "measurements:send", c, go)

    @app.post("/api/integration/v1/production-steps")
    async def send_step(request: Request, c=Depends(conn_dep)):
        async def go(tok):
            return IG.receive_step(c, tok, await body(request))
        return await machine(request, "production:send", c, go)

    @app.post("/api/integration/v1/plm/design-data")
    async def send_design_data(request: Request, c=Depends(conn_dep)):
        """PLM 26e (ADR-0026): FreeCAD sends parts and their assembly as multipart: ``data`` (JSON: nodes, links),
        ``file:<node key>`` STEP of a part, ``model`` the FreeCAD file. It waits in the design data inbox."""
        from starlette.datastructures import UploadFile  # noqa: PLC0415

        from wqops.hub.plm import intake as IN  # noqa: PLC0415
        from wqops.hub.plm import parts as PT  # noqa: PLC0415

        async def go(tok):
            if "plm" not in ((company()[0] or {}).get("modules") or []):
                raise HTTPException(404, say("the PLM module is not turned on for this company"))
            size = request.headers.get("content-length", "")
            if not size.isdigit():
                raise HTTPException(411, say("send the length of the request"))
            if int(size) > MAX_DESIGN:
                raise HTTPException(413, say("the request is larger than 200 MB"))
            form = await request.form(max_files=IN.RD.MAX_NODES + 1, max_fields=10, max_part_size=20_000_000)
            try:
                data = json.loads(str(form.get("data") or "{}"))
            except (ValueError, RecursionError) as exc:
                raise HTTPException(400, say("the request is not JSON")) from exc
            if has_nul(data):
                raise HTTPException(400, say("the request holds a NUL character"))
            files, model = {}, None
            for key, val in form.multi_items():
                if isinstance(val, UploadFile):
                    raw = await val.read(IN.F.MAX_BYTES + 1)
                    if key == "model":
                        model = (val.filename or "model.FCStd", raw)
                    elif key.startswith("file:"):
                        files[key[5:]] = (val.filename or "part.step", raw)
            try:
                v = IN.receive(c, source="freecad", sent_by=tok["name"], data=data, token_id=tok["id"],
                               file_name=model[0] if model else "", file_bytes=model[1] if model else None,
                               files=files)
            except PT.PlmError as exc:
                raise IG.IntegrationError(str(exc)) from exc
            return {"id": v["id"], "parts": len(v["rows"]), "status": v["status"]}
        return await machine(request, "plm:send", c, go)

    @app.get("/api/integration/v1/plm/explode/{code}")
    async def explode_lines(code: str, request: Request, c=Depends(conn_dep)):
        """33b (ADR-0030): the BOM lines of an assembly in order, for the FreeCAD add-on's balloons."""
        from wqops.hub.plm import explode as EX  # noqa: PLC0415
        from wqops.hub.plm import parts as PT  # noqa: PLC0415

        async def go(tok):
            if "plm" not in ((company()[0] or {}).get("modules") or []):
                raise HTTPException(404, say("the PLM module is not turned on for this company"))
            try:
                return EX.for_freecad(c, code[:100])
            except PT.PlmError as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "plm:send", c, go)

    @app.post("/api/integration/v1/plm/explode/{code}")
    async def send_explode(code: str, request: Request, c=Depends(conn_dep)):
        """33b (ADR-0030): the add-on's exploded view of an assembly, multipart: ``data`` (JSON: moves, balloons,
        view), ``svg`` the line drawing, ``png`` the same as a picture. It waits in the PLM for a person to confirm."""
        from starlette.datastructures import UploadFile  # noqa: PLC0415

        from wqops.hub.plm import explode as EX  # noqa: PLC0415
        from wqops.hub.plm import parts as PT  # noqa: PLC0415

        async def go(tok):
            if "plm" not in ((company()[0] or {}).get("modules") or []):
                raise HTTPException(404, say("the PLM module is not turned on for this company"))
            form = await request.form(max_files=2, max_fields=2, max_part_size=EX.MAX_IMAGE + 1)
            try:
                data = json.loads(str(form.get("data") or "{}"))
            except (ValueError, RecursionError) as exc:
                raise HTTPException(400, say("the request is not JSON")) from exc
            if not isinstance(data, dict) or has_nul(data):
                raise HTTPException(400, say("the request is not JSON"))
            blobs = {}
            for k in ("svg", "png"):
                up = form.get(k)
                blobs[k] = await up.read(EX.MAX_IMAGE + 1) if isinstance(up, UploadFile) else None
            if blobs["svg"] is None:
                raise HTTPException(400, say("send the line drawing (svg)"))
            try:
                return EX.from_freecad(c, tok["name"], code[:100], data, blobs["svg"], png=blobs["png"])
            except PT.PlmError as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "plm:send", c, go)

    @app.post("/api/integration/v1/training")
    async def send_training(request: Request, c=Depends(conn_dep)):
        """A course completed on the learning platform (ADR-0041 41d); waits for a person."""
        async def go(tok):
            return IG.receive_training(c, tok, await body(request))
        return await machine(request, "training:send", c, go)

    @app.post("/api/integration/v1/environment/monnit")
    async def send_readings(request: Request, c=Depends(conn_dep)):
        """Warehouse readings pushed by the monitoring system (ADR-0050): iMonnit's webhook message as it is."""
        return await readings(request, c)

    @app.post("/api/integration/v1/environment/monnit/{token}")
    async def send_readings_by_address(token: str, request: Request, c=Depends(conn_dep)):
        """The same for a system that can only be given an address. The token in it can do nothing but send readings,
        and it is not written to the call log."""
        tok = IG.authenticate(c, token)
        if tok and set(tok["scopes"]) != {"readings:send"}:
            tok = None                                # a token that may do more does not belong into an address
        path = "/api/integration/v1/environment/monnit/…"
        if tok is None:
            IG.called(c, None, "POST", path, 401)
            return JSONResponse({"detail": say("this address is not valid (any more)")}, 401)
        try:
            out = await take_readings(request, c)
        except (HTTPException, IG.IntegrationError) as exc:
            status = exc.status_code if isinstance(exc, HTTPException) else 422
            IG.called(c, tok["id"], "POST", path, status)
            return JSONResponse({"detail": str(getattr(exc, "detail", exc))}, status)
        IG.called(c, tok["id"], "POST", path, 200)
        return JSONResponse(out)

    async def take_readings(request: Request, c) -> dict:
        import datetime as dt  # noqa: PLC0415
        from zoneinfo import ZoneInfo  # noqa: PLC0415

        from wqops.hub.quality import environment as ENV  # noqa: PLC0415

        m = company()[0]
        try:
            return ENV.receive(c, await body(request), tz=ZoneInfo(m["company"]["timezone"] if m else "UTC"),
                               now=dt.datetime.now(dt.UTC))
        except ENV.EnvError as exc:
            raise IG.IntegrationError(str(exc)) from exc

    async def readings(request: Request, c):
        async def go(_tok):
            return await take_readings(request, c)
        return await machine(request, "readings:send", c, go, ok=200)

    @app.post("/api/integration/v1/parts")
    async def send_part(request: Request, c=Depends(conn_dep)):
        """A purchased part from the parts library, as its component record (ADR-0041 41d); waits for a person."""
        async def go(tok):
            return IG.receive_part(c, tok, await body(request))
        return await machine(request, "parts:send", c, go)

    @app.post("/api/integration/v1/characteristics", status_code=201)
    async def send_chars(request: Request, c=Depends(conn_dep)):
        """A drawing's characteristic list from 问渠 CAD (ADR-0038 38c): a draft list a quality engineer accepts."""
        from wqops.hub.quality import char_lists as CL  # noqa: PLC0415
        from wqops.hub.quality import char_sync as CS  # noqa: PLC0415

        async def go(tok):
            try:
                return CS.receive(c, tok, await body(request))
            except (CS.SyncError, CL.CharListError) as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "chars:send", c, go, ok=201)

    @app.get("/api/integration/v1/characteristics/results")
    async def chars_results(request: Request, drawing_no: str = "", drawing_rev: str = "", c=Depends(conn_dep)):
        """How each balloon number was judged in the drawing's latest first article report (ADR-0038 38c)."""
        from wqops.hub.quality import char_sync as CS  # noqa: PLC0415

        async def go(tok):
            try:
                return CS.results(c, drawing_no, drawing_rev)
            except CS.SyncError as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "chars:send", c, go)

    @app.post("/api/integration/v1/programs", status_code=201)
    async def send_program(request: Request, c=Depends(conn_dep)):
        """A released program from 问渠 CAM (ADR-0043 43a): kept as pending until a person approves it."""
        from wqops.hub.quality import cam_programs as CP  # noqa: PLC0415

        async def go(tok):
            try:
                return CP.receive(c, tok, await body(request))
            except CP.ProgramError as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "cam:send", c, go, ok=201)

    @app.post("/api/integration/v1/programs/check")
    async def check_program(request: Request, c=Depends(conn_dep)):
        """The check at the machine (ADR-0043 43a): pass, fail (do not run) or unknown; every check is kept."""
        from wqops.hub.quality import cam_programs as CP  # noqa: PLC0415

        async def go(tok):
            try:
                return CP.check(c, f"token {tok['name']}", await body(request))
            except CP.ProgramError as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "cam:send", c, go, ok=200)

    @app.post("/api/integration/v1/operations", status_code=201)
    async def send_operations(request: Request, c=Depends(conn_dep)):
        """Operations, tools and the features they machine, from 问渠 CAM (ADR-0043 43b)."""
        from wqops.hub.quality import cam_ops as CO  # noqa: PLC0415

        async def go(tok):
            try:
                return CO.receive(c, tok, await body(request))
            except CO.OpsError as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "cam:send", c, go, ok=201)

    @app.post("/api/integration/v1/offsets", status_code=201)
    async def send_offset(request: Request, c=Depends(conn_dep)):
        """An offset proposal from 问渠 CAM with its six checks (ADR-0043 43c); it counts only once approved."""
        from wqops.hub.quality import cam_offsets as CF  # noqa: PLC0415

        async def go(tok):
            try:
                return CF.receive(c, tok["created_by"], f"token {tok['name']}", await body(request))
            except CF.OffsetError as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "cam:send", c, go, ok=201)

    @app.get("/api/integration/v1/offsets")
    async def approved_offsets(request: Request, machine_id: str = "", c=Depends(conn_dep)):
        """What 问渠 CAM may put on a machine: approved, not yet applied (ADR-0043 43c)."""
        from wqops.hub.quality import cam_offsets as CF  # noqa: PLC0415

        async def go(tok):
            if not machine_id.strip():
                raise IG.IntegrationError(say("give {what}", what=say("the machine")))
            return {"offsets": CF.approved_for(c, machine_id)}
        return await machine(request, "cam:send", c, go)

    @app.post("/api/integration/v1/offsets/{oid}/applied")
    async def offset_applied(oid: int, request: Request, c=Depends(conn_dep)):
        """问渠 CAM put an approved offset on the machine and names the machining record it wrote."""
        from wqops.hub.quality import cam_offsets as CF  # noqa: PLC0415

        async def go(tok):
            try:
                return CF.applied(c, oid, str((await body(request)).get("record_id") or ""))
            except KeyError as exc:
                raise HTTPException(404, say("not found")) from exc
            except CF.OffsetError as exc:
                raise HTTPException(409, str(exc)) from exc
        return await machine(request, "cam:send", c, go, ok=200)

    @app.get("/api/integration/v1/measurements")
    async def cam_measured(request: Request, item: str = "", characteristic: str = "", c=Depends(conn_dep)):
        """Recorded production measurements of a characteristic, for 问渠 CAM's offset proposals (ADR-0043 43c)."""
        from wqops.hub.quality import cam_offsets as CF  # noqa: PLC0415

        async def go(tok):
            try:
                return CF.measured(c, item, characteristic)
            except CF.OffsetError as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "cam:send", c, go)

    @app.post("/api/integration/v1/first-piece", status_code=201)
    async def first_piece(request: Request, c=Depends(conn_dep)):
        """A tool, program or fixture change: a first piece to check before more good parts (ADR-0043 43c)."""
        from wqops.hub.quality import first_piece as FP  # noqa: PLC0415

        async def go(tok):
            try:
                return FP.raise_trigger(c, f"token {tok['name']}", await body(request))
            except FP.FirstPieceError as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "cam:send", c, go, ok=201)

    @app.post("/api/integration/v1/probe-results", status_code=201)
    async def probe_results(request: Request, c=Depends(conn_dep)):
        """On-machine probe results (ADR-0043 43d): judged by code, waiting for a person to confirm them."""
        from wqops.hub.quality import probe as PB  # noqa: PLC0415

        async def go(tok):
            try:
                return PB.receive(c, tok["created_by"], f"token {tok['name']}", await body(request))
            except PB.ProbeError as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "cam:send", c, go, ok=201)

    @app.post("/api/integration/v1/process-data", status_code=201)
    async def send_process(request: Request, c=Depends(conn_dep)):
        """Curves (sample points, judged against the windows set for them) and process parameters (checked with the
        Western Electric rules) from a machine (ADR-0042 42e). Raw data: kept, never edited; it changes no record."""
        from wqops.hub.quality import process_data as PD  # noqa: PLC0415

        async def go(tok):
            try:
                return PD.receive(c, tok["id"], await body(request))
            except PD.ProcessError as exc:
                raise IG.IntegrationError(str(exc)) from exc
        return await machine(request, "process:send", c, go, ok=201)

    @app.get("/api/integration/v1/events")
    async def read_events(request: Request, after: int = 0, limit: int = 100, c=Depends(conn_dep)):
        async def go(tok):
            if not 0 <= after < 2**63 or not 1 <= limit <= 500:
                raise HTTPException(400, say("after is an event id; limit is 1 to 500"))
            return IG.events(c, after, limit)
        return await machine(request, "events:read", c, go)

    @app.post("/api/mcp", include_in_schema=False)
    async def mcp(request: Request, c=Depends(conn_dep)):
        """MCP server (ADR-0041 41b), Streamable HTTP with plain JSON answers. The token needs mcp:read or
        mcp:draft and acts for one person."""
        from wqops.hub import mcp as M  # noqa: PLC0415

        auth = request.headers.get("authorization", "")
        tok = IG.authenticate(c, auth[7:].strip() if auth[:7].lower() == "bearer " else None)
        if tok is None:
            IG.called(c, None, "POST", "/api/mcp", 401)
            return JSONResponse({"detail": say("a valid access token is needed (Authorization: Bearer wqo_...)")},
                                401, headers={"WWW-Authenticate": "Bearer"})
        if not set(tok["scopes"]) & IG.MCP_SCOPES:
            IG.called(c, tok["id"], "POST", "/api/mcp", 403)
            return JSONResponse({"detail": say("this token may not: {scope}", scope=I18N.label(IG.SCOPES["mcp:read"]))},
                                403)
        try:
            msg = await body(request)
        except HTTPException as exc:
            IG.called(c, tok["id"], "POST", "/api/mcp", exc.status_code)
            return JSONResponse(M._error(None, -32700, str(exc.detail)), exc.status_code)
        out = M.handle(c, tok, msg)
        method = msg.get("method") if isinstance(msg, dict) else None
        IG.called(c, tok["id"], "POST", f"/api/mcp {method}" if method else "/api/mcp", 202 if out is None else 200)
        if out is None:
            return JSONResponse(None, 202)
        return JSONResponse(out, 200)

    @app.get("/api/mcp", include_in_schema=False)
    def mcp_stream():
        """No server-initiated stream: this server only answers requests."""
        return JSONResponse({"detail": say("use POST")}, 405, headers={"Allow": "POST"})

    # ---------------------------------------------------------------- people

    @app.get("/api/integrations/tokens")
    def list_tokens(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        return {"tokens": IG.tokens(c), "scopes": {k: I18N.label(v) for k, v in IG.SCOPES.items()},
                "people": [r["email"] for r in c.execute("select email from users where active order by email")],
                "me": u["email"]}

    @app.post("/api/integrations/tokens", status_code=201)
    async def create_token(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        d = await body(request)
        row, token = run(lambda: IG.new_token(c, u["email"], d.get("name"), d.get("scopes"), d.get("acts_for")))
        return row | {"token": token}

    @app.post("/api/integrations/tokens/{tid}/revoke")
    async def revoke_token(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        d = await body(request)
        return run(lambda: IG.revoke(c, u["email"], tid, d.get("note") or ""))

    @app.get("/api/integrations/tokens/{tid}/calls")
    def token_calls(tid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        return IG.calls(c, tid)

    @app.get("/api/integrations/inbox")
    def list_inbox(status: str = "pending", u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        if status not in ("pending", "accepted", "rejected", "all"):
            raise HTTPException(400, say("status is pending, accepted, rejected or all"))
        return {"items": IG.inbox(c, status), "can_decide": P.allows(u["roles"], "quality:edit")}

    @app.get("/api/integrations/inbox/{iid}")
    def get_item(iid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return run(lambda: IG.item(c, iid))

    @app.post("/api/integrations/inbox/{iid}/accept")
    async def accept(iid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: IG.accept(c, u, iid, str(d.get("password") or ""), seen=str(d.get("seen") or ""),
                                     today=OA.today(company()[0]),
                                     choices=d.get("choices") if isinstance(d.get("choices"), dict) else None))

    @app.post("/api/integrations/inbox/{iid}/reject")
    async def reject(iid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: IG.reject(c, u["email"], iid, d.get("note")))
