#!/usr/bin/env bash
# Back up the hub database and document files, ERPNext (database and files) and the configuration to
# backups/wqo-<time>.tar.gz.
# Keeps the backups of the last WQO_KEEP_DAYS days (default 14; the newest is always kept), and at most WQO_KEEP files
# when that is set. install.sh puts it in cron every night (ADR-0034 34c); by hand, e.g.:
#   echo "30 2 * * * root /opt/wenquest-ops/backup.sh" > /etc/cron.d/wenquest-ops-backup
# WQO_BACKUP_COPY_TO in .env: also copy each backup there (another disk, a mounted bucket). Nothing is deleted there.
. "$(dirname "$0")/lib.sh"
ts=$(date +%Y%m%d-%H%M%S)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
log "Backing up the hub database..."
dc exec -T db pg_dump -U wqo -d wqo -Fc > "$work/wqo.dump"
log "Backing up the document library files..."
# each file once (ADR-0054): a file's name is its SHA-256 and it never changes, so backups/files gets the new ones and
# the archive only the list; copy backups/files along with an archive you move elsewhere
mkdir -p backups/files && chmod 700 backups/files
dc exec -T hub sh -c 'cd /data/files 2>/dev/null && find . -type f ! -name "*.part" || true' | sort > "$work/hub-files.list"
(cd backups/files && find . -type f) | sort > "$work/have"
comm -23 "$work/hub-files.list" "$work/have" > "$work/new"
if [ -s "$work/new" ]; then
    dc exec -T hub tar -cf - -C /data/files -T - < "$work/new" | tar -xf - -C backups/files
    (cd backups/files && while read -r f; do
        n=$(basename "$f"); [[ "$n" =~ ^[0-9a-f]{64}$ ]] || continue
        [ "$(sha256sum < "$f" | cut -c1-64)" = "$n" ] || { rm -f "$f"; echo "$f"; }
    done < "$work/new") > "$work/bad"
    [ ! -s "$work/bad" ] || die "these files did not copy whole; run the backup again: $(tr '\n' ' ' < "$work/bad")"
    log "$(wc -l < "$work/new") new files copied"
fi
rm -f "$work/have" "$work/new" "$work/bad"
if has_erp; then        # 问渠质量 on its own has no ERPNext (ADR-0039)
    log "Backing up ERPNext..."
    dc exec -T erp-backend bench --site frontend backup --with-files >/dev/null
    dc exec -T erp-backend bash -c 'cd sites/frontend/private/backups && tar -cf - $(ls -t | head -n 4)' > "$work/erpnext.tar"
fi
cp .env "$work/env"
tar -cf "$work/config.tar" company Caddyfile* docker-compose*.yml 2>/dev/null || true
tar -czf "backups/wqo-$ts.tar.gz" -C "$work" .
chmod 600 "backups/wqo-$ts.tar.gz"
before=$(ls -1 backups/*.tar.gz | wc -l)
days=${WQO_KEEP_DAYS:-$(envval WQO_KEEP_DAYS)}; days=${days:-14}
find backups -maxdepth 1 -name 'wqo-*.tar.gz' -mtime +"$((days - 1))" ! -name "wqo-$ts.tar.gz" -delete
[ -z "${WQO_KEEP:-}" ] || ls -1t backups/wqo-*.tar.gz | tail -n +"$(( WQO_KEEP + 1 ))" | xargs -r rm -f
if [ "$(ls -1 backups/*.tar.gz | wc -l)" != "$before" ]; then      # a backup went: files no remaining one lists go too
    for a in backups/*.tar.gz; do tar -xzOf "$a" ./hub-files.list 2>/dev/null || true; done | sort -u > "$work/keep"
    (cd backups/files && find . -type f) | sort | comm -23 - "$work/keep" | (cd backups/files && xargs -r -d '\n' rm -f)
fi
to=${WQO_BACKUP_COPY_TO:-$(envval WQO_BACKUP_COPY_TO)}      # .env: the nightly run has no other way to know it
if [ -n "$to" ]; then
    [ -d "$to" ] || die "the backup is made, but not copied: $to is not there (is the disk or share mounted?)"
    cp "backups/wqo-$ts.tar.gz" "$to/" && mkdir -p "$to/files" && cp -Rn backups/files/. "$to/files/" \
        || die "the backup is made, but the copy to $to is not whole"
    log "Copied to $to"
fi
log "Backup done: backups/wqo-$ts.tar.gz"
echo "backups/wqo-$ts.tar.gz"
