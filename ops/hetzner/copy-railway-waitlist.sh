#!/bin/sh
# Copy the launch waitlist from the old Railway deployment into production
# on Hetzner, so nobody who signed up on Railway after the 2026-10-20 move
# is lost. Run from the project folder on your Mac (needs the railway CLI,
# logged in and linked to the TrueFans-Newsletters project, and psql):
#   sh ops/hetzner/copy-railway-waitlist.sh
# Insert-only: an email already on the Hetzner list is skipped, never changed.
# Reads Railway; changes nothing there. Run it again just before shutting
# Railway down to catch the last signups.
set -eu
HOST="${HETZNER_HOST:-root@89.167.23.152}"
OUT="${TMPDIR:-/tmp}/dispatch-railway-waitlist.json"
cd "$(dirname "$0")/../.."

URL="$(railway variables --service Postgres --kv 2>/dev/null | sed -n 's/^DATABASE_PUBLIC_URL=//p')"
[ -n "$URL" ] || { echo "Couldn't read DATABASE_PUBLIC_URL from Railway (try: railway login, railway link)"; exit 1; }

psql "$URL" -At -c "SELECT COALESCE(json_agg(json_build_object(
    'email', email, 'source', source, 'referrer', referrer, 'notified', notified,
    'created_at', to_char(created_at, 'YYYY-MM-DD HH24:MI:SS'))), '[]') FROM launch_waitlist" > "$OUT"
python3 -c "import json,sys; r=json.load(open(sys.argv[1])); print(f'Railway has {len(r)} waitlist signup(s)')" "$OUT"

ssh "$HOST" "cd /opt/dispatch/app/ops/hetzner && docker compose -p dispatch exec -T web python -c '
import json, sys
from weeklyamp.web.deps import get_repo
rows = json.load(sys.stdin)
conn = get_repo()._conn()
added = 0
try:
    for r in rows:
        if conn.execute(\"SELECT 1 FROM launch_waitlist WHERE LOWER(email) = LOWER(?)\", (r[\"email\"],)).fetchone():
            continue
        conn.execute(\"INSERT INTO launch_waitlist (email, source, referrer, notified, created_at) VALUES (?, ?, ?, ?, ?)\",
                     (r[\"email\"], r[\"source\"] or \"coming-soon\", r[\"referrer\"] or \"\", r[\"notified\"] or 0, r[\"created_at\"]))
        added += 1
        print(\"added:\", r[\"email\"], r[\"created_at\"])
    conn.commit()
finally:
    conn.close()
total = get_repo().get_launch_waitlist_count()
print(f\"{added} new on Hetzner; the list now has {total}.\")
'" < "$OUT"
rm -f "$OUT"
