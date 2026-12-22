"""The office forms in one step (ADR-0051): the ready-made form types a company ticks are added unchanged and enabled
with one signature, and one person is named who approves where no department head, manager or role is set.

The ready-made types come with the software, so nobody in the company edited them; the person who signs is the one
who looked at them (ADR-0040 keeps: someone who edited a form type does not enable it). Plain code: no AI, no network.
"""

from __future__ import annotations

from psycopg.types.json import Json

from wqops.hub.forms import engine as E
from wqops.hub.forms import service as S
from wqops.hub.forms import templates as TPL
from wqops.hub.quality import records as Q
from wqops.i18n import say

MAKER = "WenQuest Ops"                       # who drafted an unchanged ready-made type
SELDOM = {"en": {"seal_use", "cash_advance", "document_borrow"}, "zh": set()}      # not ticked at first


def state(conn, lang: str, org: dict) -> dict:
    have = {r["code"]: r["status"] for r in conn.execute(
        "select distinct on (code) code, status from form_types where status in ('draft', 'enabled') "
        "order by code, (status = 'enabled') desc")}
    return {"templates": [t | {"status": have.get(t["code"]), "usual": t["code"] not in SELDOM.get(lang, set())}
                          for t in TPL.listing(lang)],
            "approvers": S.fallback(conn),
            "people": [{"email": e, "name": p.get("name") or e, "roles": p["roles"]}
                       for e, p in sorted(org["people"].items(), key=lambda x: x[1].get("name") or x[0])
                       if p.get("active", True)]}


def set_approvers(conn, by: str, approvers, org: dict) -> list[str]:
    if not isinstance(approvers, list) or not all(isinstance(a, str) for a in approvers):
        raise S.FormError(say("name the person who approves when nobody else is set"))
    who = list(dict.fromkeys(a.strip().lower() for a in approvers if a.strip()))[:2]
    if len(who) < 2:                                                 # no one approves their own form
        raise S.FormError(say("name two people: the second one approves the first one's own forms"))
    for a in who:
        if not org["people"].get(a, {}).get("active"):
            raise S.FormError(say("no active person with email {email}", email=a))
    conn.execute("insert into form_settings (approvers, set_by) values (%s, %s) on conflict (only_one) do update set "
                 "approvers = excluded.approvers, set_by = excluded.set_by, set_at = now()", (who, by))
    S.log(conn, by, "approvers set", ", ".join(who))
    return who


def enable(conn, user: dict, d: dict, *, lang: str, org: dict, roles: set[str]) -> dict:
    """Name the approvers, add the ticked types unchanged and enable them: all of it, or nothing."""
    codes = d.get("codes") or []
    known = {t["code"] for t in TPL.listing(lang)}
    if not isinstance(codes, list) or not codes or not set(map(str, codes)) <= known:
        raise S.FormError(say("tick one or more of the ready-made forms"))
    Q.check_signer(conn, user, str(d.get("password") or ""))
    done = []
    with conn.transaction():
        set_approvers(conn, user["email"], d.get("approvers"), org)
        taken = {r["code"] for r in conn.execute("select code from form_types where status in ('draft', 'enabled')")}
        for code in dict.fromkeys(codes):
            if code in taken:                                        # a draft someone works on, or already in use
                continue
            cfg = TPL.config(code, lang)
            if errs := E.validate(cfg, roles):
                raise S.FormError(say("fix first: {list}", list="; ".join(errs)))
            v = conn.execute("select coalesce(max(version), 0) + 1 as v from form_types where code = %s",
                             (code,)).fetchone()["v"]
            t = conn.execute("insert into form_types (code, version, config, status, created_by, enabled_by, "
                             "enabled_at, fingerprint) values (%s, %s, %s, 'enabled', %s, %s, now(), %s) returning id",
                             (code, v, Json(cfg), MAKER, user["email"], E.fingerprint(cfg))).fetchone()
            Q._sign(conn, user, say("Form type enabled"), "form_type", t["id"], f"{code} v{v}")
            S.log(conn, user["email"], "form type enabled", say("ready-made, unchanged"), type_id=t["id"])
            done.append(code)
    return {"enabled": done}
