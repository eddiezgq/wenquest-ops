"""Backups kept for N days, restore by date, upgrade that rolls back (ADR-0034 34c, issue #147).

docker is a stand-in that logs what it is asked and says the hub is healthy unless its image is named "broken"; the
real thing (back up, change, restore; an upgrade that fails and rolls back) runs in CI on an installed system
(ci.yml, install-modules)."""

import os
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "deploy"
FAKE_DOCKER = """#!/usr/bin/env bash
echo "$*" >> "$WD_LOG"
img=$(grep -E '^WQO_HUB_IMAGE=' .env | tail -n 1 | cut -d= -f2-)
case "$*" in
  *"exec -T hub python -c"*) [[ "$img" == *broken* ]] && exit 1; exit 0 ;;
  *"ls -t /tmp/rs"*) echo /tmp/rs/x-database.sql.gz ;;
esac
exit 0
"""


def _install(tmp_path, env: str) -> tuple[Path, dict]:
    inst, binr = tmp_path / "wqo", tmp_path / "bin"
    inst.mkdir()
    binr.mkdir()
    for f in ("lib.sh", "backup.sh", "restore.sh", "upgrade.sh", "status.sh"):
        shutil.copy(D / f, inst)
    (inst / ".env").write_text(env)
    (inst / "company").mkdir()
    (inst / "company" / "company.yaml").write_text("company: {}\n")
    (binr / "docker").write_text(FAKE_DOCKER)
    (binr / "docker").chmod(0o755)
    (binr / "sleep").write_text("#!/bin/sh\nexit 0\n")              # no waiting between health checks
    (binr / "sleep").chmod(0o755)
    e = {"PATH": f"{binr}:/usr/bin:/bin", "WQO_DIR": str(inst), "WD_LOG": str(tmp_path / "docker.log"),
         "HOME": str(tmp_path)}
    return inst, e


