"""The DISPATCH network: each build phase's pass test (docs/BUILD.md)."""

import hashlib
import hmac
import json
import re
import time
from datetime import datetime, timedelta, timezone

import pytest
from starlette.testclient import TestClient

from weeklyamp.core import feature_flags as ff
from weeklyamp.core.config import load_config
from weeklyamp.core.database import init_database, seed_editions
from weeklyamp.db.repository import Repository
from weeklyamp.network import billing, cities, pool, readers as rd, reports, sending, sponsors
from weeklyamp.network.editions import ensure_editions, one, rows, run, save_settings

MON = datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc)      # a Monday
DAYS = {"industry": "2027-03-02", "venue": "2027-03-02", "magazine": "2027-03-03", "fan": "2027-03-04", "artist": "2027-03-07"}


class Outbox:
    name = "test"

    def __init__(self):
        self.sent, self.refuse = [], set()

    def send(self, reader, message, unsubscribe):
        if reader["email"] in self.refuse:
            raise RuntimeError("refused")
        self.sent.append((reader["email"], message))
        return f"id-{len(self.sent)}"

    def to(self, email):
        return [m for e, m in self.sent if e == email]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    path = str(tmp_path / "n.db")
    monkeypatch.setenv("WEEKLYAMP_DB_PATH", path)
    init_database(path)
    seed_editions(path)
    r = Repository(path)
    ensure_editions(r)
    ff.invalidate_cache()
    yield r
    ff.invalidate_cache()
    from weeklyamp.web import security
    security.set_public_cities(())


def on(repo, *flags):
    for f in flags:
        repo.set_feature_flag(f, True)
    ff.invalidate_cache()


def item(repo, **f):
    raw = {"type": "story", "title": "T", "summary_short": "S", "rights_ok": 1, "core_pick": 1, "expiry": "2027-06-01", "audience": "fan,artist,industry,venue", **f}
    i, _ = pool.add_item(repo, raw, "staff")
    assert pool.approve(repo, i) == ""
    return i


def stock(repo, n=8, **f):
    return [item(repo, title=f"Story {k} {f.get('city', '')}", artist_names=f"Artist {k}{f.get('city', '')}", **f) for k in range(n)]


def sign(repo, *editions):
    """Approved issues, as if the editor had signed them."""
    for e in editions:
        run(repo, "INSERT INTO network_issues (edition, issue_date, status, subject, signed_by, approved_at) VALUES (?, ?, 'approved', ?, 'Paul', 'x')",
            (e, DAYS[e], f"{e} subject"))


def week(repo, cfg, box, start=MON, days=7):
    for h in range(0, 24 * days, 4):      # sends may go up to six hours late
        sending.run_due(repo, cfg, start + timedelta(hours=h), box)


@pytest.fixture
def cfg():
    return load_config()


# ---- everything off ----

def test_nothing_shows_or_sends_with_the_flags_off(repo, cfg):
    from weeklyamp.web.app import create_app
    rd.sign_up(repo, email="a@x.com")
    stock(repo)
    sign(repo, "magazine")
    box = Outbox()
    week(repo, cfg, box)
    assert box.sent == []
    cities.save_city(repo, name="Tucson", timezone="America/Phoenix", state="live")
    c = TestClient(create_app(), follow_redirects=False)
    assert "Four editions" in c.get("/").text
    assert 'name="editions"' in c.get("/subscribe").text
    for path in ("/read", "/read/story/1", "/read/issue/magazine/2027-03-03", "/tucson", "/nowhere", "/d/join/artist/x"):
        assert c.get(path).status_code == 404, path
    # Short admin addresses still redirect to their page; the city route must not take them.
    for path in ("/drafts", "/sections", "/research", "/schedule", "/agents"):
        assert c.get(path).status_code in (302, 307), path
    from weeklyamp.web import security
    assert not security._is_public("/admin/network") and not security._is_public("/admin/city")


# ---- phase 1: the Magazine ----

def test_magazine_reaches_readers_on_wednesday_morning_their_time_once(repo, cfg):
    on(repo, "new_schedule", "mixer")
    rd.sign_up(repo, email="ny@x.com", zone="America/New_York")
    rd.sign_up(repo, email="la@x.com", zone="America/Los_Angeles")
    stock(repo, 14)
    sign(repo, "magazine")
    box = Outbox()
    at = lambda h, m=0: datetime(2027, 3, 3, h, m, tzinfo=timezone.utc)
    sending.run_due(repo, cfg, at(11, 50), box)
    assert box.sent == []
    sending.run_due(repo, cfg, at(12), box)
    assert [e for e, _ in box.sent] == ["ny@x.com"]
    box.refuse = {"la@x.com"}
    assert sending.run_due(repo, cfg, at(15), box)["failed"] == 1
    box.refuse = set()
    for m in (10, 20, 30):
        sending.run_due(repo, cfg, at(15, m), box)
    assert [e for e, _ in box.sent] == ["ny@x.com", "la@x.com"]
    msg = box.sent[0][1]
    token = one(repo, "SELECT unsubscribe_token FROM subscribers WHERE email = 'ny@x.com'")["unsubscribe_token"]
    assert f"/unsubscribe?token={token}" in msg["html"] and "Corrales" in msg["html"] and msg["subject"] == "magazine subject"
    assert len(one(repo, "SELECT item_ids FROM network_sends ORDER BY id LIMIT 1")["item_ids"].split(",")) == 12


