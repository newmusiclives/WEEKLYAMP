"""Fixes from the 2026-12-07 pre-launch site review."""

from __future__ import annotations

import re

import pytest


@pytest.fixture()
def anon(client, monkeypatch):
    """The test client, seen as a visitor who is not logged in."""
    import weeklyamp.web.security as sec
    monkeypatch.setattr(sec, "is_authenticated", lambda request: False)
    return client


def test_for_venues_is_public(anon):
    r = anon.get("/for-venues", follow_redirects=False)
    assert r.status_code == 200


def test_unknown_path_is_404_not_login(anon):
    r = anon.get("/no-such-page-anywhere", follow_redirects=False)
    assert r.status_code == 404


def test_admin_pages_still_need_login(anon):
    for path in ("/dashboard", "/admin/amp", "/subscribers/"):
        r = anon.get(path, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"].endswith("/login"), path


def test_api_docs_need_login(anon):
    for path in ("/docs", "/redoc", "/openapi.json"):
        r = anon.get(path, follow_redirects=False)
        assert r.status_code == 302, path


def test_sitemap_lists_only_pages_a_visitor_can_open(anon):
    xml = anon.get("/sitemap.xml").text
    paths = [re.sub(r"^https?://[^/]+", "", u) or "/" for u in re.findall(r"<loc>([^<]+)</loc>", xml)]
    assert "/for-venues" in paths and "/samples" in paths and "/license" in paths
    for gone in ("/trivia/leaderboard", "/contests", "/contribute", "/refer/stats"):
        assert gone not in paths
    for p in paths:
        r = anon.get(p, follow_redirects=False)
        assert r.status_code == 200, (p, r.status_code)


def test_footer_unsubscribe_explains_instead_of_erroring(anon):
    r = anon.get("/unsubscribe")
    assert r.status_code == 200
    assert "Unsubscribe</strong> link at the bottom" in r.text
    assert "Invalid unsubscribe link" not in r.text


def test_newsletters_share_links_are_absolute(anon):
    html = anon.get("/newsletters").text
    for m in re.findall(r'(?:sharer\.php\?u=|share-offsite/\?url=)([^"&]+)', html):
        assert m.startswith("http"), m


def test_scheduler_jobs_that_load_config_run():
    from weeklyamp.workers import scheduler
    cfg = scheduler._load_config()
    assert cfg is not None
    for job in ("_billing_dunning", "_billing_invoice_generation",
                "_spotify_release_scan", "_audio_generation", "_ad_auction"):
        getattr(scheduler, job)()   # used to raise NameError


def test_yaml_daily_action_and_license_revenue_are_read(tmp_path, monkeypatch):
    import yaml
    from weeklyamp.core import config as config_mod
    src = yaml.safe_load(open(config_mod._PROJECT_ROOT / "config" / "default.yaml"))
    src["daily_action"]["send_hour"] = 17
    src["license_revenue"]["network_licensee_cut_pct"] = 33.0
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(src))
    cfg = config_mod.load_config(str(p))
    assert cfg.daily_action.send_hour == 17
    assert cfg.license_revenue.network_licensee_cut_pct == 33.0


def test_advertise_hides_tiny_subscriber_count_and_says_saturday(anon):
    from weeklyamp.core import feature_flags
    from weeklyamp.web.deps import get_repo
    get_repo().set_feature_flag("advertisers", True)
    feature_flags.invalidate_cache()
    r = anon.get("/advertise")
    assert r.status_code == 200
    html = r.text
    assert "Total Subscribers" not in html          # 0 subscribers in a fresh DB
    assert "Monday, Wednesday and Saturday" in html


def test_license_page_says_four_editions(anon):
    html = anon.get("/license").text
    assert "3 Editions Per City" not in html
    assert "4 Editions Per City" in html


# ---- Paul's answers, 2026-12-07: legal pages, postal address, AI writers ----

ADDRESS = "4101 Corrales Road, Unit 1776, Corrales, NM 87048 USA"


