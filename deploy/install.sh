#!/usr/bin/env bash
# WenQuest Ops - first installation on one server (docs/ops/README.md). Safe to run again: finished steps are skipped.
#
#   ./install.sh --company company.yaml --domain ops.example.com --email it@example.com
#   ./install.sh --modules quality --company company.yaml --domain localhost --tls-internal    # one PC, no ERPNext
#
#   --modules LIST      what to install (ADR-0039): quality (问渠质量 + PLM, no ERPNext), erp (问渠 ERP + PLM) or
#                       quality,erp (both; the default). Asked in a terminal the first time when not given; kept in .env
#   --company FILE      the company manifest (python -m wqops.company template / import); required the first time
#   --domain NAME       the WenQuest Ops address; ERPNext gets erp.<NAME> unless --erp-domain is given
#   --erp-domain NAME
#   --email ADDRESS     contact for Let's Encrypt certificates (the domains must point at this server)
#   --tls-internal      self-signed certificate instead (intranet, testing)
#   --image TAG         hub image tag (default latest); --no-pull uses images already on this machine
#   --registry-token T  token for pulling the private hub image
#   --china             a deployment in China (ADR-0023): AI only through DeepSeek, no Microsoft/Google sign-in
#   --mirror REGISTRY   pull every image from this registry instead of Docker Hub and ghcr.io (in China, where those
#                       cannot be reached; the images are copied there by .github/workflows/images.yml), e.g.
#                       registry.cn-hangzhou.aliyuncs.com/wenquest
#   --edge              a module behind the server's own Caddy (ADR-0024): no ports 80/443, no certificates; our
#                       Caddy is qms-demo-edge on the external network qms-edge
#   --small             memory limits on every container, about 2.4 GB in all (ADR-0024)
#   --project NAME      the compose project name (default wqo; qms on the WenQuest server)
#   --keep-days N       keep the nightly backups this many days (default 14; ADR-0034 34c)
# --china, --mirror, --edge, --small and --project are kept in .env: running again needs only the other options.
# The first owner in the manifest gets a password: from WQO_OWNER_PASSWORD, or asked for when run in a terminal.
. "$(dirname "$0")/lib.sh"

IMAGE_GIVEN=0 REL_MODS="" KEEP_DAYS="" MODS="" COMPANY="" DOMAIN="" ERP_DOMAIN="" EMAIL="" TLS_INTERNAL=0 TAG=latest PULL=1 REG_TOKEN="${WQO_REGISTRY_TOKEN:-}" CHINA=0 MIRROR="" EDGE=0 SMALL=0 PROJ=""
# a release package (tools/bundles.py pack, issue #148) pins the hub version and says which package it is
if [ -f .release ]; then
    TAG=$(envval WQO_RELEASE_TAG .release); TAG=${TAG:-latest}
    REL_MODS=$(envval WQO_RELEASE_MODULES .release)
fi
while [ $# -gt 0 ]; do
    case "$1" in
        --modules) MODS=$2; shift 2 ;;
        --company) COMPANY=$(abspath "$2"); shift 2 ;;
        --domain) DOMAIN=$2; shift 2 ;;
        --erp-domain) ERP_DOMAIN=$2; shift 2 ;;
        --email) EMAIL=$2; shift 2 ;;
        --tls-internal) TLS_INTERNAL=1; shift ;;
        --image) TAG=$2; IMAGE_GIVEN=1; shift 2 ;;
        --no-pull) PULL=0; shift ;;
        --registry-token) REG_TOKEN=$2; shift 2 ;;
        --china) CHINA=1; shift ;;
        --mirror) MIRROR=${2%/}; shift 2 ;;
        --edge) EDGE=1; shift ;;
        --small) SMALL=1; shift ;;
        --project) PROJ=$2; shift 2 ;;
        --keep-days) KEEP_DAYS=$2; shift 2 ;;
        -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
        *) die "unknown option: $1 (see --help)" ;;
    esac
done