def test_an_unsigned_issue_never_sends_and_signing_needs_the_essentials(repo, cfg):
    on(repo, "new_schedule", "mixer")
    rd.sign_up(repo, email="a@x.com")
    run(repo, "INSERT INTO network_issues (edition, issue_date) VALUES ('magazine', ?)", (DAYS["magazine"],))
    stock(repo, 4)
    assert sending.approve_issue(repo, 1, "Paul", MON)
    box = Outbox()
    week(repo, cfg, box)
    assert box.sent == []
    item(repo, title="Feature", featured=1, artist_names="Feat", links={"support": "https://example.com/s"})
    run(repo, "UPDATE network_issues SET subject = 'S' WHERE id = 1")
    assert sending.approve_issue(repo, 1, "Paul", MON) == [
        "It needs a short opening note from the editor.", "It needs a P.S. to close the issue."]
    run(repo, "UPDATE network_issues SET intro = 'A note to open.', ps = 'One more thing.' WHERE id = 1")
    over = item(repo, type="show", title="Monday show", artist_names="M", venue_name="V", event_start="2027-03-01T20:00", expiry="")
    assert over not in [i["id"] for i in sending.candidates(repo, one(repo, "SELECT * FROM network_issues"), MON)]
    assert sending.approve_issue(repo, 1, "", MON) == ["A person has to sign it."]
    assert sending.approve_issue(repo, 1, "Paul", MON) == []
    week(repo, cfg, box)
    assert len(box.sent) == 1 and "Support Feat" in box.sent[0][1]["html"]
    html, text = box.sent[0][1]["html"], box.sent[0][1]["text"]
    # Opening note, then "In this issue" linking each story, and the editor's P.S. last, signed.
    assert html.index("A note from Paul") < html.index("A note to open.") < html.index("In this issue") < html.index("One more thing.")
    assert 'href="#ps"' in html and 'id="ps"' in html and "P.S. from Paul" in html
    assert all(f'id="s{i}"' in html for i in [int(x) for x in one(repo, "SELECT item_ids FROM network_issues")["item_ids"].split(",")][:3])
    assert html.index("One more thing.") < html.index("Unsubscribe")
    assert "IN THIS ISSUE" in text and "One more thing." in text
    # Signed "Paul Saunders" with his drawn signature, even though "Paul" typed the approval.
    assert html.index("One more thing.") < html.index("PKS_Sig.jpeg") < html.index("Paul Saunders</p>") < html.index("Unsubscribe")
    assert "Paul Saunders" in text


def test_pauls_drawn_signature_never_goes_under_another_editors_name(repo, cfg):
    from weeklyamp.network.editions import save_settings
    on(repo, "new_schedule", "mixer")
    save_settings(repo, {"editor_name": "Sam Editor"})
    rd.sign_up(repo, email="a@x.com")
    stock(repo, 4)
    item(repo, title="Feature", featured=1, artist_names="Feat", links={"support": "https://example.com/s"})
    run(repo, "INSERT INTO network_issues (edition, issue_date, subject, intro_title, intro, ps) VALUES ('magazine', ?, 'S', 'My own title', 'Hi.', 'Bye now.')", (DAYS["magazine"],))
    assert sending.approve_issue(repo, 1, "Paul Saunders", MON) == []
    box = Outbox()
    week(repo, cfg, box)
    html = box.sent[0][1]["html"]
    assert "Sam Editor</p>" in html and "PKS_Sig" not in html
    assert html.index("My own title") < html.index("Hi.</p>") and "A note from" not in html


def test_every_sign_up_is_credited_and_private(repo):
    on(repo, "new_schedule")
    from weeklyamp.web.app import create_app
    c = TestClient(create_app(), follow_redirects=False)
    r = c.post("/subscribe", data={"email": "Fan@X.com", "home": "artist", "source": "artist", "source_ref": "jane-doe", "timezone": "America/Denver"})
    assert r.status_code == 303 and r.headers["location"].startswith("/d/me/")
    p = one(repo, "SELECT * FROM reader_profiles")
    assert (p["home_edition"], p["signup_source"], p["source_ref"]) == ("artist", "artist", "jane-doe")
    assert one(repo, "SELECT ref FROM reader_follows WHERE kind = 'artist'")["ref"] == "jane-doe"
    assert {x["list"] for x in rows(repo, "SELECT list FROM reader_consents")} == {"magazine", "artist"}
    assert reports.growth(repo) == [{"source": "artist:jane-doe", "n": 1}]
    page = c.get(r.headers["location"])
    assert "You&#39;re in" in page.text or "You're in" in page.text
    # The same address again: nobody typing it gets the reader's private page or changes their choices.
    again = c.post("/subscribe", data={"email": "fan@x.com", "home": "magazine"})
    token = r.headers["location"].split("/")[-1].split("?")[0]
    assert again.status_code == 200 and token not in again.text
    assert one(repo, "SELECT COUNT(*) AS n FROM subscribers")["n"] == 1
    assert c.post("/subscribe", data={"email": "nope"}).status_code == 400


def test_daily_action_add_on_and_old_preference_links(repo):
    on(repo, "new_schedule", "daily_action")
    from weeklyamp.core.database import seed_daily_actions
    from weeklyamp.web.app import create_app
    seed_daily_actions(repo.db_path) if getattr(repo, "db_path", "") else None
    rd.sign_up(repo, email="a@x.com")
    token = one(repo, "SELECT unsubscribe_token FROM subscribers")["unsubscribe_token"]
    c = TestClient(create_app(), follow_redirects=False)
    assert c.get(f"/preferences/{token}").headers["location"] == f"/d/me/{token}"
    c.post(f"/d/me/{token}", data={"do": "daily"})
    assert "Stop the daily action" in c.get(f"/d/me/{token}").text
    c.post(f"/d/me/{token}", data={"do": "save", "editions": "magazine"})
    assert "Stop the daily action" in c.get(f"/d/me/{token}").text
    c.post(f"/d/me/{token}", data={"do": "stop_daily"})
    assert "Add it" in c.get(f"/d/me/{token}").text


