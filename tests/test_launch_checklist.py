"""Launch checklist (/admin/launch) and the launch settings that come from env."""

from __future__ import annotations

from weeklyamp.core.config import load_config
from weeklyamp.web.routes.launch import checklist


def _item(items, title):
    return next(i for i in items if i["title"] == title)


def test_nothing_set_means_everything_to_do(monkeypatch):
    for k in ("GHL_API_KEY", "GHL_USER_ID", "GHL_FROM_EMAIL", "GHL_SEND_EMAIL", "WEEKLYAMP_SUPPORT_EMAIL",
              "WEEKLYAMP_WORKERS_ENABLED", "MANIFEST_API_KEY", "WEEKLYAMP_PLAUSIBLE_DOMAIN",
              "WEEKLYAMP_EMAIL_ENABLED"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WEEKLYAMP_COMING_SOON", "true")
    items = checklist(load_config(), "dispatch.89-167-23-152.sslip.io")
    assert not any(i["ok"] for i in items if i["title"] != "Two-factor login for the owner")
    assert "GHL_API_KEY" in _item(items, "Email sending")["detail"]


def test_launch_settings_from_env(monkeypatch):
    monkeypatch.setenv("WEEKLYAMP_SUPPORT_EMAIL", "support@truefansdispatch.com")
    monkeypatch.setenv("WEEKLYAMP_PLAUSIBLE_DOMAIN", "truefansdispatch.com")
    monkeypatch.setenv("WEEKLYAMP_SITE_DOMAIN", "https://truefansdispatch.com")
    monkeypatch.setenv("GHL_API_KEY", "k")
    monkeypatch.setenv("GHL_LOCATION_ID", "loc")
    monkeypatch.setenv("GHL_FROM_EMAIL", "news@truefansdispatch.com")
    monkeypatch.setenv("GHL_USER_ID", "u")
    monkeypatch.setenv("GHL_SEND_EMAIL", "true")
    monkeypatch.setenv("WEEKLYAMP_WORKERS_ENABLED", "true")
    monkeypatch.setenv("WEEKLYAMP_COMING_SOON", "false")
    cfg = load_config()
    assert cfg.newsletter.support_email == "support@truefansdispatch.com"
    assert cfg.analytics.plausible_domain == "truefansdispatch.com"
    items = checklist(cfg, "truefansdispatch.com")
    for title in ("Site on its own domain", "GoHighLevel connected (contacts)", "Email sending",
                  "Support email address", "Background workers (scheduled sends)", "Coming-soon page off",
                  "Website analytics"):
        assert _item(items, title)["ok"], title
    # Secrets never appear in what the page shows.
    assert not any("k" == i["detail"] or "u" == i["detail"] for i in items)


def test_page_renders_for_owner_only(client):
    # Auth disabled in the shared client fixture: the owner view.
    r = client.get("/admin/launch/")
    assert r.status_code == 200 and "Launch Checklist" in r.text and "Coming-soon page off" in r.text
