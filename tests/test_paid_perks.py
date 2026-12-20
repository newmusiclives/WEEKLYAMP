"""What the paid tiers promise, the quiz-streak draw and printed replies (docs/BUILD.md)."""

import io
from datetime import date, datetime, timedelta, timezone

import pytest
from starlette.testclient import TestClient

from weeklyamp.core import feature_flags as ff
from weeklyamp.core.config import load_config
from weeklyamp.core.database import init_database, seed_editions
from weeklyamp.db.repository import Repository
from weeklyamp.network import billing, perks, pool, readers as rd, sending
from weeklyamp.network.editions import ensure_editions, one, rows, run

MON = datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc)      # a Monday
MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 200


class Outbox:
    name = "test"

    def __init__(self):
        self.sent = []

    def send(self, reader, message, unsubscribe):
        self.sent.append((reader["email"], message))
        return f"id-{len(self.sent)}"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    path = str(tmp_path / "p.db")
    monkeypatch.setenv("WEEKLYAMP_DB_PATH", path)
    init_database(path)
    seed_editions(path)
    r = Repository(path)
    ensure_editions(r)
    ff.invalidate_cache()
    yield r
    ff.invalidate_cache()


@pytest.fixture
def cfg():
    return load_config()


def on(repo, *flags):
    for f in flags:
        repo.set_feature_flag(f, True)
    ff.invalidate_cache()


def item(repo, **f):
    raw = {"type": "story", "title": "T", "summary_short": "S", "rights_ok": 1, "core_pick": 1, "expiry": "2027-06-01",
           "audience": "fan,artist,industry,venue", **f}
    i, _ = pool.add_item(repo, raw, "staff")
    assert pool.approve(repo, i) == ""
    return i


def magazine(repo, day="2027-03-03"):
    run(repo, "INSERT INTO network_issues (edition, issue_date, status, subject, signed_by, approved_at) VALUES ('magazine', ?, 'approved', 'Hi', 'Paul', 'x')", (day,))


def html_for(repo, cfg, email, at=MON):
    found = one(repo, "SELECT id FROM subscribers WHERE email = ?", (email,))
    r = rd.load_readers(repo, at, only=found["id"])[0]
    s = sending.plan_reader(repo, r, at).sends[0]
    return sending.build_message(repo, cfg, s, r, issues={}, placements=[], settings=sending.get_settings(repo), on=sending.flags(repo),
                                 token="t", now=at)[0]


def member(repo, email, tier="front_row", first=""):
    i, _ = rd.sign_up(repo, email=email, first_name=first)
    billing.set_status(repo, i, tier, "active")
    return i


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


# ---- with the flags off, nothing changes ----

def test_flags_off_no_perks_anywhere(repo, cfg):
    on(repo, "new_schedule", "mixer")
    fr = member(repo, "fr@x.com")
    for k in range(5):
        item(repo, title=f"S{k}", artist_names=f"A{k}")
    perks.add_code(repo, code="SECRET1", show_title="Show", ends_at="2027-03-20")
    perks.add_voice_note(repo, artist_name="A0", title="Hello", data=MP3, added_by="staff", live=True)
    magazine(repo)
    msg = html_for(repo, cfg, "fr@x.com")
    assert "SECRET1" not in msg["html"] and "Voice notes" not in msg["html"] and "Industry Pro" not in msg["html"]
    from weeklyamp.web.app import create_app
    c = TestClient(create_app(), follow_redirects=False)
    token = one(repo, "SELECT unsubscribe_token FROM subscribers WHERE id = ?", (fr,))["unsubscribe_token"]
    assert "SECRET1" not in c.get(f"/d/me/{token}").text
    for path in (f"/d/me/{token}/draw", f"/d/me/{token}/booking", f"/d/me/{token}/voice/1", f"/d/me/{token}/voice/1/audio"):
        assert c.get(path).status_code == 404, path
    assert perks.hold_days(repo) == 0


# ---- Front Row ----

