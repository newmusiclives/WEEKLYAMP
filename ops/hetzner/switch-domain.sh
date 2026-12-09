#!/bin/sh
# Put DISPATCH on its own domain. Run from the project folder on your Mac,
# AFTER the domain's A record points at the server:
#   sh ops/hetzner/switch-domain.sh                       # truefansdispatch.com
#   sh ops/hetzner/switch-domain.sh example.com           # another domain
#
# 1. Checks the domain (and www) already resolve to the server; stops if not,
#    so Caddy never chases certificates for a name that isn't ours yet.
# 2. Adds the domain to DISPATCH's block in the shared hub Caddyfile (the
#    sslip.io address keeps working), validates it, reloads Caddy. A backup
#    of the Caddyfile is kept next to it.
# 3. Sets WEEKLYAMP_SITE_DOMAIN and WEEKLYAMP_PLAUSIBLE_DOMAIN in dispatch.env
#    (backup kept), restarts DISPATCH, and checks https://<domain>/health.
#
# Touches only DISPATCH's own Caddy block and env file. Safe to re-run.
set -eu
DOMAIN="${1:-truefansdispatch.com}"
HOST="${HETZNER_HOST:-root@89.167.23.152}"
IP="${HOST#*@}"
cd "$(dirname "$0")/../.."

echo "== checking DNS for $DOMAIN"
for name in "$DOMAIN" "www.$DOMAIN"; do
  got="$(dig +short A "$name" | tail -1)"
  if [ "$got" != "$IP" ]; then
    echo "   $name resolves to '${got:-nothing}', not $IP."
    echo "   Point an A record for $name at $IP (DNS only, no proxy), wait for it, then run this again."
    exit 1
  fi
  echo "   $name -> $IP ok"
done

echo "== adding $DOMAIN to the Caddy block and reloading Caddy"
ssh "$HOST" DOMAIN="$DOMAIN" sh -s <<'REMOTE'
set -eu
CF=/opt/tfc-hub/app/ops/hetzner/Caddyfile
OLD='dispatch.89-167-23-152.sslip.io {'
NEW="$DOMAIN, www.$DOMAIN, dispatch.89-167-23-152.sslip.io {"
if grep -qF "$NEW" "$CF"; then
  echo "   already there"
else
  grep -qF "$OLD" "$CF" || { echo "   DISPATCH block not found in $CF; nothing changed"; exit 1; }
  cp "$CF" "$CF.bak-$(date +%Y%m%d-%H%M%S)"
  python3 - "$CF" "$OLD" "$NEW" <<'PY'
import sys
path, old, new = sys.argv[1:]
text = open(path).read()
open(path, "w").write(text.replace(old, new, 1))
PY
fi
docker exec tfc-hub-caddy-1 caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
docker exec tfc-hub-caddy-1 caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
echo "   Caddy reloaded"

echo "== setting the site domain and restarting DISPATCH"
ENV=/opt/dispatch/dispatch.env
cp "$ENV" "$ENV.bak-$(date +%Y%m%d-%H%M%S)"
setvar() {
  if grep -q "^$1=" "$ENV"; then sed -i "s|^$1=.*|$1=$2|" "$ENV"; else echo "$1=$2" >> "$ENV"; fi
}
setvar WEEKLYAMP_SITE_DOMAIN "https://$DOMAIN"
setvar WEEKLYAMP_PLAUSIBLE_DOMAIN "$DOMAIN"
cd /opt/dispatch/app/ops/hetzner
docker compose -p dispatch up -d web
for i in $(seq 1 45); do curl -sf http://127.0.0.1:8090/health/ready >/dev/null && break; sleep 2; done
REMOTE

echo "== checking https://$DOMAIN (the first certificate can take a minute)"
for i in $(seq 1 30); do
  if curl -sf "https://$DOMAIN/health" >/dev/null; then
    echo "   https://$DOMAIN is up"
    echo
    echo "Next: in ~/Documents/Projects/TFC-LIVE-MUSIC-HUB make the same change to ops/hetzner/Caddyfile"
    echo "and commit it, so the next hub deploy doesn't undo it. Then add $DOMAIN as a site in Plausible."
    exit 0
  fi
  sleep 4
done
echo "   https://$DOMAIN didn't answer yet. Check: ssh $HOST docker logs --tail 50 tfc-hub-caddy-1"
exit 1
