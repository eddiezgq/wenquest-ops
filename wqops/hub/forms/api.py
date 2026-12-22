"""Form and approval endpoints, ADR-0040 step 40a. Everyone signed in may start forms and decide the tasks given to
them; drafting form types needs workflows:configure, and enabling one (signed) needs it too and not having edited it.
"""

from __future__ import annotations

import datetime as dt

from fastapi import Depends, FastAPI, HTTPException, Request

from wqops import company as C
from wqops import i18n as I18N
from wqops.hub import mailer as MAIL
from wqops.hub import notices as N
from wqops.hub import permissions as P
from wqops.hub.forms import center as CTR
from wqops.hub.forms import engine as E
from wqops.hub.forms import service as S
from wqops.hub.forms import setup as SU
from wqops.hub.ont import api as OA
from wqops.hub.quality import records as Q
from wqops.i18n import say


def mount(app: FastAPI, conn_dep, user_dep, company, model=None) -> None:  # noqa: PLR0915 - one route after another
    def need(u: dict, perm: str) -> None:
        if not P.allows(u["roles"], perm):
            raise HTTPException(403, say("your role does not allow: {PERMISSIONS}",
                                         PERMISSIONS=I18N.label(P.PERMISSIONS[perm])))

    def run(fn):
        try:
            return fn()
        except (S.FormError, E.RouteError, Q.QualityError) as exc:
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

    def org(c) -> dict:
        return S.org(c, company()[0])

    def today():
        return OA.today(company()[0])

    def doc_page(c, u, did: int) -> dict:
        v = run(lambda: S.view(c, did))
        mine = [t for t in v["tasks"] if t["assignee"] == u["email"] and t["state"] == "open"]
        if v["applicant"] != u["email"] and not any(t["assignee"] == u["email"] for t in v["tasks"]) \
                and not P.allows(u["roles"], "workflows:configure"):
            raise HTTPException(403, say("this form is not yours to see"))
        return v | {"my_tasks": mine, "me": u["email"],
                    "people": sorted(e for e, p in org(c)["people"].items() if p.get("active", True))}

    @app.get("/api/forms")
    def home(u=Depends(user_dep), c=Depends(conn_dep)):
        return {"types": S.types(c), **S.mine(c, u["email"]),
                "can_configure": P.allows(u["roles"], "workflows:configure"),
                "can_ai": P.allows(u["roles"], "ai:use") and bool(model and model.configured())}

    @app.get("/api/forms/types/{tid}")
    def type_one(tid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        t = run(lambda: S.type_get(c, tid))
        return S._iso(t) | {"problems": E.validate(t["config"], set(C.ROLES)), "me": u["email"],
                            "can_configure": P.allows(u["roles"], "workflows:configure")}

    @app.post("/api/forms/types", status_code=201)
    async def type_new(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "workflows:configure")
        d = await body(request)
        return {"id": run(lambda: S.type_create(c, u["email"], d.get("config") or {}))["id"]}

    @app.patch("/api/forms/types/{tid}")
    async def type_change(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "workflows:configure")
        d = await body(request)
        run(lambda: S.type_update(c, u["email"], tid, d.get("config") or {}))
        return type_one(tid, u, c)

    @app.post("/api/forms/types/{tid}/enable")
    async def type_enable(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "workflows:configure")
        d = await body(request)
        run(lambda: S.type_enable(c, u, tid, str(d.get("password") or ""), set(C.ROLES)))
        return type_one(tid, u, c)

    @app.post("/api/forms/docs", status_code=201)
    async def doc_new(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        return {"id": run(lambda: S.start(c, u["email"], str(d.get("code") or ""), d.get("values")))["id"]}

    @app.get("/api/forms/docs/{did}")
    def doc_one(did: int, u=Depends(user_dep), c=Depends(conn_dep)):
        return doc_page(c, u, did)

    @app.patch("/api/forms/docs/{did}")
    async def doc_save(did: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        run(lambda: S.save(c, u["email"], did, d.get("values") or {}))
        return doc_page(c, u, did)

    @app.post("/api/forms/docs/{did}/submit")
    def doc_submit(did: int, u=Depends(user_dep), c=Depends(conn_dep)):
        run(lambda: S.submit(c, u["email"], did, org(c), today=today()))
        return doc_page(c, u, did)

    @app.post("/api/forms/docs/{did}/withdraw")
    async def doc_withdraw(did: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        run(lambda: S.withdraw(c, u["email"], did, str(d.get("note") or "")))
        return doc_page(c, u, did)

    def task_doc(c, tid: int) -> int:
        r = c.execute("select doc_id from form_tasks where id = %s", (tid,)).fetchone()
        if r is None:
            raise HTTPException(404, say("not found"))
        return r["doc_id"]

    @app.post("/api/forms/tasks/{tid}/decide")
    async def decide(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        run(lambda: S.decide(c, u, tid, str(d.get("action") or ""), note=str(d.get("note") or ""),
                             password=str(d.get("password") or ""), back_to=d.get("back_to") or None,
                             today=today()))
        return doc_page(c, u, task_doc(c, tid))

    @app.post("/api/forms/tasks/{tid}/transfer")
    async def transfer(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        did = task_doc(c, tid)
        run(lambda: S.transfer(c, u["email"], tid, str(d.get("to") or ""), org(c), note=str(d.get("note") or "")))
        return {"ok": True, "doc_id": did}

    @app.post("/api/forms/tasks/{tid}/add")
    async def add(tid: int, request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        run(lambda: S.add_approver(c, u["email"], tid, d.get("people") or [], org(c), before=bool(d.get("before")),
                                   today=today()))
        return doc_page(c, u, task_doc(c, tid))

    @app.post("/api/forms/tasks/{tid}/read")
    def read(tid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        run(lambda: S.read(c, u["email"], tid))
        return {"ok": True}

    @app.post("/api/forms/delegations", status_code=201)
    async def delegation(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        r = run(lambda: S.delegate(c, u["email"], str(d.get("to") or ""), org(c),
                                   starts_on=str(d.get("starts_on") or ""), ends_on=str(d.get("ends_on") or "")))
        return S._iso(r)

    # ---------------------------------------------------------------- templates and follow-ups (40c)

    def language(asked: str | None = None) -> str:
        """The language the person works in, else the company's: labels of a template are made in it."""
        if asked in ("en", "zh"):
            return asked
        m = company()[0]
        return ((m or {}).get("company") or {}).get("language", "en")

    @app.get("/api/forms/templates")
    def templates(lang: str | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        from wqops.hub.forms import templates as TPL  # noqa: PLC0415

        need(u, "workflows:configure")
        have = {r["code"] for r in c.execute("select distinct code from form_types")}
        return {"templates": [t | {"added": t["code"] in have} for t in TPL.listing(language(lang))]}

    @app.post("/api/forms/templates/{code}", status_code=201)
    def from_template(code: str, lang: str | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "workflows:configure")
        return {"id": run(lambda: S.from_template(c, u["email"], code, language(lang)))["id"]}

    @app.get("/api/forms/setup")
    def setup_state(lang: str | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "workflows:configure")
        return SU.state(c, language(lang), org(c))

    @app.post("/api/forms/setup")
    async def setup(request: Request, lang: str | None = None, u=Depends(user_dep), c=Depends(conn_dep)):
        """The ready-made forms in one step, signed once (ADR-0051)."""
        need(u, "workflows:configure")
        d = await body(request)
        return run(lambda: SU.enable(c, u, d, lang=language(lang), org=org(c), roles=set(C.ROLES)))

    @app.post("/api/forms/approvers")
    async def approvers(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "workflows:configure")
        d = await body(request)
        return {"approvers": run(lambda: SU.set_approvers(c, u["email"], d.get("approvers"), org(c)))}

    @app.post("/api/forms/docs/{did}/after/{kind}")
    def follow(did: int, kind: str, u=Depends(user_dep), c=Depends(conn_dep)):
        from wqops.hub import drafts as D  # noqa: PLC0415

        try:
            out = run(lambda: S.follow(c, u, did, kind, org(c), today=today()))
        except (D.DraftError, D.NotAllowed) as exc:
            raise HTTPException(403 if isinstance(exc, D.NotAllowed) else 409, str(exc)) from exc
        return doc_page(c, u, did) | {"result": out}

    # ---------------------------------------------------------------- AI drafts and summaries (40d)

    def ai_run(fn):
        from wqops.hub.ai import agent as AG  # noqa: PLC0415
        from wqops.hub.ai import llm as L  # noqa: PLC0415
        from wqops.hub.forms import ai as FAI  # noqa: PLC0415

        try:
            return run(fn)
        except FAI.NoModel as exc:
            raise HTTPException(409, str(exc)) from exc
        except AG.DailyLimit as exc:
            raise HTTPException(429, str(exc)) from exc
        except L.LlmError as exc:
            raise HTTPException(502, str(exc)) from exc

    @app.post("/api/forms/ai-draft", status_code=201)
    async def ai_draft(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        from wqops.hub.forms import ai as FAI  # noqa: PLC0415

        need(u, "ai:use")
        d = await body(request)
        return ai_run(lambda: FAI.draft(c, u, str(d.get("code") or ""), str(d.get("text") or ""), org=org(c),
                                        model=model, today=today()))

    @app.post("/api/forms/docs/{did}/summary")
    def ai_summary(did: int, u=Depends(user_dep), c=Depends(conn_dep)):
        from wqops.hub.forms import ai as FAI  # noqa: PLC0415

        use = model if P.allows(u["roles"], "ai:use") else None
        return ai_run(lambda: FAI.summary(c, u, did, use, today=today()))

    # ---------------------------------------------------------------- to-do centre, monitoring, notices (40b)

    @app.get("/api/todo")
    def my_todo(u=Depends(user_dep), c=Depends(conn_dep)):
        return {"items": CTR.todo(c, u["email"], today()), **S.mine(c, u["email"]),
                "notices": N.mine(c, u["email"])}

    @app.get("/api/forms/monitor")
    def monitor(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "workflows:configure")
        return {"types": CTR.monitor(c, dt.datetime.now(dt.UTC))}

    @app.get("/api/notices")
    def notices(u=Depends(user_dep), c=Depends(conn_dep)):
        return N.mine(c, u["email"])

    @app.post("/api/notices/read")
    async def notices_read(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        ids = [int(x) for x in d.get("ids") or [] if str(x).isdigit()]
        N.mark_read(c, u["email"], ids or None)
        return N.mine(c, u["email"])

    @app.post("/api/notices/email-me")
    async def email_me(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        N.set_optout(c, u["email"], not bool(d.get("on", True)))
        return N.mine(c, u["email"])

    @app.get("/api/notices/settings")
    def notice_settings(u=Depends(user_dep), c=Depends(conn_dep)):
        need(u, "integrations:manage")
        cfg = MAIL.settings()
        return {"email_on": N.email_on(c), "server": f"{cfg['host']}:{cfg['port']}" if cfg else None,
                "log": N.mail_log(c), "can_change": "owner" in u["roles"]}

    @app.get("/api/notices/bots")
    def bots(u=Depends(user_dep), c=Depends(conn_dep)):
        from wqops.hub import bots as BOT  # noqa: PLC0415

        need(u, "integrations:manage")
        return {"bots": BOT.listing(c), "kinds": list(BOT.KINDS), "can_change": "owner" in u["roles"]}

    @app.post("/api/notices/bots", status_code=201)
    async def bot_new(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        from wqops.hub import bots as BOT  # noqa: PLC0415

        d = await body(request)
        try:
            run(lambda: BOT.register(c, u, name=str(d.get("name") or ""), kind=str(d.get("kind") or ""),
                                     url=str(d.get("url") or ""), kinds=d.get("kinds") or []))
        except BOT.BotError as exc:
            raise HTTPException(422, str(exc)) from exc
        return bots(u, c)

    @app.post("/api/notices/bots/{bid}/revoke")
    def bot_revoke(bid: int, u=Depends(user_dep), c=Depends(conn_dep)):
        from wqops.hub import bots as BOT  # noqa: PLC0415

        run(lambda: BOT.revoke(c, u, bid))
        return bots(u, c)

    @app.post("/api/notices/settings")
    async def notice_settings_change(request: Request, u=Depends(user_dep), c=Depends(conn_dep)):
        d = await body(request)
        run(lambda: N.set_email(c, u, bool(d.get("email_on"))))
        return notice_settings(u, c)
