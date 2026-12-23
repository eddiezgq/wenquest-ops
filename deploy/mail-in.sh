#!/usr/bin/env bash
# The mail receiver of a server with pilot companies (ADR-0062): one small container on port 25 that takes mail only
# for readings-<secret>@<id>.<domain> and hands it to that company. It sends and keeps nothing. Run in a company's folder:
#   ./mail-in.sh on       this company may receive mail; starts the receiver, or renews it with this company's image
#   ./mail-in.sh renew    the same, only when this company has it on (after an upgrade)
#   ./mail-in.sh off      this company no longer offers an address; the receiver stays for the others
. "$(dirname "$0")/lib.sh"
NAME=qms-mail-in
case "${1:-}" in
on|renew)
    dom=$(envval WQO_DOMAIN)
    if [ "$1" = renew ] && [ -z "$(envval WQO_MAIL_DOMAIN)" ]; then exit 0; fi
    [[ "$dom" == *.*.* ]] || die "WQO_DOMAIN is not <id>.<domain>"
    img=$(envval WQO_HUB_IMAGE); [ -n "$img" ] || die "WQO_HUB_IMAGE is not set in .env"
    if [ "$(envval WQO_MAIL_DOMAIN)" != "$dom" ]; then envset WQO_MAIL_DOMAIN "$dom"; dc up -d hub; fi
    docker rm -f "$NAME" >/dev/null 2>&1 || true
    docker run -d --name "$NAME" --restart unless-stopped --memory 160m --read-only --tmpfs /tmp --cap-drop ALL \
        --security-opt no-new-privileges --log-opt max-size=2m --log-opt max-file=2 \
        -e "WQO_MAIL_SUFFIX=${dom#*.}" -p 25:2525 "$img" python -m wqops.mailin >/dev/null
    for _ in $(seq 1 20); do
        if (exec 3<>/dev/tcp/127.0.0.1/25 && IFS= read -r -t 5 hi <&3 && [[ "$hi" == 220* ]]) 2>/dev/null; then
            log "mail for *.${dom#*.} is received on port 25"; exit 0
        fi
        sleep 1
    done
    docker logs --tail 20 "$NAME" >&2 || true
    die "the mail receiver does not answer on port 25" ;;
off)
    envset WQO_MAIL_DOMAIN ""; dc up -d hub; log "this company receives no mail" ;;
*) sed -n '2,7p' "$0"; exit 1 ;;
esac