def test_unsubscribe_button_and_tracking_links(repo, cfg):
    on(repo, "new_schedule", "mixer", "interactive_blocks")
    from weeklyamp.web.app import create_app
    rd.sign_up(repo, email="a@x.com")
    stock(repo, 4, genres="Blues", links={"listen": "https://example.com/listen"})
    run(repo, "INSERT INTO trivia_polls (question_type, question_text, options_json, correct_option_index, explanation, edition_slug, status) "
              "VALUES ('trivia', 'Which', '[\"One\", \"Two\"]', 1, 'https://example.com', 'magazine', 'active')")
    sign(repo, "magazine")
    box = Outbox()
    week(repo, cfg, box)
    html = box.sent[0][1]["html"]
    c = TestClient(create_app(), follow_redirects=False)
    local = lambda pat: re.search(r'(/d/' + pat + r')"', html)[1]
    assert c.get(local(r"o/[^\"]+")).content[:3] == b"GIF"
    assert c.get(local(r"c/[^\"]+/listen")).headers["location"] == "https://example.com/listen"
    assert c.get(local(r"c/[^\"]+/listen").replace("/listen", "/https:evil")).status_code == 404
    assert "next issue" in c.get(local(r"a/[^\"]+/1")).text
    assert one(repo, "SELECT is_correct FROM trivia_poll_votes")["is_correct"] == 1
    assert "genre:blues" in rd.load_readers(repo, datetime.now(timezone.utc))[0]["affinity"]
    assert "less like that" in c.get(local(r"less/[^\"]+")).text
    token = one(repo, "SELECT unsubscribe_token FROM subscribers")["unsubscribe_token"]
    assert c.post(f"/unsubscribe?token={token}", data={"List-Unsubscribe": "One-Click"}).status_code == 200
    assert rd.load_readers(repo, MON) == []
    assert one(repo, "SELECT COUNT(*) AS n FROM reader_consents WHERE revoked_at IS NULL")["n"] == 0


def test_archive_pages_and_email_view(repo, cfg):
    on(repo, "new_schedule")
    from weeklyamp.web.app import create_app
    ids = stock(repo, 4)
    item(repo, title="Feature <b>x</b>", featured=1, artist_names="Feat", links={"support": "https://example.com/s"}, body="Para one.\n\nPara two.")
    paid = item(repo, title="Secret", paid_only=1)
    day = "2026-01-07"
    run(repo, "INSERT INTO network_issues (edition, issue_date, subject, intro, ps, lead_item_id) VALUES ('magazine', ?, 'Big news', 'Note', 'P.S.', ?)", (day, ids[0]))
    assert sending.approve_issue(repo, 1, "Paul") == []
    c = TestClient(create_app(), follow_redirects=False)
    for path in ("/", "/read", "/read?q=feature", f"/read/issue/magazine/{day}", f"/read/issue/magazine/{day}/email", f"/read/story/{ids[0]}", "/read/artist/feat", "/subscribe"):
        r = c.get(path)
        assert r.status_code == 200, path
        assert "<b>x</b>" not in r.text and "Secret" not in r.text, path
    assert c.get(f"/read/story/{paid}").status_code == 404
    assert f"/read/issue/magazine/{day}" in c.get("/sitemap.xml").text
    assert "Big news" in c.get("/read").text


# ---- phase 2: several editions ----

def test_each_item_once_and_never_over_the_cap(repo, cfg):
    on(repo, "new_schedule", "mixer")
    i, _ = rd.sign_up(repo, email="all@x.com", home="magazine")
    rd.set_editions(repo, i, ["magazine", "artist", "industry", "venue", "fan"])
    stock(repo, 30)
    for k in range(6):
        item(repo, type="action", title=f"Act {k}", effort_minutes=5 + k, audience="artist", expiry="")
    sign(repo, *DAYS)
    for cap in (3, 1):
        rd.save_profile(repo, i, weekly_cap=cap)
        box, start = Outbox(), MON if cap == 3 else MON + timedelta(days=7)
        if cap == 1:
            run(repo, "UPDATE network_issues SET issue_date = REPLACE(REPLACE(REPLACE(REPLACE(issue_date, '03-07', '03-14'), '03-04', '03-11'), '03-03', '03-10'), '03-02', '03-09')")
        week(repo, cfg, box, start)
        assert 1 <= len(box.sent) <= cap, (cap, len(box.sent))
    ids = [x for s in rows(repo, "SELECT item_ids FROM network_sends") for x in s["item_ids"].split(",")]
    assert len(ids) == len(set(ids))
    times = [datetime.fromisoformat(s["sent_at"]) for s in rows(repo, "SELECT sent_at FROM network_sends ORDER BY sent_at")]
    assert all(b - a >= timedelta(hours=12) for a, b in zip(times, times[1:]))


def test_same_day_editions_arrive_as_one_email(repo, cfg):
    on(repo, "new_schedule", "mixer")
    i, _ = rd.sign_up(repo, email="b@x.com", home="industry")
    rd.set_editions(repo, i, ["industry", "venue"])
    stock(repo, 20)
    sign(repo, "industry", "venue")
    box = Outbox()
    week(repo, cfg, box)
    assert len(box.sent) == 1 and "Venue Edition" in box.sent[0][1]["html"] and "Industry Brief" in box.sent[0][1]["html"]


