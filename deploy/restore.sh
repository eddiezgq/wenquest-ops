#!/usr/bin/env bash
# Restore from a backup: ./restore.sh backups/wqo-<time>.tar.gz | latest | YYYY-MM-DD [--yes]
#   a date restores the newest backup made that day (ADR-0034 34c); ./restore.sh --list shows them
# Restores the hub database, the document library files and ERPNext. The configuration in the backup (.env, company manifest) is unpacked into
# backups/restore-<time>/ for comparison and is NOT copied over the current one.
. "$(dirname "$0")/lib.sh"
arg=${1:?usage: ./restore.sh backups/wqo-<time>.tar.gz | latest | YYYY-MM-DD [--yes]}
if [ "$arg" = --list ]; then ls -1t backups/wqo-*.tar.gz 2>/dev/null || echo "no backups yet"; exit 0; fi
picked=$(pick_backup "$arg")
[ -n "$picked" ] || die "no backup for $arg (./restore.sh --list shows them)"
[ "$picked" = "$arg" ] || log "Restoring $picked"
arg=$picked
f=$(abspath "$arg")
[ -f "$f" ] || f="$WD/$arg"              # also accept a path relative to the install directory
[ -f "$f" ] || die "no such backup: $arg"
work="backups/restore-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$work" && tar -xzf "$f" -C "$work"
if [ "${2:-}" != "--yes" ]; then
    read -r -p "This overwrites the current hub and ERPNext data. Type yes to continue: " ok
    [ "$ok" = yes ] || die "not restored"
fi
files="$(dirname "$f")/files"
[ -d "$files" ] || files="$WD/backups/files"
if [ -f "$work/hub-files.list" ]; then            # before anything is overwritten: is every file of that day there?
    lost=$(while read -r x; do [ -f "$files/$x" ] || echo "$x"; done < "$work/hub-files.list" | wc -l)
    [ "$lost" = 0 ] || die "$lost document files of this backup are not in $files; nothing restored"
fi
log "Restoring the hub database..."
dc stop hub
# into an empty database: restoring over the current one with --clean could not drop a table that a newer table points
# to, so that table kept its newer columns while the list of migrations went back, and the hub then failed to start
# on a migration it had already applied (the demo's nightly reset of 2026-11-10, WenQuest round 132)
dc exec -T db psql -q -v ON_ERROR_STOP=1 -U wqo -d wqo -c 'drop schema public cascade' -c 'create schema public' \
    || die "could not empty the hub database; nothing restored"
dc exec -T db pg_restore -U wqo -d wqo --no-owner < "$work/wqo.dump" || true    # notices about the schema itself
dc exec -T db psql -q -t -U wqo -d wqo -c 'select count(*) from schema_migrations' > /dev/null \
    || die "the hub database did not come back from $f"
if [ -f "$work/hub-files.list" ]; then
    log "Restoring the document library files..."
    dc run --rm --no-deps -T --entrypoint sh hub -c \
        'mkdir -p /data/files && find /data/files -mindepth 1 -delete && tar -xf - -C /data/files' \
        < <(tar -cf - -C "$files" -T "$work/hub-files.list")
elif [ -f "$work/hub-files.tar" ]; then           # made before each file was kept once; older ones have none
    log "Restoring the document library files..."
    dc run --rm --no-deps -T --entrypoint sh hub -c 'find /data/files -mindepth 1 -delete && tar -xf - -C /data' \
        < "$work/hub-files.tar"
fi
if has_erp && [ -f "$work/erpnext.tar" ]; then        # 问渠质量 on its own has no ERPNext (ADR-0039)
    log "Restoring ERPNext..."
    dc exec -T erp-backend bash -c 'rm -rf /tmp/rs && mkdir -p /tmp/rs' && dc exec -T erp-backend bash -c 'cd /tmp/rs && tar -xf -' < "$work/erpnext.tar"
    db=$(dc exec -T erp-backend bash -c 'ls -t /tmp/rs/*-database.sql.gz | head -n 1')
    pub=$(dc exec -T erp-backend bash -c 'ls -t /tmp/rs/*-files.tar 2>/dev/null | grep -v private | head -n 1' || true)
    priv=$(dc exec -T erp-backend bash -c 'ls -t /tmp/rs/*-private-files.tar 2>/dev/null | head -n 1' || true)
    dc exec -T erp-backend bench --site frontend restore "$db" --db-root-username root \
        --db-root-password "$(envval ERP_DB_ROOT_PASSWORD)" ${pub:+--with-public-files "$pub"} ${priv:+--with-private-files "$priv"}
elif has_erp; then
    log "note: this backup has no ERPNext part; ERPNext is left as it is"
fi
dc up -d hub
log "Restore done; the configuration from the backup is in $work/ (env, config.tar)"
