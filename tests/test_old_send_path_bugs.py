"""Bugs in the older sending path: the scheduled-send runner and the SMTP push.

Each test was written to fail against the code as it was, then the code was fixed.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from weeklyamp.core.models import EmailConfig, SchedulerConfig
from weeklyamp.delivery.scheduler import SendScheduler

HTML = ("<html><body><p>" + "Hello readers. " * 30 + "</p>"
        '<a href="{{ unsubscribe_url }}">Unsubscribe</a></body></html>')


class FakeSMTP:
    """Stands in for smtplib.SMTP and keeps every message it is handed."""
    sent: list = []

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        pass

    def login(self, *a):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)

    def quit(self):
        pass


@pytest.fixture(autouse=True)
def _reset_outbox():
    FakeSMTP.sent = []
    yield
    FakeSMTP.sent = []


def _email_on() -> EmailConfig:
    return EmailConfig(enabled=True, smtp_host="smtp.example.com", smtp_user="u", smtp_password="p",
                       from_address="news@example.com")


def _issue(repo, edition="fan"):
    issue_id = repo.create_issue_with_schedule(1, "One", edition_slug=edition)
    repo.save_assembled(issue_id, HTML, "Hello readers. " * 30)
    return issue_id


def _past(minutes=5, fmt="%Y-%m-%dT%H:%M"):
    """A time a few minutes ago, the way the browser's datetime-local box sends it (UTC here)."""
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime(fmt)


def _sched(repo, email=None, tz="UTC"):
    return SendScheduler(repo, SchedulerConfig(enabled=True, default_timezone=tz), email or _email_on(),
                         site_domain="https://dispatch.example.com")


def _row(repo, send_id):
    conn = repo._conn()
    row = dict(conn.execute("SELECT * FROM scheduled_sends WHERE id = ?", (send_id,)).fetchone())
    conn.close()
    return row


# ---- the scheduled-send runner ----

def test_a_due_send_from_the_form_is_picked_up_the_same_day(repo):
    """The form stores '2026-12-20T09:00'. SQLite compared that text with
    CURRENT_TIMESTAMP ('2026-12-20 10:00:00'), and 'T' sorts after ' ', so a
    send was never due until the next day."""
    issue_id = _issue(repo)
    sid = _sched(repo).schedule_send(issue_id, "fan", "Hi", _past())
    assert [s["id"] for s in _sched(repo).get_pending_sends()] == [sid]


def test_a_future_send_is_not_due(repo):
    issue_id = _issue(repo)
    _sched(repo).schedule_send(issue_id, "fan", "Hi", _past(minutes=-90))
    assert _sched(repo).get_pending_sends() == []