# ---------------------------------------------------------------- 0 what to install (ADR-0039, issue #145)
norm_modules() {   # quality / erp / both, any order, "+" or spaces allowed -> quality, erp or quality,erp
    local v q=0 e=0 one
    v=$(printf '%s' "$1" | tr 'A-Z+ ' 'a-z,,')
    [ "$v" != both ] || v=quality,erp
    IFS=, read -ra parts <<< "$v"
    for one in "${parts[@]}"; do
        case "$one" in quality) q=1 ;; erp) e=1 ;; "") ;; *) return 1 ;; esac
    done
    if [ $q = 1 ] && [ $e = 1 ]; then echo quality,erp; elif [ $q = 1 ]; then echo quality; elif [ $e = 1 ]; then echo erp
    else return 1; fi
}
[ -n "$MODS" ] || MODS=$(envval WQO_INSTALL)
[ -n "$MODS" ] || MODS=${REL_MODS:-}              # the package this release is (quality-cad -> quality, ...)
if [ -z "$MODS" ] && [ -t 0 ]; then
    echo "Which package? / 安装哪一套？"
    echo "  1) Quality (with PLM), no ERPNext / 问渠质量（含 PLM），不装 ERPNext"
    echo "  2) ERP (with PLM) / 问渠 ERP（含 PLM）"
    echo "  3) Quality + ERP on this server / 质量 + ERP，装在同一台"
    read -r -p "1, 2 or 3 [3]: " pick
    case "${pick:-3}" in 1) MODS=quality ;; 2) MODS=erp ;; 3) MODS=quality,erp ;; *) die "answer 1, 2 or 3" ;; esac
fi
MODS=$(norm_modules "${MODS:-quality,erp}") || die "--modules is quality, erp or quality,erp"
envset WQO_INSTALL "$MODS"
log "Installing: $MODS (PLM comes with it)"

# ---------------------------------------------------------------- 1 checks
log "Checking this server..."
command -v docker >/dev/null || die "Docker is missing. On Ubuntu: curl -fsSL https://get.docker.com | sh"
docker compose version >/dev/null 2>&1 || die "the docker compose plugin is missing"
command -v curl >/dev/null || die "curl is missing"
mem_gb=$(awk '/MemTotal/ {printf "%d", $2/1024/1024}' /proc/meminfo 2>/dev/null || echo 0)
if has_erp; then need_mem=7 need_disk=40; else need_mem=1 need_disk=10; fi    # 问渠质量 alone: caddy, db, hub
[ "$mem_gb" -ge "${WQO_MIN_MEM_GB:-$need_mem}" ] || die "${mem_gb} GB of memory; at least $((need_mem + 1)) GB is needed"
disk_gb=$(df -Pk "$WD" | awk 'NR==2 {printf "%d", $4/1024/1024}')
[ "$disk_gb" -ge "${WQO_MIN_DISK_GB:-$need_disk}" ] || die "${disk_gb} GB of free disk; at least $need_disk GB is needed"
[ -z "$COMPANY" ] || [ -f "$COMPANY" ] || die "no such company manifest: $COMPANY"
[ -n "$COMPANY" ] || [ -f company/company.yaml ] || die "give --company company.yaml (see docs/ops/README.md)"

# ---------------------------------------------------------------- 2 settings and secrets (generated once)
[ -n "$DOMAIN" ] || DOMAIN=$(envval WQO_DOMAIN)
[ -n "$DOMAIN" ] || die "give --domain"
[ -n "$ERP_DOMAIN" ] || ERP_DOMAIN=$(envval WQO_ERP_DOMAIN)
[ -n "$ERP_DOMAIN" ] || ERP_DOMAIN="erp.$DOMAIN"
envset WQO_DOMAIN "$DOMAIN"
envset WQO_ERP_DOMAIN "$ERP_DOMAIN"
# the compose project and files; what an earlier run chose stays unless given again
[ -z "$PROJ" ] || envset WQO_PROJECT "$PROJ"
files=$(envval WQO_COMPOSE_FILES); files=${files:-docker-compose.yml}
if [ "$EDGE" = 1 ] && [[ ":$files:" != *:docker-compose.edge.yml:* ]]; then files="$files:docker-compose.edge.yml"; fi
if [ "$SMALL" = 1 ] && [[ ":$files:" != *:docker-compose.small.yml:* ]]; then files="$files:docker-compose.small.yml"; fi
envset WQO_COMPOSE_FILES "$files"
if [[ ":$files:" == *:docker-compose.edge.yml:* ]]; then
    envset WQO_TLS edge                     # the server's own Caddy holds the certificates
    docker network inspect qms-edge >/dev/null 2>&1 || docker network create qms-edge >/dev/null
elif [ "$TLS_INTERNAL" = 1 ]; then envset WQO_TLS internal
elif [ -n "$EMAIL" ]; then envset WQO_TLS "$EMAIL"
elif [ -z "$(envval WQO_TLS)" ]; then die "give --email (Let's Encrypt) or --tls-internal"
fi
if [[ ":$files:" != *:docker-compose.edge.yml:* ]]; then   # without ERPNext Caddy serves only the WenQuest Ops address
    if has_erp; then envset WQO_CADDYFILE Caddyfile; else envset WQO_CADDYFILE Caddyfile.quality; fi