def test_privacy_and_terms_are_public_and_linked(anon):
    for path in ("/privacy", "/terms"):
        r = anon.get(path, follow_redirects=False)
        assert r.status_code == 200, path
        assert ADDRESS in r.text
        assert "Draft." not in r.text                 # reviewed 2026-12-07
        assert "privacy@truefansdispatch.com" not in r.text   # domain not live yet
    home = anon.get("/").text
    assert 'href="/privacy"' in home and 'href="/terms"' in home
    assert ADDRESS in home                            # site footer
    assert 'href="/privacy"' in anon.get("/subscribe").text


def test_every_newsletter_footer_has_the_postal_address():
    from weeklyamp.delivery.templates import get_env
    env = get_env()
    for name in ("newsletter.html.j2", "edition_fan.html.j2", "edition_artist.html.j2",
                 "edition_industry.html.j2", "edition_venue.html.j2",
                 "daily_action.html.j2", "amp_magazine.html.j2"):
        assert ADDRESS in env.get_template(name).render(), name


def test_edition_emails_keep_real_unsubscribe_and_preferences_tokens():
    """These rendered as href="#" before, so the in-body links were dead."""
    from weeklyamp.delivery.templates import get_env, for_web
    for ed in ("fan", "artist", "industry", "venue"):
        html = get_env().get_template(f"edition_{ed}.html.j2").render()
        assert 'href="{{ unsubscribe_url }}"' in html, ed
        assert 'href="{{ preferences_url }}"' in html, ed
        web = for_web(html)
        assert "{{ unsubscribe_url }}" not in web and 'href="/unsubscribe"' in web


def test_sender_fills_unsubscribe_and_preferences_links(monkeypatch):
    from weeklyamp.delivery import smtp_sender
    sent = []

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def starttls(self, *a, **k): pass
        def ehlo(self, *a, **k): pass
        def login(self, *a, **k): pass
        def send_message(self, msg, *a, **k): sent.append(msg)
        def sendmail(self, *a, **k): sent.append(a)
        def quit(self): pass
        def close(self): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass

    monkeypatch.setattr(smtp_sender.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtp_sender.smtplib, "SMTP_SSL", FakeSMTP, raising=False)
    from weeklyamp.core.models import EmailConfig
    cfg = EmailConfig(enabled=True, smtp_host="x", smtp_port=587, smtp_user="u",
                      smtp_password="p", from_address="a@b.c")
    sender = smtp_sender.SMTPSender(cfg)
    html = '<a href="{{ unsubscribe_url }}">U</a> <a href="{{ preferences_url }}">P</a>'
    sender.send_bulk([{"email": "r@x.com", "unsubscribe_token": "TOK"}],
                     "S", html, "t", site_domain="https://d.example")
    msg = sent[0]
    body = next(part.get_payload(decode=True).decode()
                for part in msg.walk() if part.get_content_type() == "text/html")
    assert 'href="https://d.example/unsubscribe?token=TOK"' in body
    assert 'href="https://d.example/preferences/TOK"' in body
    assert "_url" not in body          # no token left, plain or URL-encoded


def test_fill_recipient_links_handles_the_inliners_encoding():
    from weeklyamp.delivery.css_inliner import inline_css
    from weeklyamp.delivery.smtp_sender import fill_recipient_links
    html = inline_css('<a href="{{ unsubscribe_url }}">U</a><a href="{{ preferences_url }}">P</a>')
    out = fill_recipient_links(html, "https://u", "https://p")
    assert 'href="https://u"' in out and 'href="https://p"' in out


def test_landing_pages_label_writers_as_ai(anon):
    for path in ("/for-fans", "/for-artists", "/for-venues", "/for-industry"):
        html = anon.get(path).text
        assert "our AI writers" in html and "our AI editor" in html, path


def test_api_docs_pages_are_allowed_to_load_their_scripts(client):
    """Swagger UI and ReDoc come from jsDelivr; the site CSP blanked them."""
    for path in ("/docs", "/redoc"):
        csp = client.get(path).headers["content-security-policy"]
        assert "https://cdn.jsdelivr.net" in csp and "'unsafe-inline'" in csp.split("script-src")[1].split(";")[0]
    home = client.get("/").headers["content-security-policy"]
    assert "cdn.jsdelivr.net" not in home and "script-src 'self' 'unsafe-inline'" not in home
