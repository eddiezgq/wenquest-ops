#!/usr/bin/env bash
# Upgrade: back up first, then pull the new hub image and restart; the hub migrates its database when it starts.
#   ./upgrade.sh [image tag, default latest] [--company new-company.yaml]
# If the new version does not come up healthy, everything goes back (ADR-0034 34c): the previous image, and the hub
# database and files from the backup taken just before.
# A new company manifest is checked first (nothing changes when it has errors); new warehouses, departments and
# addresses are then created in ERPNext. Company name, currency and time zone are fixed at installation.
. "$(dirname "$0")/lib.sh"
tag=latest COMPANY=""
while [ $# -gt 0 ]; do
    case "$1" in
        --company) COMPANY=$(abspath "$2"); shift 2 ;;
        -h|--help) sed -n '2,5p' "$0"; exit 0 ;;
        *) tag=$1; shift ;;
    esac
done
[ -z "$COMPANY" ] || [ -f "$COMPANY" ] || die "no such company manifest: $COMPANY"
# WQO_SKIP_BACKUP=1: the nightly demo reset (ADR-0027) has just restored a snapshot; nothing to keep
before=""
if [ "${WQO_SKIP_BACKUP:-0}" != 1 ]; then
    before=$("$WD/backup.sh" | tail -n 1) && log "Backed up before upgrading: $before"
fi
cur=$(envval WQO_HUB_IMAGE)                # keep the registry the installation pulls from (a mirror in China)
cp company/company.yaml "company/company.before-upgrade.yaml" 2>/dev/null || true
rollback() {
    log "The new version did not come up healthy: going back to ${cur:-the previous image}..."
    envset WQO_HUB_IMAGE "$cur"
    [ ! -f company/company.before-upgrade.yaml ] || mv company/company.before-upgrade.yaml company/company.yaml
    dc up -d hub
    if [ -n "$before" ]; then "$WD/restore.sh" "$before" --yes; fi
    hub_healthy 60 || die "rolled back, but the hub is still not healthy: see docker compose logs hub"
    die "upgrade to $tag failed; rolled back to ${cur:-the previous image}${before:+ and the data of $before}"
}
case "$tag" in
    */*|*:*) envset WQO_HUB_IMAGE "$tag" ;;    # a whole image name (a local test image, another registry)
    *) envset WQO_HUB_IMAGE "${cur%/wenquest-ops-hub:*}/wenquest-ops-hub:$tag"
       [ -n "$cur" ] || envset WQO_HUB_IMAGE "ghcr.io/eddiezgq/wenquest-ops-hub:$tag" ;;
esac
if [ "${WQO_NO_PULL:-0}" != 1 ] && ! dc pull --quiet hub; then
    envset WQO_HUB_IMAGE "$cur"; die "could not get the new image; nothing changed"
fi
[ -z "$COMPANY" ] || company_put "$COMPANY"
dc up -d
dc restart hub
hub_healthy "${WQO_UPGRADE_WAIT:-60}" || rollback
rm -f company/company.before-upgrade.yaml
# the ERPNext side of the company (idempotent): new settings such as signing in once reach older installations too
if has_erp; then
    dc exec -T hub python -m wqops.erp_setup apply /company/company.yaml \
        || { [ -z "$COMPANY" ] && log "note: ERPNext setup did not finish (see above); the upgrade goes on"; } || exit 1
    erp_quiet_onboarding
fi
log "Upgrade done ($tag)"
"$WD/status.sh"
