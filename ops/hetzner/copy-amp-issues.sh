#!/bin/sh
# Copy AMP issues from the local database (data/weeklyamp.db) into production. Run from your Mac:
#   sh ops/hetzner/copy-amp-issues.sh            # copies every local AMP issue
#   sh ops/hetzner/copy-amp-issues.sh 1 2        # copies only these local ids
# An issue whose date already exists in production is skipped, never overwritten.
# A local row stuck at "generating"/"queued" is copied as a draft ready for review.
set -eu
HOST="${HETZNER_HOST:-root@89.167.23.152}"
cd "$(dirname "$0")/../.."

python3 - "$@" <<'PY' > /tmp/dispatch-amp-export.json
import json, sqlite3, sys
ids = [int(a) for a in sys.argv[1:]]
db = sqlite3.connect("data/weeklyamp.db"); db.row_factory = sqlite3.Row
q = "SELECT * FROM amp_issues" + (f" WHERE id IN ({','.join('?' * len(ids))})" if ids else "") + " ORDER BY issue_date"
rows = []
for r in db.execute(q, ids):
    r = dict(r)
    r.pop("id", None); r.pop("created_at", None)
    if r["status"] in ("generating", "queued") and r.get("html_content"):
        r["status"], r["progress"], r["error"] = "draft", "Ready for review", ""
    rows.append(r)
json.dump(rows, sys.stdout)
sys.stderr.write(f"Exporting {len(rows)} issue(s): " + ", ".join(f"{r['kind']} #{r['issue_number']} ({r['issue_date']})" for r in rows) + "\n")
PY

ssh "$HOST" "cd /opt/dispatch/app/ops/hetzner && docker compose -p dispatch exec -T web python -c '
import json, sys
from weeklyamp.web.deps import get_repo
rows = json.load(sys.stdin)
conn = get_repo()._conn()
try:
    for r in rows:
        if conn.execute(\"SELECT id FROM amp_issues WHERE issue_date = ?\", (r[\"issue_date\"],)).fetchone():
            print(\"skipped (date already in production):\", r[\"kind\"], r[\"issue_number\"], r[\"issue_date\"]); continue
        cols = list(r)
        conn.execute(\"INSERT INTO amp_issues (\" + \", \".join(cols) + \") VALUES (\" + \", \".join(\"?\" * len(cols)) + \")\", [r[c] for c in cols])
        print(\"copied:\", r[\"kind\"], r[\"issue_number\"], r[\"issue_date\"])
    conn.commit()
finally:
    conn.close()
'" < /tmp/dispatch-amp-export.json
rm -f /tmp/dispatch-amp-export.json