def test_a_venue_sees_its_own_name_on_the_venue_edition(repo, cfg):
    on(repo, "new_schedule", "mixer")
    for email, venue in (("a@x.com", "The Sandia Bar, Corrales"), ("b@x.com", "<b>Sneaky</b>"), ("c@x.com", "")):
        i, _ = rd.sign_up(repo, email=email, home="venue")
        rd.save_profile(repo, i, venue_name=venue)
    stock(repo, 12)
    sign(repo, "venue", "magazine")
    box = Outbox()
    week(repo, cfg, box)
    got = {e: [m["html"] for to, m in box.sent if to == e] for e in ("a@x.com", "b@x.com", "c@x.com")}
    assert sum("Made for" in h and "The Sandia Bar, Corrales" in h for h in got["a@x.com"]) == 1      # not on the Magazine
    assert not any("Sandia" in h for h in got["b@x.com"] + got["c@x.com"]) and not any("<b>Sneaky" in h for h in got["b@x.com"])
    assert not any("Made for" in h for h in got["c@x.com"])
    issue = one(repo, "SELECT * FROM network_issues WHERE edition = 'venue'")
    assert "Made for" not in sending.web_issue(repo, cfg, issue, "", MON)["html"]
    save_settings(repo, {"sample_venue": "The Sandia Bar, Corrales"})
    assert "The Sandia Bar, Corrales" in sending.web_issue(repo, cfg, issue, "", MON)["html"]


def test_setlist_sends_five_or_not_at_all(repo, cfg):
    on(repo, "new_schedule", "mixer")
    rd.sign_up(repo, email="a@x.com", home="artist")
    for k in range(4):
        item(repo, type="action", title=f"Act {k}", effort_minutes=10, audience="artist", expiry="")
    sign(repo, "artist")
    box = Outbox()
    week(repo, cfg, box)
    assert box.sent == []
    item(repo, type="action", title="Act 5", effort_minutes=10, audience="artist", expiry="")
    sending.run_due(repo, cfg, datetime(2027, 3, 8, 0, 0, tzinfo=timezone.utc), box)
    assert len(box.sent) == 1


def test_kill_switches_and_warm_up_limit(repo, cfg):
    on(repo, "new_schedule", "mixer")
    for k in range(5):
        rd.sign_up(repo, email=f"r{k}@x.com")
    stock(repo)
    sign(repo, "magazine")
    at, box = datetime(2027, 3, 3, 12, 5, tzinfo=timezone.utc), Outbox()
    for switch in ({"paused_all": True}, {"paused_all": False, "paused_editions": ["magazine"]}):
        save_settings(repo, switch)
        sending.run_due(repo, cfg, at, box)
        assert box.sent == []
    save_settings(repo, {"paused_editions": [], "daily_send_limit": 2})
    sending.run_due(repo, cfg, at, box)
    sending.run_due(repo, cfg, at + timedelta(minutes=10), box)
    assert len(box.sent) == 2


def test_quiet_readers_slow_down_then_stop(repo):
    i, _ = rd.sign_up(repo, email="q@x.com")
    run(repo, "INSERT INTO network_sends (subscriber_id, slot_key, token, sent_at) VALUES (?, 'x', 't', ?)", (i, rd.stamp(MON)))
    rd.save_profile(repo, i, last_open=rd.stamp(MON))
    for days, state in ((30, "active"), (61, "cooling"), (91, "quiet"), (121, "suppressed")):
        rd.refresh_engagement(repo, MON + timedelta(days=days))
        assert one(repo, "SELECT engagement_state AS s FROM reader_profiles")["s"] == state
    assert rd.load_readers(repo, MON)[0]["engagement_state"] == "suppressed"


# ---- phase 3: a city ----

ICS = """BEGIN:VCALENDAR
{}END:VCALENDAR
"""


def _ics(n=7):
    return ICS.format("".join(
        f"BEGIN:VEVENT\nUID:{k}\nSUMMARY:Band {k}\nDTSTART;TZID=America/Phoenix:202703{5 + k % 3:02d}T200000\nEND:VEVENT\n" for k in range(n)))


def test_a_week_of_shows_lands_once_and_the_city_issue_is_half_local(repo, cfg):
    on(repo, "new_schedule", "mixer", "local_pool")
    assert cities.save_city(repo, name="Tucson", timezone="America/Phoenix", state="live") == ("tucson", "")
    city = cities.get_city(repo, "tucson")
    first = pool.import_ical(repo, _ics(), venue="Sample Hall", city=city, now=MON)
    assert first["added"] == 7
    again = pool.import_ical(repo, _ics(), venue="Sample Hall", city=city, now=MON)
    assert again == {"added": 0, "merged": 0, "unchanged": 7, "cancelled": 0}
    # CONNECT knows the same show: one card, and CONNECT's facts win.
    i, what = pool.add_item(repo, {"type": "show", "title": "Band 0 live", "artists": ["Band 0"], "venue_name": "Sample Hall", "city": "tucson",
                                   "event_start": "2027-03-05T19:30", "price": "$10", "rights_ok": 1}, "connect")
    assert what == "merged" and one(repo, "SELECT price, event_start FROM pool_items WHERE id = ?", (i,)) == {"price": "$10", "event_start": "2027-03-05T19:30:00"}
    assert {r["status"] for r in rows(repo, "SELECT status FROM pool_items")} == {"approved"}
    run(repo, "UPDATE pool_items SET core_pick = 1")
    stock(repo, 12)
    rd.sign_up(repo, email="t@x.com", city="tucson", home="fan")
    rd.sign_up(repo, email="other@x.com", home="magazine")
    later = item(repo, type="show", title="Next month", artist_names="Later", venue_name="V", event_start="2027-04-01T20:00", expiry="", city="tucson", scope="local")
    sign(repo, "fan", "magazine")
    box = Outbox()
    week(repo, cfg, box)
    assert len(box.to("t@x.com")) == 2 and "Band" not in "".join(m["html"] for m in box.to("other@x.com"))
    fan = one(repo, "SELECT item_ids FROM network_sends WHERE edition = 'fan'")["item_ids"].split(",")
    assert str(later) not in fan                         # it's called This Weekend
    local = [x for x in fan if one(repo, "SELECT city FROM pool_items WHERE id = ?", (int(x),))["city"] == "tucson"]
    assert len(local) * 2 >= len(fan)


