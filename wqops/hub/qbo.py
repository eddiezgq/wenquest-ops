"""QuickBooks Online client (ADR-0035): Intuit OAuth 2.0 and the accounting API, over httpx.

Configuration, from the environment only:

    WQO_QBO_CLIENT_ID / WQO_QBO_CLIENT_SECRET   the company's Intuit developer app
    WQO_QBO_ENV                                 sandbox (default) or production
    WQO_PUBLIC_URL                              for the redirect URI <WQO_PUBLIC_URL>/auth/quickbooks/callback

The tokens Intuit gives are stored in the hub's database encrypted with a key derived from the client secret, so the
database on its own does not open them; the refresh token is written back each time Intuit rotates it.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import os
import secrets
import urllib.parse

import httpx
from cryptography.fernet import Fernet, InvalidToken

from wqops.i18n import say

AUTHORIZE = "https://appcenter.intuit.com/connect/oauth2"
TOKEN = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"  # noqa: S105 - an address, not a password
REVOKE = "https://developer.api.intuit.com/v2/oauth2/tokens/revoke"
API = {"sandbox": "https://sandbox-quickbooks.api.intuit.com", "production": "https://quickbooks.api.intuit.com"}
SCOPE = "com.intuit.quickbooks.accounting"
MINOR = "75"
PAGE = 1000                                     # the most a query returns at once


class QboError(RuntimeError):
    pass


def settings(env=None) -> dict | None:
    env = os.environ if env is None else env
    cid, secret = env.get("WQO_QBO_CLIENT_ID", "").strip(), env.get("WQO_QBO_CLIENT_SECRET", "").strip()
    if not cid or not secret:
        return None
    which = (env.get("WQO_QBO_ENV") or "sandbox").strip().lower()
    if which not in API:
        raise QboError("WQO_QBO_ENV is sandbox or production")
    return {"client_id": cid, "secret": secret, "env": which,
            "redirect": f"{(env.get('WQO_PUBLIC_URL') or '').rstrip('/')}/auth/quickbooks/callback"}


def _fernet(cfg: dict) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"wqo-qbo:" + cfg["secret"].encode()).digest()))


def seal(cfg: dict, tokens: dict) -> str:
    return _fernet(cfg).encrypt(json.dumps(tokens).encode()).decode()


def unseal(cfg: dict, blob: str) -> dict:
    try:
        return json.loads(_fernet(cfg).decrypt(blob.encode()))
    except InvalidToken as exc:
        raise QboError(say("the QuickBooks connection cannot be opened with this app's secret; connect again")) from exc


def authorize_url(cfg: dict) -> tuple[str, str]:
    state = secrets.token_urlsafe(24)
    q = {"client_id": cfg["client_id"], "response_type": "code", "scope": SCOPE, "redirect_uri": cfg["redirect"],
         "state": state}
    return f"{AUTHORIZE}?{urllib.parse.urlencode(q)}", state


class Client:
    def __init__(self, cfg: dict, *, transport: httpx.BaseTransport | None = None):
        self.cfg = cfg
        self.http = httpx.Client(timeout=30, transport=transport)

    def _token(self, form: dict) -> dict:
        r = self.http.post(TOKEN, data=form, auth=(self.cfg["client_id"], self.cfg["secret"]),
                           headers={"accept": "application/json"})
        if r.status_code != 200:
            raise QboError(say("QuickBooks sign-in failed ({status}): {msg}", status=r.status_code,
                               msg=r.text[:200]))
        t = r.json()
        now = dt.datetime.now(dt.UTC)
        return {"access_token": t["access_token"], "refresh_token": t["refresh_token"],
                "access_expires": (now + dt.timedelta(seconds=int(t.get("expires_in", 3600)))).isoformat()}

    def exchange(self, code: str) -> dict:
        return self._token({"grant_type": "authorization_code", "code": code, "redirect_uri": self.cfg["redirect"]})

    def refresh(self, refresh_token: str) -> dict:
        return self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def revoke(self, refresh_token: str) -> None:
        self.http.post(REVOKE, json={"token": refresh_token}, auth=(self.cfg["client_id"], self.cfg["secret"]))

    def call(self, method: str, realm: str, access: str, path: str, *, params: dict | None = None,
             body: dict | None = None) -> dict:
        url = f"{API[self.cfg['env']]}/v3/company/{realm}/{path}"
        r = self.http.request(method, url, params={**(params or {}), "minorversion": MINOR}, json=body,
                              headers={"authorization": f"Bearer {access}", "accept": "application/json"})
        if r.status_code >= 400:
            try:
                errs = r.json().get("Fault", {}).get("Error", [])
                msg = "; ".join(f"{e.get('Message')}: {e.get('Detail')}" for e in errs) or r.text
            except ValueError:
                msg = r.text
            raise QboError(say("QuickBooks answered {status}: {msg}", status=r.status_code, msg=str(msg)[:300]))
        return r.json()

    def query_all(self, realm: str, access: str, entity: str, where: str = "") -> list[dict]:
        """Every record of an entity, page by page."""
        out, start = [], 1
        while True:
            # QuickBooks' own query language; entity and filter come from this code, never from a person
            q = f"select * from {entity}{(' where ' + where) if where else ''} startposition {start} maxresults {PAGE}"  # noqa: S608
            got = self.call("GET", realm, access, "query", params={"query": q}).get("QueryResponse", {}).get(entity) \
                or []
            out += got
            if len(got) < PAGE:
                return out
            start += PAGE