def test_backups_older_than_the_kept_days_go(tmp_path):
    inst, e = _install(tmp_path, "WQO_INSTALL=quality\nWQO_KEEP_DAYS=3\n")
    b = inst / "backups"
    b.mkdir()
    old = time.time() - 10 * 86400
    for name, age in (("wqo-20261201-023000.tar.gz", old), ("wqo-20261210-023000.tar.gz", time.time() - 86400)):
        (b / name).write_bytes(b"x")
        os.utime(b / name, (age, age))
    r = subprocess.run(["bash", str(inst / "backup.sh")], env=e, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    names = sorted(p.name for p in b.glob("wqo-*.tar.gz"))
    assert "wqo-20261201-023000.tar.gz" not in names and "wqo-20261210-023000.tar.gz" in names and len(names) == 2
    log = (tmp_path / "docker.log").read_text()
    assert "pg_dump" in log and "erp-backend" not in log                 # quality alone: no ERPNext part


def test_the_nightly_backup_is_copied_to_the_second_place(tmp_path):
    """The place is in .env: cron starts the script without any other settings."""
    away = tmp_path / "away"
    inst, e = _install(tmp_path, f"WQO_INSTALL=quality\nWQO_DOMAIN=x\nWQO_BACKUP_COPY_TO={away}\n")

    def run(script: str):
        return subprocess.run(["bash", str(inst / script)], env=e, capture_output=True, text=True, check=False)
    r = run("backup.sh")
    assert r.returncode != 0 and "not copied" in r.stderr                # not mounted: said, never silent
    assert len(list((inst / "backups").glob("wqo-*.tar.gz"))) == 1       # the backup itself is there
    away.mkdir()
    assert "FAILED (none from the last two days)" in run("status.sh").stdout
    (inst / "backups" / "files" / "ab").mkdir(parents=True, exist_ok=True)
    r = run("backup.sh")
    assert r.returncode == 0 and f"Copied to {away}" in r.stdout
    assert len(list(away.glob("wqo-*.tar.gz"))) == 1 and (away / "files").is_dir()
    assert f"Copy of the backup in {away}: ok" in run("status.sh").stdout


def test_restore_picks_the_newest_backup_of_a_day(tmp_path):
    inst, e = _install(tmp_path, "WQO_INSTALL=quality\n")
    b = inst / "backups"
    b.mkdir()
    work = tmp_path / "w"
    work.mkdir()
    (work / "wqo.dump").write_bytes(b"")
    for stamp in ("20261210-023000", "20261210-153000", "20261211-023000"):
        subprocess.run(["tar", "-czf", str(b / f"wqo-{stamp}.tar.gz"), "-C", str(work), "wqo.dump"], check=True)
    r = subprocess.run(["bash", str(inst / "restore.sh"), "2026-12-10", "--yes"], env=e, capture_output=True,
                       text=True, check=False)
    assert r.returncode == 0, r.stderr
    assert "Restoring backups/wqo-20261210-153000.tar.gz" in r.stdout
    r = subprocess.run(["bash", str(inst / "restore.sh"), "2026-12-09", "--yes"], env=e, capture_output=True,
                       text=True, check=False)
    assert r.returncode != 0 and "no backup for 2026-12-09" in r.stderr
    r = subprocess.run(["bash", str(inst / "restore.sh"), "--list"], env=e, capture_output=True, text=True, check=False)
    assert r.stdout.count("wqo-2026121") == 3


def test_upgrade_rolls_back_when_the_new_version_is_not_healthy(tmp_path):
    inst, e = _install(tmp_path, "WQO_INSTALL=quality\nWQO_HUB_IMAGE=ghcr.io/eddiezgq/wenquest-ops-hub:1.0\n")
    e.update(WQO_NO_PULL="1", WQO_UPGRADE_WAIT="2")
    r = subprocess.run(["bash", str(inst / "upgrade.sh"), "broken"], env=e, capture_output=True, text=True,
                       check=False)
    assert r.returncode != 0
    assert "upgrade to broken failed; rolled back to ghcr.io/eddiezgq/wenquest-ops-hub:1.0" in r.stderr, r.stderr
    env = (inst / ".env").read_text()
    assert "WQO_HUB_IMAGE=ghcr.io/eddiezgq/wenquest-ops-hub:1.0" in env.splitlines()
    log = (tmp_path / "docker.log").read_text()
    assert log.index("pg_dump") < log.index("pg_restore")                 # backed up first, restored after
    assert list((inst / "backups").glob("wqo-*.tar.gz"))
    assert (inst / "company" / "company.yaml").read_text() == "company: {}\n"


def test_upgrade_that_comes_up_healthy_stays(tmp_path):
    inst, e = _install(tmp_path, "WQO_INSTALL=quality\nWQO_HUB_IMAGE=ghcr.io/eddiezgq/wenquest-ops-hub:1.0\n")
    e.update(WQO_NO_PULL="1", WQO_UPGRADE_WAIT="2")
    r = subprocess.run(["bash", str(inst / "upgrade.sh"), "1.1"], env=e, capture_output=True, text=True, check=False)
    assert "Upgrade done (1.1)" in r.stdout, r.stderr
    assert "WQO_HUB_IMAGE=ghcr.io/eddiezgq/wenquest-ops-hub:1.1" in (inst / ".env").read_text().splitlines()
    assert "pg_restore" not in (tmp_path / "docker.log").read_text()
    assert not (inst / "company" / "company.before-upgrade.yaml").exists()


def test_running_install_again_keeps_the_hub_image(tmp_path):
    """Running install.sh again must not move an installation to "latest" (found in CI: the restore after it then
    tried to pull the published image); WQO_HUB_IMAGE or --image still choose."""
    import re

    text = (D / "install.sh").read_text(encoding="utf-8")
    fn = re.search(r"hub_image\(\) \{.*?\n\}\n", text, re.S).group(0)
    shutil.copy(D / "lib.sh", tmp_path)

    def run(env_file: str, given: int, caller: str = "") -> str:
        (tmp_path / ".env").write_text(env_file)
        e = {"PATH": "/usr/bin:/bin", "WQO_DIR": str(tmp_path)}
        if caller:
            e["WQO_HUB_IMAGE"] = caller
        r = subprocess.run(["bash", "-c", f". ./lib.sh; TAG=1.2; IMAGE_GIVEN={given}; {fn} hub_image ghcr.io/x"],
                           cwd=tmp_path, env=e, capture_output=True, text=True, check=True)
        return r.stdout

    assert run("WQO_HUB_IMAGE=mirror/wenquest-ops-hub:1.0\n", 0) == "mirror/wenquest-ops-hub:1.0"
    assert run("WQO_HUB_IMAGE=mirror/wenquest-ops-hub:1.0\n", 1) == "ghcr.io/x/wenquest-ops-hub:1.2"
    assert run("", 0) == "ghcr.io/x/wenquest-ops-hub:1.2"
    assert run("WQO_HUB_IMAGE=a:1\n", 0, "local:ci") == "local:ci"


HUB_WITH_FILES = """#!/usr/bin/env bash
echo "$*" >> "$WD_LOG"
while [ $# -gt 0 ] && [ "$1" != hub ]; do shift; done
[ "$1" = hub ] || exit 0
shift
args=("${@//\\/data/$HUB_DATA}")
case "${args[0]}" in
  sh|tar) exec "${args[@]}" ;;
  -c) exec sh -c "${args[1]}" ;;
esac
"""


def test_each_document_file_is_backed_up_once(tmp_path):
    """ADR-0054: a second backup copies only new files, restoring a day brings back that day's files, a file no
    remaining backup lists goes, and a backup whose files are missing restores nothing."""
    import hashlib

    inst, e = _install(tmp_path, "WQO_INSTALL=quality\n")
    data = tmp_path / "data"
    (tmp_path / "bin" / "docker").write_text(HUB_WITH_FILES)
    e["HUB_DATA"] = str(data)

    def put(text: bytes) -> Path:
        sha = hashlib.sha256(text).hexdigest()
        p = data / "files" / sha[:2] / sha
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text)
        return p

    def run(script: str, *a: str, **more: str):
        return subprocess.run(["bash", str(inst / script), *a], env=e | more, capture_output=True, text=True,
                              check=False)

    one = put(b"one")
    (one.parent / f"{one.name}.1.ab.part").write_bytes(b"half")
    a = run("backup.sh")
    assert a.returncode == 0, a.stderr
    assert "1 new files copied" in a.stdout
    first = inst / a.stdout.splitlines()[-1]
    first = first.rename(first.with_name("wqo-20261201-020000.tar.gz"))
    two = put(b"two")
    b = run("backup.sh")
    assert "1 new files copied" in b.stdout, b.stderr
    second = inst / b.stdout.splitlines()[-1]
    kept = inst / "backups" / "files"
    assert sorted(p.name for p in kept.rglob("*") if p.is_file()) == sorted([one.name, two.name])
    assert "new files" not in run("backup.sh").stdout                       # nothing new: nothing copied
    r = run("restore.sh", str(first), "--yes")
    assert r.returncode == 0, r.stderr
    assert [p.name for p in (data / "files").rglob("*") if p.is_file()] == [one.name]      # that day's files
    shutil.rmtree(kept / two.name[:2])
    r = run("restore.sh", str(second), "--yes")
    assert r.returncode != 0 and "1 document files of this backup are not in" in r.stderr
    assert one.exists()                                                    # checked before anything was overwritten
    one.unlink()
    c = run("backup.sh", WQO_KEEP="1")
    assert c.returncode == 0, c.stderr
    assert not [p for p in kept.rglob("*") if p.is_file()]                  # no backup left that lists it