def test_a_city_readers_magazine_keeps_its_lead_and_half_its_stories(repo, cfg):
    on(repo, "new_schedule", "mixer", "local_pool")
    cities.save_city(repo, name="Tucson", timezone="America/Phoenix", state="live")
    lead = item(repo, title="The lead", summary_short="lead")
    stock(repo, 12)
    for k in range(14):
        item(repo, type="show", title=f"Show {k}", artist_names=f"B{k}", venue_name="V", event_start=f"2027-03-{4 + k % 2:02d}T{20 - k % 5}:00", expiry="", city="tucson", scope="local")
    run(repo, "INSERT INTO network_issues (edition, issue_date, subject, lead_item_id) VALUES ('magazine', '2027-03-03', 'S', ?)", (lead,))
    made = sending.web_issue(repo, cfg, one(repo, "SELECT * FROM network_issues"), "tucson", MON)
    near = [p.item for p in made["picks"] if p.item["city"] == "tucson"]
    assert len(made["picks"]) == 12 and len(near) == 6 and lead in [p.item["id"] for p in made["picks"]]
    titles = re.findall(r"Show \d+", made["html"])
    starts = {i["title"]: i["event_start"] for i in near}
    assert [starts[t] for t in dict.fromkeys(titles)] == sorted(starts.values())


def test_story_text_has_headings_quotes_lists_and_nothing_unsafe(repo, cfg):
    from weeklyamp.network.render import blocks, plain
    text = ("One line.\nNext line.\n\n## A heading\n\n> Words said.\n> \u2014 Who\n\n- **one** (1968)\n\n- two\n\n3. first\n4. second\n\n***Stop here.***\n\n"
            "<script>x</script> [bad](javascript:alert(1)) [good](https://example.com/a?b=1&c=2\") 5 * 3 * 2\n\n## Sources\n\n- [Paper](https://example.com/p)")
    got = blocks(text)
    assert [b["kind"] for b in got] == ["p", "h", "quote", "list", "list", "big", "p", "label", "sources"]
    assert got[2]["who"] == "Who" and len(got[3]["items"]) == 2 and got[4]["numbered"] and got[4]["start"] == 3
    joined = "".join(str(b.get("html", "")) + "".join(map(str, b.get("items", []))) for b in got)
    assert "<script" not in joined and 'href="javascript' not in joined and "5 * 3 * 2" in joined and "<b>one</b>" in joined
    assert "##" not in plain(text) and "**" not in plain(text) and "Paper (https://example.com/p)" in plain(text)
    assert blocks("") == [] and blocks("## ")[0]["kind"] == "p"


def test_stories_print_in_full_except_in_this_weekend(repo, cfg):
    on(repo, "new_schedule")
    for k in range(4):
        item(repo, title=f"Story {k}", body=f"Opening {k}.\n\n## Deeper {k}\n\nThe end of {k}.\n\n## Sources\n\n- [S](https://example.com/{k})")
    for e, whole in (("industry", 4), ("fan", 1)):
        run(repo, "INSERT INTO network_issues (edition, issue_date, subject) VALUES (?, ?, 'S')", (e, DAYS[e]))
        made = sending.web_issue(repo, cfg, one(repo, "SELECT * FROM network_issues WHERE edition = ?", (e,)), "", MON)
        assert sum(f"The end of {k}." in made["html"] for k in range(4)) == whole
        assert sum(f"The end of {k}." in made["text"] for k in range(4)) == whole
        assert made["html"].count("Read the full story") == 4 - whole


def test_a_cancelled_show_is_pulled_and_corrected_once(repo, cfg):
    on(repo, "new_schedule", "mixer")
    i, _ = rd.sign_up(repo, email="a@x.com")
    show = item(repo, type="show", title="Big Show", featured=1, artist_names="X", venue_name="Hall", event_start="2027-03-20T20:00", expiry="")
    stock(repo, 24)
    sign(repo, "magazine")
    box = Outbox()
    week(repo, cfg, box)
    pool.update_item(repo, show, {"status": "cancelled"})
    for d in ("2027-03-10", "2027-03-17"):
        run(repo, "INSERT INTO network_issues (edition, issue_date, status, subject, signed_by) VALUES ('magazine', ?, 'approved', 'S', 'P')", (d,))
    week(repo, cfg, box, MON + timedelta(days=7), 14)
    assert ["has been cancelled" in m["html"] for _, m in box.sent] == [False, True, False][:len(box.sent)] and len(box.sent) >= 2


