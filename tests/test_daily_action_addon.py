"""The Single Daily Action as an Artist Edition add-on, by 9am reader's time."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from weeklyamp.content import daily_action as da
from weeklyamp.core import feature_flags as ff

MON = date(2026, 8, 10)


def utc(hour, minute=0, day=10):
    return datetime(2026, 8, day, hour, minute, tzinfo=timezone.utc)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    from weeklyamp.core.database import init_database, seed_daily_actions, seed_editions
    path = str(tmp_path / "addon.db")
    init_database(path)
    seed_editions(path)
    seed_daily_actions(path)
    monkeypatch.setenv("WEEKLYAMP_DB_PATH", path)
    ff.invalidate_cache()
    yield path
    ff.invalidate_cache()


@pytest.fixture()
def repo(db):
    from weeklyamp.db.repository import Repository
    return Repository(db)


@pytest.fixture()
def cfg():
    from weeklyamp.core.config import load_config
    c = load_config()
    c.daily_action.enabled = True
    c.daily_action.ai_rewrite = False
    c.email.enabled = True
    return c


@pytest.fixture()
def outbox(monkeypatch):
    """Stands in for the mail server. Addresses in ``outbox.refuse`` fail."""
    class Box(list):
        refuse: set = set()
    box = Box()

    def send_bulk(self, recipients, subject, html_body, plain_text, site_domain="", *,
                  personalize=None, on_sent=None):
        sent = failed = 0
        for r in recipients:
            if r["email"] in box.refuse:
                failed += 1
                continue
            personalize(r)
            box.append(r["email"])
            on_sent(r)
            sent += 1
        return {"sent": sent, "failed": failed, "errors": []}

    monkeypatch.setattr("weeklyamp.delivery.smtp_sender.SMTPSender.send_bulk", send_bulk)
    return box


def add(repo, email, zone=""):
    sid = repo.subscribe_to_editions(email, ["artist", da.EDITION_SLUG])
    da.set_timezone(repo, sid, zone)
    return sid


def approve(repo, cfg, day=MON):
    issue = da.build_daily_action(repo, cfg, day)
    da.set_status(repo, issue["id"], "approved")
    return issue


# ---- each reader's own morning ----

def test_each_reader_is_sent_to_in_their_own_morning(repo, cfg, outbox):
    add(repo, "ny@x.com", "America/New_York")
    add(repo, "la@x.com", "America/Los_Angeles")
    add(repo, "blank@x.com")            # no zone: Eastern
    approve(repo, cfg)

    da.send_due(repo, cfg, utc(10, 50))         # 6:50am Eastern
    assert outbox == []
    da.send_due(repo, cfg, utc(11, 0))          # 7am Eastern, 4am Pacific
    assert sorted(outbox) == ["blank@x.com", "ny@x.com"]
    da.send_due(repo, cfg, utc(11, 10))
    assert len(outbox) == 2
    da.send_due(repo, cfg, utc(14, 0))          # 7am Pacific
    assert outbox[2:] == ["la@x.com"]
    issue = da.get_issue_for_date(repo, MON)
    assert (issue["recipients"], issue["status"]) == (3, "approved")


def test_nothing_starts_after_nine(repo, cfg, outbox):
    add(repo, "ny@x.com", "America/New_York")
    approve(repo, cfg)
    da.send_due(repo, cfg, utc(13, 0))
    assert outbox == []


def test_readers_ahead_of_utc_get_their_own_dates_action(repo, cfg, outbox):
    add(repo, "syd@x.com", "Australia/Sydney")
    approve(repo, cfg, MON)
    tue = approve(repo, cfg, MON + timedelta(days=1))
    da.send_due(repo, cfg, utc(21, 30))         # 7:30am Tuesday in Sydney
    assert outbox == ["syd@x.com"]
    assert da.get_issue_for_date(repo, MON + timedelta(days=1))["recipients"] == 1
    assert da.get_issue_for_date(repo, MON)["recipients"] == 0
    assert tue


def test_weekends_send_too(repo, cfg, outbox):
    add(repo, "ny@x.com")
    approve(repo, cfg, date(2026, 8, 15))
    da.send_due(repo, cfg, utc(11, 0, day=15))
    assert outbox == ["ny@x.com"]


def test_a_refused_send_is_retried_then_not_repeated(repo, cfg, outbox):
    add(repo, "a@x.com")
    add(repo, "b@x.com")
    approve(repo, cfg)
    outbox.refuse = {"b@x.com"}
    assert da.send_due(repo, cfg, utc(11, 0))["failed"] == 1
    outbox.refuse = set()
    da.send_due(repo, cfg, utc(11, 10))
    da.send_due(repo, cfg, utc(11, 20))
    assert outbox == ["a@x.com", "b@x.com"]


def test_a_reader_already_claimed_by_another_run_is_left_alone(repo, cfg, outbox):
    sid = add(repo, "a@x.com")
    issue = approve(repo, cfg)
    da._claim(repo, issue["id"], [{"id": sid}])
    da.send_due(repo, cfg, utc(11, 0))
    assert outbox == []


def test_unapproved_day_does_not_send(repo, cfg, outbox):
    add(repo, "a@x.com")
    da.build_daily_action(repo, cfg, MON)
    assert "status=draft" in da.send_due(repo, cfg, utc(11, 0))["skipped"]
    assert outbox == []


def test_email_switched_off_sends_nothing_and_can_go_later(repo, cfg, outbox):
    add(repo, "a@x.com")
    approve(repo, cfg)
    cfg.email.enabled = False
    assert "email" in da.send_due(repo, cfg, utc(11, 0))["skipped"]
    cfg.email.enabled = True
    da.send_due(repo, cfg, utc(11, 10))
    assert outbox == ["a@x.com"]


def test_day_is_not_rewritten_once_out_and_closes_afterwards(repo, cfg, outbox):
    add(repo, "a@x.com")
    issue = approve(repo, cfg)
    da.send_due(repo, cfg, utc(11, 0))
    da.build_daily_action(repo, cfg, MON, force=True)
    assert da.get_issue_for_date(repo, MON)["subject"] == issue["subject"]
    assert da.get_issue_for_date(repo, MON)["status"] == "approved"
    da.send_due(repo, cfg, utc(11, 0, day=12))
    assert da.get_issue_for_date(repo, MON)["status"] == "sent"


def test_send_now_reaches_everyone_still_waiting(repo, cfg, outbox):
    add(repo, "ny@x.com", "America/New_York")
    add(repo, "la@x.com", "America/Los_Angeles")
    approve(repo, cfg)
    da.send_due(repo, cfg, utc(11, 0))
    da.send_daily_action(repo, cfg, MON)
    assert outbox == ["ny@x.com", "la@x.com"]
    issue = da.get_issue_for_date(repo, MON)
    assert (issue["recipients"], issue["status"]) == (2, "sent")


def test_bad_time_zone_is_ignored(repo):
    sid = add(repo, "a@x.com", "America/Chicago")
    da.set_timezone(repo, sid, "../../etc/passwd")
    da.set_timezone(repo, sid, "Mars/Olympus")
    assert repo.get_subscriber_preferences(sid)["timezone"] == "America/Chicago"


# ---- sign-up, preferences, stop ----

@pytest.fixture()
def client(db, monkeypatch):
    from starlette.testclient import TestClient
    import weeklyamp.web.security as sec
    from weeklyamp.web.app import create_app
    monkeypatch.delenv("WEEKLYAMP_ADMIN_HASH", raising=False)
    monkeypatch.delenv("WEEKLYAMP_ADMIN_PASSWORD", raising=False)
    sec.invalidate_admin_hash_cache()
    return TestClient(create_app())


def turn_on(repo, on=True):
    repo.set_feature_flag("daily_action", on)
    ff.invalidate_cache()


def slugs(repo, email):
    sub = repo.get_subscriber_by_email(email)
    conn = repo._conn()
    rows = conn.execute(
        "SELECT ne.slug FROM subscriber_editions se JOIN newsletter_editions ne "
        "ON ne.id = se.edition_id WHERE se.subscriber_id = ?", (sub["id"],)).fetchall()
    conn.close()
    return {r["slug"] for r in rows}


def test_signup_is_unchanged_while_the_flag_is_off(client, repo):
    page = client.get("/subscribe").text
    assert 'name="daily_action"' not in page and "data-browser-timezone" not in page
    assert 'value="daily-action"' in page


def test_addon_flow(client, repo):
    turn_on(repo)
    page = client.get("/subscribe").text
    assert 'name="daily_action"' in page and "data-browser-timezone" in page
    assert 'value="daily-action"' not in page

    r = client.post("/subscribe", data={
        "email": "art@x.com", "editions": "artist", "daily_action": "1", "timezone": "America/Phoenix"})
    assert r.status_code == 200
    assert slugs(repo, "art@x.com") == {"artist", "daily-action"}

    # not without the Artist Edition
    client.post("/subscribe", data={"email": "fan@x.com", "editions": "fan", "daily_action": "1"})
    assert slugs(repo, "fan@x.com") == {"fan"}

    # preferences show what was saved, and saving them back changes nothing
    token = "tok-art"
    conn = repo._conn()
    conn.execute("UPDATE subscribers SET unsubscribe_token = ? WHERE email = 'art@x.com'", (token,))
    conn.commit()
    conn.close()
    prefs = client.get(f"/preferences/{token}").text
    assert 'value="America/Phoenix" selected' in prefs
    assert prefs.count("checked") >= 3
    client.post(f"/preferences/{token}", data={
        "editions": "artist", "daily_action": "1", "timezone": "America/Phoenix"})
    assert slugs(repo, "art@x.com") == {"artist", "daily-action"}

    # the stop link asks first, then drops only the daily action
    assert client.get(f"/daily/stop?s={token}").status_code == 200
    assert slugs(repo, "art@x.com") == {"artist", "daily-action"}
    assert client.post("/daily/stop", data={"s": token}).status_code == 200
    assert slugs(repo, "art@x.com") == {"artist"}
    assert client.post("/daily/stop", data={"s": "nope"}).status_code == 404
    assert "<script>" not in client.get("/daily/stop?s=%22%3E%3Cscript%3E").text


def test_email_has_a_stop_link(repo, cfg):
    html, text = da.render_daily_action(
        {"subject": "s", "hook": "h", "action_text": "a", "why_it_works": "w", "time_minutes": 5},
        da.pillar_for_date(MON), MON, cfg, issue_id=1, subscriber_token="tok")
    assert "/daily/stop?s=tok" in html and "/daily/stop?s=tok" in text


def test_approve_all_covers_the_week(client, repo):
    client.cookies.set("_csrf", "tok")
    assert 'name=\'csrf_token\' value=\'tok\'' in client.get("/admin/daily-action").text
    for step in ("build", "approve-all"):
        r = client.post(f"/admin/daily-action/{step}", data={"csrf_token": "tok"})
        assert r.status_code == 200
    assert {i["status"] for i in da.list_issues(repo)} == {"approved"}


def test_the_admin_page_survives_a_reload(client, repo):
    client.cookies.set("_csrf", "tok")
    r = client.post("/admin/daily-action/build", data={"csrf_token": "tok"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/admin/daily-action?")
    assert client.get("/admin/daily-action/build").status_code == 200                  # an old tab on the form's address
    first = da.list_issues(repo)[0]["id"]
    shown = client.get(f"/admin/daily-action/preview/{first}", follow_redirects=False)
    assert shown.status_code == 200 and "/daily/stop" in shown.text
    assert "no longer exists" in client.get("/admin/daily-action/preview/99999").text
