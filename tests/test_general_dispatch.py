"""The General DISPATCH: the sister network for towns and businesses, on the same engine."""

from datetime import datetime, timedelta, timezone

import pytest

from weeklyamp.core import feature_flags as ff
from weeklyamp.core.config import load_config
from weeklyamp.network import cities, pool, readers as rd, sending, sponsors
from weeklyamp.network.editions import EDITIONS, GENERAL, MUSIC, ensure_editions, one, rows, run, visible

MON = datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc)      # a Monday
DAYS = {"gd-business": "2027-03-02", "gd-town": "2027-03-05", "magazine": "2027-03-03"}


class Outbox:
    name = "test"

    def __init__(self):
        self.sent = []

    def send(self, reader, message, unsubscribe):
        self.sent.append((reader["email"], message))
        return f"id-{len(self.sent)}"


@pytest.fixture
def net(repo, monkeypatch, tmp_db):
    monkeypatch.setenv("WEEKLYAMP_DB_PATH", tmp_db)
    ensure_editions(repo)
    ff.invalidate_cache()
    yield repo
    ff.invalidate_cache()
    from weeklyamp.web import security
    security.set_public_cities(())


def on(repo, *flags):
    for f in flags:
        repo.set_feature_flag(f, True)
    ff.invalidate_cache()


def add(repo, **f):
    raw = {"type": "story", "title": "T", "summary_short": "S", "rights_ok": 1, "core_pick": 1, "expiry": "2027-06-01", **f}
    i, _ = pool.add_item(repo, raw, "staff")
    assert pool.approve(repo, i) == ""
    return i


def sign(repo, *editions):
    for e in editions:
        run(repo, "INSERT INTO network_issues (edition, issue_date, status, subject, signed_by, approved_at) VALUES (?, ?, 'approved', ?, 'Paul', 'x')",
            (e, DAYS[e], f"{e} subject"))


def week(repo, box):
    cfg = load_config()
    for h in range(0, 24 * 7, 4):
        sending.run_due(repo, cfg, MON + timedelta(hours=h), box)


def test_hidden_until_switched_on(net, client):
    assert set(visible(net)) == set(MUSIC) and not set(GENERAL) & set(visible(net))
    assert client.get("/general").status_code == 404
    assert client.get("/general/read").status_code == 404
    on(net, "general_dispatch")
    assert set(visible(net)) == set(EDITIONS)
    page = client.get("/general")
    assert page.status_code == 200 and "General <span>DISPATCH</span>" in page.text and "Town Edition" in page.text


def test_a_general_reader_gets_only_their_edition_and_the_town_one_needs_an_open_town(net, client):
    on(net, "general_dispatch", "local_pool")
    cities.save_city(net, name="Corrales", timezone="America/Denver", state="live")
    client.get("/general")
    tok = client.cookies.get("_csrf")
    bad = client.post("/general/join", data={"csrf_token": tok, "email": "a@x.com", "gd-town": "1", "town": ""})
    assert bad.status_code == 400 and "open yet" in bad.text
    ok = client.post("/general/join", data={"csrf_token": tok, "email": "b@x.com", "gd-town": "1", "gd-business": "1", "town": "corrales"})
    assert ok.status_code == 200 and "in</h1>" in ok.text
    sid = one(net, "SELECT id FROM subscribers WHERE email = 'b@x.com'")["id"]
    got = {r["slug"] for r in rows(net, "SELECT ne.slug FROM subscriber_editions se JOIN newsletter_editions ne ON ne.id = se.edition_id "
                                        "WHERE se.subscriber_id = ?", (sid,))}
    assert got == {"gd-town", "gd-business"}                   # no Magazine: they didn't ask for it


def test_each_family_keeps_its_own_stories_and_town_readers_get_local_shows(net):
    on(net, "new_schedule", "mixer", "interactive_blocks")
    cities.save_city(net, name="Corrales", timezone="America/Denver", state="live")
    rd.sign_up(net, email="town@x.com", city="corrales", home="gd-town", zone="America/Denver")
    rd.sign_up(net, email="fan@x.com", city="corrales", zone="America/Denver")
    for k in range(5):
        add(net, title=f"Music story {k}", audience="fan,artist,industry,venue")
        add(net, title=f"Town story {k}", audience="residents", city="corrales", scope="local")
    add(net, type="offer", title="Sample offer: two for one", audience="residents,owners", city="corrales", scope="local")
    show = add(net, type="show", title="Duo on the patio", venue_name="Sample Bar", event_start="2027-03-06T14:00", city="corrales", scope="local", audience="fan")
    pool.update_item(net, show, {"status": "approved"})
    q = "INSERT INTO trivia_polls (question_type, question_text, options_json, correct_option_index, explanation, edition_slug, status) VALUES (?, ?, ?, ?, ?, ?, ?)"
    run(net, q, ("trivia", "Town quiz?", '["A", "B"]', 0, "A. Source: https://example.com", "gd-town", "active"))
    run(net, q, ("poll", "Town poll?", '["Yes", "No"]', -1, "", "gd-town", "active"))
    sign(net, "gd-town", "magazine")
    box = Outbox()
    week(net, box)
    town = [m for e, m in box.sent if e == "town@x.com"]
    fan = [m for e, m in box.sent if e == "fan@x.com"]
    assert len(town) == 1 and fan
    html = town[0]["html"]
    assert "Town story" in html and "Music story" not in html
    assert "Duo on the patio" in html and "two for one" in html            # live music nearby, and the local deal
    assert "General <span" in html and "Big Shoulders" not in html         # its own look
    assert html.index("Town quiz?") < html.index("Town poll?")             # between the stories, quiz first
    assert town[0]["from_name"] == "General DISPATCH"
    assert all("Town story" not in m["html"] and "two for one" not in m["html"] for m in fan)