def test_connect_hook_is_signed(repo, monkeypatch):
    on(repo, "local_pool")
    from weeklyamp.web.app import create_app
    c = TestClient(create_app())
    body = json.dumps({"event": "show.scheduled", "item": {"title": "A", "artists": ["A"], "venue_name": "V", "city": "tucson", "event_start": "2030-01-01T20:00", "rights_ok": 1}})
    good = {"X-Dispatch-Signature": hmac.new(b"k", body.encode(), hashlib.sha256).hexdigest()}
    assert c.post("/d/hooks/pool/connect", content=body, headers=good).status_code == 401      # no secret set
    monkeypatch.setenv("DISPATCH_HOOK_SECRET", "k")
    assert c.post("/d/hooks/pool/connect", content=body, headers={"X-Dispatch-Signature": "bad"}).status_code == 401
    assert c.post("/d/hooks/pool/connect", content=body, headers=good).json()["result"] == "added"


def test_city_pages_open_and_close_with_the_city(repo):
    on(repo, "new_schedule", "local_pool")
    from weeklyamp.web.app import create_app
    cities.save_city(repo, name="Tucson", timezone="America/Phoenix", state="setup")
    c = TestClient(create_app(), follow_redirects=False)
    assert c.get("/tucson").status_code == 404
    cities.save_city(repo, name="Tucson", timezone="America/Phoenix", state="warm-up")
    assert c.get("/tucson").status_code == 200
    assert cities.save_city(repo, name="Admin", timezone="America/Phoenix")[1]
    assert cities.save_city(repo, name="Reno", timezone="Mars")[1]


# ---- phase 4: letters ----

def test_an_artist_letter_has_only_that_artist_and_is_credited(repo, cfg):
    on(repo, "new_schedule", "mixer", "artist_letters")
    from weeklyamp.web.app import create_app
    run(repo, "INSERT INTO owner_letters (kind, ref, name, token, active) VALUES ('artist', 'jane', 'Jane', 'owner-token-123', 1)")
    c = TestClient(create_app(), follow_redirects=False)
    assert c.post("/d/join/artist/jane", data={"email": "f@x.com", "timezone": "America/New_York"}).status_code == 200
    item(repo, title="Jane news", artist_names="Jane")
    stock(repo, 6)
    sign(repo, "magazine")
    box = Outbox()
    week(repo, cfg, box)
    assert box.sent == []                                # not until the artist approves
    assert c.get("/d/owner/owner-token-123").status_code == 200
    c.post("/d/owner/owner-token-123", data={"do": "approve"})
    week(repo, cfg, box)
    assert len(box.sent) == 1                            # and no Magazine: they didn't tick it
    msg = box.sent[0][1]
    assert msg["from_name"] == "Jane via DISPATCH" and "Jane news" in msg["html"] and "Story" not in msg["html"] and "read DISPATCH" in msg["html"]
    letter = one(repo, "SELECT * FROM owner_letters")
    got = reports.letter_report(repo, letter)
    assert (got["subscribers"], got["delivered"], got["brought"]) == (1, 1, 1)
    assert "f@x.com" in c.get("/d/owner/owner-token-123/subscribers.csv").text
    week(repo, cfg, box, MON + timedelta(days=7))
    assert len(box.sent) == 1                            # nothing new, so no letter


# ---- phase 5: sponsors ----

def _book(repo, **f):
    i, bad = sponsors.book(repo, **{"sponsor_name": "S", "headline": "H", "edition": "magazine", "starts_on": "2027-03-01", "ends_on": "2027-03-07",
                                    "link": "https://example.com", **f})
    if i:
        run(repo, "UPDATE sponsor_placements SET staff_ok = 1, sponsor_ok = 1, operator_ok = 1 WHERE id = ?", (i,))
    return i, bad


def test_local_and_national_sponsors_run_together_and_split(repo, cfg):
    on(repo, "new_schedule", "mixer", "local_pool", "network_sponsors")
    for n in ("Tucson", "Reno"):
        cities.save_city(repo, name=n, timezone="America/Phoenix", state="live")
    _book(repo, sponsor_name="Local Shop", position="top", category="shop", cities="tucson", price_cents=10000)
    _book(repo, sponsor_name="Big Brand", position="mid", category="drinks", tier="national", price_cents=30000)
    assert _book(repo, sponsor_name="Rival", position="bottom", category="shop", cities="tucson")[1]
    assert _book(repo, sponsor_name="Late", position="mid", category="x", tier="national")[1]
    for e, city in (("a@x.com", "tucson"), ("b@x.com", "tucson"), ("c@x.com", "reno")):
        rd.sign_up(repo, email=e, city=city)
    stock(repo, 10)
    sign(repo, "magazine")
    box = Outbox()
    week(repo, cfg, box)
    assert "Local Shop" in box.to("a@x.com")[0]["html"] and "Big Brand" in box.to("a@x.com")[0]["html"]
    assert "Local Shop" not in box.to("c@x.com")[0]["html"] and "Big Brand" in box.to("c@x.com")[0]["html"]
    s = sponsors.split(repo, "2027-03-01", "2027-03-31")
    local = {x["city"]: x for x in s if x["sponsor"] == "Local Shop"}
    nat = {x["city"]: x for x in s if x["sponsor"] == "Big Brand"}
    assert (local["tucson"]["operator_cents"], local["TrueFans"]["share_cents"]) == (7000, 3000)
    assert (nat["tucson"]["operator_cents"], nat["reno"]["operator_cents"], nat["TrueFans"]["share_cents"]) == (6000, 3000, 21000)


