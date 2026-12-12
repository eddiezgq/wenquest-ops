"""Choosing what to install (ADR-0034, ADR-0039; issue #145): 问渠质量 on its own runs without ERPNext, keeps its own
items, suppliers and customers, and no page fails."""

import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub import masterdata as MD
from wqops.hub import modules as MOD
from wqops.hub.ai import llm as L
from wqops.hub.app import create_app
from wqops.hub.ont import project as OP

DEMO = C.load(C.DEMO_FILE)
SEWING = C.DEMO_FILE.parent / "demo-sewing.yaml"
OWNER = "dana@demo.example"
PW = "Owner pass 2026"


def test_parse_the_choice():
    assert MOD.parse("quality") == {"quality", "plm"}
    assert MOD.parse("erp") == {"erp", "plm"}
    assert MOD.parse(" ERP , quality ") == MOD.parse("quality+erp") == MOD.parse("both") == {"quality", "erp", "plm"}
    assert MOD.parse("") == MOD.parse(None) == {"quality", "erp", "plm"}       # installations before #145
    with pytest.raises(MOD.ModulesError, match="unknown"):
        MOD.parse("quality,crm")
    with pytest.raises(MOD.ModulesError, match="at least one"):
        MOD.parse(",")


def test_installed_reads_the_environment(monkeypatch):
    monkeypatch.setenv("WQO_INSTALL", "quality")
    assert MOD.has("quality") and MOD.has("plm") and not MOD.has("erp")
    monkeypatch.delenv("WQO_INSTALL")
    assert MOD.has("erp")


def test_master_data_kept_in_the_hub(conn):
    out = MD.save(conn, "item", [{"code": "BOLT-M8", "name": "Hex bolt M8", "uom": "pcs"},
                                 {"code": "NUT-M8"}], "q@x")
    assert out == {"created": 2, "updated": 0, "unchanged": 0}
    MD.save(conn, "Supplier", [{"code": "ACME", "name": "Acme Fasteners"}], "q@x")
    MD.save(conn, "customer", [{"code": "C-1", "name": "Blue Boats", "group": "Retail"}], "q@x")
    OP.project(conn)
    o = conn.execute("select title, props from ont_objects where type = 'Item' and key = 'BOLT-M8'").fetchone()
    assert o["props"]["item_name"] == "Hex bolt M8" and o["props"]["stock_uom"] == "pcs"
    assert conn.execute("select props from ont_objects where type = 'Item' and key = 'NUT-M8'").fetchone()[
        "props"]["item_name"] == "NUT-M8"                                    # no name: the code
    assert conn.execute("select count(*) as n from ont_objects where type in ('Supplier', 'Customer')").fetchone()[
        "n"] == 2
    # the same again changes nothing; a change is an update the objects follow
    assert MD.save(conn, "item", [{"code": "NUT-M8"}], "q@x")["unchanged"] == 1
    assert MD.save(conn, "item", [{"code": "NUT-M8", "name": "Hex nut M8", "disabled": True}], "q@x")["updated"] == 1
    OP.project(conn)
    p = conn.execute("select props from ont_objects where type = 'Item' and key = 'NUT-M8'").fetchone()["props"]
    assert p["item_name"] == "Hex nut M8" and p["disabled"] is True
    rows = {r["code"]: r for r in MD.listing(conn, "item")}
    assert rows["BOLT-M8"] == {"code": "BOLT-M8", "name": "Hex bolt M8", "disabled": False, "local": True,
                               "uom": "pcs"}
    # the objects can be rebuilt from the events: nothing kept here is lost
    OP.project(conn, rebuild=True)
    assert conn.execute("select count(*) as n from ont_objects where type = 'Item'").fetchone()["n"] == 2


def test_master_data_checks_rows_all_or_nothing(conn):
    with pytest.raises(MD.MasterDataError, match="row 2: the code is missing"):
        MD.save(conn, "item", [{"code": "A"}, {"name": "no code"}], "q@x")
    with pytest.raises(MD.MasterDataError, match="given twice"):
        MD.save(conn, "item", [{"code": "A"}, {"code": "A"}], "q@x")
    with pytest.raises(MD.MasterDataError, match="control character"):
        MD.save(conn, "item", [{"code": "A\x07"}], "q@x")
    with pytest.raises(MD.MasterDataError, match="unknown record type"):
        MD.save(conn, "warehouse", [{"code": "W"}], "q@x")
    with pytest.raises(MD.MasterDataError, match="no rows"):
        MD.save(conn, "item", [], "q@x")
    assert MD.listing(conn, "item") == []                                   # nothing kept from the failed batches
    # a record ERPNext sent is ERPNext's
    from wqops.hub import sync as Y

    Y.record(conn, None, "Item", {"name": "ERP-1", "item_name": "From ERPNext", "modified": "2026-01-01"})
    with pytest.raises(MD.MasterDataError, match="came from ERPNext"):
        MD.save(conn, "item", [{"code": "ERP-1", "name": "mine"}], "q@x")


