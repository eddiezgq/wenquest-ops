#!/usr/bin/env bash
# A CI runner sometimes comes with port 443 taken, and the installation then fails for a reason that is not ours.
# Say who holds it, stop the usual web servers, then whatever is left. Only for throw-away CI machines.
set -uo pipefail
[ "${CI:-}" = true ] || { echo "only on a CI machine"; exit 1; }
held() { sudo ss -Hltnp 'sport = :443'; }
for _ in 1 2 3; do
    who=$(held); [ -n "$who" ] || { echo "port 443 is free"; exit 0; }
    echo "::notice title=port 443 was taken::$who"
    sudo systemctl stop nginx apache2 caddy haproxy 2>/dev/null
    [ -z "$(held)" ] || sudo fuser -k 443/tcp 2>/dev/null
    sleep 2
done
held; echo "port 443 is still taken"; exit 1
