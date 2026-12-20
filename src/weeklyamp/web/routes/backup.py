"""Export/backup routes (admin)."""

from __future__ import annotations

import csv
import io
import json
import logging
import re
from datetime import datetime, timezone

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, Response

from weeklyamp.web.deps import get_config, get_repo, render

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/", response_class=HTMLResponse)
async def backup_page():
    cfg = get_config()
    repo = get_repo()

    # Fetch recent exports
    try:
        conn = repo._conn()
        exports = conn.execute(
            "SELECT * FROM export_log ORDER BY created_at DESC LIMIT 20"
        ).fetchall()
        exports = [dict(r) for r in exports]
        conn.close()
    except Exception:
        exports = []

    return render("backup.html", exports=exports, config=cfg)


@router.post("/subscribers")
async def export_subscribers():
    """Export all subscribers as a CSV download."""
    repo = get_repo()

    try:
        conn = repo._conn()
        rows = conn.execute(
            "SELECT email, status, subscribed_at, synced_at FROM subscribers ORDER BY email"
        ).fetchall()
        rows = [dict(r) for r in rows]
        conn.close()

        # Build CSV
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=["email", "status", "subscribed_at", "synced_at"])
        writer.writeheader()
        for row in rows:
            writer.writerow(row)

        csv_content = output.getvalue()

        # Log the export
        _log_export(repo, "subscribers", len(rows), len(csv_content.encode("utf-8")))

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        return Response(
            content=csv_content,
            media_type="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename=subscribers_{timestamp}.csv",
            },
        )
    except Exception as exc:
        return render("partials/alert.html",
            message=f"Export failed: {exc}", level="error")


# Logins stay out of a file that gets downloaded and passed around.
_SECRET = re.compile(r"password|secret|totp|api_key|_hash$", re.IGNORECASE)
_SECRET_TABLES = {"security_log", "admin_sessions"}


def _json_download(repo, export_type: str, data: dict, records: int) -> Response:
    content = json.dumps(data, indent=2, default=str)
    _log_export(repo, export_type, records, len(content.encode("utf-8")))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return Response(content=content, media_type="application/json",
                    headers={"Content-Disposition": f"attachment; filename=dispatch_{export_type}_{stamp}.json"})


@router.post("/content")
async def export_content():
    """Every issue, draft and story, as one JSON file."""
    repo = get_repo()
    data = _dump(repo, ["issues", "drafts", "assembled_issues", "network_issues", "pool_items"])
    return _json_download(repo, "content", data, sum(len(v) for v in data.values()))


@router.post("/full")
async def full_backup():
    """Every table, as one JSON file, without passwords or keys."""
    repo = get_repo()
    data = _dump(repo)
    return _json_download(repo, "full_backup", data, sum(len(v) for v in data.values()))


def _dump(repo, only: list[str] | None = None) -> dict:
    conn = repo._conn()
    try:
        if repo._is_pg:
            found = conn.execute("SELECT tablename AS name FROM pg_tables WHERE schemaname = 'public'").fetchall()
        else:
            found = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite%'").fetchall()
        names = sorted(dict(r)["name"] for r in found)
        out = {}
        for table in names:
            if table in _SECRET_TABLES or (only and table not in only):
                continue
            rows = [dict(r) for r in conn.execute(f'SELECT * FROM "{table}"').fetchall()]
            if table == "admin_settings":
                rows = [r for r in rows if not _SECRET.search(str(r.get("key", "")))]
            out[table] = [{k: ("" if _SECRET.search(k) else v) for k, v in r.items()} for r in rows]
        return out
    finally:
        conn.close()


def _log_export(repo, export_type: str, record_count: int, size_bytes: int):
    """Log an export to the export_log table."""
    try:
        conn = repo._conn()
        conn.execute(
            """INSERT INTO export_log (export_type, record_count, file_size_bytes, created_at)
               VALUES (?, ?, ?, ?)""",
            (export_type, record_count, size_bytes, datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
        conn.close()
    except Exception:
        logger.exception("Failed to log export")