def _app(db_url, monkeypatch, install, manifest=DEMO, owner=OWNER):
    monkeypatch.setenv("WQO_INSTALL", install)
    monkeypatch.delenv("WQO_ERP_PUBLIC_URL", raising=False)
    app = create_app(None, lambda: (manifest, "ok"), db_url=db_url, ai=L.Anthropic("", env={}))
    c = TestClient(app, raise_server_exceptions=False)
    c.__enter__()
    with DB.connect(db_url) as conn:
        Acc.set_password(conn, owner, PW)
    assert c.post("/api/login", json={"email": owner, "password": PW}).status_code == 200
    return app, c


def test_quality_on_its_own(db_url, monkeypatch):
    monkeypatch.setenv("WQO_DB", db_url)                  # the real health check reads it
    _, c = _app(db_url, monkeypatch, "quality", C.load(SEWING), "linhai@demo.example")   # a company with PLM on
    monkeypatch.setenv("WQO_ERP_PUBLIC_URL", "https://erp.example")
    h = c.get("/api/health").json()
    assert h["ok"] and set(h["checks"]) == {"database", "company_manifest"}   # no ERPNext to ping
    ws = c.get("/api/workspace").json()
    assert ws["installed"] == ["plm", "quality"] and ws["erp_url"] is None
    r = c.post("/api/sync/run")
    assert r.status_code == 409 and "ERPNext" in r.json()["detail"]          # said plainly, in the company language
    r = c.post("/api/masterdata/item", json={"rows": [{"code": "BOLT-M8", "name": "Hex bolt M8"}]})
    assert r.status_code == 200 and r.json()["created"] == 1
    assert c.get("/api/ont/objects/Item/BOLT-M8").status_code == 200
    got = c.get("/api/masterdata/item").json()
    assert got["editable"] and got["rows"][0]["code"] == "BOLT-M8"
    assert c.post("/api/masterdata/item", json={"rows": [{}]}).status_code == 400
    n = c.post("/api/quality/ncrs", json={"title": "Bent bolts", "description": "12 pcs", "quantity": 12,
                                          "item_code": "BOLT-M8"})
    assert n.status_code == 201, n.text
    # PLM comes with it: a part is made here only, no ERPNext item
    p = c.post("/api/plm/parts", json={"name": "Side frame", "category": "frame", "source": "make",
                                       "confirm_new": True})
    assert p.status_code in (200, 201), p.text
    body = p.json()
    part = body.get("part", body)
    assert part["erp_state"] == "pending" and part["code"] == "FRM-00001"   # numbered here, no ERPNext item


def test_erp_installed_keeps_master_data_in_erpnext(db_url, monkeypatch):
    _, c = _app(db_url, monkeypatch, "quality,erp")
    ws = c.get("/api/workspace").json()
    assert ws["installed"] == ["erp", "plm", "quality"]
    r = c.post("/api/masterdata/item", json={"rows": [{"code": "X"}]})
    assert r.status_code == 409 and "ERPNext" in r.json()["detail"]
    assert c.get("/api/masterdata/item").json()["editable"] is False


def test_no_page_fails_without_erpnext(db_url, monkeypatch):
    """Every GET the web workspace can call, as the owner, with 问渠质量 on its own: no server error (#145)."""
    monkeypatch.setenv("WQO_DB", db_url)
    app, c = _app(db_url, monkeypatch, "quality")
    c.post("/api/masterdata/item", json={"rows": [{"code": "BOLT-M8"}]})
    c.post("/api/quality/ncrs", json={"title": "Bent", "description": "x", "quantity": 1})
    bad, seen = [], 0
    for route in app.routes:
        if not isinstance(route, APIRoute) or "GET" not in route.methods:
            continue
        path = route.path
        if not path.startswith("/api/") or path in ("/api/logout",) or "oauth" in path or "oidc" in path:
            continue
        # fill path parameters with something plausible; a 404 or 400 is fine, a 5xx is not
        path = re.sub(r"\{type_?\}", "item", path)
        path = re.sub(r"\{[a-z_]*id\}", "1", path)
        path = re.sub(r"\{[a-z_]+(:path)?\}", "1", path)
        r = c.get(path)
        seen += 1
        if r.status_code >= 500:
            bad.append(f"{path} {r.status_code} {r.text[:120]}")
    assert seen > 100, seen
    assert not bad, "\n".join(bad)