def test_presale_codes_reach_front_row_members_only(repo, cfg):
    on(repo, "new_schedule", "mixer", "paid_front_row")
    member(repo, "fr@x.com")
    rd.sign_up(repo, email="free@x.com")
    for k in range(5):
        item(repo, title=f"S{k}", artist_names=f"A{k}")
    assert perks.add_code(repo, code="", show_title="x", ends_at="2027-03-20")[1]
    assert perks.add_code(repo, code="X", show_title="x", ends_at="")[1]
    perks.add_code(repo, code="LANTERN26", show_title="The Paper Lanterns, Half Moon Hall", ends_at="2027-03-20")
    perks.add_code(repo, code="OVER", show_title="Old show", ends_at="2027-02-01")
    magazine(repo)
    paid, free = html_for(repo, cfg, "fr@x.com"), html_for(repo, cfg, "free@x.com")
    assert "LANTERN26" in paid["html"] and "LANTERN26" in paid["text"] and "OVER" not in paid["html"]
    assert "LANTERN26" not in free["html"] and "LANTERN26" not in free["text"]
    # Web copies are a reader with no history: never a code.
    issue = one(repo, "SELECT * FROM network_issues")
    assert "LANTERN26" not in (sending.web_issue(repo, cfg, issue, now=MON) or {"html": ""})["html"]


def test_owner_adds_a_code_and_a_voice_note(repo):
    on(repo, "artist_letters", "paid_front_row")
    run(repo, "INSERT INTO owner_letters (kind, ref, name, token, active) VALUES ('artist', 'jane-doe', 'Jane Doe', 'owner-token-123456', 1)")
    from weeklyamp.web.app import create_app
    c = TestClient(create_app(), follow_redirects=False)
    r = c.post("/d/owner/owner-token-123456", data={"do": "presale", "code": "JANE", "show_title": "Jane at the Hall", "ends_at": "2030-01-01T20:00"})
    assert r.headers["location"].endswith("saved=presale")
    code = one(repo, "SELECT * FROM presale_codes")
    assert code["artist_ref"] == "jane-doe" and code["added_by"] == "artist:jane-doe"
    r = c.post("/d/owner/owner-token-123456", data={"do": "voice", "title": "Hello", "rights": "1"},
               files={"audio": ("hi.mp3", io.BytesIO(MP3), "audio/mpeg")})
    assert r.headers["location"].endswith("saved=voice")
    n = one(repo, "SELECT id, status, artist_ref, mime FROM voice_notes")
    assert n["status"] == "review" and n["artist_ref"] == "jane-doe" and n["mime"] == "audio/mpeg"
    bad = c.post("/d/owner/owner-token-123456", data={"do": "voice", "title": "Not audio", "rights": "1"},
                 files={"audio": ("x.mp3", io.BytesIO(b"<html>not audio</html>"), "audio/mpeg")})
    assert bad.headers["location"].endswith("saved=voice-bad")
    big = c.post("/d/owner/owner-token-123456", data={"do": "voice", "title": "Too long", "rights": "1"},
                 files={"audio": ("x.mp3", io.BytesIO(b"ID3" + b"\x00" * (perks.MAX_AUDIO + 10)), "audio/mpeg")})
    assert big.headers["location"].endswith("saved=voice-bad")
    assert one(repo, "SELECT COUNT(*) AS n FROM voice_notes")["n"] == 1
    assert "JANE" in c.get("/d/owner/owner-token-123456").text
    assert c.get(f"/d/owner/owner-token-123456/voice/{n['id']}/audio").content == MP3
    c.post("/d/owner/owner-token-123456", data={"do": "presale_off", "id": str(code["id"])})
    assert one(repo, "SELECT active FROM presale_codes")["active"] == 0


