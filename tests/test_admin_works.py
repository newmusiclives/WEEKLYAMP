"""Faults found by walking every admin page and pressing every button (December 2026)."""
import json
import re
from pathlib import Path

import pytest

from weeklyamp.content.lead_magnets import LeadMagnetManager
from weeklyamp.core.config import load_config
from weeklyamp.db.migrations import _CREATE_TABLE_RE, MIGRATIONS, PG_MIGRATIONS


@pytest.fixture
def admin(client, repo, monkeypatch):
    monkeypatch.setattr("weeklyamp.web.deps.get_repo", lambda: repo)
    client.get("/dashboard")
    return client, client.cookies.get("_csrf")


def test_backups_download_and_leave_passwords_out(admin, repo):
    c, tok = admin
    repo.set_admin_setting("some_secret", "do-not-export")
    repo.subscribe_to_editions(email="r@x.com", edition_slugs=["fan"])
    full = c.post("/backup/full", data={"csrf_token": tok})
    assert full.status_code == 200 and "attachment" in full.headers["content-disposition"]
    assert "r@x.com" in full.text and "do-not-export" not in full.text
    assert {"subscribers", "drafts", "pool_items", "reader_profiles"} <= set(json.loads(full.text))
    assert "issues" in json.loads(c.post("/backup/content", data={"csrf_token": tok}).text)
    page = c.get("/backup/").text
    assert "full_backup" in page and "No exports yet" not in page                       # the history now records them


def test_every_admin_page_loads_the_script_that_signs_forms():
    base = Path("templates/web/base.html").read_text()
    script = Path("templates/web/static/csrf.js").read_text()
    assert "/static/csrf.js" in base and "addEventListener('submit'" in script and "csrf_token" in script


def test_marketing_buttons_answer_when_the_writer_fails(admin, monkeypatch):
    c, tok = admin
    from weeklyamp.agents.marketing import MarketingAgent

    def broken(self, task_id):
        raise RuntimeError("no key")
    monkeypatch.setattr(MarketingAgent, "_run", broken)
    for step in ("prospect-scan", "outreach", "growth-tactics", "retention-check", "weekly-report"):
        r = c.post(f"/admin/marketing/automation/{step}", headers={"X-CSRF-Token": tok})
        assert r.status_code == 200 and "nothing was sent" in r.text, step


def test_a_guide_with_no_file_is_never_offered(repo):
    mgr = LeadMagnetManager(repo, load_config().lead_magnets)
    mgr.create_magnet("Empty", "empty-guide", "", "fan", "")
    mgr.create_magnet("Real", "real-guide", "", "fan", "/static/x.pdf")
    assert [m["slug"] for m in mgr.get_active_magnets() if m["slug"] in ("empty-guide", "real-guide")] == ["real-guide"]
    assert mgr.record_download("empty-guide", "a@x.com") is None
    assert mgr.record_download("real-guide", "a@x.com") == "/static/x.pdf"
    assert repo.get_subscriber_by_email("a@x.com") is None                              # downloading is not signing up


def test_the_same_name_twice_is_explained(admin):
    c, tok = admin
    form = {"edition_slug": "fan", "market_slug": "folk", "market_name": "Folk", "csrf_token": tok}
    assert c.post("/admin/markets/create", data=form).status_code == 200
    r = c.post("/admin/markets/create", data=form, headers={"HX-Request": "true"})
    assert r.status_code == 200 and "already there" in r.text


def test_dates_in_pages_work_on_postgres():
    """Postgres hands back real dates, and a date can't be cut like text."""
    bad = [f"{p}: {m}" for p in Path("templates").rglob("*.html")
           for m in re.findall(r"(?<![(\w.])\w+\.\w+_at\[:\d+\]", p.read_text())]
    assert not bad, bad


def test_a_new_postgres_database_gets_every_table():
    def tables(source):
        return {t.lower() for sql in source.values() if isinstance(sql, str) for t in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", sql)}
    found = {m[1].lower() for sql in PG_MIGRATIONS.values() if isinstance(sql, str) for m in _CREATE_TABLE_RE.finditer(sql)}
    assert tables(MIGRATIONS) <= tables(PG_MIGRATIONS) == found


def test_notifications_save(admin, repo):
    from weeklyamp.notifications.manager import NotificationManager
    NotificationManager(repo).notify("New signup", "Someone joined", entity_type="artist", entity_id=3)
    source = Path("src/weeklyamp/notifications/manager.py").read_text()
    assert set(re.findall(r'category="(\w+)"', source)) <= {"system", "subscriber", "sponsor", "content", "agent", "revenue"}
    assert "New signup" in admin[0].get("/notifications").text


def test_sqlite_phrases_are_turned_into_postgres():
    from weeklyamp.db.postgres import PgRow
    from weeklyamp.db.repository import _PgConnAdapter
    sql = _PgConnAdapter._convert("INSERT OR IGNORE INTO t (a, b) VALUES (?, datetime('now'))")
    assert sql == "INSERT INTO t (a, b) VALUES (%s, CURRENT_TIMESTAMP) ON CONFLICT DO NOTHING"
    row = PgRow(n=4)
    assert row[0] == 4 and row["n"] == 4 and dict(row) == {"n": 4}


def test_a_reader_best_hour(repo):
    sid = repo.subscribe_to_editions(email="h@x.com", edition_slugs=["fan"])
    sid = repo.get_subscriber_by_email("h@x.com")["id"]
    conn = repo._conn()
    for at in ("2026-12-01 07:10:00", "2026-12-02 07:40:00", "2026-12-03 18:00:00"):
        conn.execute("INSERT INTO send_time_history (subscriber_id, opened_at) VALUES (?, ?)", (sid, at))
    conn.commit()
    conn.close()
    assert repo.get_optimal_send_hour(sid) == 7
    assert repo.get_inactive_subscribers(30)