# ---- the installer (deploy/): what is started and backed up follows the choice

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "deploy"


def test_erpnext_services_only_with_erp():
    import yaml

    svc = yaml.safe_load((D / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    erp = {k for k in svc if k.startswith("erp-")}
    assert erp and all(svc[k].get("profiles") == ["erp"] for k in erp), {k: svc[k].get("profiles") for k in erp}
    assert {k for k in svc if not svc[k].get("profiles")} == {"caddy", "db", "hub"}       # 问渠质量 on its own
    assert svc["hub"]["environment"]["WQO_INSTALL"] == "${WQO_INSTALL:-quality,erp}"
    q = (D / "Caddyfile.quality").read_text(encoding="utf-8")
    assert "reverse_proxy hub:8100" in q and "erp-frontend" not in q and "WQO_ERP_DOMAIN" not in q


def _lib(tmp_path, env: str, fn: str) -> int:
    import shutil
    import subprocess

    shutil.copy(D / "lib.sh", tmp_path)
    (tmp_path / ".env").write_text(env)
    return subprocess.run(["bash", "-c", f". ./lib.sh; {fn}"], cwd=tmp_path, check=False,
                          env={"PATH": "/usr/bin:/bin", "WQO_DIR": str(tmp_path)}).returncode


def test_the_scripts_know_what_is_installed(tmp_path):
    assert _lib(tmp_path, "", "has_erp && has_quality") == 0                     # before #145: both
    assert _lib(tmp_path, "WQO_INSTALL=quality\n", "has_erp") == 1
    assert _lib(tmp_path, "WQO_INSTALL=quality\n", "has_quality") == 0
    assert _lib(tmp_path, "WQO_INSTALL=erp\n", "has_quality") == 1
    assert _lib(tmp_path, "WQO_INSTALL=quality,erp\n", "has_erp && has_quality") == 0
    for f in ("backup.sh", "restore.sh", "status.sh", "upgrade.sh"):
        text = (D / f).read_text(encoding="utf-8")
        assert "has_erp" in text, f"{f} should leave ERPNext out when it is not installed"
    inst = (D / "install.sh").read_text(encoding="utf-8")
    assert "--modules" in inst and "WQO_INSTALL" in inst and "Caddyfile.quality" in inst


def test_install_modules_option(tmp_path):
    """install.sh normalises --modules and refuses anything else, before it touches Docker."""
    import re as _re
    import subprocess

    text = (D / "install.sh").read_text(encoding="utf-8")
    fn = _re.search(r"norm_modules\(\) \{.*?\n\}\n", text, _re.S).group(0)
    for given, want in (("quality", "quality"), ("ERP", "erp"), ("erp,quality", "quality,erp"),
                        ("quality+erp", "quality,erp"), ("both", "quality,erp")):
        r = subprocess.run(["bash", "-c", fn + f"norm_modules '{given}'"], capture_output=True, text=True, check=False)
        assert r.returncode == 0 and r.stdout.strip() == want, (given, r.stdout, r.stderr)
    for bad in ("crm", "quality,crm", ""):
        r = subprocess.run(["bash", "-c", fn + f"norm_modules '{bad}'"], capture_output=True, text=True, check=False)
        assert r.returncode != 0, bad


def test_windows_installer_only_checks_and_guides():
    """install.ps1 (#146): read correctly by Windows PowerShell 5.1 (UTF-8 with BOM, the Chinese steps), never changes
    Windows settings itself (it prints the commands), and installs through the same install.sh. Its branches are
    tested with Pester on the Windows runner (tests/windows, ci.yml install-windows)."""
    raw = (D / "install.ps1").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    # PowerShell takes curly quotes for quote marks: one inside a string ends it (the first Windows run, #146)
    for p in (D / "install.ps1", ROOT / "tests" / "windows" / "install.Tests.ps1"):
        assert not set("\u201c\u201d\u2018\u2019") & set(p.read_text(encoding="utf-8-sig")), p
    calls = re.findall(r"Invoke-WqExe '(\w+\.exe)' @\(([^)]*)\)", text)
    assert calls and all(a.split(",")[0].strip(" '") in ("--list", "-d", "version", "info") for _, a in calls), calls
    for change in ("Enable-WindowsOptionalFeature", "dism", "Set-ItemProperty", "--set-default-version",
                   "Restart-Computer"):
        assert change not in text, change
    assert "./install.sh" in text and "wsl --install -d Ubuntu-24.04" in text
    assert "以管理员身份打开 PowerShell" in text