def test_voice_notes_play_for_members_and_files_are_checked(repo, cfg):
    on(repo, "new_schedule", "mixer", "paid_front_row")
    fr = member(repo, "fr@x.com")
    free, _ = rd.sign_up(repo, email="free@x.com")
    assert perks.sniff(b"OggS" + b"\x00" * 20) == "audio/ogg" and perks.sniff(b"\x00\x00\x00\x18ftypM4A ") == "audio/mp4"
    assert perks.sniff(b"MZ\x90\x00") == "" and perks.sniff(b"RIFF\x00\x00\x00\x00WAVEfmt ") == "audio/wav"
    nid, bad = perks.add_voice_note(repo, artist_name="A0", title="Why we wrote it", data=MP3, added_by="staff", live=True)
    assert nid and not bad
    run(repo, "UPDATE voice_notes SET created_at = '2027-02-25 10:00:00'")      # recorded the week before the send
    for k in range(5):
        item(repo, title=f"S{k}", artist_names=f"A{k}")
    magazine(repo)
    paid = html_for(repo, cfg, "fr@x.com")["html"]
    assert "Why we wrote it" in paid and f"/voice/{nid}" in paid
    assert "Why we wrote it" not in html_for(repo, cfg, "free@x.com")["html"]
    from weeklyamp.web.app import create_app
    c = TestClient(create_app(), follow_redirects=False)
    tok = lambda i: one(repo, "SELECT unsubscribe_token FROM subscribers WHERE id = ?", (i,))["unsubscribe_token"]   # noqa: E731
    page = c.get(f"/d/me/{tok(fr)}/voice/{nid}")
    assert page.status_code == 200 and "<audio" in page.text
    audio = c.get(f"/d/me/{tok(fr)}/voice/{nid}/audio")
    assert audio.content == MP3 and audio.headers["content-type"] == "audio/mpeg" and audio.headers["x-content-type-options"] == "nosniff"
    part = c.get(f"/d/me/{tok(fr)}/voice/{nid}/audio", headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == MP3[:10] and part.headers["content-range"] == f"bytes 0-9/{len(MP3)}"
    assert c.get(f"/d/me/{tok(free)}/voice/{nid}/audio").status_code == 404
    assert "Front Row" in c.get(f"/d/me/{tok(free)}/voice/{nid}").text
    perks.set_voice_status(repo, nid, "hidden")
    assert c.get(f"/d/me/{tok(fr)}/voice/{nid}/audio").status_code == 404


def test_guest_list_draw_is_fair_logged_and_can_be_redrawn(repo, cfg):
    on(repo, "paid_front_row")
    ids = [member(repo, f"m{k}@x.com") for k in range(6)]
    gone = member(repo, "gone@x.com")
    run(repo, "UPDATE subscribers SET status = 'unsubscribed' WHERE id = ?", (gone,))
    rd.sign_up(repo, email="free@x.com")
    d, bad = perks.run_draw(repo, "guest_list", "2027-03", "", today=date(2027, 3, 5))
    assert d is None and "prize" in bad
    d, bad = perks.run_draw(repo, "guest_list", "2027-03", "Two spots, The Paper Lanterns, March 20", today=date(2027, 3, 5))
    assert not bad and d["entrant_count"] == 6 and d["winner_id"] in ids and perks.check(d)
    assert [int(x) for x in d["entrants"].split(",")] == sorted(ids)
    assert perks.pick(d["seed"], sorted(ids)) == sorted(ids).index(d["winner_id"])
    assert perks.run_draw(repo, "guest_list", "2027-03", "again", today=date(2027, 3, 5))[1]       # one live draw a month
    box = Outbox()
    assert perks.notify(repo, cfg, d["id"], adapter=box) == ""
    assert box.sent and "/d/claim/" in box.sent[0][1]["html"] and perks.get_draw(repo, d["id"])["status"] == "notified"
    again, bad = perks.redraw(repo, d["id"], today=date(2027, 3, 12))
    assert not bad and again["winner_id"] != d["winner_id"] and again["entrant_count"] == 5 and again["draw_round"] == 2
    assert perks.get_draw(repo, d["id"])["status"] == "no reply"
    from weeklyamp.web.app import create_app
    c = TestClient(create_app(), follow_redirects=False)
    assert c.get(f"/d/claim/{d['claim_token']}").status_code == 200
    assert "closed" in c.post(f"/d/claim/{d['claim_token']}").text
    assert perks.get_draw(repo, again["id"])["status"] == "drawn"       # just opening the link claims nothing
    c.get(f"/d/claim/{again['claim_token']}")
    assert perks.get_draw(repo, again["id"])["status"] == "drawn"
    c.post(f"/d/claim/{again['claim_token']}")
    assert perks.get_draw(repo, again["id"])["status"] == "claimed"
    assert perks.redraw(repo, again["id"])[1]
    assert perks.run_draw(repo, "guest_list", "2027-05", "x", today=date(2027, 3, 5))[1]          # not yet


def test_notify_without_email_set_up_says_so(repo, cfg):
    on(repo, "paid_front_row")
    member(repo, "m@x.com")
    d, _ = perks.run_draw(repo, "guest_list", "2027-03", "Two spots", today=date(2027, 3, 5))
    bad = perks.notify(repo, cfg, d["id"])
    assert "m@x.com" in bad and perks.get_draw(repo, d["id"])["status"] == "drawn"
    perks.mark(repo, d["id"], "notified")
    assert perks.get_draw(repo, d["id"])["status"] == "notified"


# ---- Industry Pro ----

def test_whos_booking_reaches_pro_readers_first(repo, cfg):
    on(repo, "new_schedule", "mixer")
    pro = member(repo, "pro@x.com", "industry_pro")
    free, _ = rd.sign_up(repo, email="free@x.com", home="industry")
    rd.set_editions(repo, pro, ["magazine", "industry"])
    for k in range(4):
        item(repo, title=f"Story {k}", artist_names=f"A{k}", audience="industry")
    new = item(repo, type="opportunity", title="Open dates at Half Moon Hall", audience="industry")
    run(repo, "UPDATE pool_items SET created_at = ? WHERE id = ?", ("2027-03-01 08:00:00", new))
    run(repo, "INSERT INTO network_issues (edition, issue_date, status, subject, signed_by, approved_at) VALUES ('industry', '2027-03-02', 'approved', 'Hi', 'Paul', 'x')")

    def got(email):
        found = one(repo, "SELECT id FROM subscribers WHERE email = ?", (email,))
        r = rd.load_readers(repo, MON, only=found["id"])[0]
        return [p.item["title"] for s in sending.plan_reader(repo, r, MON).sends for p in s.picks()]

    assert "Open dates at Half Moon Hall" in got("free@x.com")          # Industry Pro off: everybody, straight away
    on(repo, "paid_industry_pro")
    assert "Open dates at Half Moon Hall" in got("pro@x.com")
    assert "Open dates at Half Moon Hall" not in got("free@x.com")
    perks.save_perk_settings(repo, {"pro_early_days": 0})
    assert "Open dates at Half Moon Hall" in got("free@x.com")
    perks.save_perk_settings(repo, {"pro_early_days": 7})
    items, waiting = perks.booking_list(repo, pro=False, now=MON)
    assert not items and waiting == 1
    assert perks.booking_list(repo, pro=True, now=MON)[0][0]["title"] == "Open dates at Half Moon Hall"
    assert perks.booking_list(repo, pro=False, now=MON + timedelta(days=8))[0]
    msg = html_for(repo, cfg, "pro@x.com")
    assert "/draw" in msg["html"] and "Who&#39;s Booking" in msg["html"]


def test_draw_data_counts_only_what_is_there(repo):
    on(repo, "paid_industry_pro")
    pro = member(repo, "pro@x.com", "industry_pro")
    free, _ = rd.sign_up(repo, email="free@x.com")
    s = item(repo, type="show", title="Jane live", artist_names="Jane Doe", venue_name="Half Moon Hall", city="tucson", scope="local", event_start="2030-03-10T20:00",
             links={"tickets": "https://example.com/t"}, audience="fan", expiry="")
    rd.follow(repo, free, "artist", "jane-doe")
    run(repo, "INSERT INTO network_events (event, subscriber_id, item_id, value, created_at) VALUES ('clicked', ?, ?, 'tickets', ?)",
        (free, s, rd.stamp()))
    data = perks.draw_data(repo)
    row = next(r for r in data["rows"] if r["artist"] == "jane-doe" and r["city"] == "tucson")
    assert (row["shows"], row["upcoming"], row["clicks"], row["name"]) == (1, 1, 1, "Jane Doe")
    assert "no ticket sales or attendance" in data["note"]
    from weeklyamp.web.app import create_app
    c = TestClient(create_app(), follow_redirects=False)
    tok = lambda i: one(repo, "SELECT unsubscribe_token FROM subscribers WHERE id = ?", (i,))["unsubscribe_token"]   # noqa: E731
    page = c.get(f"/d/me/{tok(pro)}/draw")
    assert "Jane Doe" in page.text and "attendance" in page.text
    assert "Jane Doe" not in c.get(f"/d/me/{tok(free)}/draw").text and "Industry Pro" in c.get(f"/d/me/{tok(free)}/draw").text


# ---- the quiz streak draw and printed replies ----

def _quiz(repo, month_day, status="closed"):
    return run(repo, "INSERT INTO trivia_polls (question_type, question_text, options_json, correct_option_index, status, created_at) "
                     "VALUES ('trivia', 'Q', '[\"a\", \"b\"]', 0, ?, ?)", (status, month_day))


def test_quiz_streak_draw_and_names_in_the_next_magazine(repo, cfg):
    on(repo, "new_schedule", "mixer", "interactive_blocks")
    q1, q2 = _quiz(repo, "2027-02-03 10:00:00"), _quiz(repo, "2027-02-17 10:00:00")
    ana, _ = rd.sign_up(repo, email="ana@x.com", first_name="Ana Lopez")
    ben, _ = rd.sign_up(repo, email="ben@x.com", first_name="Ben")
    nameless, _ = rd.sign_up(repo, email="n@x.com")
    half, _ = rd.sign_up(repo, email="half@x.com", first_name="Half")
    for s in (ana, ben, nameless):
        for q in (q1, q2):
            run(repo, "INSERT INTO trivia_poll_votes (trivia_poll_id, subscriber_id, selected_option_index) VALUES (?, ?, 0)", (q, s))
    run(repo, "INSERT INTO trivia_poll_votes (trivia_poll_id, subscriber_id, selected_option_index) VALUES (?, ?, 0)", (q1, half))
    assert perks.run_draw(repo, "quiz_streak", "2027-03", "A spot", today=date(2027, 3, 1))[1]     # not over yet
    d, bad = perks.run_draw(repo, "quiz_streak", "2027-02", "Two spots at Half Moon Hall", today=date(2027, 3, 1))
    assert not bad and d["entrant_count"] == 3 and d["winner_id"] in (ana, ben, nameless) and d["print_on"] == "2027-03-03"
    for k in range(5):
        item(repo, title=f"S{k}", artist_names=f"A{k}")
    magazine(repo, "2027-03-03")
    html = html_for(repo, cfg, "half@x.com")["html"]
    assert "Every quiz in February 2027" in html and "Ana and Ben, and 1 more reader answered every one." in html
    assert "Half" not in html.split("Every quiz in")[1].split("</td>")[0]
    # After a redraw, the first winner still qualified, so their name stays on the list.
    again, _ = perks.redraw(repo, d["id"], today=date(2027, 3, 1))
    assert again["print_on"] == "2027-03-03" and perks.streak_names(repo, "2027-03-03")["count"] == 3
    on(repo, "new_schedule")
    repo.set_feature_flag("interactive_blocks", False)
    ff.invalidate_cache()
    assert "Every quiz in" not in html_for(repo, cfg, "half@x.com")["html"]


def test_best_replies_print_only_with_permission(repo, cfg, admin):
    on(repo, "new_schedule", "mixer", "interactive_blocks")
    q = run(repo, "INSERT INTO trivia_polls (question_type, question_text, options_json, correct_option_index, edition_slug, status) "
                  "VALUES ('poll', 'What show changed your life?', '[]', -1, 'magazine', 'active')")
    rd.sign_up(repo, email="reader@x.com", first_name="Maria")
    post = lambda **d: admin.post("/admin/network/questions", data={"csrf_token": "tok", **d})     # noqa: E731
    assert "err=" not in post(do="reply", question_id=str(q), email="reader@x.com", place="Tucson",
                              reply="Seeing my first show at the Rialto in 1998.").headers["location"]
    r = one(repo, "SELECT * FROM reader_replies")
    assert r["first_name"] == "Maria" and r["subscriber_id"] and r["status"] == "new" and not r["permission"]
    for k in range(5):
        item(repo, title=f"S{k}", artist_names=f"A{k}")
    magazine(repo, "2027-03-03")
    assert "Rialto in 1998" not in html_for(repo, cfg, "reader@x.com")["html"]          # no permission, no print
    assert "err=" in post(do="pick_reply", reply_id=str(r["id"]), permission_note="", print_on="2027-03-03").headers["location"]
    assert "err=" in post(do="pick_reply", reply_id=str(r["id"]), permission_note="Said yes", print_on="2027-03-04").headers["location"]
    assert "err=" not in post(do="pick_reply", reply_id=str(r["id"]), permission_note="Replied yes by email, Feb 28", print_on="2027-03-03").headers["location"]
    msg = html_for(repo, cfg, "reader@x.com")
    assert "Rialto in 1998" in msg["html"] and "Maria, Tucson" in msg["html"] and "Rialto in 1998" in msg["text"]
    assert "reader@x.com" not in msg["html"].split("You wrote back")[1].split("</td>")[0]
    post(do="drop_reply", reply_id=str(r["id"]))
    assert "Rialto in 1998" not in html_for(repo, cfg, "reader@x.com")["html"]


# ---- admin screens ----

def test_admin_perks_page_and_sidebar(repo, admin, cfg):
    on(repo, "new_schedule", "interactive_blocks")
    assert "Paid Perks" not in admin.get("/admin/network/questions").text
    assert admin.get("/admin/network/perks").status_code == 200          # set it up before launch
    on(repo, "paid_front_row", "paid_industry_pro")
    member(repo, "m@x.com")
    page = admin.get("/admin/network/perks")
    assert page.status_code == 200 and "Paid Perks" in page.text and "/static/upload.js" in page.text
    post = lambda **d: admin.post("/admin/network/perks", data={"csrf_token": "tok", **d})     # noqa: E731
    assert "err=" not in post(do="code", code="ABC", show_title="A show", ends_at="2030-01-01T20:00").headers["location"]
    assert "err=" in post(do="code", code="ABC", show_title="", ends_at="2030-01-01T20:00").headers["location"]
    month = date.today().strftime("%Y-%m")
    assert "err=" not in post(do="draw", kind="guest_list", month=month, prize="Two spots").headers["location"]
    d = rows(repo, "SELECT * FROM perk_draws")[0]
    assert "Email+isn" in post(do="notify", id=str(d["id"])).headers["location"]
    post(do="claimed", id=str(d["id"]))
    assert perks.get_draw(repo, d["id"])["status"] == "claimed"
    up = admin.post("/admin/network/perks", data={"do": "voice", "artist_name": "Jane", "title": "Hi"},
                    files={"audio": ("a.mp3", io.BytesIO(MP3), "audio/mpeg")}, headers={"X-CSRF-Token": "tok"})
    assert "err=" not in up.headers["location"]
    n = one(repo, "SELECT id, status FROM voice_notes")
    assert n["status"] == "live" and admin.get(f"/admin/network/perks/voice/{n['id']}/audio").content == MP3
    assert "err=" in post(do="settings", pro_early_days="99").headers["location"]
    post(do="settings", pro_early_days="3")
    assert perks.hold_days(repo) == 3
    text = admin.get("/admin/network/perks").text
    assert "ABC" in text and "Two spots" in text and "Checks out." in text
    assert admin.get("/admin/network/questions").status_code == 200


def test_a_code_for_another_city_reaches_only_followers(repo):
    perks.add_code(repo, code="FAR", show_title="Far show", ends_at="2030-01-01", city="santa-fe", artist_ref="jane-doe")
    perks.add_code(repo, code="ANY", show_title="Anywhere", ends_at="2030-01-01")
    assert [c["code"] for c in perks.current_codes(repo, city="tucson")] == ["ANY"]
    assert {c["code"] for c in perks.current_codes(repo, city="santa-fe")} == {"FAR", "ANY"}
    assert perks.current_codes(repo, city="tucson", follows={"artist": {"jane-doe"}})[0]["code"] == "FAR"
