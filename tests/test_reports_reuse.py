"""Report emails, free guides, welcome words and reuse outputs (docs/BUILD.md
growth, reuse and analytics sections). Every new piece is off until its flag is on."""

import re
from datetime import datetime, timezone

import pytest
from starlette.testclient import TestClient

from weeklyamp.core import feature_flags as ff
from weeklyamp.core.config import load_config
from weeklyamp.core.database import init_database, seed_editions
from weeklyamp.db.repository import Repository
from weeklyamp.network import pool, readers as rd, report_mail as rm, reuse, sponsors
from weeklyamp.network.editions import ensure_editions, one, rows, run

MON = datetime(2027, 3, 8, 12, 0, tzinfo=timezone.utc)        # a Monday; last week is March 1 to 7
FLAGS = ("network_reports", "reuse_outputs", "free_guides", "welcome_words", "backstory_podcast")


class Outbox:
    name = "test"

    def __init__(self, refuse=False):
        self.sent, self.refuse = [], refuse

    def send(self, reader, message, unsubscribe):
        if self.refuse:
            raise RuntimeError("refused")
        self.sent.append((reader["email"], message))
        return f"id-{len(self.sent)}"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    path = str(tmp_path / "r.db")
    monkeypatch.setenv("WEEKLYAMP_DB_PATH", path)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("WEEKLYAMP_ADMIN_EMAIL", raising=False)
    init_database(path)
    seed_editions(path)
    r = Repository(path)
    ensure_editions(r)
    ff.invalidate_cache()
    yield r
    ff.invalidate_cache()


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")      # blank, so .env can't fill it in and tests never call the real AI
    return load_config()


def on(repo, *flags):
    for f in flags:
        repo.set_feature_flag(f, True)
    ff.invalidate_cache()


