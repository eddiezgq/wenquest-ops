"""Packages and versions (ADR-0039 §4, issue #148): bundles.yaml agrees with the code, the release notes are in English
and Chinese, the server package pins the hub version, releases are at least 7 days apart."""

import copy
import datetime as dt
import importlib.util
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bundles", ROOT / "tools" / "bundles.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
M = B.load()


def test_the_manifest_agrees_with_the_code():
    assert B.check(M) == []
    assert set(M["bundles"]) >= {"quality-erp", "quality-cad"}                       # the two packages (ADR-0033)
    assert M["modules"]["quality"]["version"] == B.hub_version()
    assert M["modules"]["erp"]["erpnext"] == B.erpnext_image() and B.erpnext_image().startswith("v")


def test_drift_is_caught():
    m = copy.deepcopy(M)
    m["modules"]["plm"]["version"] = "9.9.9"
    m["modules"]["erp"]["erpnext"] = "v15.0.0"
    m["bundles"]["quality-cad"]["install"] = "quality,erp"
    m["bundles"]["quality"]["modules"].append("crm")
    m["bundles"]["erp"]["version"] = "soon"
    m["min_days_between_releases"] = 1
    bad = "\n".join(B.check(m))
    for want in ("module plm: version 9.9.9 but the hub is", "ERPNext v15.0.0 but docker-compose.yml runs",
                 "bundle quality-cad: install quality,erp does not match", "bundle quality: modules ['crm']",
                 "bundle erp: version 'soon'", "at least 7"):
        assert want in bad, want


def test_notes_in_both_languages_and_honest():
    n = B.notes(M, "quality-cad")
    assert "Quality + CAD" in n and "质量 + CAD" in n and "--modules quality " in n
    assert "not on the download page" in n and "不登记下载页" in n
    assert f"releases/tag/v{M['modules']['wqcad']['version']}" in n
    assert "later version" in n                       # the quality link of WenQuest CAD is not there yet (ADR-0038)
    assert "ERPNext" in B.notes(M, "quality-erp") and "WenQuest CAD" not in B.notes(M, "quality-erp")
    assert B.tag(M, "quality-cad") == f"quality-cad-v{M['bundles']['quality-cad']['version']}"


def test_the_package_pins_the_hub_version(tmp_path):
    p = B.pack(M, "quality-cad", tmp_path)
    v = M["bundles"]["quality-cad"]["version"]
    assert p.name == f"wenquest-ops-quality-cad-{v}.tar.gz"
    with tarfile.open(p) as t:
        names = t.getnames()
        top = f"wenquest-ops-quality-cad-{v}"
        for f in ("install.sh", "install.ps1", "docker-compose.yml", "Caddyfile.quality", ".release",
                  "RELEASE-NOTES.md", "bundles.yaml"):
            assert f"{top}/{f}" in names, f
        rel = t.extractfile(f"{top}/.release").read().decode()
        assert f"WQO_RELEASE_TAG={M['modules']['quality']['version']}" in rel and "WQO_RELEASE_MODULES=quality" in rel
        assert t.getmember(f"{top}/install.sh").mode & 0o111                     # still runnable
        assert t.getmember(f"{top}/MANUAL.md") and t.getmember(f"{top}/MANUAL.zh.md")   # the manual goes with it
    # install.sh reads the pin: the image tag and the package's modules
    t = (ROOT / "deploy" / "install.sh").read_text()
    assert "WQO_RELEASE_TAG" in t and "WQO_RELEASE_MODULES" in t


def test_releases_at_least_seven_days_apart():
    today = dt.date(2026, 12, 20)
    assert B.may_release(M, None, today)[0]
    assert not B.may_release(M, "2026-12-15T10:00:00Z", today)[0]
    assert B.may_release(M, "2026-12-13T10:00:00Z", today)[0]


def test_packages_of_one_batch_go_out_together():
    """ADR-0039 §3 addendum: the 7 days run from the batch; a different package version or the same package waits."""
    today = dt.date(2026, 12, 16)
    v = M["bundles"]["quality"]["version"]
    assert B.may_release(M, "2026-12-16T10:00:00Z", today, f"quality-erp-v{v}", "quality")[0]
    assert not B.may_release(M, "2026-12-16T10:00:00Z", today, "quality-erp-v1999.1.0", "quality")[0]
    assert not B.may_release(M, "2026-12-16T10:00:00Z", today, f"quality-v{v}", "quality")[0]
    assert not B.may_release(M, "2026-12-16T10:00:00Z", today, None, "quality")[0]


def test_cli_check_runs_without_the_project_installed():
    r = subprocess.run(["python3", "-I", str(ROOT / "tools" / "bundles.py"), "check"], capture_output=True, text=True,
                       check=False, cwd=ROOT)
    assert r.returncode == 0 and "bundles.yaml ok" in r.stdout, r.stderr
