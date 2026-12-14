"""Characteristic lists, inspection specifications (38a) and first article reports (38b), ADR-0038. Seeing needs
quality:view; importing, accepting, drafting and entering results need quality:edit; releasing a specification and
signing a report need quality:edit and the person's password.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request, Response

from wqops import i18n as I18N
from wqops.hub import permissions as P
from wqops.hub.ont import api as OA
from wqops.hub.quality import char_import as IM
from wqops.hub.quality import char_lists as CL
from wqops.hub.quality import char_rules as R
from wqops.hub.quality import fai as F
from wqops.hub.quality import qif as X
from wqops.hub.quality import records as Q
from wqops.hub.quality import revision_gate as RG
from wqops.i18n import say

MAX_UPLOAD = IM.MAX_BYTES


def mount(app: FastAPI, conn_dep, user_dep, company) -> None:  # noqa: PLR0915 - one route per action
    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def run(fn):
        try:
            return fn()
        except (CL.CharListError, F.FaiError, RG.HoldError, Q.QualityError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    def ident(v: int) -> int:
        if not 0 < v < 2**63:
            raise HTTPException(404, say("not found"))
        return v

    async def body(request: Request) -> dict:
        raw = await request.body()
        d = (await request.json()) if raw else {}
        return d if isinstance(d, dict) else {}

    @app.get("/api/chars")
    def home(part: str | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        """Characteristic lists and inspection specifications, newest first; with ?part= for one part."""
        need(u, "quality:view")
        return {"lists": CL.lists(c, part), "specs": CL.specs(c, part), "reports": F.listing(c, part),
                "holds": RG.open_holds(c, part), "concessions": RG.concessions(c, OA.today(company()[0]), part),
                "kinds": list(R.KINDS), "reasons": list(F.REASONS), "can_edit": P.allows(u["roles"], "quality:edit")}

    @app.get("/api/chars/template.xlsx")
    def template(u=Depends(user_dep)):
        need(u, "quality:view")
        return Response(IM.template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="characteristics-template.xlsx"'})

    @app.post("/api/chars/import", status_code=201)
    async def import_list(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """A list from a file (multipart: file, and part fields) or JSON (``{"source": "json", "doc": {...}}``)."""
        need(u, "quality:edit")
        if request.headers.get("content-type", "").startswith("multipart/"):
            form = await request.form()
            f = form.get("file")
            if f is None or not hasattr(f, "read"):
                raise HTTPException(400, say("choose a file"))
            try:
                data = await f.read(MAX_UPLOAD + 1)
            finally:
                await f.close()
            if len(data) > MAX_UPLOAD:
                raise HTTPException(413, say("the file is larger than 20 MB"))
            name = (getattr(f, "filename", "") or "").lower()
            source = "qif" if name.endswith((".qif", ".xml")) else "json" if name.endswith(".json") else "excel"
            part = {k: str(form.get(k) or "").strip() for k in ("code", "name", "drawing_no", "drawing_rev",
                                                                "general_tolerance") if form.get(k)}
            return run(lambda: CL.create(c, u["email"], source, data, part=part, file_name=name))
        d = await body(request)
        return run(lambda: CL.create(c, u["email"], str(d.get("source") or "json"), d.get("doc") or {},
                                     part=d.get("part") or None))

    @app.get("/api/chars/lists/{lid}")
    def list_view(lid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {**run(lambda: CL.view(c, ident(lid))), "earlier": CL.earlier_lists(c, lid)}

    @app.get("/api/chars/compare")
    def compare(old: int, new: int, u=Depends(user_dep), c=Depends(conn_dep)):
        """What changed between two lists of one part (drawing revisions), and what the specification needs."""
        need(u, "quality:view")
        return run(lambda: CL.compare(c, ident(old), ident(new)))

    @app.put("/api/chars/lists/{lid}")
    async def list_update(lid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: CL.update(c, u["email"], ident(lid), d.get("doc") or {}))

    @app.post("/api/chars/lists/{lid}/accept")
    async def list_accept(lid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: CL.accept(c, u["email"], ident(lid), d.get("seen")))

    @app.post("/api/chars/lists/{lid}/discard")
    def list_discard(lid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        return run(lambda: CL.discard(c, u["email"], ident(lid)))

    @app.post("/api/chars/lists/{lid}/spec", status_code=201)
    def spec_new(lid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        return run(lambda: CL.new_spec(c, u["email"], ident(lid)))

    @app.get("/api/chars/specs/{sid}")
    def spec_view(sid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return run(lambda: CL.spec_view(c, ident(sid)))

    @app.put("/api/chars/specs/{sid}")
    async def spec_update(sid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: CL.update_spec(c, u["email"], ident(sid), d.get("rows"), d.get("note")))

    @app.post("/api/chars/specs/{sid}/release")
    async def spec_release(sid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: CL.release(c, u, ident(sid), str(d.get("password") or ""), d.get("seen")))

    @app.post("/api/chars/specs/{sid}/discard")
    def spec_discard(sid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        return run(lambda: CL.discard_spec(c, u["email"], ident(sid)))

    @app.post("/api/chars/specs/{sid}/version", status_code=201)
    async def spec_version(sid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        lid = d.get("list_id")
        return run(lambda: CL.new_version(c, u["email"], ident(sid), ident(int(lid)) if lid else None))

    # ---- first article reports (38b)

    def today():
        return OA.today(company()[0])

    @app.post("/api/chars/specs/{sid}/fai", status_code=201)
    async def fai_new(sid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        delta = d.get("delta_from")
        return run(lambda: F.create(c, u["email"], ident(sid), str(d.get("reason") or ""),
                                    reason_note=str(d.get("reason_note") or ""), serial=str(d.get("serial") or ""),
                                    supplier=str(d.get("supplier") or ""),
                                    delta_from=ident(int(delta)) if delta else None))

    @app.get("/api/fai/{fid}")
    def fai_view(fid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {**run(lambda: F.view(c, ident(fid), today())), "can_edit": P.allows(u["roles"], "quality:edit")}

    @app.put("/api/fai/{fid}")
    async def fai_update(fid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: F.update(c, u["email"], ident(fid), d))

    @app.post("/api/fai/{fid}/results")
    async def fai_results(fid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: F.enter(c, u["email"], ident(fid), d.get("results") or [], today=today()))
        return run(lambda: F.view(c, fid, today()))

    @app.post("/api/fai/materials")
    async def fai_materials(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """Form 2 material rows from released incoming inspections: ``{"items": [item codes]}``."""
        need(u, "quality:view")
        d = await body(request)
        return {"rows": F.bring_in_materials(c, d.get("items") or [])}

    @app.post("/api/fai/{fid}/sign")
    async def fai_sign(fid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: F.sign(c, u, ident(fid), str(d.get("password") or ""), today=today()))

    @app.post("/api/fai/{fid}/ncr", status_code=201)
    def fai_ncr(fid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        """Open the proposed nonconformance report of a failed first article (the person confirms it here)."""
        need(u, "quality:edit")
        return run(lambda: F.open_ncr(c, u, ident(fid), today=today()))

    @app.post("/api/fai/{fid}/void")
    async def fai_void(fid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: F.void(c, u["email"], ident(fid), str(d.get("reason") or "")))

    @app.get("/api/fai/{fid}/export.{fmt}")
    def fai_export(fid: int, fmt: str, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        if fmt == "qif":                                   # QIF 3.0 results (ADR-0041 41c)
            return fai_qif(c, fid)
        v = run(lambda: F.view(c, ident(fid), today()))
        if fmt == "xlsx":
            return Response(F.to_excel(v), headers={"Content-Disposition": f'attachment; filename="{v["name"]}.xlsx"'},
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if fmt == "pdf":
            return Response(F.to_pdf(v), media_type="application/pdf",
                            headers={"Content-Disposition": f'inline; filename="{v["name"]}.pdf"'})
        raise HTTPException(404, say("not found"))

    # ---- QIF 3.0 out and in (ADR-0041 41c)

    def qif(data: bytes, name: str) -> Response:
        return Response(data, media_type="application/xml",
                        headers={"Content-Disposition": f'attachment; filename="{name}.qif"'})

    def checked(doc: dict) -> dict:
        out, _errs = R.check(doc)
        return out

    @app.get("/api/chars/lists/{lid}/export.qif")
    def list_qif(lid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        row = run(lambda: CL.get(c, lid))
        return qif(X.export_characteristics(checked(row["doc"])), f"{row['part_code']}-characteristics")

    @app.get("/api/chars/specs/{sid}/export.qif")
    def spec_qif(sid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        """The inspection spec as a QIF plan: one step per characteristic it measures."""
        need(u, "quality:view")
        s = run(lambda: CL.spec(c, sid))
        doc = checked(CL.get(c, s["char_list_id"])["doc"])
        return qif(X.export_plan(doc, [r["no"] for r in s["rows"]]), f"{s['part_code']}-plan-v{s['version']}")

    def fai_qif(c, fid: int) -> Response:
        r = run(lambda: F.get(c, ident(fid)))
        s = CL.spec(c, r["spec_id"])
        doc = checked(CL.get(c, s["char_list_id"])["doc"])
        only = set(r["only_nos"]) if r.get("only_nos") else None
        if only:
            doc = {**doc, "characteristics": [x for x in doc["characteristics"] if x["no"] in only]}
        return qif(X.export_results(doc, r["results"], serial=r.get("serial") or "", report=r["name"]),
                   f"{r['name']}-results")

    @app.post("/api/fai/{fid}/import.qif")
    async def fai_from_qif(fid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """Measured values from a QIF results file (a CMM's) into the draft report, matched by characteristic number;
        WenQuest Ops judges each value itself, and a person still signs the report. Values the file lacks stay
        unknown; numbers the report does not have are listed, not taken."""
        need(u, "quality:edit")
        data = await request.body()
        try:
            got = X.read_results(data)
        except X.QifError as exc:
            raise HTTPException(409, str(exc)) from exc
        r = run(lambda: F.get(c, ident(fid)))
        _s, lines, _p = F._chars(c, r)
        mine = {ln["no"] for ln in lines}
        values, seen, skipped = [], set(), []
        for x in got["results"]:
            if x["no"] not in mine:
                skipped.append(x["no"])
            elif x["no"] not in seen and x["value"] is not None:
                seen.add(x["no"])
                values.append({"no": x["no"], "value": format(x["value"], ".12g"),
                               "note": say("from QIF; the measuring program said {status}", status=x["status"])})
        if values:
            run(lambda: F.enter(c, u["email"], r["id"], values, today=today()))
        return {"entered": [v["no"] for v in values], "not_in_report": sorted(set(skipped)),
                "without_value": sorted((mine & {x["no"] for x in got["results"]}) - seen),
                "report": run(lambda: F.view(c, r["id"], today()))}

    # ---- inspection follows the revision; concessions and trial lots (42a)

    @app.post("/api/concessions", status_code=201)
    async def concession_new(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """A concession or a trial lot, signed by the person agreeing (their password)."""
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: RG.register(c, u, d, str(d.get("password") or ""), today=today()))

    @app.post("/api/concessions/{cid}/use")
    async def concession_use(cid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: RG.use(c, u["email"], ident(cid), str(d.get("lot_no") or ""), d.get("qty"),
                                  today=today()))

    @app.post("/api/concessions/{cid}/cancel")
    async def concession_cancel(cid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        return run(lambda: RG.cancel(c, u["email"], ident(cid), str(d.get("reason") or "")))

    @app.get("/api/concessions/{cid}/uses")
    def concession_uses(cid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return {"uses": RG.uses(c, ident(cid))}
