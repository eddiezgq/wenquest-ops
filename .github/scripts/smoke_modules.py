"""After installing one package on its own (ADR-0039, issue #145), in a browser:

    python smoke_modules.py https://ops.localtest.me <owner email> <owner password> quality|erp

quality: the owner adds items on the Master data page, opens a nonconformance from the Quality page, then opens every
         page in the menu and every GET API the hub offers: no server error (5xx) anywhere.
erp:     the Quality pages are not in the menu; the dashboard, objects and master data (read only) open.
"""

from __future__ import annotations

import re
import sys

from playwright.sync_api import sync_playwright

BASE, OWNER, OWNER_PW, WHAT = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
NO_TOUR = "try { localStorage.setItem('wqo-tour-done', '1') } catch (e) {}"
failures: list[str] = []
server_errors: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        failures.append(what)


def main() -> int:  # noqa: PLR0915 - one flow, step by step
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        ctx = b.new_context(viewport={"width": 1280, "height": 800}, ignore_https_errors=True)
        ctx.add_init_script(NO_TOUR)
        p = ctx.new_page()
        errors: list[str] = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.on("response", lambda r: server_errors.append(f"{r.status} {r.url}") if r.status >= 500 else None)
        p.goto(f"{BASE}/login")
        p.fill("#email", OWNER)
        p.fill("#password", OWNER_PW)
        p.click("button[type=submit]")
        p.wait_for_url(f"{BASE}/", timeout=60_000)
        p.wait_for_selector('nav[aria-label="Main"]', timeout=60_000)
        ws = p.request.get(f"{BASE}/api/workspace").json()
        nav = p.locator('nav[aria-label="Main"] a').all_inner_texts()
        print("installed:", ws.get("installed"), "menu:", nav)

        if WHAT == "quality":
            check(ws.get("installed") == ["plm", "quality"] and not ws.get("erp_url"), "workspace: quality on its own")
            check("Quality" in nav and "ERPNext" not in nav and "Master data" in nav, "menu: Quality, no ERPNext")
            # master data kept here
            p.goto(f"{BASE}/masterdata")
            p.wait_for_selector("form[data-help=masterdata-form]", timeout=30_000)
            p.fill("form[data-help=masterdata-form] input >> nth=0", "BOLT-M8")
            p.fill("form[data-help=masterdata-form] input >> nth=1", "Hex bolt M8")
            p.get_by_role("button", name="Add", exact=True).click()
            p.wait_for_selector("text=1 added", timeout=30_000)
            p.locator("summary", has_text="Paste many").click()
            p.fill("textarea", "NUT-M8,Hex nut M8,pcs\nWASHER-8\tFlat washer 8")
            p.get_by_role("button", name=re.compile(r"Add 2 records")).click()
            p.wait_for_selector("text=2 added", timeout=30_000)
            rows = p.request.get(f"{BASE}/api/masterdata/item").json()["rows"]
            check({r["code"] for r in rows} == {"BOLT-M8", "NUT-M8", "WASHER-8"}, f"master data: 3 items ({rows})")
            # a nonconformance from the Quality page
            p.goto(f"{BASE}/quality")
            p.wait_for_selector("h1", timeout=30_000)
            p.get_by_role("button", name="New nonconformance").click()
            p.fill("form.form input[placeholder=Title]", "Bent bolts at receiving")
            p.fill("form.form textarea", "12 bolts bent in the box.")
            p.fill("form.form input[placeholder='Item code (optional)']", "BOLT-M8")
            p.fill("form.form input[placeholder=Quantity]", "12")
            p.get_by_role("button", name="Open the report").click()
            p.wait_for_url("**/quality/ncr/*", timeout=30_000)
            nid = p.url.rstrip("/").split("/")[-1]
            n = p.request.get(f"{BASE}/api/quality/ncrs/{nid}").json()
            check(n.get("status") == "open" and n.get("item_code") == "BOLT-M8", f"NCR opened: {n.get('name')}")
        else:
            check(ws.get("installed") == ["erp", "plm"] and bool(ws.get("erp_url")), "workspace: ERP without quality")
            check("Quality" not in nav and "ERPNext" in nav, "menu: no Quality pages, ERPNext linked")
            r = p.request.get(f"{BASE}/api/masterdata/item").json()
            check(r["editable"] is False, "master data: ERPNext keeps it")

        # every page in the menu, then every GET API: no server error
        for href in p.locator('nav[aria-label="Main"] a').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            if not href or not href.startswith("/"):
                continue
            p.goto(f"{BASE}{href}")
            p.wait_for_load_state("networkidle", timeout=60_000)
        spec = p.request.get(f"{BASE}/openapi.json").json()
        n_api = 0
        for path, ops in spec["paths"].items():
            if "get" not in ops or not path.startswith("/api/") or "oauth" in path or "oidc" in path:
                continue
            url = re.sub(r"\{type_?\}", "item", path)
            url = re.sub(r"\{[a-z_]*id\}", "1", url)
            url = re.sub(r"\{[a-z_]+(:path)?\}", "1", url)
            r = p.request.get(f"{BASE}{url}")
            n_api += 1
            if r.status >= 500:
                server_errors.append(f"{r.status} {url} {r.text()[:120]}")
        check(n_api > 100, f"{n_api} APIs called")
        check(not server_errors, f"no server errors ({server_errors[:5]})")
        check(not errors, f"no script errors ({errors[:2]})")
        b.close()
    print(f"{len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