def test_unapproved_copy_never_runs(repo, cfg):
    i, _ = sponsors.book(repo, sponsor_name="S", headline="H", edition="magazine", starts_on="2027-03-01", ends_on="2027-03-07", cities="tucson")
    for col in ("staff_ok", "sponsor_ok"):
        assert sponsors.for_date(repo, "2027-03-03") == []
        run(repo, f"UPDATE sponsor_placements SET {col} = 1 WHERE id = ?", (i,))
    assert len(sponsors.for_date(repo, "2027-03-03")) == 1


# ---- phase 6: paid tiers ----

def _stripe(c, event, secret="whsec"):
    body, t = json.dumps(event), int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.{body}".encode(), hashlib.sha256).hexdigest()
    return c.post("/d/hooks/stripe", content=body, headers={"Stripe-Signature": f"t={t},v1={sig}"})


def test_front_row_on_lets_a_reader_upgrade_and_off_hides_it(repo, cfg, monkeypatch):
    on(repo, "new_schedule", "mixer")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec")
    from weeklyamp.web.app import create_app
    c = TestClient(create_app(), follow_redirects=False)
    i, _ = rd.sign_up(repo, email="a@x.com")
    token = one(repo, "SELECT unsubscribe_token FROM subscribers")["unsubscribe_token"]
    stock(repo, 4)
    item(repo, title="Front Row only", paid_only=1)
    item(repo, title="Feature", featured=1, artist_names="Feat")
    sign(repo, "magazine")
    reader = rd.load_readers(repo, MON)[0]

    def html():
        r = rd.load_readers(repo, MON)[0]
        s = sending.plan_reader(repo, r, MON).sends[0]
        return sending.build_message(repo, cfg, s, r, issues={}, placements=[], settings=sending.get_settings(repo), on=sending.flags(repo), token="t", now=MON)[0]["html"]

    assert "Front Row" not in c.get(f"/d/me/{token}").text and "Front Row" not in html()
    assert c.get(f"/d/upgrade/{token}/front_row").status_code == 404
    on(repo, "paid_front_row")
    assert "Join Front Row" in c.get(f"/d/me/{token}").text and "Join Front Row" in html() and "From TrueFans" in html()
    assert c.get(f"/d/upgrade/{token}/front_row").status_code == 503           # no keys yet: nothing is charged
    done = {"type": "checkout.session.completed", "data": {"object": {"metadata": {"tier": "front_row", "reader": str(i)}, "customer": "c", "subscription": "sub_1"}}}
    assert _stripe(c, done, "wrong").status_code == 400
    assert _stripe(c, done).text == "upgraded"
    assert "From TrueFans" not in html() and "Join Front Row" not in html() and "Front Row only" in html()
    rd.follow(repo, i, "artist", "feat")
    fail = lambda n: {"type": "invoice.payment_failed", "data": {"object": {"subscription": "sub_1", "attempt_count": n, "next_payment_attempt": 1 if n < 4 else None}}}
    assert _stripe(c, fail(1)).text == "past due" and rd.load_readers(repo, MON)[0]["paid"]
    assert _stripe(c, fail(4)).text == "dropped to free"
    after = rd.load_readers(repo, MON)[0]
    assert not after["paid"] and after["follows"]["artist"] == {"feat"}
    assert reader["id"] == i


def test_front_row_share_is_92_percent(repo):
    i, _ = rd.sign_up(repo, email="a@x.com")
    billing.set_status(repo, i, "front_row", "active")
    for n in ("A", "B", "C"):
        run(repo, "INSERT INTO reader_seen (subscriber_id, item_id, seen_at) VALUES (?, ?, '2027-02-10 00:00:00')", (i, item(repo, title=n, artist_names=n, featured=1)))
    for _ in range(2):
        assert billing.allocate_front_row(repo, "2027-02")["artist_cents"] == 460
    assert sum(p["cents"] for p in billing.payouts(repo, "2027-02")) == 460
    assert billing.fee_cents(500) == 46


# ---- guardrails, admin and data requests ----

def test_untraced_claims_block_approval(repo, cfg, monkeypatch):
    from weeklyamp.content import factcheck, generator
    i, _ = pool.add_item(repo, {"type": "story", "title": "Tour", "source_text": "Jane plays Tucson on Friday.", "source_url": "https://example.com/a", "rights_ok": 1}, "research")
    monkeypatch.setattr(generator, "generate_draft", lambda *a, **k: (json.dumps({"title": "Jane tours", "summary": "Jane sold 48,213 tickets", "body": "Jane sold 48,213 tickets."}), "m"))
    monkeypatch.setattr(factcheck, "crosscheck", lambda *a, **k: [])
    assert pool.write_copy(repo, cfg, i)["blocked"] >= 1
    assert "trace" in pool.approve(repo, i)


def test_reader_data_export_and_delete(repo):
    i, _ = rd.sign_up(repo, email="gone@x.com", genres=["Blues"])
    assert rd.export_reader(repo, i)["reader_follows"][0]["ref"] == "blues"
    rd.forget_reader(repo, i)
    assert "gone@x.com" not in json.dumps(rd.export_reader(repo, i), default=str)


def test_welcome_series_sends_each_step_once(repo, cfg):
    on(repo, "new_schedule", "welcome_sequence")
    rd.sign_up(repo, email="w@x.com")
    for n, h in ((1, 0), (2, 48)):
        run(repo, "INSERT INTO welcome_sequence_steps (edition_slug, step_number, delay_hours, subject, plain_text, is_active) VALUES ('magazine', ?, ?, ?, 'Hello', 1)", (n, h, f"Step {n}"))
    box, now = Outbox(), datetime.now(timezone.utc) + timedelta(minutes=1)
    for t in (now, now, now + timedelta(hours=47), now + timedelta(hours=49), now + timedelta(hours=50)):
        sending.welcome(repo, cfg, t, box)
    assert [m["subject"] for _, m in box.sent] == ["Step 1", "Step 2"]