def test_a_business_offer_waits_for_a_person(net, client):
    on(net, "general_dispatch")
    client.get("/general")
    tok = client.cookies.get("_csrf")
    r = client.post("/general/offer", data={"csrf_token": tok, "business": "Sample Shop", "email": "shop@x.com", "town": "",
                                            "title": "Free gift wrap", "details": "All month.", "link": "https://example.com", "for": "residents"})
    assert r.status_code == 200 and "reads every offer" in r.text
    o = one(net, "SELECT * FROM pool_items WHERE type = 'offer'")
    assert o["status"] == "review" and o["audience"] == "residents"
    assert client.post("/general/offer", data={"csrf_token": tok, "business": "", "email": "nope", "title": "", "details": ""}).status_code == 400


def test_one_booking_covers_several_editions(net, client, monkeypatch):
    on(net, "general_dispatch", "new_schedule", "network_sponsors")
    monkeypatch.setattr("weeklyamp.web.deps.get_repo", lambda: net)
    client.get("/admin/network/sponsors")
    tok = client.cookies.get("_csrf")
    r = client.post("/admin/network/sponsors", data={"csrf_token": tok, "do": "book", "tier": "national", "position": "top", "sponsor_name": "Sample Co",
                                                    "edition": ["magazine", "gd-town", "gd-business"], "starts_on": "2027-03-01", "ends_on": "2027-03-14",
                                                    "headline": "Hello", "link": "https://example.com", "category": "tools"}, follow_redirects=False)
    assert r.status_code == 303 and "3+editions" in r.headers["location"]
    assert {p["edition"] for p in rows(net, "SELECT edition FROM sponsor_placements")} == {"magazine", "gd-town", "gd-business"}


def test_unsold_slots_in_the_general_dispatch_ask_for_a_sponsor_there(net):
    ads = sponsors.choose([], edition="gd-business", city="", paid=False, lead=None)
    assert ads["mid"]["link"] == "https://truefansconnect.com" and ads["bottom"]["link"] == "/general#advertise"
    assert sponsors.choose([], edition="venue", city="", paid=False, lead=None)["bottom"]["link"] == "/advertise"


def test_the_admin_desk_and_menu_follow_the_switch(net, client, monkeypatch):
    monkeypatch.setattr("weeklyamp.web.deps.get_repo", lambda: net)
    on(net, "new_schedule")
    assert "General DISPATCH" not in client.get("/admin/network").text
    assert client.get("/admin/network/general").status_code == 404
    on(net, "general_dispatch")
    desk = client.get("/admin/network/general")
    assert desk.status_code == 200 and "Offers from businesses" in desk.text
    assert 'href="/admin/network/general"' in client.get("/dashboard").text


def test_an_issue_page_may_frame_its_own_email(net, client):
    """The issue page shows the email in a frame; the site's no-framing rule left it blank."""
    on(net, "general_dispatch")
    r = client.get("/general/issue/gd-town/2026-12-18/email")
    assert r.headers.get("x-frame-options") == "SAMEORIGIN"
    assert "frame-ancestors 'self'" in r.headers.get("content-security-policy", "")
    assert client.get("/general").headers.get("x-frame-options") == "DENY"


def test_links_in_a_framed_issue_open_the_whole_page_and_never_point_at_a_closed_page(net, client):
    from weeklyamp.network import sending, sponsors
    assert '<head><base target="_top">' in sending.in_frame("<html><head><title>x</title></head></html>")
    asking = sponsors.choose([], edition="magazine", city="", paid=False, lead=None)
    assert asking["bottom"]["link"] == "/advertise"
    closed = sponsors.choose([], edition="magazine", city="", paid=False, lead=None, asking=False)
    assert "bottom" not in closed and closed["mid"]["link"] == "https://truefansconnect.com"
    general = sponsors.choose([], edition="gd-town", city="", paid=False, lead=None, asking=False)
    assert general["bottom"]["link"] == "/general#advertise"
