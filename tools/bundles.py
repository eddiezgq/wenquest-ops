"""The packages and their versions (ADR-0039 §4, issue #148).

    python tools/bundles.py check                       # bundles.yaml agrees with the code (CI)
    python tools/bundles.py notes quality-cad           # release notes, English and Chinese
    python tools/bundles.py pack quality-cad out/       # the server package: deploy/ pinned to this hub version
    python tools/bundles.py may-release 2026-12-05 [LAST_TAG BUNDLE]   # 7 days since the last release, or same batch?

Standard library and PyYAML only, so the release workflow runs it without installing the project.
"""

from __future__ import annotations

import datetime as dt
import io
import re
import sys
import tarfile
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "bundles.yaml"
VERSION = re.compile(r"^\d+\.\d+\.\d+(-[a-z0-9.]+)?$")
HUB_MODULES = ("quality", "plm", "erp")       # in the hub image: they carry its version
INSTALL = {"quality", "erp", "quality,erp"}


def load(path: Path = MANIFEST) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def hub_version(root: Path = ROOT) -> str:
    return tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def erpnext_image(root: Path = ROOT) -> str:
    m = re.search(r"frappe/erpnext:(v[\d.]+)", (root / "deploy" / "docker-compose.yml").read_text(encoding="utf-8"))
    return m.group(1) if m else ""


def check(m: dict, root: Path = ROOT) -> list[str]:  # noqa: PLR0912 - one rule a branch
    """What is wrong with the manifest; empty when it agrees with the code."""
    bad: list[str] = []
    mods = m.get("modules") or {}
    hub = hub_version(root)
    for k, mod in mods.items():
        if not VERSION.match(str(mod.get("version", ""))):
            bad.append(f"module {k}: version {mod.get('version')!r} is not like 1.2.3 or 1.2.3-beta")
        if not (mod.get("name") or {}).get("en") or not (mod.get("name") or {}).get("zh"):
            bad.append(f"module {k}: needs an English and a Chinese name")
        if k in HUB_MODULES and str(mod.get("version")) != hub:
            bad.append(f"module {k}: version {mod.get('version')} but the hub is {hub} (pyproject.toml)")
    for k in HUB_MODULES:
        if k not in mods:
            bad.append(f"module {k} is missing")
    if mods.get("erp", {}).get("erpnext") != erpnext_image(root):
        bad.append(f"erp: ERPNext {mods.get('erp', {}).get('erpnext')} "
                   f"but docker-compose.yml runs {erpnext_image(root)}")
    if "wqcad" in mods and not re.match(r"^[\w.-]+/[\w.-]+$", str(mods["wqcad"].get("repo", ""))):
        bad.append("module wqcad: repo is owner/name")
    for k, b in (m.get("bundles") or {}).items():
        if not VERSION.match(str(b.get("version", ""))):
            bad.append(f"bundle {k}: version {b.get('version')!r} is not like 2026.12.0 or 2026.12.0-beta")
        unknown = [x for x in b.get("modules") or [] if x not in mods]
        if unknown or not b.get("modules"):
            bad.append(f"bundle {k}: modules {unknown or 'missing'}")
        if b.get("install") not in INSTALL:
            bad.append(f"bundle {k}: install is quality, erp or quality,erp")
        server = {x for x in b.get("modules") or [] if x in ("quality", "erp")}
        if set(str(b.get("install", "")).split(",")) != server:
            bad.append(f"bundle {k}: install {b.get('install')} does not match its modules {sorted(server)}")
        if not (b.get("name") or {}).get("en") or not (b.get("name") or {}).get("zh"):
            bad.append(f"bundle {k}: needs an English and a Chinese name")
    if not isinstance(m.get("min_days_between_releases"), int) or m["min_days_between_releases"] < 7:
        bad.append("min_days_between_releases is at least 7 (ADR-0039 §3)")
    return bad


def tag(m: dict, bundle: str) -> str:
    return f"{bundle}-v{m['bundles'][bundle]['version']}"


