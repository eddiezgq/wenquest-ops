"""Document library endpoints (ADR-0014): upload, classify, review, controlled documents, search and overview.

Reading needs documents:view; changes need documents:edit. Taking text and classifying run after the response,
in the background; the page polls the import.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import zipfile
from decimal import Decimal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from starlette.datastructures import UploadFile

from wqops import i18n as I18N
from wqops.hub import db as DB
from wqops.hub import integration as IG
from wqops.hub import permissions as P
from wqops.hub.docs import access as ACC
from wqops.hub.docs import adoption as AD
from wqops.hub.docs import ai_classify as AIC
from wqops.hub.docs import approvals as AP
from wqops.hub.docs import checks as CK
from wqops.hub.docs import classify as K
from wqops.hub.docs import control as CTL
from wqops.hub.docs import folders as FO
from wqops.hub.docs import library as LIB
from wqops.hub.docs import lists as DL
from wqops.hub.docs import requests as RQ
from wqops.hub.docs import sets as SETS
from wqops.hub.docs import store as F
from wqops.hub.docs import training as TM
from wqops.hub.ont import api as OA
from wqops.hub.quality import records as Q
from wqops.i18n import say

log = logging.getLogger("wqops.hub.docs")
MAX_FILES = 2000
MAX_ZIP_TOTAL = 2 * 1024 * 1024 * 1024
TEXT_SHOWN = 30000


def _iso(row: dict) -> dict:
    return {k: v.isoformat() if isinstance(v, (dt.date, dt.datetime)) else float(v) if isinstance(v, Decimal) else v
            for k, v in row.items()}


def _zip(c, imp_id: int, up: UploadFile, taken: list[int]) -> None:
    """Every accepted file inside a zip, under a folder named after the zip."""
    root = (up.filename or "archive.zip").rsplit(".", 1)[0]
    try:
        z = zipfile.ZipFile(up.file)
    except zipfile.BadZipFile:
        LIB.skip(c, imp_id, up.filename or "archive.zip", say("not a readable zip file"))
        return
    total = 0
    with z:
        for info in z.infolist():
            name = info.filename
            if info.is_dir() or "__MACOSX" in name or name.rsplit("/", 1)[-1].startswith("."):
                continue
            if taken[0] >= MAX_FILES:
                LIB.skip(c, imp_id, name, say("more than {n} files in one import", n=MAX_FILES))
                continue
            if info.file_size > F.MAX_BYTES or total + info.file_size > MAX_ZIP_TOTAL:
                LIB.skip(c, imp_id, name, say("too large"))
                continue
            total += info.file_size
            try:
                with z.open(info) as fh:
                    data = fh.read(F.MAX_BYTES + 1)
                LIB.add_file(c, imp_id, f"{root}/{name}", data)
                taken[0] += 1
            except LIB.DocError as exc:
                LIB.skip(c, imp_id, name, str(exc))
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:  # encrypted or unknown method
                LIB.skip(c, imp_id, name, say("could not unpack: {error}", error=exc))


AUTO_AI = 500                 # files of one import the model reads by itself; the rest keep the rules' proposal


def carry_on(c, imp_id: int, today: dt.date, model=None, company: str = "the company") -> None:
    """What the sender of an import asked to follow (ADR-0049): the rules classify it, and what the file name and the
    title block agree on is confirmed in their name. With ``auto`` the company's model, when there is one, then reads
    what the rules are not sure of; its proposals wait for a person like all others. ``propose``: the same, and nothing
    is confirmed (files a computer sent, ADR-0056)."""
    imp = LIB.get_import(c, imp_id)
    if not imp["then_do"]:
        return
    user = {"email": imp["created_by"], "roles": []}
    AIC.run(c, user, imp_id, None, today=today, use_ai=False)
    if imp["then_do"] in ("confirm", "auto"):
        FO.confirm_sure(c, imp["created_by"], imp_id)
    if imp["then_do"] in ("auto", "propose") and model is not None and model.configured():
        AIC.run(c, user, imp_id, model, today=today, company=company, unsure=AUTO_AI)


def resume(db_url: str, model=None, company: str = "the company") -> None:
    """Continue reading text of imports a restart interrupted (in the background, so start-up is not delayed)."""
    with DB.connect(db_url) as c:
        ids = LIB.recover(c)

    def work():
        for i in ids:
            try:
                with DB.connect(db_url) as c:
                    LIB.extract_import(c, i)
                    carry_on(c, i, dt.datetime.now(dt.UTC).date(), model, company)
            except Exception:
                log.exception("taking text from import %s failed", i)

    if ids:
        threading.Thread(target=work, name="docs-resume", daemon=True).start()


def mount(app: FastAPI, conn_dep, user_dep, company, model, db_url: str | None) -> None:  # noqa: PLR0915, PLR0917
    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                           PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def run(fn):
        try:
            return fn()
        except (LIB.DocError, CTL.ControlError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, say("no such document")) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    async def body(request: Request) -> dict:
        raw = await request.body()
        return (await request.json()) if raw else {}

    def ai_on() -> bool:
        return model is not None and model.configured()

    def extract_job(imp_id: int) -> None:
        try:
            with DB.connect(db_url) as c:
                LIB.extract_import(c, imp_id)
                m = company()[0]
                carry_on(c, imp_id, OA.today(m), model, (m or {}).get("company", {}).get("name", "the company"))
        except Exception:
            log.exception("taking text from import %s failed", imp_id)
            with DB.connect(db_url) as c:
                c.execute("update doc_imports set status = 'ready', error = %s where id = %s",
                          (say("taking the text stopped early; see the hub log"), imp_id))

    def classify_job(imp_id: int, user: dict, use_ai: bool) -> None:
        m = company()[0]
        try:
            with DB.connect(db_url) as c:
                AIC.run(c, user, imp_id, model, today=OA.today(m),
                        company=(m or {}).get("company", {}).get("name", "the company"), use_ai=use_ai)
        except Exception:
            log.exception("classifying import %s failed", imp_id)
            with DB.connect(db_url) as c:
                c.execute("update doc_imports set status = 'done', error = %s where id = %s",
                          (say("classification stopped early; see the hub log"), imp_id))

    def import_view(c, r: dict) -> dict:
        counts = {x["status"]: x["n"] for x in c.execute(
            "select status, count(*) as n from documents where import_id = %s group by 1", (r["id"],))}
        text = {x["text_status"]: x["n"] for x in c.execute(
            "select text_status, count(*) as n from documents where import_id = %s group by 1", (r["id"],))}
        dup = c.execute("select count(*) as n from documents where import_id = %s and duplicate_of is not null",
                        (r["id"],)).fetchone()["n"]
        return _iso(r) | {"counts": counts, "text": text, "duplicates": dup, "estimate": LIB.estimate(c, r["id"])}

    @app.get("/api/docs/meta")
    def meta(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        return {"types": K.type_names(), "controlled": sorted(LIB.controlled(c)), "processes": LIB.process_names(c),
                "ai": ai_on(), "model": model.model if ai_on() else None,
                "can_edit": P.allows(u["roles"], "documents:edit"), "max_mb": F.MAX_BYTES // (1024 * 1024),
                "batch_rule": say("high confidence and every quote found in the file")}

    @app.post("/api/docs/imports", status_code=201)
    async def upload(request: Request, background: BackgroundTasks, u=Depends(user_dep),
                     c=Depends(conn_dep)):
        """Files, folders (relative paths as file names) and zip files in one import batch. A folder comes in several
        requests (``more``, then ``import_id``) and can say what follows (``then_do``, ADR-0049)."""
        need(u, "documents:edit")
        return await take_in_files(request, background, u["email"], c)

    async def take_in_files(request: Request, background: BackgroundTasks, who: str, c,  # noqa: PLR0912
                            always: str | None = None) -> dict:
        form = await request.form(max_files=MAX_FILES + 1, max_fields=MAX_FILES + 10)
        ups = [f for f in form.getlist("files") if isinstance(f, UploadFile)]
        if not ups:
            raise HTTPException(400, say("choose some files"))
        def number(key: str) -> int | None:
            v = str(form.get(key) or "")
            if v and not v.isdigit():
                raise HTTPException(400, say("{key} is a number", key=key))
            return ident(int(v)) if v else None

        folder, going_on, more = number("folder_id"), number("import_id"), form.get("more") == "1"
        then_do = always or str(form.get("then_do") or "")
        if then_do not in ("", "classify", "confirm", "auto", "propose"):
            raise HTTPException(400, say("then_do is classify, confirm or auto"))
        if folder:
            run(lambda: FO.get(c, folder))
        if going_on:
            imp = run(lambda: LIB.get_import(c, going_on))
            if imp["complete"] or imp["created_by"] != who or imp["folder_id"] != folder:
                raise HTTPException(409, say("this import does not take more files"))
        else:
            imp = LIB.new_import(c, who, str(form.get("label") or ""))
            c.execute("update doc_imports set folder_id = %s, then_do = %s, complete = %s where id = %s",
                      (folder, then_do, not more, imp["id"]))
        taken = [imp["files"]]
        try:
            for up in ups:
                name = up.filename or "file"
                if name.lower().endswith(".zip"):
                    _zip(c, imp["id"], up, taken)
                    continue
                if taken[0] >= MAX_FILES:
                    LIB.skip(c, imp["id"], name, say("more than {n} files in one import", n=MAX_FILES))
                    continue
                data = await up.read(F.MAX_BYTES + 1)
                try:
                    stored = LIB.add_file(c, imp["id"], name, data)
                    taken[0] += 1
                    if folder:
                        FO.took(c, who, folder, stored)
                except LIB.DocError as exc:
                    LIB.skip(c, imp["id"], name, str(exc))
        finally:                                     # also when the upload stops early (disk full): no stuck import
            if more:
                pass                                 # the last request, or the next synchronisation, starts the work
            elif taken[0]:
                c.execute("update doc_imports set complete = true where id = %s", (imp["id"],))
                background.add_task(extract_job, imp["id"])
            else:
                c.execute("update doc_imports set status = 'done' where id = %s", (imp["id"],))
        return import_view(c, LIB.get_import(c, imp["id"]))

    @app.get("/api/docs/imports")
    def imports(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        return [import_view(c, r) for r in c.execute("select * from doc_imports order by id desc limit 100")]

    @app.get("/api/docs/imports/{imp_id}")
    def one_import(imp_id: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        return run(lambda: import_view(c, LIB.get_import(c, imp_id)))

    @app.post("/api/docs/imports/{imp_id}/classify", status_code=202)
    async def classify(imp_id: int, request: Request, background: BackgroundTasks, u=Depends(user_dep),
                       c=Depends(conn_dep)):
        """Classify with the model (default when there is one) or with the rules (``{"engine": "rules"}``)."""
        need(u, "documents:edit")
        d = await body(request)
        imp = run(lambda: LIB.get_import(c, imp_id))
        if imp["status"] not in ("ready", "done"):
            raise HTTPException(409, say("this import is {status}; wait until its text is taken",
                                         status=I18N.label(f"import status::{imp['status']}")))
        if not c.execute("select 1 from documents where import_id = %s and status = 'to_classify'",
                         (imp_id,)).fetchone():
            raise HTTPException(409, say("nothing in this import is waiting for classification"))
        if not c.execute("update doc_imports set status = 'classifying' where id = %s and status in ('ready', 'done') "
                         "returning id", (imp_id,)).fetchone():          # a second click does not start a second run
            raise HTTPException(409, say("this import is already being classified"))
        background.add_task(classify_job, imp_id, {"email": u["email"], "roles": u["roles"]},
                            d.get("engine", "ai") != "rules")
        return {"status": "classifying", "engine": "ai" if ai_on() and d.get("engine", "ai") != "rules" else "rules"}

    @app.get("/api/docs/overview")
    def overview(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        st = LIB.check(c)
        by_proc: dict[str, int] = {}
        for i in st["issues"]:
            if i["severity"] != "info":
                for p in {i["process"]} | {d["process"] for d in st["docs"] if d["id"] in i["docs"]}:
                    if p:
                        by_proc[p] = by_proc.get(p, 0) + 1
        return LIB.overview(c) | {"issues_by_process": by_proc,
                                  "issues": {s: sum(i["severity"] == s for i in st["issues"]) for s in CK.SEVERITY}}

    @app.get("/api/docs/issues")
    def issues(process: str = "", u=Depends(user_dep), c=Depends(conn_dep)):
        """Problems in the library (ADR-0014 item 4): duplicates, revisions, numbers, gaps."""
        need(u, "documents:view")
        st = LIB.check(c)
        found = st["issues"]
        if process:
            ids = {d["id"] for d in st["docs"] if d["process"] == process}
            found = [i for i in found if i["process"] == process or ids & set(i["docs"])]
        seen = {i for x in found for i in x["docs"]}
        docs = {d["id"]: {"label": CK.label(d), "status": d["status"], "file": d["original_name"],
                          "path": d["path"], "number": d["number"]} for d in st["docs"] if d["id"] in seen}
        return {"issues": found, "docs": docs, "conventions": st["conventions"], "codes": st["codes"],
                "processes": I18N.localize(st["processes"], keys=frozenset({"name"}))}

    # ---------------------------------------------------------------- folders (ADR-0049)

    @app.get("/api/docs/folders")
    def folders(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        return {"folders": [_iso(r) for r in FO.listing(c)]}

    @app.post("/api/docs/folders")
    async def point_at(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """Point at a folder: its record, and the number formats its file names show that are not set yet."""
        need(u, "documents:edit")
        return pointed(c, u["email"], await body(request))

    def pointed(c, who: str, d) -> dict:
        names = d.get("names") if isinstance(d, dict) else None
        if not isinstance(names, list) or len(names) > FO.MAX_FILES or not all(isinstance(n, str) for n in names):
            raise HTTPException(400, say("send the names of the files in the folder"))
        row = run(lambda: FO.point_at(c, who, str(d.get("name") or "")))
        have = LIB.number_formats(c)
        shapes = {r["shape"] for r in have}
        return {"folder": _iso(row), "formats": have, "controlled": sorted(LIB.controlled(c)),
                "suggestions": [s for s in FO.suggest(names) if s["shape"] not in shapes]}

    @app.post("/api/docs/folders/{fid}/compare")
    async def compare(fid: int, request: Request, background: BackgroundTasks, u=Depends(user_dep),
                      c=Depends(conn_dep)):
        """What the library has not seen: the browser sends each file's path, size and SHA-256, and then only those."""
        need(u, "documents:edit")
        return compared(c, u["email"], fid, await body(request), background)

    def compared(c, who: str, fid: int, d, background: BackgroundTasks) -> dict:
        for i in run(lambda: FO.unfinished(c, ident(fid))):          # sending broke off earlier
            background.add_task(extract_job, i)
        return run(lambda: FO.compare(c, who, ident(fid), d.get("files") if isinstance(d, dict) else None,
                                      d.get("left_out") if isinstance(d, dict) else None,
                                      unread=d.get("unread") if isinstance(d, dict) else None))

    # ---------------------------------------------------------------- a computer that sends a folder (ADR-0056)

    async def sent(request: Request, c, fn):
        """A call with a documents:send token: checked, run and logged. It can do these three things and no more."""
        auth, path = request.headers.get("authorization", ""), request.url.path
        tok = IG.authenticate(c, auth[7:].strip() if auth[:7].lower() == "bearer " else None)
        status = 200
        try:
            if tok is None:
                raise HTTPException(401, say("a valid access token is needed (Authorization: Bearer wqo_...)"))
            if "documents:send" not in tok["scopes"]:
                raise HTTPException(403, say("this token may not: {scope}",
                                             scope=I18N.label(IG.SCOPES["documents:send"])))
            return await fn(f"computer: {tok['name']}")
        except HTTPException as exc:
            status = exc.status_code
            raise
        except Exception:
            status = 500
            raise
        finally:
            IG.called(c, tok["id"] if tok else None, request.method, path, status)

    @app.post("/api/integration/v1/documents/folders")
    async def machine_folder(request: Request, c=Depends(conn_dep)):
        """The folder's record. Number formats its names show and the company has not set are taken when sure."""
        async def go(who):
            v = pointed(c, who, await body(request))
            new = [{k: x[k] for k in ("shape", "version", "doc_type")} for x in v["suggestions"] if x["sure"]]
            if new:
                run(lambda: LIB.set_number_formats(c, who, [*v["formats"], *new]))
            return {"folder": v["folder"], "formats_added": new}
        return await sent(request, c, go)

    @app.post("/api/integration/v1/documents/folders/{fid}/compare")
    async def machine_compare(fid: int, request: Request, background: BackgroundTasks, c=Depends(conn_dep)):
        async def go(who):
            return compared(c, who, fid, await body(request), background)
        return await sent(request, c, go)

    @app.post("/api/integration/v1/documents/files")
    async def machine_files(request: Request, background: BackgroundTasks, c=Depends(conn_dep)):
        """Files as on the page (``folder_id``, ``more``, ``import_id``). Nothing is confirmed: a person does that."""
        async def go(who):
            return await take_in_files(request, background, who, c, always="propose")
        return await sent(request, c, go)

    @app.get("/api/docs/number-formats")
    def get_number_formats(u=Depends(user_dep), c=Depends(conn_dep)):
        """The shapes of the company's own document numbers (ADR-0045)."""
        need(u, "documents:view")
        return {"formats": LIB.number_formats(c)}

    @app.put("/api/docs/number-formats")
    async def put_number_formats(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:edit")
        d = await body(request)
        return {"formats": run(lambda: LIB.set_number_formats(c, u["email"], d.get("formats")))}

    @app.put("/api/docs/numbering/{doc_type}")
    async def set_numbering(doc_type: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:edit")
        d = await body(request)
        return _iso(run(lambda: LIB.set_rule(c, u["email"], doc_type, str(d.get("template", "")),
                                             d.get("digits"))))

    @app.delete("/api/docs/numbering/{doc_type}")
    def clear_numbering(doc_type: str, u=Depends(user_dep), c=Depends(conn_dep)):
        """Back to the convention learned from the company's own numbers."""
        need(u, "documents:edit")
        LIB.clear_rule(c, doc_type)
        return {"ok": True}

    @app.get("/api/docs")
    def documents(*, status: str = "library", process: str = "", type: str = "", q: str = "",
                  import_id: int | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        rows = LIB.listing(c, status=status, process=process, doc_type=type, q=q, import_id=import_id)
        return [_iso(r) | {"batch_ok": K.batch_ok(r)} for r in ACC.shown(c, u, rows, q)]

    @app.post("/api/docs/confirm-batch")
    async def confirm_batch(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:edit")
        ids = [int(i) for i in (await body(request)).get("ids", [])]
        return LIB.confirm_batch(c, u["email"], ids)

    def doc_view(c, doc: dict) -> dict:
        body_ = LIB.text(c, doc["id"])
        family = []
        if doc["number"]:
            family = c.execute("select id, number, title, revision, status, effective_date, approved_at from documents "
                               "where number = %s and status <> 'rejected' order by id", (doc["number"],)).fetchall()
        imp = c.execute("select id, label, created_by, created_at from doc_imports where id = %s",
                        (doc["import_id"],)).fetchone()
        same = c.execute("select id, original_name, path, status from documents where sha256 = %s and id <> %s "
                         "order by id", (doc["sha256"], doc["id"])).fetchall()
        nxt = CTL.next_review(c, doc)
        return _iso(doc) | {
            "text": body_[:TEXT_SHOWN], "text_more": max(0, len(body_) - TEXT_SHOWN),
            "history": LIB.history(c, doc["id"]), "signatures": Q.signatures(c, "document", doc["id"]),
            "revisions": [_iso(r) for r in family], "import": _iso(imp) if imp else None,
            "same_file": same, "batch_ok": K.batch_ok(doc),
            "controlled": doc["copy_for"] is None and doc["doc_type"] in LIB.controlled(c),
            "adoption": AD.of(c, doc["adoption"]), "approval": AP.view(c, doc, OA.today(company()[0])),
            "request": RQ.of_revision(c, doc["id"]), "requests": RQ.of_document(c, doc["id"]),
            "request_required": LIB.request_required(c),
            "involved": sorted(LIB.involved(c, doc)),
            "process_name": LIB.process_names(c).get(doc["process"] or "", None),
            "suggest": LIB.suggestions(c, doc),
            "next_review": nxt.isoformat() if nxt else None,
            "review_overdue": bool(nxt and nxt < OA.today(company()[0])),
            "reviews": CTL.reviews(c, doc["id"]), "review_outcomes": CTL.OUTCOMES,
            "review_why": CTL.WHY,
            "training": CTL.training(c, document_id=doc["id"], today=OA.today(company()[0])),
            "readers_now": CTL.readers(c, doc["trainees"]), "reads_first": CTL.reads_first(c, doc),
            "roles": sorted(P.ROLE_PERMISSIONS), "people": [r["email"] for r in c.execute(
                "select email from users where active order by email")]}

    def opener(doc_id: int, u=Depends(user_dep), c=Depends(conn_dep)):
        """The person, once it is clear that they may open this document (ADR-0055)."""
        if not ACC.may_open(c, u, run(lambda: LIB.get(c, doc_id))):
            raise HTTPException(403, say("only some people open this document; ask Quality if you need it"))
        return u

    @app.get("/api/docs/{doc_id}")
    def document(doc_id: int, u=Depends(opener), c=Depends(conn_dep)):
        need(u, "documents:view")
        return run(lambda: doc_view(c, LIB.get(c, doc_id))) | {"may_release": P.allows(u["roles"], "qms:configure")}

    @app.get("/api/docs/{doc_id}/file")
    def file(doc_id: int, inline: bool = False, standard: bool = False, u=Depends(opener), c=Depends(conn_dep)):
        """The original file; ``standard=1`` names the download "<number> <title> Rev <rev>.<ext>"."""
        need(u, "documents:view")
        doc = run(lambda: LIB.get(c, doc_id))
        p = F.path(doc["sha256"])
        if not p.exists():
            raise HTTPException(410, say("the stored file is missing; restore it from a backup"))
        show = inline and (doc["mime"] in ("application/pdf", "text/plain") or doc["mime"].startswith("image/"))
        name = (CK.standard_name(doc) if standard else None) or doc["original_name"]
        return FileResponse(p, media_type=doc["mime"], filename=name,
                            content_disposition_type="inline" if show else "attachment",
                            headers={"x-content-type-options": "nosniff", "cache-control": "private, no-cache"})

    @app.post("/api/docs/{doc_id}/confirm")
    async def confirm(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        need(u, "documents:edit")
        d = await body(request)
        return doc_view(c, run(lambda: LIB.confirm(c, u["email"], doc_id, d.get("fields") or {})))

    @app.post("/api/docs/{doc_id}/reject")
    async def reject(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        need(u, "documents:edit")
        d = await body(request)
        return doc_view(c, run(lambda: LIB.reject(c, u["email"], doc_id, str(d.get("reason", "")))))

    @app.post("/api/docs/{doc_id}/edit")
    async def edit(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        need(u, "documents:edit")
        d = await body(request)
        return doc_view(c, run(lambda: LIB.edit(c, u["email"], doc_id, d.get("fields") or {})))

    @app.post("/api/docs/{doc_id}/submit")
    async def submit(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        """Send for approval; with several signatures (ADR-0047) the body names who signs."""
        need(u, "documents:edit")
        d = await body(request)
        if isinstance(d, dict) and LIB.several(c):
            return doc_view(c, run(lambda: AP.submit(c, u["email"], doc_id, d, OA.today(company()[0]))))
        return doc_view(c, run(lambda: LIB.submit(c, u["email"], doc_id)))

    @app.post("/api/docs/{doc_id}/send-back")
    async def send_back(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        need(u, "documents:view")
        d = await body(request)
        if not P.allows(u["roles"], "documents:edit"):               # someone only asked to sign
            return doc_view(c, run(lambda: AP.send_back(c, u["email"], doc_id, str(d.get("reason", "")))))
        return doc_view(c, run(lambda: LIB.send_back(c, u["email"], doc_id, str(d.get("reason", "")))))

    def rechecked(c, u) -> None:
        """A document came into effect or went out of it: the quality system is checked again (ADR-0016)."""
        from wqops.hub.system import qms as QMS  # noqa: PLC0415

        m = company()[0]
        QMS.evaluate_changed(c, OA.today(m), u["email"], m["company"]["timezone"] if m else "UTC")

    def day(d: dict, key: str) -> dt.date | None:
        try:
            return dt.date.fromisoformat(str(d[key])[:10]) if d.get(key) else None
        except ValueError as exc:
            raise HTTPException(400, say("{key} is a date like 2026-11-02", key=key)) from exc

    @app.post("/api/docs/{doc_id}/sign")
    async def sign(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        """One of the signatures a document needs (ADR-0047): open to the people named, whatever their role."""
        need(u, "documents:view")
        d = await body(request)
        row = run(lambda: AP.sign(c, u, doc_id, str(d.get("password", "")), today=OA.today(company()[0]),
                                  effective_on=day(d, "effective_on")))
        if row["status"] != "in_review":
            rechecked(c, u)
        return doc_view(c, row)

    @app.post("/api/docs/{doc_id}/approve")
    async def approve(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        need(u, "documents:edit")
        d = await body(request)
        today, on = OA.today(company()[0]), day(d, "effective_on")
        out = doc_view(c, run(lambda: LIB.approve(c, u, doc_id, str(d.get("password", "")), today, on)))
        rechecked(c, u)
        return out

    @app.post("/api/docs/{doc_id}/release")
    async def release(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        """A revision waiting for its readers: a later day, or signed in effect now (ADR-0052)."""
        need(u, "qms:configure")
        d = await body(request)
        row = run(lambda: LIB.release(c, u, doc_id, reason=str(d.get("reason") or ""), today=today_(),
                                      password=str(d.get("password") or ""), effective_on=day(d, "effective_on")))
        rechecked(c, u)
        return doc_view(c, row) | {"may_release": True}

    @app.post("/api/docs/{doc_id}/archive")
    async def archive(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        """Keep an older revision found among the imported files as obsolete."""
        need(u, "documents:edit")
        d = await body(request)
        out = doc_view(c, run(lambda: LIB.archive(c, u["email"], doc_id, str(d.get("reason", "")))))
        rechecked(c, u)
        return out

    @app.post("/api/docs/{doc_id}/obsolete")
    async def make_obsolete(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        need(u, "documents:edit")
        d = await body(request)
        out = doc_view(c, run(lambda: LIB.obsolete(c, u["email"], doc_id, str(d.get("reason", "")))))
        rechecked(c, u)
        return out

    @app.post("/api/docs/{doc_id}/revision", status_code=201)
    async def revision(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        need(u, "documents:edit")
        form = await request.form()
        up = form.get("file")
        if not isinstance(up, UploadFile):
            raise HTTPException(400, say("choose the file of the new revision"))
        data = await up.read(F.MAX_BYTES + 1)
        return doc_view(c, run(lambda: LIB.new_revision(c, u["email"], doc_id, name=up.filename or "file", data=data,
                                                                 revision=str(form.get("revision") or ""))))

    # ---------------------------------------------------------------- document control and reading (17d)

    def today_() -> dt.date:
        return OA.today(company()[0])

    def ident(v: int) -> int:
        if not 0 < v < 2**63:
            raise HTTPException(404, say("not found"))
        return v

    @app.put("/api/docs/{doc_id}/readers")
    async def set_readers(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        """Who must read the document, and whether this revision needs it."""
        need(u, "documents:edit")
        d = await body(request)
        if not isinstance(d, dict):
            raise HTTPException(400, say("send the readers"))
        doc = run(lambda: CTL.set_training(c, u["email"], ident(doc_id), d.get("trainees"),
                                           d.get("needs_training", False), today=today_()))
        return doc_view(c, doc)

    @app.post("/api/docs/{doc_id}/reviews", status_code=201)
    async def record_review(doc_id: int, request: Request, u=Depends(opener), c=Depends(conn_dep)):
        need(u, "documents:edit")
        d = await body(request)
        rev = d.get("revision_id")
        if rev is not None and (type(rev) is not int or not 0 < rev < 2**63):
            raise HTTPException(400, say("revision_id is a document number"))
        run(lambda: CTL.record_review(c, u["email"], ident(doc_id), str(d.get("outcome") or ""),
                                      str(d.get("note") or ""), today=today_(), revision_id=rev,
                                      next_due=d.get("next_due"), why=str(d.get("why") or "periodic"),
                                      reference=str(d.get("reference") or "")))
        return doc_view(c, LIB.get(c, doc_id))

    @app.post("/api/doc-reviews/{rid}/{how}")
    async def decide_review(rid: int, how: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        if how not in ("approve", "send-back"):
            raise HTTPException(404, say("not found"))
        d = await body(request)
        r = run(lambda: CTL.decide_review(c, u, ident(rid), how == "approve", password=str(d.get("password") or ""),
                                          note=str(d.get("note") or "")))
        return doc_view(c, LIB.get(c, r["document_id"]))

    @app.get("/api/doc-control")
    def control(u=Depends(user_dep), c=Depends(conn_dep)):
        """Reviews due, reading by everyone, my reading, and the settings per document type."""
        need(u, "documents:view")
        LIB.take_effect_due(c, today_())
        return {"reviews": CTL.review_list(c, today_()), "training": CTL.training(c, today=today_()),
                "mine": CTL.training(c, email=u["email"], today=today_()),
                "types": CTL.type_settings(c),
                "doc_types": K.type_names(), "controlled": sorted(LIB.controlled(c)),
                "may_control": sorted(K.MAY_CONTROL), "can_configure": P.allows(u["roles"], "qms:configure")}

    # ---------------------------------------------------------------- who signs documents (ADR-0047)

    def signing_view(c, u) -> dict:
        s = AP.settings(c, today_())
        return {"several": s["several"], "signers": s["signers"],
                "can_configure": P.allows(u["roles"], "qms:configure"),
                "people": [r["email"] for r in c.execute("select email from users where active order by email")],
                **{k: [_iso(r) for r in s[k]] for k in ("entries", "changes")}}

    @app.get("/api/doc-signing")
    def signing(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        return signing_view(c, u)

    @app.post("/api/doc-signing/rule")
    async def signing_rule(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        if not isinstance(d, dict) or type(d.get("several")) is not bool:
            raise HTTPException(400, say("several is yes or no"))
        run(lambda: AP.set_rule(c, u["email"], d["several"], str(d.get("reason") or ""), today_()))
        return signing_view(c, u)

    @app.post("/api/doc-signing/signers", status_code=201)
    async def signing_add(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        run(lambda: AP.add_signer(c, u["email"], str(d.get("email") or ""), str(d.get("role") or ""),
                                  str(d.get("evidence") or ""), valid_until=day(d, "valid_until"), today=today_()))
        return signing_view(c, u)

    @app.post("/api/doc-signing/signers/{sid}/end")
    def signing_end(sid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        run(lambda: AP.end_signer(c, u["email"], ident(sid), today_()))
        return signing_view(c, u)

    # ---------------------------------------------------------------- document change requests (ADR-0048)

    def configurers(c) -> list[str]:
        return [r["email"] for r in c.execute("select email, roles from users where active order by email")
                if P.allows(r["roles"], "qms:configure")]

    def request_view(c, rid: int) -> dict:
        v = RQ.view(c, rid, configurers(c), today_())
        return _iso(v) | {"items": [_iso(i) for i in v["items"]]}

    @app.get("/api/doc-requests")
    def requests(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        return {"required": LIB.request_required(c), "can_configure": P.allows(u["roles"], "qms:configure"),
                "can_edit": P.allows(u["roles"], "documents:edit"), "rows": [_iso(r) for r in RQ.listing(c)],
                "changes": c.execute("select id, name, title, status from changes where status not in ('cancelled') "
                                     "order by id desc limit 300").fetchall()}

    @app.post("/api/doc-requests/rule")
    async def request_rule(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        if not isinstance(d, dict) or type(d.get("required")) is not bool:
            raise HTTPException(400, say("required is yes or no"))
        run(lambda: RQ.set_rule(c, u["email"], d["required"], str(d.get("reason") or "")))
        return {"required": LIB.request_required(c)}

    @app.post("/api/doc-requests", status_code=201)
    async def request_new(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:edit")
        d = await body(request)
        return request_view(c, run(lambda: RQ.save(c, u["email"], None, d))["id"])

    @app.get("/api/doc-requests/{rid}")
    def request_one(rid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        return run(lambda: request_view(c, ident(rid)))

    @app.put("/api/doc-requests/{rid}")
    async def request_save(rid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:edit")
        d = await body(request)
        run(lambda: RQ.save(c, u["email"], ident(rid), d))
        return request_view(c, rid)

    @app.post("/api/doc-requests/{rid}/{how}")
    async def request_step(rid: int, how: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """submit, approve (signed), send-back, cancel or close."""
        need(u, "qms:configure" if how == "close" else "documents:view")
        d = await body(request)
        note, who = str(d.get("note") or ""), configurers(c)
        steps = {"submit": lambda: RQ.submit(c, u["email"], ident(rid)),
                 "approve": lambda: RQ.approve(c, u, ident(rid), str(d.get("password") or ""), configurers=who,
                                               today=today_()),
                 "send-back": lambda: RQ.send_back(c, u["email"], ident(rid), note, configurers=who, today=today_()),
                 "cancel": lambda: RQ.cancel(c, u["email"], ident(rid), note, configurers=who),
                 "close": lambda: RQ.close(c, u["email"], ident(rid))}
        if how not in steps:
            raise HTTPException(404, say("not found"))
        run(steps[how])
        return request_view(c, rid)

    # ---------------------------------------------------------------- documents already in force (ADR-0046)

    def in_force_view(c, u) -> dict:
        s = AD.state(c, u["email"], today_())
        return {"open": s["open"], "can_sign": P.allows(u["roles"], "qms:configure"),
                **{k: [_iso(r) for r in s[k]] for k in ("rows", "past", "door")}}

    @app.get("/api/docs-in-force")
    def in_force(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        return in_force_view(c, u)

    @app.post("/api/docs-in-force", status_code=201)
    async def take_in(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        ids = d.get("ids") if isinstance(d, dict) else None
        if not isinstance(ids, list) or not all(type(i) is int and 0 < i < 2**63 for i in ids):
            raise HTTPException(400, say("send the documents to take in"))
        run(lambda: AD.adopt(c, u, ids, basis=str(d.get("basis") or ""), accepted=str(d.get("accepted") or ""),
                             password=str(d.get("password") or ""), today=today_(), alone=str(d.get("alone") or "")))
        rechecked(c, u)
        return in_force_view(c, u)

    @app.post("/api/docs-in-force/door")
    async def door(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        if not isinstance(d, dict) or type(d.get("open")) is not bool:
            raise HTTPException(400, say("open is yes or no"))
        run(lambda: AD.set_door(c, u["email"], d["open"], str(d.get("reason") or "")))
        return in_force_view(c, u)

    def access_view(c, u) -> dict:
        return {"rules": [_iso(r) for r in ACC.rules(c, every=True)], "roles": sorted(P.ROLE_PERMISSIONS),
                "people": [r["email"] for r in c.execute("select email from users where active order by email")],
                "can_configure": P.allows(u["roles"], "qms:configure")}

    @app.get("/api/doc-access")
    def access(u=Depends(user_dep), c=Depends(conn_dep)):
        """Which documents only some people open (ADR-0055)."""
        need(u, "documents:view")
        return access_view(c, u)

    @app.post("/api/doc-access", status_code=201)
    async def access_add(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        run(lambda: ACC.add(c, u["email"], d if isinstance(d, dict) else {}))
        return access_view(c, u)

    @app.post("/api/doc-access/{rid}/end")
    async def access_end(rid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        run(lambda: ACC.end(c, u["email"], ident(rid), str(d.get("reason") or "")))
        return access_view(c, u)

    @app.get("/api/doc-sets")
    def doc_sets(q: str = "", u=Depends(user_dep), c=Depends(conn_dep)):
        """Specifications by product (ADR-0053), found by item number, name or supplier."""
        need(u, "documents:view")
        rows = SETS.sets(c)
        return {"sets": SETS.of_item(rows, q) if q.strip() else rows, "shape": SETS.shape(c),
                "can_configure": P.allows(u["roles"], "qms:configure")}

    @app.post("/api/doc-sets/shape")
    async def doc_sets_shape(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        return {"shape": run(lambda: SETS.set_shape(c, u["email"], str(d.get("shape") or "")))}

    @app.get("/api/training-matrix")
    def training_matrix(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        return TM.matrix(c, today_())

    @app.get("/api/training-matrix.xlsx")
    def training_workbook(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "documents:view")
        return Response(TM.workbook(TM.matrix(c, today_())),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="training-matrix-{today_()}.xlsx"'})

    @app.get("/api/doc-lists/{what}.xlsx")
    def doc_lists(what: str, u=Depends(user_dep), c=Depends(conn_dep)):
        """The master list and the review log as workbooks (ADR-0057)."""
        need(u, "documents:view")
        make = {"master-list": DL.master_book, "review-log": DL.review_book}.get(what)
        if make is None:
            raise HTTPException(404, say("not found"))
        name = ((company()[0] or {}).get("company") or {}).get("name", "")
        return Response(make(c, name, today_()),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{DL.file_name(what, today_())}"'})

    @app.post("/api/training-matrix/import")
    async def training_import(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        """A workbook with who must read what and earlier readings: what it would change, or (``apply``) taken over."""
        need(u, "qms:configure")
        async with request.form(max_files=1) as form:
            f = form.get("file")
            if not isinstance(f, UploadFile):
                raise HTTPException(400, say("choose a file"))
            data, name, go = await f.read(F.MAX_BYTES + 1), f.filename or "matrix.xlsx", form.get("apply") == "1"
        if len(data) > F.MAX_BYTES:
            raise HTTPException(413, say("too large"))
        p = run(lambda: TM.plan(c, TM.read_workbook(data), today_()))
        return TM.summary(p) | (TM.apply(c, u["email"], p, name[:120], today_()) if go else {})

    @app.get("/api/my-reading")
    def mine(u=Depends(user_dep), c=Depends(conn_dep)):
        """What I must read: open to everyone signed in."""
        LIB.take_effect_due(c, today_())
        return CTL.training(c, email=u["email"], today=today_())

    @app.post("/api/my-reading/{tid}/acknowledge")
    async def acknowledge(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        run(lambda: CTL.acknowledge(c, u, ident(tid), str(d.get("password") or "")))
        return CTL.training(c, email=u["email"], today=today_())

    @app.post("/api/doc-training/{tid}/waive")
    async def waive(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        d = await body(request)
        run(lambda: CTL.waive(c, u["email"], ident(tid), str(d.get("reason") or "")))
        return CTL.training(c, today=today_())

    @app.post("/api/doc-types/{doc_type}")
    async def set_type(doc_type: str, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "qms:configure")
        if doc_type not in K.TYPES:
            raise HTTPException(404, say("no such document type"))
        d = await body(request)
        return run(lambda: CTL.set_type(c, u["email"], doc_type, d.get("review_months"),
                                        d.get("training_days", 30), d.get("controlled"),
                                        read_first=d.get("read_first")))