@pytest.fixture
def admin(repo, monkeypatch):
    monkeypatch.setenv("WEEKLYAMP_SECRET_KEY", "k" * 40)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")      # blank, so .env can't fill it in and tests never call the real AI
    from weeklyamp.web import security
    from weeklyamp.web.app import create_app
    from weeklyamp.web.routes import network_admin, network_extras
    from weeklyamp.web.team import OWNER
    monkeypatch.setattr(security, "is_authenticated", lambda request: True)
    for mod in (security, network_admin, network_extras):
        monkeypatch.setattr(mod, "get_actor", lambda request: OWNER)
    c = TestClient(create_app(), follow_redirects=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")      # the app reads .env, which can put a real AI key back
    c.cookies.set("_csrf", "tok")
    return c


def story(repo, **f):
    raw = {"type": "story", "title": "A story", "summary_short": "Short.", "rights_ok": 1, "core_pick": 1, "expiry": "2027-12-01",
           "audience": "fan,artist,industry,venue", **f}
    i, _ = pool.add_item(repo, raw, "staff")
    assert pool.approve(repo, i) == ""
    return i


FEATURE = ('Night Owls started in a garage in 2019. Their singer, Ana Ruiz, put it simply: "We only wanted to play loud for our friends." '
           "The band now plays two shows a month.\n\n## Where to start\n\nTheir first record is called Lamps.\n\n## Sources\n\n- Night Owls, band site https://example.com/owls")


# ---- flags ----

def test_new_flags_exist_and_start_off(repo, admin):
    defaults = load_config().features
    for f in FLAGS:
        assert f in ff.FLAG_METADATA and defaults[f] is False
    for url in ("/admin/network/report-mail", "/admin/network/reuse", "/admin/free-guides", "/resources/guide/show-night-checklist",
                "/resources/guide/show-calendar"):
        assert admin.get(url).status_code == 404, url
    home = admin.get("/dashboard").text
    for url in ("/admin/network/report-mail", "/admin/network/reuse", "/admin/free-guides"):
        assert url not in home
    on(repo, "welcome_sequence")
    assert "Ready-written welcome words" not in admin.get("/admin/welcome-sequence/").text
    assert admin.post("/admin/welcome-sequence/load-words", data={"csrf_token": "tok"}).status_code == 404
    assert rm.run_scheduled(repo, load_config(), MON, Outbox()) == {}


def test_flags_on_show_menu_and_pages(repo, admin):
    on(repo, *FLAGS)
    home = admin.get("/dashboard").text
    for url in ("/admin/network/report-mail", "/admin/network/reuse", "/admin/free-guides"):
        assert url in home
        assert admin.get(url).status_code == 200
    net = admin.get("/admin/network/reports").text
    assert "Report emails" in net and "/admin/network/reuse" in net


# ---- report emails ----

def _sponsor(repo, email="shop@example.com"):
    sid = run(repo, "INSERT INTO sponsors (name, contact_name, contact_email) VALUES ('Sample Shop', 'Jo Sample', ?)", (email,))
    pid, why = sponsors.book(repo, sponsor_id=sid, sponsor_name="Sample Shop", edition="magazine", position="mid", cities="", tier="national",
                             headline="Strings", starts_on="2027-03-01", ends_on="2027-03-14", link="https://example.com")
    assert pid, why
    sub = run(repo, "INSERT INTO subscribers (email, status) VALUES ('reader@example.com', 'active')")
    for n, opened in enumerate((True, True, False)):
        send = run(repo, "INSERT INTO network_sends (subscriber_id, slot_key, token, status, edition, opened_at) VALUES (?, ?, ?, 'sent', 'magazine', ?)",
                   (sub, f"k{n}", f"t{n}", "x" if opened else ""))
        rd.log_event(repo, "sponsor delivered", subscriber_id=sub, send_id=send, placement_id=pid, edition="magazine", now=datetime(2027, 3, 3, 9, tzinfo=timezone.utc))
    rd.log_event(repo, "sponsor clicked", subscriber_id=sub, send_id=1, placement_id=pid, edition="magazine", now=datetime(2027, 3, 3, 10, tzinfo=timezone.utc))
    rd.log_event(repo, "sponsor delivered", subscriber_id=sub, send_id=1, placement_id=pid, edition="magazine", now=datetime(2027, 2, 20, tzinfo=timezone.utc))
    return pid


def test_sponsor_weekly_report_counts_only_last_week(repo, cfg):
    on(repo, "network_reports")
    _sponsor(repo)
    box = Outbox()
    got = rm.run_scheduled(repo, cfg, MON, box)
    assert got.get("sent", 0) >= 1
    to, msg = next((e, m) for e, m in box.sent if e == "shop@example.com")
    assert "March 1 to March 7, 2027" in msg["subject"]
    assert "DISPATCH Magazine | 3 | 2 (66.7%) | 1 (33.3%)" in msg["text"]           # last week only, by edition
    assert "4 / " in msg["text"]                                                     # to date includes February's
    assert "/d/sponsor/" in msg["html"]
    # Once sent, the schedule doesn't send it again the same week
    rm.run_scheduled(repo, cfg, MON, box)
    assert len([e for e, _ in box.sent if e == "shop@example.com"]) == 1
    # Not a Monday: nothing weekly is due
    assert rm.due(repo, datetime(2027, 3, 9, tzinfo=timezone.utc)) == []


def test_reports_record_why_they_could_not_send(repo, cfg):
    on(repo, "network_reports")
    _sponsor(repo)
    run(repo, "UPDATE sponsors SET contact_email = ''")
    rm.run_scheduled(repo, cfg, MON)                       # real adapter: email isn't configured here
    log = rm.recent_log(repo)
    assert {row["status"] for row in log} <= {"no_address", "not_sent"}
    assert any(row["status"] == "no_address" and row["kind"] == "sponsor" for row in log)
    run(repo, "UPDATE sponsors SET contact_email = 'shop@example.com'")
    assert rm.send_one(repo, cfg, "sponsor", f"id:{one(repo, 'SELECT id FROM sponsors')['id']}", sent_by="Owner", now=MON) == "not_sent"
    row = rm.recent_log(repo)[0]
    assert row["status"] == "not_sent" and "Still needed" in row["detail"] and row["sent_by"] == "Owner"
    assert rm.send_one(repo, cfg, "sponsor", f"id:{one(repo, 'SELECT id FROM sponsors')['id']}", sent_by="Owner", now=MON,
                       adapter=Outbox(refuse=True)) == "failed"
    assert one(repo, "SELECT COUNT(*) AS n FROM notifications")["n"] >= 1


def test_owner_monthly_report(repo, cfg):
    on(repo, "network_reports", "artist_letters")
    run(repo, "INSERT INTO owner_letters (kind, ref, name, token, active, first_approved, reply_to) VALUES ('artist', 'night-owls', 'Night Owls', 'tok-owls', 1, 1, 'owls@example.com')")
    i = story(repo, artist_names="Night Owls", title="Owls news")
    sub, _ = rd.sign_up(repo, email="fan@example.com", source="artist", source_ref="night-owls", letter="letter:artist:night-owls")
    run(repo, "UPDATE network_events SET created_at = '2027-02-10 10:00:00'")
    rd.log_event(repo, "followed", subscriber_id=sub, value="artist:night-owls", now=datetime(2027, 2, 11, tzinfo=timezone.utc))
    rd.log_event(repo, "clicked", subscriber_id=sub, item_id=i, now=datetime(2027, 2, 12, tzinfo=timezone.utc))
    rd.log_event(repo, "clicked", subscriber_id=sub, item_id=i, now=datetime(2027, 1, 12, tzinfo=timezone.utc))    # last month's, not counted
    box = Outbox()
    rm.run_scheduled(repo, cfg, datetime(2027, 3, 1, 9, tzinfo=timezone.utc), box)
    msg = next(m for e, m in box.sent if e == "owls@example.com")
    assert "February 2027" in msg["subject"]
    for line in ("Your subscribers | 1", "Clicks on your items, in your letter and every edition | 1",
                 "New readers who signed up through you | 1", "Fans who followed you from a DISPATCH edition | 1"):
        assert line in msg["text"], line


def test_health_report_goes_to_owner_and_operators(repo, cfg, monkeypatch):
    on(repo, "network_reports")
    monkeypatch.setenv("WEEKLYAMP_ADMIN_EMAIL", "paul@example.com")
    from weeklyamp.network import cities
    cities.save_city(repo, name="Tucson", timezone="America/Phoenix", state="live", operator_name="Op", operator_email="op@example.com")
    box = Outbox()
    rm.run_scheduled(repo, cfg, MON, box)
    to = {e for e, _ in box.sent}
    assert {"paul@example.com", "op@example.com"} <= to
    msg = next(m for e, m in box.sent if e == "op@example.com")
    assert "Tucson" in msg["subject"] and "Merges and items dropped" in msg["text"]


def test_admin_preview_and_send_now(repo, admin):
    on(repo, "network_reports")
    _sponsor(repo)
    from datetime import date, timedelta
    run(repo, "UPDATE sponsor_placements SET starts_on = ?, ends_on = ?", ((date.today() - timedelta(days=12)).isoformat(), (date.today() + timedelta(days=5)).isoformat()))
    page = admin.get("/admin/network/report-mail").text
    assert "Sample Shop" in page and "Send now" in page
    ref = f"id:{one(repo, 'SELECT id FROM sponsors')['id']}"
    assert "Sample Shop" in admin.get("/admin/network/report-mail/preview/sponsor", params={"ref": ref}).text
    r = admin.post("/admin/network/report-mail/send", data={"csrf_token": "tok", "kind": "sponsor", "ref": ref})
    assert "set+up" in r.headers["location"] or "set%20up" in r.headers["location"]
    assert rm.recent_log(repo)[0]["status"] == "not_sent"
    assert "couldn&#39;t send" in admin.get("/admin/network/report-mail").text


# ---- free guides ----

def test_show_calendar_uses_real_items_and_says_when_thin(repo):
    from weeklyamp.content import free_guides as fg
    from weeklyamp.network import cities
    cities.save_city(repo, name="Tucson", timezone="America/Phoenix", state="live")
    i, _ = pool.add_item(repo, {"type": "show", "title": "Late show", "artist_names": "Night Owls", "venue_name": "Club Sample", "city": "tucson",
                                "scope": "local", "event_start": "2027-03-12T20:00", "rights_ok": 1, "links": {"tickets": "https://example.com/t"}}, "staff")
    pool.update_item(repo, i, {"status": "approved"})
    cal = fg.show_calendar(repo, "tucson", MON)
    assert [s["title"] for s in cal["shows"]] == ["Late show"]
    assert cal["shows"][0]["when"] == "Friday, March 12, 8pm"
    assert "thin" in cal["note"] and "1 show " in cal["note"]
    assert fg.show_calendar(repo, "", MON)["city"] is None
    wb = fg.whos_booking(repo, MON)
    assert wb["rooms"][0]["venue"] == "Club Sample" and wb["rooms"][0]["artists"] == ["Night Owls"]
    assert "thin" in wb["note"]


def test_guides_in_lead_magnets_follow_the_flag(repo, admin):
    on(repo, "free_guides")
    r = admin.post("/admin/free-guides", data={"csrf_token": "tok", "key": "music-community-prompt-kit"})
    assert "Lead+Magnets" in r.headers["location"]
    m = one(repo, "SELECT * FROM lead_magnets")
    assert m["file_url"] == "/resources/guide/music-community-prompt-kit" and m["edition_slug"] == "artist"
    assert "already" in admin.post("/admin/free-guides", data={"csrf_token": "tok", "key": "music-community-prompt-kit"}).headers["location"]
    assert "The Music Community Prompt Kit" in admin.get("/resources").text
    landing = admin.get(f"/resources/{m['slug']}").text
    assert "Expert insights" not in landing                    # the generic promises don't sit on our guides
    repo.set_feature_flag("free_guides", False)
    ff.invalidate_cache()
    assert "The Music Community Prompt Kit" not in admin.get("/resources").text
    assert admin.get(f"/resources/{m['slug']}").status_code == 404


def test_evergreen_words_follow_the_house_rules():
    from weeklyamp.content import free_guides as fg, welcome_words as ww
    text = " ".join(" ".join([g.title, *g.intro] + [" ".join(s.get("items", []) + s.get("paragraphs", [])) for s in g.sections])
                    for g in fg.EVERGREEN.values())
    text += " ".join(s["plain_text"] for s in ww.steps())
    assert not re.search(r"\btip(s|ped|ping)?\b", text, re.I)
    assert not re.search(r"\d+\s*%|\$\d", text)                         # no statistics or prices
    assert len(fg.PROMPT_KIT.sections[0]["items"]) + sum(len(s["items"]) for s in fg.PROMPT_KIT.sections[1:4]) == 20


# ---- welcome words ----

def test_welcome_words_per_edition_end_with_a_second_edition(repo, admin):
    from weeklyamp.content import welcome_words as ww
    steps = ww.steps()
    for slug in ("magazine", "fan", "artist", "industry", "venue"):
        mine = [s for s in steps if s["edition_slug"] == slug]
        assert [s["delay_hours"] for s in mine] == [0, 72, 168]
        assert "Choose what you get" in mine[-1]["plain_text"]
    assert all(s["plain_text"].rstrip().endswith("Editor, TrueFans DISPATCH") for s in steps if s["edition_slug"] == "magazine")
    assert "every Wednesday morning" in steps[0]["plain_text"]
    on(repo, "welcome_sequence", "welcome_words")
    assert "Ready-written welcome words" in admin.get("/admin/welcome-sequence/").text
    admin.post("/admin/welcome-sequence/load-words", data={"csrf_token": "tok"})
    assert one(repo, "SELECT COUNT(*) AS n FROM welcome_sequence_steps WHERE is_active = 1")["n"] == 15
    admin.post("/admin/welcome-sequence/load-words", data={"csrf_token": "tok"})
    assert one(repo, "SELECT COUNT(*) AS n FROM welcome_sequence_steps")["n"] == 15        # nothing doubled


def test_welcome_words_send_through_the_network_welcome(repo, cfg):
    from weeklyamp.content import welcome_words as ww
    from weeklyamp.network import sending
    on(repo, "welcome_sequence", "new_schedule")
    ww.load(repo)
    rd.sign_up(repo, email="new@example.com", home="artist")
    box = Outbox()
    assert sending.welcome(repo, cfg, adapter=box) == 1
    assert box.sent[0][1]["subject"] == "Welcome to The Setlist"


def test_created_welcome_steps_show_up(repo, admin):
    on(repo, "welcome_sequence")
    admin.post("/admin/welcome-sequence/create", data={"csrf_token": "tok", "edition_slug": "fan", "step_number": "1", "delay_hours": "0",
                                                       "subject": "Hello there", "html_content": "<p>Hi</p>"})
    assert "Hello there" in admin.get("/admin/welcome-sequence/").text


# ---- reuse ----

def _issue_with_feature(repo):
    lead = story(repo, title="The lead", body="Rooms are booking earlier this year. One booker said the calendar fills by March.",
                 source_text="Rooms are booking earlier this year.")
    feat = story(repo, title="Night Owls, loud for friends", artist_names="Night Owls", featured=1, body=FEATURE,
                 source_text='Ana Ruiz: "We only wanted to play loud for our friends." Night Owls started in a garage in 2019.',
                 links={"support": "https://example.com/support"}, source_name="Night Owls", source_url="https://example.com/owls")
    iid = run(repo, "INSERT INTO network_issues (edition, issue_date, lead_item_id) VALUES ('magazine', '2027-03-10', ?)", (lead,))
    return one(repo, "SELECT * FROM network_issues WHERE id = ?", (iid,)), lead, feat


def test_issue_pack_without_an_ai_key_uses_the_story_text(repo, cfg):
    issue, lead, feat = _issue_with_feature(repo)
    made = reuse.make_issue_pack(repo, cfg, issue, podcast=True)
    outs = {o["kind"]: o for o in (reuse.get(repo, m) for m in made)}
    assert set(outs) == {"video_script", "quote_card", "radio", "podcast"}
    assert all(not o["ai_assisted"] for o in outs.values())
    card = outs["quote_card"]
    assert card["body"] == "We only wanted to play loud for our friends."
    assert "Ana Ruiz" in card["attribution"] and "source: Night Owls" in card["attribution"]
    assert card["check_status"] == "passed"
    assert "<svg" in reuse.card_svg(card) and "We only wanted" in reuse.card_svg(card)
    assert "support Night Owls directly at https://example.com/support" in outs["radio"]["body"]
    assert outs["video_script"]["check_status"] == "passed"
    assert outs["podcast"]["check_status"] == "unchecked"
    assert "https://example.com/owls" in outs["podcast"]["body"]


def test_quote_cards_must_be_exact_and_scripts_cannot_add_figures(repo, cfg):
    issue, lead, feat = _issue_with_feature(repo)
    made = reuse.make_issue_pack(repo, cfg, issue)
    card = next(reuse.get(repo, m) for m in made if reuse.get(repo, m)["kind"] == "quote_card")
    assert "exact quote" in reuse.edit(repo, cfg, card["id"], body="We wanted to play loud.")
    script = next(reuse.get(repo, m) for m in made if reuse.get(repo, m)["kind"] == "video_script")
    assert reuse.edit(repo, cfg, script["id"], body=script["body"] + "\nThey sold 5,000 records.") == ""
    assert reuse.get(repo, script["id"])["check_status"] == "blocked"
    assert "accuracy check" in reuse.approve(repo, script["id"], "Paul")
    assert reuse.get(repo, script["id"])["status"] == "draft"


def test_book_needs_the_artists_okay_and_a_fresh_check(repo, cfg):
    issue, lead, feat = _issue_with_feature(repo)
    new, why = reuse.build_collection(repo, cfg, kind="book", period="2027", title="The DISPATCH Book of 2027", item_ids=[lead, feat], refetch=False)
    o = reuse.get(repo, new)
    assert o["checks"]["stories"][str(feat)]["status"] == "left out"
    assert "Night Owls" in o["checks"]["stories"][str(feat)]["notes"][0]
    assert o["checks"]["stories"][str(lead)]["status"] == "passed"
    assert [s["id"] for s in reuse.collection_stories(repo, o)] == [lead]
    # The okay is recorded, then the book is checked again
    oid, _ = reuse.record_okay(repo, artist_name="Night Owls", covers="books", given_by="Ana Ruiz", how="Email of March 3", recorded_by="Owner")
    assert oid
    reuse.recheck_output(repo, cfg, new, refetch=False)
    o = reuse.get(repo, new)
    assert o["checks"]["stories"][str(feat)]["status"] == "passed"
    assert reuse.approve(repo, new, "Paul") == ""
    # Withdrawn after approval: it drops out of what's printed
    reuse.revoke_okay(repo, oid)
    assert [s["id"] for s in reuse.collection_stories(repo, reuse.get(repo, new))] == [lead]


def test_long_lived_reuse_fails_closed_without_a_source(repo, cfg):
    i = story(repo, title="No source", body='Someone said "this is a quote nobody can check here" once.', evergreen=1)
    new, _ = reuse.build_collection(repo, cfg, kind="collection", period="2027-Q1", title="Topic", item_ids=[i], refetch=False)
    o = reuse.get(repo, new)
    assert o["check_status"] == "blocked"
    assert "can't be checked again" in o["checks"]["stories"][str(i)]["notes"][0]
    assert "accuracy check" in reuse.approve(repo, new, "Paul")
    assert reuse.confirm_story(repo, new, i, by="Paul", how="Read the source by phone") == ""
    assert reuse.get(repo, new)["check_status"] == "passed"


def test_paid_only_and_unrighted_stories_never_go_in(repo, cfg):
    i = story(repo, title="Members only", paid_only=1, source_text="x", body="x y z w.")
    new, _ = reuse.build_collection(repo, cfg, kind="collection", period="2027-Q1", title="T", item_ids=[i], refetch=False)
    assert reuse.get(repo, new)["checks"]["stories"][str(i)]["status"] == "left out"


def test_reuse_admin_flow(repo, admin):
    on(repo, "reuse_outputs", "free_guides")
    issue, lead, feat = _issue_with_feature(repo)
    run(repo, "UPDATE pool_items SET evergreen = 1, created_at = '2027-02-01 10:00:00'")
    assert "drafts+made" in admin.post(f"/admin/network/reuse/issue/{issue['id']}", data={"csrf_token": "tok"}).headers["location"]
    page = admin.get("/admin/network/reuse").text
    assert "Video script: Video: The lead" in page and "Quote card" in page
    card = one(repo, "SELECT id FROM reuse_outputs WHERE kind = 'quote_card'")["id"]
    assert admin.get(f"/admin/network/reuse/{card}/card.svg").headers["content-type"].startswith("image/svg")
    assert "Approved" in admin.post(f"/admin/network/reuse/{card}", data={"csrf_token": "tok", "do": "approve", "by": "Paul"}).headers["location"]
    picker = admin.get("/admin/network/reuse", params={"quarter": "2027-Q1"}).text
    assert "Night Owls, loud for friends" in picker
    r = admin.post("/admin/network/reuse/collection", data={"csrf_token": "tok", "kind": "collection", "period": "2027-Q1", "title": "Starting out",
                                                             "item_ids": [str(lead), str(feat)], "no_fetch": "1"})
    cid = int(r.headers["location"].split("/")[-1].split("?")[0])
    admin.post(f"/admin/network/reuse/{cid}", data={"csrf_token": "tok", "do": "approve", "by": "Paul"})
    assert reuse.get(repo, cid)["status"] == "approved"
    assert "Starting out" in admin.get(f"/admin/network/reuse/{cid}/print").text
    assert "Night Owls" in admin.get(f"/resources/guide/collection/{cid}").text
    assert "Approved quarterly collections" in admin.get("/admin/free-guides").text
    admin.post("/admin/network/reuse/okay", data={"csrf_token": "tok", "artist_name": "Night Owls", "covers": "books", "given_by": "Ana", "how": "Email"})
    assert reuse.has_okay(repo, "night-owls", "books") and not reuse.has_okay(repo, "night-owls", "paid")


def test_podcast_notes_follow_their_own_flag(repo, admin):
    on(repo, "reuse_outputs")
    issue, _, _ = _issue_with_feature(repo)
    admin.post(f"/admin/network/reuse/issue/{issue['id']}", data={"csrf_token": "tok"})
    assert not rows(repo, "SELECT id FROM reuse_outputs WHERE kind = 'podcast'")
    on(repo, "backstory_podcast")
    admin.post(f"/admin/network/reuse/issue/{issue['id']}", data={"csrf_token": "tok"})
    assert rows(repo, "SELECT id FROM reuse_outputs WHERE kind = 'podcast'")


def test_migration_66_is_on_both_databases():
    from weeklyamp.db.migrations import MIGRATIONS, PG_MIGRATIONS
    for table in ("report_mail_log", "reuse_outputs", "artist_reuse_okays"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in MIGRATIONS[66]
        assert f"CREATE TABLE IF NOT EXISTS {table}" in PG_MIGRATIONS[66]
    assert "SERIAL PRIMARY KEY" in PG_MIGRATIONS[66] and "AUTOINCREMENT" not in PG_MIGRATIONS[66]
    assert "ON CONFLICT DO NOTHING" in PG_MIGRATIONS[66]
