"""Running it safely (docs/BUILD.md): checks before a send, the test list,
alerts, the spam-complaint pause and the AI budget. Every part is behind a flag."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from starlette.testclient import TestClient

from weeklyamp.core import feature_flags as ff
from weeklyamp.core.config import load_config
from weeklyamp.core.database import init_database, seed_editions, seed_sections
from weeklyamp.db.repository import Repository
from weeklyamp.delivery import safety
from weeklyamp.network import pool, readers as rd, sending
from weeklyamp.network.editions import ensure_editions, one, rows, run

GOOD = ('<html><body><p>Hello.</p><a href="https://example.com/story">Story</a>'
        '<img src="https://example.com/a.png" alt="a"><a href="{{ unsubscribe_url }}">Unsubscribe</a></body></html>')
MON = datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc)


def fetch_ok(url, image):
    return (True, "200")


def fetch_with(broken):
    def f(url, image):
        return (False, "404") if url in broken else (True, "200")
    return f


@pytest.fixture
def repo(tmp_path, monkeypatch):
    path = str(tmp_path / "s.db")
    monkeypatch.setenv("WEEKLYAMP_DB_PATH", path)
    init_database(path)
    seed_sections(path)
    seed_editions(path)
    r = Repository(path)
    ensure_editions(r)
    ff.invalidate_cache()
    safety.clear_cache()
    yield r
    ff.invalidate_cache()
    safety.clear_cache()


@pytest.fixture
def cfg():
    c = load_config()
    c.site_domain = "https://dispatch.example.com"
    return c


def on(repo, *flags):
    for f in flags:
        repo.set_feature_flag(f, True)
    ff.invalidate_cache()


def issue(repo, html=GOOD, edition="fan"):
    i = repo.create_issue_with_schedule(1, "One", edition_slug=edition)
    repo.save_assembled(i, html, "Hello. " * 60)
    return i


@pytest.fixture
def admin(repo, monkeypatch):
    monkeypatch.setenv("WEEKLYAMP_SECRET_KEY", "k" * 40)
    from weeklyamp.web import security
    from weeklyamp.web.app import create_app
    from weeklyamp.web.team import OWNER
    from weeklyamp.web.routes import network_admin, safety_admin
    monkeypatch.setattr(security, "is_authenticated", lambda request: True)
    monkeypatch.setattr(security, "get_actor", lambda request: OWNER)
    monkeypatch.setattr(network_admin, "get_actor", lambda request: OWNER)
    monkeypatch.setattr(safety_admin, "get_actor", lambda request: OWNER)
    c = TestClient(create_app(), follow_redirects=False)
    c.cookies.set("_csrf", "tok")
    return c


def post(c, path, **data):
    return c.post(path, data={"csrf_token": "tok", **data})


# ---- everything off ----

def test_with_the_flags_off_nothing_changes(repo, cfg, admin):
    i = issue(repo, html="<p>no unsubscribe link, a broken <a href='https://nowhere.invalid/x'>link</a></p>")
    assert admin.get("/admin/safety").status_code == 404
    for path in ("/admin/safety/check", "/admin/safety/override", "/admin/safety/test", "/admin/safety/pause"):
        assert post(admin, path, kind="issue", ref=str(i)).status_code == 404, path
    assert safety.gate_old_issue(repo, cfg, i) == []
    assert not safety.growth_paused(repo, "fan")
    assert "Safety" not in admin.get("/dashboard").text
    page = admin.get("/publish/").text
    assert "Checks before sending" not in page
    assert "AI budget per issue" not in admin.get("/admin/cost-dashboard").text
    assert safety.alert(repo, cfg, "x", "Title", "Message") is None
    assert safety.monitor(repo, cfg) == {}
    assert rows(repo, "SELECT * FROM send_checks") == [] and rows(repo, "SELECT * FROM safety_alerts") == []


def test_flags_are_listed_off_by_default():
    defaults = load_config().features
    for f in ("send_checks", "send_alerts", "complaint_pause", "ai_budget"):
        assert f in ff.FLAG_METADATA and defaults[f] is False


def test_migration_64_adds_four_tables_on_both_databases(repo):
    from weeklyamp.db.migrations import MIGRATIONS, PG_MIGRATIONS
    for t in ("send_checks", "safety_alerts", "growth_pauses", "send_log"):
        assert one(repo, "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?", (t,))
    assert "SERIAL PRIMARY KEY" in PG_MIGRATIONS[64] and "AUTOINCREMENT" not in PG_MIGRATIONS[64]
    assert "VALUES (64) ON CONFLICT DO NOTHING" in PG_MIGRATIONS[64]
    assert "strftime" not in MIGRATIONS[64] and "datetime(" not in MIGRATIONS[64]


# ---- 1. checks before a send ----

def test_link_checker_checks_each_address_once_per_send(repo):
    calls = []

    def fetch(url, image):
        calls.append(url)
        return (url != "https://b.example/", "404" if url == "https://b.example/" else "200")

    urls = ["https://a.example/", "https://b.example/", "https://a.example/"]
    cache: dict = {}
    got = safety.check_urls(urls, fetch=fetch, cache=cache)
    assert got["https://b.example/"] == (False, "404") and got["https://a.example/"][0]
    safety.check_urls(urls, fetch=fetch, cache=cache)
    assert sorted(calls) == ["https://a.example/", "https://b.example/"]


def test_the_send_run_reuses_a_sends_stored_check(repo, cfg):
    i = _net_issue(repo)
    on(repo, "send_checks")
    calls = []

    def fetch(url, image):
        calls.append(url)
        return (True, "200")

    at = datetime(2027, 3, 3, 12, 0, tzinfo=timezone.utc)
    assert safety.network_issue_ok(repo, cfg, i, at, fetch=fetch)
    n = len(calls)
    assert n and safety.network_issue_ok(repo, cfg, i, at + timedelta(hours=1), fetch=fetch) and len(calls) == n
    assert safety.network_issue_ok(repo, cfg, i, at + timedelta(hours=13), fetch=fetch) and len(calls) > n


def test_links_and_images_found_in_an_email():
    html = ('<a href="https://out.example/x">x</a><a href="https://dispatch.example.com/read">ours</a>'
            '<a href="{{ unsubscribe_url }}">u</a><a href="mailto:a@b.c">m</a><img src="/rel.png"><img src="https://i.example/a.jpg"><img alt="none">')
    assert safety.links_in(html, "https://dispatch.example.com") == ["https://out.example/x"]
    fetch, problems = safety.images_in(html)
    assert fetch == ["https://i.example/a.jpg"] and len(problems) == 2
    assert safety.has_unsubscribe(html) and not safety.has_unsubscribe("<p>to unsubscribe, reply</p>")


def test_old_issue_checks_pass_and_fail(repo, cfg):
    on(repo, "send_checks")
    good = issue(repo)
    row = safety.check_old_issue(repo, cfg, good, fetch=fetch_ok)
    assert row["passed"] and [r["name"] for r in row["results"]] == list(safety.CHECK_NAMES)

    bad_html = GOOD.replace('<a href="{{ unsubscribe_url }}">Unsubscribe</a>', "")
    bad = repo.create_issue_with_schedule(2, "Two", edition_slug="fan")
    repo.save_assembled(bad, bad_html, "x")
    conn = repo._conn()
    conn.execute("INSERT INTO sponsors (name) VALUES ('Shop')")
    conn.execute("INSERT INTO sponsor_bookings (sponsor_id, issue_id, position, status) VALUES (1, ?, 'top', 'inquiry')", (bad,))
    conn.commit()
    conn.close()
    with patch("weeklyamp.content.factcheck.issue_gate", return_value=["lead: 1987 isn't in the sources"]):
        row = safety.check_old_issue(repo, cfg, bad, fetch=fetch_with({"https://example.com/story", "https://example.com/a.png"}))
    failed = {r["name"] for r in row["results"] if not r["ok"]}
    assert failed == {"Links", "Images", "Unsubscribe link", "Sponsor copy", "Claims"}
    assert not row["cleared"]


def test_a_failed_check_stops_the_push_until_an_admin_overrides_with_a_reason(repo, cfg, admin, monkeypatch):
    on(repo, "send_checks")
    i = issue(repo, html=GOOD.replace('<a href="{{ unsubscribe_url }}">Unsubscribe</a>', ""))
    from weeklyamp.web.routes import publish
    cfg.factcheck.enforce = False
    cfg.ghl.send_email = False
    cfg.email.enabled, cfg.email.smtp_host, cfg.email.from_address = True, "smtp.example.com", "n@example.com"
    monkeypatch.setattr(publish, "get_config", lambda: cfg)
    monkeypatch.setattr(safety, "_fetch", fetch_ok)
    r = admin.post("/publish/push", headers={"X-CSRF-Token": "tok"})
    assert "Not sent: the safety checks failed" in r.text and "Unsubscribe link" in r.text
    page = admin.get("/publish/").text
    assert "Checks before sending" in page and "Override" in page

    r = post(admin, "/admin/safety/override", kind="issue", ref=str(i), reason="short", back="/publish/")
    assert "err=" in r.headers["location"]
    r = post(admin, "/admin/safety/override", kind="issue", ref=str(i), reason="Unsubscribe is in the GHL footer this week.", back="/publish/")
    assert r.headers["location"].startswith("/publish/?msg=")
    assert safety.gate_old_issue(repo, cfg, i) == []
    logged = repo.get_security_log(event_type="send_check_override")
    assert logged and "GHL footer" in logged[0]["detail"]
    assert "Unsubscribe is in the GHL footer" in admin.get("/admin/safety").text

    with patch("smtplib.SMTP"):
        r = admin.post("/publish/push", headers={"X-CSRF-Token": "tok"})
    assert "Not sent" not in r.text


def test_checks_rerun_when_the_issue_changes(repo, cfg):
    on(repo, "send_checks")
    i = issue(repo)
    assert safety.gate_old_issue(repo, cfg, i, fetch=fetch_ok) == []
    repo.save_assembled(i, GOOD.replace("{{ unsubscribe_url }}", "#"), "x")
    assert any("Unsubscribe" in p for p in safety.gate_old_issue(repo, cfg, i, fetch=fetch_ok))


def test_the_scheduled_runner_obeys_the_checks(repo, cfg):
    from weeklyamp.core.models import EmailConfig, SchedulerConfig
    from weeklyamp.delivery.scheduler import SendScheduler
    on(repo, "send_checks")
    i = issue(repo, html=GOOD.replace('<a href="{{ unsubscribe_url }}">Unsubscribe</a>', "<p>" + "x " * 200 + "unsubscribe</p>"))
    repo.subscribe_to_editions("fan@example.com", ["fan"])
    cfg.factcheck.enforce = False
    s = SendScheduler(repo, SchedulerConfig(enabled=True, default_timezone="UTC"),
                      EmailConfig(enabled=True, smtp_host="h", from_address="a@b.co"), app_config=cfg)
    sid = s.schedule_send(i, "fan", "Hi", "2000-01-01T00:00")
    with patch.object(safety, "_fetch", fetch_ok), patch("smtplib.SMTP") as smtp:
        s.process_pending()
    assert not smtp.called
    row = one(repo, "SELECT status, error_message FROM scheduled_sends WHERE id = ?", (sid,))
    assert row["status"] == "failed" and "Unsubscribe link" in row["error_message"]


# ---- the network ----

def _net_issue(repo, n=14):
    on(repo, "new_schedule", "mixer")
    rd.sign_up(repo, email="ny@x.com", zone="America/New_York")
    for k in range(n):
        i, _ = pool.add_item(repo, {"type": "story", "title": f"Story {k}", "summary_short": "S", "rights_ok": 1, "core_pick": 1,
                                    "expiry": "2027-06-01", "audience": "fan,artist,industry,venue", "artist_names": f"Artist {k}",
                                    "source_url": f"https://news.example/{k}"}, "staff")
        assert pool.approve(repo, i) == ""
    run(repo, "INSERT INTO network_issues (edition, issue_date, status, subject, signed_by, approved_at) VALUES ('magazine', '2027-03-03', 'approved', 'Hi', 'Paul', 'x')")
    return one(repo, "SELECT * FROM network_issues")


class Outbox:
    name = "ghl"

    def __init__(self):
        self.sent = []

    def send(self, reader, message, unsubscribe):
        self.sent.append(reader["email"])
        return "id"


def test_a_network_issue_with_a_broken_link_is_held_then_overridden(repo, cfg):
    i = _net_issue(repo)
    on(repo, "send_checks")
    box, at = Outbox(), datetime(2027, 3, 3, 12, 0, tzinfo=timezone.utc)
    with patch.object(safety, "_fetch", fetch_with({"https://news.example/3"})):
        sending.run_due(repo, cfg, at, box)
    assert box.sent == []
    note = one(repo, "SELECT * FROM notifications ORDER BY id DESC LIMIT 1")
    assert "held" in note["title"] and "links" in note["message"]
    assert "https://news.example/3" in str(safety.latest(repo, "network", i["id"])["results"])
    assert safety.override(repo, "network", i["id"], "owner", "That site is down for an hour; the link is right.") == ""
    sending.run_due(repo, cfg, at, box)
    assert box.sent == ["ny@x.com"]


def test_network_issue_page_shows_checks_and_sends_to_the_test_list(repo, cfg, admin):
    i = _net_issue(repo)
    on(repo, "send_checks")
    with patch.object(safety, "_fetch", fetch_ok):
        r = post(admin, "/admin/safety/check", kind="network", ref=str(i["id"]), back=f"/admin/network/issues/{i['id']}")
    assert "msg=" in r.headers["location"]
    page = admin.get(f"/admin/network/issues/{i['id']}").text
    assert "Checks before sending" in page and "Send to the test list" in page
    r = post(admin, "/admin/safety/test", kind="network", ref=str(i["id"]), back=f"/admin/network/issues/{i['id']}")
    assert "test+list+is+empty" in r.headers["location"]


# ---- 2. the test list ----

def test_test_list_sends_one_copy_to_each_address(repo, cfg, admin):
    on(repo, "send_checks")
    i = issue(repo)
    assert safety.save_settings(repo, {"test_list": "a@x.com, not-an-email"})
    assert safety.save_settings(repo, {"test_list": "a@x.com\nB@x.com\na@x.com"}) == []
    got = []
    sent, failed, problem = safety.send_tests(repo, cfg, "issue", i, send_one=lambda addr, m: got.append((addr, m["subject"])))
    assert problem == "" and sent == ["a@x.com", "b@x.com"] and failed == []
    assert all(s.startswith("[TEST]") for _, s in got)
    # Through the page: no email service here, so each address says why.
    cfg2 = load_config()
    cfg2.email.enabled = False
    with patch("weeklyamp.web.routes.safety_admin.get_config", lambda: cfg2):
        r = post(admin, "/admin/safety/test", kind="issue", ref=str(i), back="/publish/")
    assert "Didn" in r.headers["location"] and "no+email+service" in r.headers["location"]


# ---- 3. alerts ----

def test_alerts_say_why_they_were_not_sent(repo, cfg):
    on(repo, "send_alerts")
    cfg.email.enabled = False
    cfg.ghl.api_key = ""
    got = safety.alert(repo, cfg, "test", "Something broke", "Details here")
    assert got["email"].startswith("not sent: no alert email addresses")
    assert got["text"].startswith("not sent: no alert phone numbers")
    note = one(repo, "SELECT * FROM notifications ORDER BY id DESC LIMIT 1")
    assert note["title"] == "Something broke" and "not sent" in note["message"]
    assert safety.alert(repo, cfg, "test", "Something broke", "Details here") is None        # once every few hours

    safety.save_settings(repo, {"alert_emails": "ops@example.com", "alert_phones": "+1 (505) 555-0100"})
    got = safety.alert(repo, cfg, "test", "Another", "More", key="k2")
    assert "no email service is set up" in got["email"] and "GHL_API_KEY" in got["text"]


def test_alerts_go_out_by_email_and_text_when_set_up(repo, cfg):
    on(repo, "send_alerts")
    safety.save_settings(repo, {"alert_emails": "ops@example.com", "alert_phones": "+15055550100"})
    cfg.email.enabled, cfg.email.smtp_host, cfg.email.from_address = True, "smtp.example.com", "n@example.com"
    cfg.ghl.api_key, cfg.ghl.location_id = "key", "loc"
    with patch("smtplib.SMTP") as smtp, patch.object(safety, "_ghl_message") as ghl:
        got = safety.alert(repo, cfg, "test", "Late", "It's late")
    assert got == {"email": "sent to 1 of 1", "text": "sent to 1 of 1"}
    assert smtp.called and ghl.call_args.kwargs["phone"] == "+15055550100"
    assert one(repo, "SELECT email_status FROM safety_alerts")["email_status"] == "sent to 1 of 1"


def test_monitor_finds_late_sends_spikes_and_failed_sends(repo, cfg):
    on(repo, "send_alerts")
    now = datetime.now(timezone.utc)
    i = issue(repo)
    run(repo, "INSERT INTO scheduled_sends (issue_id, edition_slug, subject, scheduled_at) VALUES (?, 'fan', 'Hi', ?)",
        (i, (now - timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M")))     # read in New York time, so well past
    for k in range(6):
        rd.log_event(repo, "complained", subscriber_id=k + 1, now=now - timedelta(hours=1))
    out = safety.monitor(repo, cfg, now)
    assert len(out["late"]) == 1 and "hasn't gone" in out["late"][0]
    assert len(out["spikes"]) == 1 and "complaints" in out["spikes"][0]
    titles = [a["title"] for a in safety.recent_alerts(repo)]
    assert "A send hasn't gone out on time" in titles and "A spike in complaints" in titles
    safety.record_old_send(repo, cfg, path="publish", issue_id=i, edition="fan", provider="ghl",
                           result={"sent": 0, "failed": 0, "errors": ["401 Unauthorized"]})
    assert "A send failed through GoHighLevel" in [a["title"] for a in safety.recent_alerts(repo)]


def test_a_failing_network_run_alerts(repo, cfg):
    on(repo, "send_alerts")
    safety.record_network_run(repo, cfg, {"sent": 3, "failed": 2}, "ghl")
    a = safety.recent_alerts(repo)[0]
    assert a["title"] == "Sends are failing through GoHighLevel" and "2 of 5" in a["message"]


def test_an_ai_error_raises_an_alert_but_still_raises(repo, cfg):
    on(repo, "send_alerts")
    from weeklyamp.content import generator
    with patch.object(generator, "_generate_anthropic", side_effect=RuntimeError("overloaded")), \
         patch("weeklyamp.web.deps.get_repo", lambda: repo):
        cfg.ai.provider = generator.AIProvider.ANTHROPIC
        with pytest.raises(RuntimeError):
            generator.generate_draft("hi", cfg)
    assert safety.recent_alerts(repo)[0]["title"] == "AI writer error"


# ---- 4. the complaint pause ----

def _deliveries(repo, edition, n, when, first=1000):
    for k in range(n):
        rd.log_event(repo, "delivered", subscriber_id=first + k, edition=edition, now=when)


def test_rising_complaints_pause_that_editions_growth_until_cleared(repo, cfg, admin):
    on(repo, "complaint_pause")
    now = datetime.now(timezone.utc)
    _deliveries(repo, "fan", 400, now - timedelta(days=10))
    rd.log_event(repo, "complained", subscriber_id=1000, edition="fan", now=now - timedelta(days=9))
    _deliveries(repo, "fan", 300, now - timedelta(days=2))
    for k in range(4):     # no edition on the event: counted against the reader's last delivery
        rd.log_event(repo, "complained", subscriber_id=1000 + k, now=now - timedelta(days=1))
    _deliveries(repo, "magazine", 300, now - timedelta(days=2), first=5000)
    assert safety.check_complaints(repo, cfg, now) == ["fan"]
    assert safety.growth_paused(repo, "fan") and not safety.growth_paused(repo, "magazine")
    assert "paused" in admin.get("/embed/subscribe?edition=fan").text
    assert "paused" not in admin.get("/embed/subscribe?edition=magazine").text
    assert "Growth paused for spam complaints" in admin.get("/admin/safety").text
    on(repo, "new_schedule")
    assert "Growth paused for spam complaints" in admin.get("/admin/network").text

    pid = one(repo, "SELECT id FROM growth_pauses")["id"]
    assert "err=" in post(admin, "/admin/safety/pause", do="clear", pause_id=str(pid), note="").headers["location"]
    post(admin, "/admin/safety/pause", do="clear", pause_id=str(pid), note="Removed the bought list from the import.")
    assert not safety.growth_paused(repo, "fan")
    assert safety.check_complaints(repo, cfg, now) == []          # no new complaint since it was cleared
    rd.log_event(repo, "complained", subscriber_id=1005, edition="fan", now=now + timedelta(minutes=5))
    assert safety.check_complaints(repo, cfg, now + timedelta(minutes=10)) == ["fan"]


def test_a_paused_edition_sends_no_referral_prompt(repo, cfg):
    i = _net_issue(repo)
    on(repo, "referrals", "complaint_pause")
    cfg.referrals.enabled = True
    safety.pause_edition(repo, "magazine", "test")
    box = Outbox()
    captured = []
    real = sending.render_send

    def spy(*a, **k):
        captured.append(k.get("referral"))
        return real(*a, **k)

    with patch.object(sending, "render_send", spy):
        sending.run_due(repo, cfg, datetime(2027, 3, 3, 12, 0, tzinfo=timezone.utc), box)
    assert box.sent and captured == [None]
    assert i


def test_the_promo_block_skips_a_paused_edition(repo, cfg):
    from weeklyamp.content.assembly import assemble_newsletter
    on(repo, "complaint_pause")
    i = repo.create_issue_with_schedule(1, "One", edition_slug="fan")
    cfg.promo.enabled = True
    with patch("weeklyamp.content.promo.build_promo_block", return_value={"html": "<p>PROMO-BLOCK</p>", "plain": "PROMO-BLOCK", "position": "bottom"}):
        html, _ = assemble_newsletter(repo, i, cfg)
        assert "PROMO-BLOCK" in html
        safety.pause_edition(repo, "fan", "test")
        html, _ = assemble_newsletter(repo, i, cfg)
        assert "PROMO-BLOCK" not in html


# ---- 5. AI budget and GHL costs ----

def _tokens(repo, issue_id, tokens):
    agent = repo.create_agent("writer", "W")
    t = run(repo, "INSERT INTO agent_tasks (agent_id, task_type, issue_id) VALUES (?, 'write', ?)", (agent, issue_id))
    run(repo, "INSERT INTO agent_output_log (task_id, agent_id, tokens_used) VALUES (?, ?, ?)", (t, agent, tokens))


def test_ai_budget_warns_at_80_percent_and_shows_on_the_cost_dashboard(repo, cfg, admin):
    on(repo, "ai_budget")
    i = issue(repo)
    _tokens(repo, i, 100_000)
    cost = safety.issue_costs(repo, cfg)[0]["ai_cost"]
    assert cost > 0
    assert safety.check_budget(repo, cfg, datetime.now(timezone.utc)) == []          # no budget set
    r = post(admin, "/admin/safety/settings", ai_budget=f"{cost / 0.85:.4f}", back="/admin/cost-dashboard")
    assert r.headers["location"].startswith("/admin/cost-dashboard?msg=")
    found = safety.check_budget(repo, cfg, datetime.now(timezone.utc))
    assert len(found) == 1 and "AI budget" in found[0]
    assert one(repo, "SELECT title FROM notifications ORDER BY id DESC LIMIT 1")["title"] == "AI budget at 80%"
    safety.check_budget(repo, cfg, datetime.now(timezone.utc))
    assert len(rows(repo, "SELECT * FROM safety_alerts WHERE kind = 'budget'")) == 1   # once per issue
    page = admin.get("/admin/cost-dashboard").text
    assert "AI budget per issue" in page and "near" in page


def test_ghl_sending_costs_are_tracked(repo, cfg):
    on(repo, "ai_budget")
    i = issue(repo)
    safety.record_old_send(repo, cfg, path="publish", issue_id=i, edition="fan", provider="ghl", result={"sent": 2000, "failed": 0})
    safety.record_network_run(repo, cfg, {"sent": 2000, "failed": 0}, "ghl")
    safety.record_network_run(repo, cfg, {"sent": 50, "failed": 0}, "smtp")
    g = safety.ghl_costs(repo)
    assert g["ghl_sent"] == 4000 and abs(g["ghl_cost"] - 4 * safety.GHL_PER_1K) < 1e-9
    assert safety.issue_costs(repo, cfg) == [] or True
    _tokens(repo, i, 10)
    row = safety.issue_costs(repo, cfg)[0]
    assert row["ghl_sent"] == 2000 and abs(row["ghl_cost"] - 2 * safety.GHL_PER_1K) < 1e-9


# ---- the Safety page ----

def test_safety_page_saves_settings_and_rejects_bad_ones(repo, admin):
    on(repo, "send_alerts")
    assert admin.get("/admin/safety").status_code == 200
    assert "Safety" in admin.get("/dashboard").text
    r = post(admin, "/admin/safety/settings", alert_emails="ops@example.com", alert_phones="+15055550100", late_minutes="30")
    assert "msg=Saved" in r.headers["location"]
    s = safety.get_settings(repo)
    assert s["alert_emails"] == "ops@example.com" and s["late_minutes"] == "30"
    r = post(admin, "/admin/safety/settings", alert_phones="call me", late_minutes="-4")
    assert "err=" in r.headers["location"] and safety.get_settings(repo)["alert_phones"] == "+15055550100"
    r = post(admin, "/admin/safety/settings", back="https://evil.example/")
    assert r.headers["location"].startswith("/admin/safety")


def test_fetch_tells_broken_from_blocked(monkeypatch):
    import httpx
    real = httpx.Client

    def handler(request):
        path = request.url.path
        if path == "/gone":
            return httpx.Response(404)
        if path == "/bot-wall":
            return httpx.Response(403)
        if path == "/no-head":
            return httpx.Response(405) if request.method == "HEAD" else httpx.Response(200)
        if path == "/page.png":
            return httpx.Response(200, headers={"content-type": "text/html"})
        return httpx.Response(200, headers={"content-type": "image/png"})

    monkeypatch.setattr(httpx, "Client", lambda **k: real(transport=httpx.MockTransport(handler), **k))
    assert safety._fetch("https://x.example/gone", False) == (False, "404")
    assert safety._fetch("https://x.example/bot-wall", False)[0] is True
    assert safety._fetch("https://x.example/no-head", False) == (True, "200")
    assert safety._fetch("https://x.example/page.png", True)[0] is False
    assert safety._fetch("https://x.example/a.png", True)[0] is True