@pytest.fixture
def admin(repo, monkeypatch):
    monkeypatch.setenv("WEEKLYAMP_SECRET_KEY", "k" * 40)
    from weeklyamp.web import security
    from weeklyamp.web.app import create_app
    from weeklyamp.web.team import OWNER
    monkeypatch.setattr(security, "is_authenticated", lambda request: True)
    monkeypatch.setattr(security, "get_actor", lambda request: OWNER)
    from weeklyamp.web.routes import network_admin
    monkeypatch.setattr(network_admin, "get_actor", lambda request: OWNER)
    c = TestClient(create_app(), follow_redirects=False)
    c.cookies.set("_csrf", "tok")
    return c


def test_admin_can_run_an_issue_from_start_to_signed(repo, admin):
    on(repo, "new_schedule", "mixer", "local_pool", "network_sponsors", "artist_letters", "interactive_blocks")
    post = lambda path, **d: admin.post(path, data={"csrf_token": "tok", **d})
    post("/admin/network/cities", name="Tucson", timezone="America/Phoenix", state="live", feeds="Hall | webcal://example.com/a.ics")
    assert cities.get_city(repo, "tucson")["feeds"] == [{"venue": "Hall", "url": "https://example.com/a.ics"}]
    for k in range(3):
        r = post("/admin/network/item/0", do="approve", type="story", scope="national", title=f"S{k}", summary_short="x", rights_ok="1", core_pick="1",
                 artist_names=f"A{k}", featured="1" if k == 0 else "", support="https://example.com/s", audience="fan")
        assert "Approved" in r.headers["location"], r.headers["location"]
    wed = next(d for d in (datetime.now() + timedelta(days=n) for n in range(7)) if d.weekday() == 2).date().isoformat()
    thursday = (datetime.fromisoformat(wed) + timedelta(days=1)).date().isoformat()
    assert "err=" in post("/admin/network/issues", edition="magazine", issue_date=thursday).headers["location"]
    post("/admin/network/issues", edition="magazine", issue_date=wed)
    r = post("/admin/network/issues/1", do="approve", subject="Hello", intro_title="My title", intro="Hi", ps="Bye for now.", signed_by="Paul Saunders", lead_item_id="2")
    assert "Signed" in r.headers["location"], r.headers["location"]
    assert one(repo, "SELECT status, signed_by, number FROM network_issues") == {"status": "approved", "signed_by": "Paul Saunders", "number": 1}
    assert one(repo, "SELECT intro_title FROM network_issues")["intro_title"] == "My title"
    post("/admin/network/sponsors", do="book", sponsor_name="Shop", headline="H", edition="magazine", position="top", tier="local", cities="tucson",
         starts_on=wed, ends_on=wed, price="125.50", link="https://example.com")
    assert one(repo, "SELECT price_cents FROM sponsor_placements")["price_cents"] == 12550
    post("/admin/network/letters", name="Jane Doe", kind="artist")
    post("/admin/network/questions", kind="quiz", question="Q?", options="a\nb", correct="1", source="https://example.com")
    post("/admin/network/settings", points_core_pick="35", limit_magazine="9", editor_name="Paul Saunders")
    assert sending.get_settings(repo)["points_core_pick"] == 35
    sponsor, owner = (one(repo, f"SELECT token FROM {t}")["token"] for t in ("sponsor_placements", "owner_letters"))
    for path in ("", "/pool", "/pool?status=review&find=x", "/item/new", "/item/1", "/issues", "/issues/1", "/issues/1/preview", "/issues/1/preview?city=tucson",
                 f"/preview?editions=magazine&city=tucson&week={'next' if False else ''}", "/questions", "/sponsors", "/cities", "/letters", "/reports", "/settings"):
        r = admin.get("/admin/network" + path)
        assert r.status_code == 200, path
    for path in ("/admin/city", "/tucson", f"/d/sponsor/{sponsor}", f"/d/owner/{owner}", "/d/join/artist/jane-doe"):
        assert admin.get(path).status_code == 200, path


def test_local_operator_sees_only_their_city(repo, admin, monkeypatch):
    on(repo, "local_pool")
    from weeklyamp.web.routes import network_admin
    from weeklyamp.web.team import Actor
    for n in ("Tucson", "Reno"):
        cities.save_city(repo, name=n, timezone="America/Phoenix", state="live")
    cities.set_operator_member(repo, "reno", 7)
    me = Actor(kind="member", id=7, role="writer", areas=["city"])
    assert me.allows_path("/admin/city") and not me.allows_path("/admin/network")
    monkeypatch.setattr(network_admin, "get_actor", lambda request: me)
    item(repo, title="Tucson secret", city="tucson", scope="local")
    page = admin.get("/admin/city?city=tucson").text
    assert "Reno" in page and "Tucson secret" not in page
    admin.post("/admin/city?city=tucson", data={"csrf_token": "tok", "do": "item", "type": "show", "title": "Mine", "venue_name": "V", "artist_names": "M",
                                                 "event_start": "2030-01-01T20:00", "rights_ok": "1", "core_pick": "1"})
    assert one(repo, "SELECT city, core_pick, status FROM pool_items WHERE title = 'Mine'") == {"city": "reno", "core_pick": 0, "status": "review"}