def test_the_form_time_is_read_in_the_schedulers_time_zone(repo):
    """A time typed into the form is local to the newsletter, not UTC."""
    issue_id = _issue(repo)
    ny_now = datetime.now(timezone.utc).astimezone(__import__("zoneinfo").ZoneInfo("America/New_York"))
    in_ten = (ny_now + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M")
    _sched(repo, tz="America/New_York").schedule_send(issue_id, "fan", "Hi", in_ten)
    assert _sched(repo, tz="America/New_York").get_pending_sends() == []


def test_processing_a_due_send_works_and_reaches_only_that_edition(repo):
    """process_pending wrote to columns the table doesn't have (updated_at,
    result_json), so every run raised before a single email went out."""
    issue_id = _issue(repo, "fan")
    repo.subscribe_to_editions("fan@example.com", ["fan"])
    repo.subscribe_to_editions("artist@example.com", ["artist"])
    conn = repo._conn()
    conn.execute("UPDATE subscribers SET status = 'active', unsubscribe_token = 'tok-' || id")
    conn.commit()
    conn.close()
    sid = _sched(repo).schedule_send(issue_id, "fan", "Hi", _past())
    with patch("smtplib.SMTP", FakeSMTP):
        assert _sched(repo).process_pending() == [sid]
    assert _row(repo, sid)["status"] == "sent"
    assert [m["To"] for m in FakeSMTP.sent] == ["fan@example.com"]


def test_scheduled_emails_carry_a_working_unsubscribe_link(repo):
    """send_bulk was called without the site address, so the body link became
    '#' and the List-Unsubscribe header was left off."""
    issue_id = _issue(repo, "fan")
    repo.subscribe_to_editions("fan@example.com", ["fan"])
    conn = repo._conn()
    conn.execute("UPDATE subscribers SET status = 'active', unsubscribe_token = 'tok123'")
    conn.commit()
    conn.close()
    _sched(repo).schedule_send(issue_id, "fan", "Hi", _past())
    with patch("smtplib.SMTP", FakeSMTP):
        _sched(repo).process_pending()
    msg = FakeSMTP.sent[0]
    assert msg["List-Unsubscribe"] == "<https://dispatch.example.com/unsubscribe?token=tok123>"
    body = msg.get_payload()[-1].get_payload(decode=True).decode()
    assert "https://dispatch.example.com/unsubscribe?token=tok123" in body


def test_a_send_that_reached_nobody_is_failed_not_sent(repo):
    issue_id = _issue(repo, "fan")
    repo.subscribe_to_editions("fan@example.com", ["fan"])
    sid = _sched(repo, email=EmailConfig(enabled=False)).schedule_send(issue_id, "fan", "Hi", _past())
    _sched(repo, email=EmailConfig(enabled=False)).process_pending()
    row = _row(repo, sid)
    assert row["status"] == "failed" and "disabled" in row["error_message"].lower()


def test_a_scheduled_send_respects_the_fact_check_hard_stop(repo):
    """The Publish button refuses an issue with uncleared claims; the timer didn't."""
    issue_id = _issue(repo, "fan")
    repo.subscribe_to_editions("fan@example.com", ["fan"])
    sid = _sched(repo).schedule_send(issue_id, "fan", "Hi", _past())
    with patch("weeklyamp.content.factcheck.issue_gate", return_value=["lead: a date that doesn't trace"]), \
         patch("smtplib.SMTP", FakeSMTP):
        _sched(repo).process_pending()
    assert FakeSMTP.sent == []
    row = _row(repo, sid)
    assert row["status"] == "failed" and "fact-check" in row["error_message"]


def test_cancel_works(repo):
    """cancel_send also wrote to updated_at, so it always failed (and the page
    said 'Send cancelled' anyway)."""
    issue_id = _issue(repo)
    sid = _sched(repo).schedule_send(issue_id, "fan", "Hi", _past(minutes=-60))
    assert _sched(repo).cancel_send(sid) is True
    assert _row(repo, sid)["status"] == "cancelled"


def test_two_runners_never_send_the_same_row_twice(repo):
    issue_id = _issue(repo, "fan")
    repo.subscribe_to_editions("fan@example.com", ["fan"])
    conn = repo._conn()
    conn.execute("UPDATE subscribers SET status = 'active'")
    conn.commit()
    conn.close()
    sid = _sched(repo).schedule_send(issue_id, "fan", "Hi", _past())
    assert _sched(repo)._claim(sid) is True
    assert _sched(repo)._claim(sid) is False


# ---- the SMTP push on the Publish page ----

def test_smtp_push_reaches_only_the_issues_edition(client, monkeypatch, tmp_db):
    from weeklyamp.db.repository import Repository
    from weeklyamp.web import security
    monkeypatch.setattr(security, "is_authenticated", lambda request: True)
    repo = Repository(tmp_db)
    issue_id = _issue(repo, "fan")
    repo.subscribe_to_editions("fan@example.com", ["fan"])
    repo.subscribe_to_editions("artist@example.com", ["artist"])
    conn = repo._conn()
    conn.execute("UPDATE subscribers SET status = 'active', unsubscribe_token = 'tok-' || id")
    conn.commit()
    conn.close()
    from weeklyamp.core.config import load_config
    from weeklyamp.web.routes import publish
    cfg = load_config()
    cfg.email = _email_on()
    cfg.ghl.send_email = False
    cfg.factcheck.enforce = False
    monkeypatch.setattr(publish, "get_config", lambda: cfg)
    client.cookies.set("_csrf", "tok")
    with patch("smtplib.SMTP", FakeSMTP):
        r = client.post("/publish/push", headers={"X-CSRF-Token": "tok"})
    assert r.status_code == 200, r.text
    assert [m["To"] for m in FakeSMTP.sent] == ["fan@example.com"], r.text
    assert issue_id