def notes(m: dict, bundle: str) -> str:
    b = m["bundles"][bundle]
    mods = m["modules"]
    hub = mods["quality"]["version"]
    lines = [f"# {b['name']['en']} {b['version']} / {b['name']['zh']} {b['version']}", "",
             "Test version for the project lead to try; not on the download page until he says it goes live.",
             "测试版，供项目负责人试用；他说“上线”之前不登记下载页。", "", "## Contents / 内容", "",
             "| Module / 模块 | Version / 版本 |", "| --- | --- |"]
    for k in b["modules"]:
        extra = f" (ERPNext {mods[k]['erpnext']})" if k == "erp" else ""
        lines.append(f"| {mods[k]['name']['en']} / {mods[k]['name']['zh']} | {mods[k]['version']}{extra} |")
    lines += ["", "## Install the server part / 装服务器端", "",
              f"Unpack `wenquest-ops-{bundle}-{b['version']}.tar.gz`, then / 解压后：", "", "```bash",
              f"./install.sh --modules {b['install']} --company company.yaml --domain <name> --email <address>",
              "```", "", "Windows: `.\\install.ps1 -CheckOnly`, then / 然后 "
              f"`.\\install.ps1 -Modules {b['install']} -Company company.yaml`.", "",
              f"The package pins the hub image to {hub} (`install.sh --image` changes it). / "
              f"安装包把中枢镜像固定在 {hub}（`install.sh --image` 可改）。", "",
              "Full steps (company file, backup, restore, upgrade): `MANUAL.md` in the package. / "
              "完整步骤（企业清单、备份、恢复、升级）见包里的 `MANUAL.zh.md`。"]
    if "wqcad" in b["modules"]:
        c = mods["wqcad"]
        lines += ["", "## WenQuest CAD on each designer's PC / 每个设计人员的电脑装问渠 CAD", "",
                  f"Windows installer: https://github.com/{c['repo']}/releases/tag/v{c['version']}",
                  "Windows 安装包见上面的链接。", "",
                  "Drawing characteristics go to the quality server from WenQuest CAD (Drawing > Annotation > "
                  "Inspection characteristics; ADR-0038). Sending CAM programs, operations and probe results from "
                  "WenQuest CAM comes in a later version (ADR-0043). / 图纸特性从问渠 CAD 推送到质量服务器"
                  "（工程图 → 标注 → 检验特性；ADR-0038）；问渠 CAM 推送程序、工序与在机测量在后续版本（ADR-0043）。"]
    return "\n".join(lines) + "\n"


def pack(m: dict, bundle: str, out: Path, root: Path = ROOT) -> Path:
    """deploy/ as wenquest-ops-<bundle>-<version>/, with .release pinning the hub image and the notes inside."""
    b = m["bundles"][bundle]
    name = f"wenquest-ops-{bundle}-{b['version']}"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.tar.gz"
    release = (f"WQO_RELEASE_BUNDLE={bundle}\nWQO_RELEASE_VERSION={b['version']}\n"
               f"WQO_RELEASE_TAG={m['modules']['quality']['version']}\nWQO_RELEASE_MODULES={b['install']}\n")
    with tarfile.open(path, "w:gz") as tar:
        for f in sorted((root / "deploy").rglob("*")):
            if f.is_file():
                tar.add(f, arcname=f"{name}/{f.relative_to(root / 'deploy')}")
        for f in ("README.md", "README.zh.md"):          # the install and operations manual, English and Chinese
            tar.add(root / "docs" / "ops" / f, arcname=f"{name}/{f.replace('README', 'MANUAL')}")
        for arc, text in ((".release", release), ("RELEASE-NOTES.md", notes(m, bundle)),
                          ("bundles.yaml", (root / "bundles.yaml").read_text(encoding="utf-8"))):
            data = text.encode("utf-8")
            info = tarfile.TarInfo(f"{name}/{arc}")
            info.size, info.mode, info.mtime = len(data), 0o644, int(dt.datetime.now(dt.UTC).timestamp())
            tar.addfile(info, io.BytesIO(data))
    return path


def may_release(m: dict, last: str | None, today: dt.date | None = None,
                last_tag: str | None = None, bundle: str | None = None) -> tuple[bool, str]:
    if not last:
        return True, "no earlier release"
    # One release = one batch: another package of the same package version goes out with it (ADR-0039 §3 addendum).
    # Re-releasing the same package is stopped separately (its tag exists).
    if last_tag and bundle and last_tag != tag(m, bundle) and \
            last_tag.endswith("-v" + m["bundles"][bundle]["version"]):
        return True, f"same batch as {last_tag}"
    days = ((today or dt.datetime.now(dt.UTC).date()) - dt.date.fromisoformat(last[:10])).days
    need = m["min_days_between_releases"]
    if days < need:
        return False, f"the last release was {days} days ago; at least {need} days between releases (ADR-0039 §3)"
    return True, f"{days} days since the last release"


def main(argv: list[str]) -> int:
    m = load()
    cmd = argv[0] if argv else "check"
    if cmd == "check":
        bad = check(m)
        listed = ", ".join(f"{k} {b['version']}" for k, b in m["bundles"].items())
        print("\n".join(bad) or f"bundles.yaml ok: {listed}")
        return 1 if bad else 0
    if cmd == "notes":
        sys.stdout.write(notes(m, argv[1]))
        return 0
    if cmd == "tag":
        print(tag(m, argv[1]))
        return 0
    if cmd == "pack":
        print(pack(m, argv[1], Path(argv[2])))
        return 0
    if cmd == "may-release":
        ok, why = may_release(m, argv[1] if len(argv) > 1 and argv[1] else None, None,
                              argv[2] if len(argv) > 2 and argv[2] else None, argv[3] if len(argv) > 3 else None)
        print(why)
        return 0 if ok else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
