"""Incoming inspection endpoints, step 17b (ADR-0017). Seeing needs quality:view; starting, entering, signing,
releasing and rejecting need quality:edit; drafting plans needs quality:edit; the sampling table, enabling plans,
the switching rules, inspection levels and the settings need qms:configure. Signing, enabling, releasing and
rejecting are signed with the person's password.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from wqops import i18n as I18N
from wqops.hub import drafts as D
from wqops.hub import permissions as P
from wqops.hub.docs import lists as DL
from wqops.hub.ont import api as OA
from wqops.hub.quality import calibration as CAL
from wqops.hub.quality import capa_plan as CPL
from wqops.hub.quality import first_lot as FL
from wqops.hub.quality import iqc as I
from wqops.hub.quality import iqc_spec as SP
from wqops.hub.quality import logs as LOG
from wqops.hub.quality import records as Q
from wqops.hub.quality import samples as SMP
from wqops.hub.quality import sampling as S
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company, model=None) -> None:  # noqa: PLR0915 - one route per action
    def need(u: dict, *perms: str) -> None:
        for perm in perms:
            if not P.allows(u["roles"], perm):
                raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                             PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def run(fn):
        from wqops.hub.ai import agent as AG  # noqa: PLC0415 - the AI only where it is asked for
        from wqops.hub.ai import llm as L  # noqa: PLC0415
        from wqops.hub.quality import iqc_spec_ai as SAI  # noqa: PLC0415

        try:
            return fn()
        except AG.DailyLimit as exc:
            raise HTTPException(429, str(exc)) from exc
        except L.LlmError as exc:
            raise HTTPException(502, str(exc)) from exc
        except (SAI.NoModel, SP.SpecError, I.IqcError, Q.QualityError, D.DraftError, S.SamplingError,
                CAL.CalError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("not found")) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        d = (await request.json()) if raw else {}
        return d if isinstance(d, dict) else {}

    def ident(v: int) -> int:
        if not 0 < v < 2**63:
            raise HTTPException(404, say("not found"))
        return v

    def can(u: dict) -> dict:
        return {"can_edit": P.allows(u["roles"], "quality:edit"), "can_configure": P.allows(u["roles"],
                                                                                            "qms:configure")}

    @app.get("/api/iqc")
    def home(status: str = "open", u=Depends(user_dep), c=Depends(conn_dep)):
        """Inspections, receipt lines waiting, plans, the sampling table, levels, rules and settings."""
        need(u, "quality:view")
        return {"inspections": I.listing(c, status), "waiting": I.awaiting(c), "plans": I.plans(c),
                "rows": I.rows(c), "levels": I.levels(c), "rules": I.switch_rules(c), "settings": I.settings(c),
                "setting_labels": {k: I18N.label(v[1]) for k, v in I.SETTINGS.items()}, "conditions": S.CONDITIONS,
                "items": I.items(c), "suppliers": I.suppliers(c), **can(u)}

    @app.get("/api/quality-logs/{what}.xlsx")
    def logs(what: str, u=Depends(user_dep), c=Depends(conn_dep)):
        """The inspection log and the nonconformance log, made from the records (ADR-0061)."""
        need(u, "quality:view")
        make = {"inspection-log": LOG.inspection_book, "nonconformance-log": LOG.ncr_book,
                "corrective-action-log": CPL.book, "retained-samples": SMP.book}.get(what)
        if make is None:
            raise HTTPException(404, say("not found"))
        mine, today = (company()[0] or {}).get("company") or {}, OA.today(company()[0])
        return Response(make(c, mine.get("name", ""), today, ZoneInfo(mine.get("timezone") or "UTC")),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{DL.file_name(what, today)}"'})

    # ------------------------------------------------ inspections

    @app.post("/api/iqc/inspections", status_code=201)
    async def start(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        row = run(lambda: I.start(c, u["email"], str(d.get("item_code") or ""), d.get("lot_qty"),
                                  receipt=str(d["receipt"]) if d.get("receipt") else None,
                                  supplier=str(d["supplier"]) if d.get("supplier") else None,
                                  lot_no=str(d.get("lot_no") or ""), today=OA.today(company()[0]), **lot(d)))
        return {"id": row["id"], "name": row["name"]}

    def lot(d: dict) -> dict:
        return {"po_no": str(d.get("po_no") or ""), "mfg_date": d.get("mfg_date"), "exp_date": d.get("exp_date")}

    @app.post("/api/iqc/deliveries", status_code=201)
    async def start_many(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """One lot delivered in several items: an inspection for each (ADR-0058)."""
        need(u, "quality:edit")
        d = await body(request)
        rows = run(lambda: I.start_many(c, u["email"], d.get("lines"), lot_no=str(d.get("lot_no") or ""), **lot(d),
                                        supplier=str(d.get("supplier") or ""), today=OA.today(company()[0])))
        return [{"id": r["id"], "name": r["name"]} for r in rows]

    @app.put("/api/iqc/inspections/{iid}/lot")
    async def set_lot(iid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: I.set_lot(c, u["email"], ident(iid), d, today=OA.today(company()[0])))
        return page(c, u, iid)

    @app.post("/api/iqc/inspections/{iid}/layers/{what}")
    async def layer_step(iid: int, what: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """How many were sampled (n), all checked (checked), a defect on some units (defects), struck out (strike)."""
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: I.layer_step(c, u["email"], ident(iid), what, d))
        return page(c, u, iid)

    def page(c, u, iid: int) -> dict:
        v = run(lambda: I.view(c, iid, OA.today(company()[0])))
        return {**v, "first_article": FL.of_inspection(c, I.get(c, iid)), **can(u)}

    @app.get("/api/iqc/inspections/{iid}")
    def inspection(iid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return page(c, u, ident(iid))

    @app.put("/api/iqc/inspections/{iid}/readings")
    async def enter(iid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: I.enter(c, u["email"], ident(iid), d.get("readings")))
        return page(c, u, iid)

    @app.post("/api/iqc/inspections/{iid}/sign")
    async def sign(iid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: I.sign(c, u, ident(iid), str(d.get("password") or ""), today=OA.today(company()[0])))
        return page(c, u, iid)

    @app.put("/api/iqc/inspections/{iid}/gauges")
    async def gauges(iid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """Name the measuring equipment used for a measured characteristic (17f)."""
        need(u, "quality:edit")
        d = await body(request)
        gid = d.get("gauge_id")
        if gid is not None and (type(gid) is not int or not 0 < gid < 2**63):
            raise HTTPException(400, say("gauge_id is an equipment number"))
        run(lambda: I.set_gauge(c, u["email"], ident(iid), str(d.get("characteristic") or ""), gid,
                                today=OA.today(company()[0])))
        return page(c, u, iid)

    @app.post("/api/iqc/inspections/{iid}/decide")
    async def decide(iid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: I.decide(c, u, ident(iid), str(d.get("password") or ""), str(d.get("note") or ""),
                             today=OA.today(company()[0])))
        return page(c, u, iid)

    @app.post("/api/iqc/inspections/{iid}/void")
    async def void(iid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: I.void(c, u["email"], ident(iid), str(d.get("reason") or "")))
        return page(c, u, iid)

    # ------------------------------------------------ plans

    def plan_page(c, u, pid: int) -> dict:
        p = run(lambda: I.plan(c, pid))
        return {**I._iso(p), "history": I.history(c, "plan", pid), "signatures": Q.signatures(c, "iqc_plan", pid),
                "versions": I.plans(c, p["item_code"]), "settings": I.settings(c), **can(u),
                "outdated": SP.outdated(c, p["sources"])}

    @app.post("/api/iqc/plans", status_code=201)
    async def new_plan(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        row = run(lambda: I.new_plan(c, u["email"], str(d.get("item_code") or ""), d.get("aql"),
                                     d.get("characteristics"), str(d.get("note") or "")))
        return {"id": row["id"]}

    @app.get("/api/iqc/specification")
    def specification(item: str = "", u=Depends(user_dep), c=Depends(conn_dep)):
        """The product specification an item belongs to, for drafting its plan (ADR-0060)."""
        need(u, "quality:edit")
        return run(lambda: SP.chapters(c, u, item.strip())) | {
            "can_ai": P.allows(u["roles"], "ai:use") and bool(model and model.configured())}

    @app.post("/api/iqc/plans-from-specification", status_code=201)
    async def from_specification(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        from wqops.hub.quality import iqc_spec_ai as SAI  # noqa: PLC0415

        need(u, "quality:edit", "ai:use")
        d = await body(request)
        ids = [x for x in d.get("chapters") or [] if type(x) is int]
        also = [str(x) for x in d.get("also") or []]
        return await run_in_threadpool(lambda: run(lambda: SAI.draft(
            c, u, str(d.get("item_code") or ""), d.get("aql"), model, also=also, chapters=ids,
            today=OA.today(company()[0]))))

    @app.get("/api/iqc/plans/{pid}")
    def show_plan(pid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return plan_page(c, u, ident(pid))

    @app.put("/api/iqc/plans/{pid}")
    async def change_plan(pid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:edit")
        d = await body(request)
        run(lambda: I.update_plan(c, u["email"], ident(pid), aql=d.get("aql"),
                                  characteristics=d.get("characteristics"), layers=d.get("layers"),
                                  accept=d.get("accept"),
                                  note=str(d["note"]) if isinstance(d.get("note"), str) else None))
        return plan_page(c, u, pid)

    @app.post("/api/iqc/plans/{pid}/{action}")
    async def plan_action(pid: int, action: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        if action == "enable":
            need(u, "qms:configure")
            run(lambda: I.enable_plan(c, u, ident(pid), str(d.get("password") or ""),
                                      str(d["seen"]) if d.get("seen") else None))
        elif action == "discard":
            need(u, "quality:edit")
            run(lambda: I.discard_plan(c, u["email"], ident(pid)))
        elif action == "copy":
            need(u, "quality:edit")
            made = run(lambda: I.copy_plan(c, u["email"], ident(pid), d.get("items")))
            return {**plan_page(c, u, pid), "copied": [{"id": r["id"], "item_code": r["item_code"]} for r in made]}
        elif action == "new-version":
            need(u, "quality:edit")
            row = run(lambda: I.new_version(c, u["email"], ident(pid)))
            return plan_page(c, u, row["id"])
        else:
            raise HTTPException(404, say("not found"))
        return plan_page(c, u, pid)

    # ------------------------------------------------ sampling table, rules, levels, settings

    @app.post("/api/iqc/rows", status_code=201)
    async def add_row(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        run(lambda: I.add_row(c, u["email"], d))
        return I.rows(c)

    @app.post("/api/iqc/rows/{rid}/{action}")
    async def row_action(rid: int, action: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        if action == "check":
            run(lambda: I.verify_row(c, u["email"], ident(rid), str(d.get("source") or "")))
        elif action in ("archive", "restore"):
            run(lambda: I.archive_row(c, u["email"], ident(rid), action == "restore"))
        else:
            raise HTTPException(404, say("not found"))
        return I.rows(c)

    @app.post("/api/iqc/rules")
    async def save_rule(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        rid = d.get("id")
        if rid is not None and (type(rid) is not int or not 0 < rid < 2**63):
            raise HTTPException(400, say("id is a rule number"))
        return run(lambda: I.save_rule(c, u["email"], rid, d))

    @app.post("/api/iqc/levels")
    async def switch(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        run(lambda: I.switch(c, u, str(d.get("supplier") or ""), str(d.get("item_code") or ""),
                             str(d.get("to_level") or ""), str(d.get("reason") or "")))
        return I.levels(c)

    @app.get("/api/iqc/levels/history")
    def level_history(supplier: str = "", item_code: str = "", u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "quality:view")
        return I.switches(c, supplier or None, item_code or None)

    @app.post("/api/iqc/settings")
    async def setting(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        return run(lambda: I.set_setting(c, u["email"], str(d.get("key") or ""), d.get("value")))