fi
[ -n "$MIRROR" ] || MIRROR=$(envval WQO_MIRROR)      # running again keeps the registry chosen the first time
# the hub image: WQO_HUB_IMAGE from the caller, else --image, else what this installation already runs (running again
# must not switch it to "latest": an upgrade is upgrade.sh's job), else the registry's image of the release or latest
hub_image() {
    local keep; keep=$(envval WQO_HUB_IMAGE)
    if [ -n "${WQO_HUB_IMAGE:-}" ]; then printf '%s' "$WQO_HUB_IMAGE"
    elif [ "$IMAGE_GIVEN" = 0 ] && [ -n "$keep" ]; then printf '%s' "$keep"
    else printf '%s/wenquest-ops-hub:%s' "$1" "$TAG"; fi
}
if [ -n "$MIRROR" ]; then
    envset WQO_MIRROR "$MIRROR"
    # the same images under one registry (images.yml copies them); the names keep their tags
    envset WQO_HUB_IMAGE "$(hub_image "$MIRROR")"
    envset WQO_ERP_IMAGE "$MIRROR/erpnext:v16.34.1"
    envset WQO_CADDY_IMAGE "$MIRROR/caddy:2.10-alpine"
    envset WQO_DB_IMAGE "$MIRROR/postgres:16-alpine"
    envset WQO_MARIADB_IMAGE "$MIRROR/mariadb:11.8"
    envset WQO_REDIS_IMAGE "$MIRROR/redis:6.2-alpine"
else
    envset WQO_HUB_IMAGE "$(hub_image ghcr.io/eddiezgq)"
fi
if [ "$CHINA" = 1 ]; then envset WQO_DEPLOYMENT cn; fi
for k in WQO_DB_PASSWORD WQO_SECRET WQO_ERP_SSO_SECRET ERP_DB_ROOT_PASSWORD; do
    [ -n "$(envval "$k")" ] || envset "$k" "$(rand 32)"
done
[ -n "$(envval ERP_ADMIN_PASSWORD)" ] || envset ERP_ADMIN_PASSWORD "$(rand 20)"

