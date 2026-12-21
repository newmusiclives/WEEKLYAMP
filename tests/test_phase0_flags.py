"""Phase 0 of docs/BUILD.md: every upgrade flag exists and starts off, and the
switched-off pages are really off, with no links left pointing at them."""

from __future__ import annotations

import pytest

from weeklyamp.core import feature_flags as ff

NEW_FLAGS = [
    "local_pool", "mixer", "new_schedule", "ghl_sending", "interactive_blocks",
    "artist_letters", "venue_whats_on", "network_sponsors", "paid_front_row",
    "paid_industry_pro", "venue_billing", "resend_non_openers", "subscriber_import",
]


@pytest.fixture()
def site(tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    import weeklyamp.web.security as sec
    from weeklyamp.core.database import init_database, seed_editions
    from weeklyamp.db.repository import Repository
    from weeklyamp.web.app import create_app
    path = str(tmp_path / "p0.db")
    init_database(path)
    seed_editions(path)
    monkeypatch.setenv("WEEKLYAMP_DB_PATH", path)
    monkeypatch.delenv("WEEKLYAMP_ADMIN_HASH", raising=False)
    monkeypatch.delenv("WEEKLYAMP_ADMIN_PASSWORD", raising=False)
    sec.invalidate_admin_hash_cache()
    ff.invalidate_cache()
    from weeklyamp.web.routes import subscribe as sub
    sub._subscribe_attempts.clear()      # the sign-up limit is per address and in memory: earlier tests in the same run can use it up
    repo = Repository(path)

    def flip(key, on):
        repo.set_feature_flag(key, on)
        ff.invalidate_cache()

    yield TestClient(create_app()), flip
    ff.invalidate_cache()


def test_new_flags_are_listed_and_off():
    from weeklyamp.core.config import load_config
    defaults = load_config().features
    for key in NEW_FLAGS:
        assert key in ff.FLAG_METADATA
        assert defaults[key] is False


def test_resend_and_import_follow_their_flags(site):
    client, flip = site
    home = client.get("/dashboard").text
    for url, key in (("/admin/resend/", "resend_non_openers"), ("/subscribers/import", "subscriber_import")):
        assert client.get(url).status_code == 404
        assert url not in home
        flip(key, True)
        assert client.get(url).status_code == 200
    assert client.get("/subscribers/").status_code == 200
    page = client.get("/dashboard").text
    assert "/admin/resend/" in page and "/subscribers/import" in page


def test_amp_desk_goes_away_with_its_flag(site):
    client, flip = site
    flip("amp_magazine", True)
    assert client.get("/admin/amp").status_code == 200
    flip("amp_magazine", False)
    assert client.get("/admin/amp").status_code == 404
    assert "/admin/amp" not in client.get("/dashboard").text


def test_no_referral_links_when_referrals_are_off(site):
    client, flip = site
    flip("referrals", False)
    page = client.post("/subscribe", data={"email": "a@x.com", "editions": "fan"}).text
    assert "subscribed" in page and "/refer" not in page and "Referral Rewards" not in page
    flip("referrals", True)
    page = client.post("/subscribe", data={"email": "b@x.com", "editions": "fan"}).text
    assert "Referral Rewards" in page


def test_advertise_page_sells_the_new_editions_only_while_the_network_is_on(site):
    client, flip = site
    flip("advertisers", True)
    old = client.get("/advertise").text
    assert "3x per week" in old and "This Weekend" not in old          # switched off: exactly as before
    flip("new_schedule", True)
    flip("daily_action", True)
    new = client.get("/advertise").text
    for name in ("DISPATCH Magazine", "This Weekend", "The Setlist", "Industry Brief", "Venue Edition", "Wednesdays, 7am"):
        assert name in new
    assert "3x per week" not in new and "Fan Edition" not in new and "Monday, Wednesday and Saturday" not in new
    assert "Add-on: Single Daily Action" in new and 'value="magazine"' in new
