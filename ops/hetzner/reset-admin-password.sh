#!/bin/sh
# Set a new DISPATCH admin password in production. Run from your Mac:
#   sh ops/hetzner/reset-admin-password.sh
# Prompts inside the container (nothing lands in shell history or arguments), writes the hash to
# admin_settings, then restarts web because the hash is cached in-process.
set -eu
HOST="${HETZNER_HOST:-root@89.167.23.152}"
ssh -t "$HOST" "cd /opt/dispatch/app/ops/hetzner && docker compose -p dispatch exec web python -c '
import getpass, sys
from weeklyamp.web.deps import get_repo
from weeklyamp.web.security import hash_password, verify_password
p = getpass.getpass(\"New admin password (12+ characters): \")
if len(p) < 12 or len(p.encode()) > 72: sys.exit(\"Must be 12 characters to 72 bytes. Nothing changed.\")
if p != getpass.getpass(\"Again: \"): sys.exit(\"They do not match. Nothing changed.\")
r = get_repo()
r.set_admin_setting(\"admin_password_hash\", hash_password(p))
if not verify_password(p, r.get_admin_setting(\"admin_password_hash\")): sys.exit(\"Saved value did not verify.\")
print(\"Password saved and verified.\")
' && docker compose -p dispatch restart web"
