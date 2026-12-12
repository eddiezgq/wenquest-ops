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