# ---------------------------------------------------------------- 3 images and the company manifest
if [ "$PULL" = 1 ]; then
    host=ghcr.io; [ -z "$MIRROR" ] || host=${MIRROR%%/*}
    [ -z "$REG_TOKEN" ] || printf '%s' "$REG_TOKEN" | docker login "$host" -u "${WQO_REGISTRY_USER:-wqo}" --password-stdin >/dev/null
    log "Pulling images (5-10 minutes the first time)..."
    dc pull --quiet
fi
if [ -n "$COMPANY" ]; then log "Checking the company manifest..."; company_put "$COMPANY"; fi
log "Domains: $DOMAIN and $ERP_DOMAIN; certificate: $(envval WQO_TLS)"

# ---------------------------------------------------------------- 4 ERPNext (not when 问渠质量 is installed on its own)
if has_erp; then
log "Starting ERPNext..."
workers=(erp-queue-short erp-queue-long)
if small; then
    workers=(erp-queue-long)                 # one worker takes every queue (docker-compose.small.yml)
    # creating the site and the setup wizard need more memory than ERPNext needs afterwards
    if ! dc exec -T erp-backend test -f sites/frontend/site_config.json 2>/dev/null; then export WQO_ERP_BACKEND_MEM=1536m; fi
fi
dc up -d erp-db erp-redis-cache erp-redis-queue
dc up -d erp-configurator
dc up -d erp-backend erp-websocket "${workers[@]}" erp-scheduler erp-frontend
for _ in $(seq 1 60); do dc exec -T erp-backend true 2>/dev/null && break; sleep 3; done
if ! dc exec -T erp-backend test -d sites/frontend; then
    log "Creating the ERPNext site (3-5 minutes)..."
    dc exec -T erp-backend bench new-site --mariadb-user-host-login-scope='%' \
        --admin-password="$(envval ERP_ADMIN_PASSWORD)" \
        --db-root-username=root --db-root-password="$(envval ERP_DB_ROOT_PASSWORD)" \
        --install-app erpnext --set-default frontend
fi
setup=$(bench_exec frappe.is_setup_complete 2>/dev/null | tail -n 1 || true)
if [ "$setup" != "true" ] && [ "$setup" != "True" ] && [ "$setup" != "1" ]; then
    log "Running the ERPNext setup wizard for the company..."
    wiz=$(dc run --rm --no-deps -T hub python -m wqops.erp_setup wizard-args /company/company.yaml)
    bench_exec frappe.desk.page.setup_wizard.setup_wizard.initialize_system_settings_and_user \
        --kwargs "$(printf '%s\n' "$wiz" | sed -n 1p)"
    bench_exec frappe.desk.page.setup_wizard.setup_wizard.setup_complete --kwargs "$(printf '%s\n' "$wiz" | sed -n 2p)"
fi
if [ -n "${WQO_ERP_BACKEND_MEM:-}" ]; then
    unset WQO_ERP_BACKEND_MEM
    log "Back to the small memory limit for ERPNext..."
    dc up -d erp-backend
    for _ in $(seq 1 60); do dc exec -T erp-backend true 2>/dev/null && break; sleep 3; done
fi
dc exec -T erp-backend bench --site frontend set-config host_name "https://$ERP_DOMAIN" >/dev/null
erp_quiet_onboarding
if [ -z "$(envval WQO_ERP_API_KEY)" ]; then
    log "Creating the API key the hub uses to talk to ERPNext..."
    keys=$(bench_exec frappe.core.doctype.user.user.generate_keys --args "['Administrator']" | tail -n 1)
    envset WQO_ERP_API_KEY "$(printf '%s' "$keys" | python3 -c 'import json,sys; print(json.load(sys.stdin)["api_key"])')"
    envset WQO_ERP_API_SECRET "$(printf '%s' "$keys" | python3 -c 'import json,sys; print(json.load(sys.stdin)["api_secret"])')"
fi
fi   # has_erp

# ---------------------------------------------------------------- 5 hub, entry point, the business in ERPNext
log "Starting the hub..."
dc up -d db hub caddy
if has_erp; then
    log "Creating warehouses, departments and addresses in ERPNext..."
    ok=0
    for i in 1 2 3 4 5; do
        if dc exec -T hub python -m wqops.erp_setup apply /company/company.yaml; then ok=1; break; fi
        log "not yet, retrying in 20 s ($i)..."; sleep 20
    done
    [ "$ok" = 1 ] || die "could not create the business in ERPNext (see above)"
fi
for _ in $(seq 1 60); do
    dc exec -T hub python -c "import urllib.request; urllib.request.urlopen('http://localhost:8100/api/health', timeout=5)" \
        >/dev/null 2>&1 && break
    sleep 5
done

# ---------------------------------------------------------------- 6 the first owner's password
has_pw=$(dc exec -T hub python -c "
import os
from wqops.hub import db, accounts
c = db.connect(os.environ['WQO_DB'])
print(int(bool(c.execute(\"select 1 from users where 'owner' = any(roles) and password_hash is not null\").fetchone())))
" 2>/dev/null | tail -n 1 || echo 0)
if [ "$has_pw" != 1 ]; then
    pw="${WQO_OWNER_PASSWORD:-}"
    if [ -z "$pw" ] && [ -t 0 ]; then
        read -r -s -p "Password for the owner in company.yaml (10+ characters, letters and digits): " pw; echo
    fi
    if [ -n "$pw" ]; then
        printf '%s\n' "$pw" | dc exec -T hub python -m wqops.hub.accounts set-owner-password || die "could not set the owner password"
    else
        log "No owner password set yet. Set it with:"
        log "  echo 'the password' | docker compose -p $(project) exec -T hub python -m wqops.hub.accounts set-owner-password"
    fi
fi

if [ -n "$KEEP_DAYS" ]; then
    [[ "$KEEP_DAYS" =~ ^[1-9][0-9]*$ ]] || die "--keep-days is a whole number of days"
    envset WQO_KEEP_DAYS "$KEEP_DAYS"
fi
"$WD/backup.sh" >/dev/null && log "First backup done (backups/)"
# every night at 02:30 (ADR-0034 34c); one line per installation, so running again does not add another
line="30 2 * * * $WD/backup.sh >> $WD/backups/backup.log 2>&1"
days=$(envval WQO_KEEP_DAYS); days=${days:-14}
if [ -w /etc/cron.d ]; then
    printf '%s\n' "${line/\* \* \* /* * * root }" > "/etc/cron.d/wenquest-ops-backup-$(project)"
    log "Nightly backup at 02:30: /etc/cron.d/wenquest-ops-backup-$(project) (kept $days days)"
elif command -v crontab >/dev/null; then
    { crontab -l 2>/dev/null | grep -vF "$WD/backup.sh" || true; echo "$line"; } | crontab -
    log "Nightly backup at 02:30 (your crontab; kept $days days)"
else
    log "note: no cron on this machine; run $WD/backup.sh every day (docs/ops/README.md, Backup)"
fi
envset WQO_INSTALLED "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
log "Installed:"
log "  WenQuest Ops  https://$DOMAIN (sign in as the owner in company.yaml)"
if has_erp; then
    log "  ERPNext       https://$ERP_DOMAIN (user Administrator; password is ERP_ADMIN_PASSWORD in $WD/.env)"
else
    log "  No ERPNext: items, suppliers and customers are kept in WenQuest Ops (Objects > Master data)"
fi
log "  Health check  https://$DOMAIN/api/health"
log "  Open source   https://$DOMAIN/help/about (components and licenses; THIRD_PARTY_NOTICES.md in the hub image)"
"$WD/status.sh"
