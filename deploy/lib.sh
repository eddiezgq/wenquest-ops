# shellcheck shell=bash
# Shared helpers for the WenQuest Ops deployment scripts. Sourced, never run directly.
# The install directory is the directory holding these scripts (e.g. /opt/wenquest-ops).
set -euo pipefail

WD="${WQO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
CALLER_PWD=$PWD
abspath() { case "$1" in /*) printf '%s' "$1" ;; *) printf '%s/%s' "$CALLER_PWD" "$1" ;; esac; }
cd "$WD"
mkdir -p backups company

log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }

envval() {   # read one key from .env without sourcing it
    local line
    line=$(grep -E "^$1=" "${2:-.env}" 2>/dev/null | tail -n 1 || true)
    printf '%s' "${line#*=}"
}

envset() {
    touch .env && chmod 600 .env
    local v=${2//|/\\|}
    if grep -qE "^$1=" .env; then
        sed -i "s|^$1=.*|$1=$v|" .env
    else
        printf '%s=%s\n' "$1" "$2" >> .env
    fi
}

rand() { tr -dc 'A-Za-z0-9' < /dev/urandom | head -c "${1:-24}" || true; }

# The compose project and files (ADR-0024): install.sh keeps them in .env (WQO_PROJECT, WQO_COMPOSE_FILES with ":"
# between files) for a module on a shared server, e.g. qms with docker-compose.edge.yml and docker-compose.small.yml.
project() { local p; p=$(envval WQO_PROJECT); printf '%s' "${p:-wqo}"; }
# What is installed (ADR-0039, issue #145): WQO_INSTALL is quality, erp or quality,erp; empty = both (installations
# made before #145). Without ERP the ERPNext services (compose profile "erp") are not started and not backed up.
installed() { local m; m=$(envval WQO_INSTALL); printf '%s' "${m:-quality,erp}"; }
has_erp() { case ",$(installed)," in *,erp,*) return 0 ;; *) return 1 ;; esac; }
has_quality() { case ",$(installed)," in *,quality,*) return 0 ;; *) return 1 ;; esac; }
dc() {
    local list one dc_files=() dc_args=()
    list=$(envval WQO_COMPOSE_FILES)
    IFS=: read -ra dc_files <<< "${list:-docker-compose.yml}"
    for one in "${dc_files[@]}"; do dc_args+=(-f "$one"); done
    if has_erp; then dc_args+=(--profile erp); fi
    docker compose -p "$(project)" --env-file .env "${dc_args[@]}" "$@"
}
small() { case ":$(envval WQO_COMPOSE_FILES):" in *:docker-compose.small.yml:*) return 0 ;; *) return 1 ;; esac; }

# The backup to restore (ADR-0034 34c): a file, "latest", or a date (YYYY-MM-DD: the newest backup of that day)
pick_backup() {
    local want=$1 f
    case "$want" in
        latest) ls -1 backups/wqo-*.tar.gz 2>/dev/null | sort | tail -n 1 ;;   # the names sort by time
        [0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9])
            f=$(ls -1 backups/wqo-"${want//-/}"-*.tar.gz 2>/dev/null | sort | tail -n 1)
            printf '%s' "$f" ;;
        *) printf '%s' "$want" ;;
    esac
}

# Wait for the hub's health check (inside its container, so it works with any address and certificate)
hub_healthy() {
    local tries=${1:-60} i
    for ((i = 0; i < tries; i++)); do
        dc exec -T hub python -c "import urllib.request; urllib.request.urlopen('http://localhost:8100/api/health', timeout=5)" \
            >/dev/null 2>&1 && return 0
        sleep 5
    done
    return 1
}

# Run a Python function inside ERPNext (bench execute) and print its return value
bench_exec() { dc exec -T erp-backend bench --site frontend execute "$@"; }

# Validate a company manifest with the hub image, then install it as company/company.yaml
company_put() {
    cp "$1" company/company.new.yaml && chmod 644 company/company.new.yaml
    if ! dc run --rm --no-deps -T hub python -m wqops.company check /company/company.new.yaml; then
        rm -f company/company.new.yaml
        die "the company manifest has errors (listed above); fix them and run again"
    fi
    mv company/company.new.yaml company/company.yaml
}

# ERPNext's own onboarding panel ("Setup Company", "Invite Users" ...) repeats our guided setup and is only partly in
# Chinese, so it is switched off (ADR-0025). Harmless when already off.
erp_quiet_onboarding() {
    bench_exec frappe.db.set_single_value --args "['System Settings', 'enable_onboarding', 0]" >/dev/null 2>&1 \
        || log "note: could not switch off ERPNext's onboarding panel"
}
