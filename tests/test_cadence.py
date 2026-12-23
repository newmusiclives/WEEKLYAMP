"""The weekly cadence: three formats, the days they go out, and promotion weeks (network/cadence.py)."""

from datetime import timedelta

import pytest

from tests.test_network import MON, Outbox, admin, cfg, item, on, repo, stock, week      # noqa: F401
from weeklyamp.network import cadence, pool, readers as rd, sending
from weeklyamp.network.editions import EDITIONS, get_settings, one, rows, run, save_settings

MON_D, WED, FRI = "2027-03-01", "2027-03-03", "2027-03-05"
FLAGS = ("new_schedule", "mixer", "network_cadence")


def issue(repo, day, edition="magazine", **f):
    f = {"subject": f"{edition} {day}", "status": "approved", "signed_by": "Paul", "approved_at": "x", **f}
    run(repo, f"INSERT INTO network_issues (edition, issue_date, {', '.join(f)}) VALUES (?, ?, {', '.join('?' * len(f))})", (edition, day, *f.values()))
    return one(repo, "SELECT * FROM network_issues WHERE edition = ? AND issue_date = ?", (edition, day))


def three(repo, *editions):
    on(repo, *FLAGS)
    cadence.set_modes(repo, {e: "three" for e in editions or ("magazine",)})


def beats(repo):
    return {b: item(repo, title=f"The {b} piece", artist_names=f"Someone {b}", beat=b, body=f"Body of {b}.") for b in cadence.BEATS}


# ---- off ----

def test_switched_off_nothing_changes_even_with_settings_saved(repo, cfg):
    three(repo)
    repo.set_feature_flag("network_cadence", False)
    on(repo, "new_schedule", "mixer")
    s = get_settings(repo)
    assert s["cadence"] == {"magazine": "three"} and not s["cadence_on"]
    assert [cadence.beat_on(EDITIONS["magazine"], d, s) for d in range(7)] == [None, None, "", None, None, None, None]
    rd.sign_up(repo, email="a@x.com")
    stock(repo)
    beats(repo)
    for d in (MON_D, WED, FRI):
        issue(repo, d, next_text="Do the thing")
    box = Outbox()
    week(repo, cfg, box)
    assert [m["subject"] for m in box.to("a@x.com")] == [f"magazine {WED}"]
    html = box.sent[0][1]["html"]
    assert "Do the thing" not in html and "The Deep Cut" not in html


def test_the_flag_is_never_saved_as_a_setting(repo):
    on(repo, *FLAGS)
    save_settings(repo, {"default_cap": 4})
    assert "cadence_on" not in repo.get_admin_setting("network_settings")


# ---- the days ----

def test_three_a_week_sends_each_format_on_its_day_and_only_there(repo, cfg):
    three(repo)
    rd.sign_up(repo, email="a@x.com")
    stock(repo)
    beats(repo)
    for d in (MON_D, WED, FRI):
        issue(repo, d)
    box = Outbox()
    week(repo, cfg, box)
    got = box.to("a@x.com")
    assert [m["subject"] for m in got] == [f"magazine {d}" for d in (MON_D, WED, FRI)]
    for m, name in zip(got, ("replay", "deep", "story")):
        assert [b for b in cadence.BEATS if f"The {b} piece" in m["html"]] == [name]
    assert got[1]["html"].index("The deep piece") < got[1]["html"].index("Story 7")            # the Deep Cut leads
    assert "In this issue" not in got[0]["html"] and "Story 1" not in got[0]["html"]


def test_the_short_sends_carry_no_sponsor_quiz_or_house_ad(repo, cfg):
    three(repo)
    on(repo, "interactive_blocks", "advertisers")
    beats(repo)
    stock(repo)
    short, main = sending.web_issue(repo, cfg, issue(repo, FRI)), sending.web_issue(repo, cfg, issue(repo, WED))
    assert "From TrueFans" in main["html"] and "From TrueFans" not in short["html"]


def test_days_by_edition_and_the_two_that_stay_weekly(repo):
    three(repo, "magazine", "industry", "fan", "artist")
    s = get_settings(repo)
    assert cadence.days_text(EDITIONS["magazine"], s) == "Mondays, Wednesdays and Fridays"
    assert cadence.days_text(EDITIONS["industry"], s) == "Tuesdays, Thursdays and Sundays"
    assert cadence.days_text(EDITIONS["fan"], s) == "Thursdays" and cadence.days_text(EDITIONS["artist"], s, False) == "Sunday"


# ---- the cap ----

@pytest.mark.parametrize("cap,days", [(1, [WED]), (2, [MON_D, WED]), (3, [MON_D, WED, FRI])])
def test_the_weekly_cap_holds_and_the_main_issue_always_goes(repo, cfg, cap, days):
    three(repo)
    rd.sign_up(repo, email="a@x.com")
    rd.save_profile(repo, one(repo, "SELECT id FROM subscribers")["id"], weekly_cap=cap)
    stock(repo)
    beats(repo)
    for d in (MON_D, WED, FRI):
        issue(repo, d)
    box = Outbox()
    week(repo, cfg, box)
    assert [m["subject"] for m in box.to("a@x.com")] == [f"magazine {d}" for d in days]


def test_a_replay_does_not_come_back_to_the_same_reader_for_ninety_days(repo, cfg):
    three(repo)
    rd.sign_up(repo, email="a@x.com")
    i = beats(repo)["replay"]
    box = Outbox()
    for n in (0, 7, 98, 105):
        issue(repo, (MON + timedelta(days=n)).date().isoformat())
        run(repo, "UPDATE reader_profiles SET engagement_state = 'active'")
        week(repo, cfg, box, MON + timedelta(days=n), 2)
    assert len(box.sent) == 2 and one(repo, "SELECT COUNT(*) AS n FROM reader_seen WHERE item_id = ?", (i,))["n"] == 1


# ---- one issue with all three in it ----

def test_one_a_week_carries_all_three_in_order_under_the_lead(repo, cfg):
    on(repo, *FLAGS)
    b, lead = beats(repo), item(repo, title="The big one", body="Lead body.")
    stock(repo, 4)
    html = sending.web_issue(repo, cfg, issue(repo, WED, lead_item_id=lead))["html"]
    at = [html.rindex(x) for x in ("Lead body.", "Body of deep.", "Body of story.", "The replay piece")]
    assert at == sorted(at) and b


def test_this_weekend_and_the_setlist_keep_their_shape(repo):
    on(repo, *FLAGS)
    from weeklyamp.network.mixer import Pick
    from weeklyamp.network.render import sections
    it = pool.hydrate(one(repo, "SELECT * FROM pool_items WHERE id = ?", (beats(repo)["deep"],)))
    got = sections("fan", [Pick(it, 1, [])], rd.blank_reader(), beats=True)
    assert [s["title"] for s in got] == ["One artist to discover"]


# ---- the closing line and promotion weeks ----

def test_a_promotion_takes_the_place_of_the_closing_line_for_its_week_only(repo, cfg):
    three(repo)
    beats(repo)
    stock(repo)
    assert cadence.add_campaign(repo, name="CONNECT", start=WED, editions=["magazine"], text="Free to sign up this week.", url="https://x.com/c", label="Join") == ""
    own = {"next_text": "Do it yourself, or ask us.", "next_url": "https://x.com/own", "next_label": "Ask"}
    made = {d: sending.web_issue(repo, cfg, issue(repo, d, **own)) for d in (MON_D, WED, FRI, "2027-03-10")}
    promo = {d: "Free to sign up this week." in m["html"] for d, m in made.items()}
    assert promo == {MON_D: False, WED: True, FRI: True, "2027-03-10": False}
    assert "Do it yourself" not in made[MON_D]["html"] + made[WED]["html"] and "Do it yourself" in made["2027-03-10"]["html"]
    assert "Join: https://x.com/c" in made[WED]["text"]


def test_promotions_keep_four_weeks_apart_per_newsletter(repo):
    on(repo, *FLAGS)
    add = lambda start, eds, url="https://x.com": cadence.add_campaign(repo, name="P", start=start, editions=eds, text="t", url=url, label="l")      # noqa: E731
    assert add(WED, ["magazine"]) == ""
    assert "four weeks" in add("2027-03-24", ["magazine", "venue"])
    assert add("2027-03-24", ["venue"]) == "" and add("2027-03-29", ["magazine"]) == ""
    assert "https" in add("2027-06-01", ["venue"], "javascript:alert(1)")
    assert [c["start"] for c in get_settings(repo)["campaigns"]] == [MON_D, "2027-03-22", "2027-03-29"]


# ---- writing and signing ----

def test_an_outline_cannot_be_approved_until_its_prompts_are_gone(repo):
    i, _ = pool.add_item(repo, {"type": "story", "title": "T", "summary_short": "S", "rights_ok": 1, "beat": "deep", "body": cadence.BEATS["deep"].outline}, "staff")
    assert "double brackets" in pool.approve(repo, i)
    pool.update_item(repo, i, {"body": "Done."})
    assert pool.approve(repo, i) == ""


def test_a_replay_never_expires_and_only_stories_take_a_format(repo):
    i = item(repo, beat="replay")
    show, _ = pool.add_item(repo, {"type": "show", "title": "S", "beat": "story", "venue_name": "V", "event_start": "2027-03-05T20:00"}, "staff")
    got = {r["id"]: r for r in rows(repo, "SELECT * FROM pool_items")}
    assert got[i]["expiry"] == "" and got[show]["beat"] == ""


def test_a_short_send_needs_only_its_piece_and_a_subject_and_takes_no_number(repo):
    three(repo)
    fri = issue(repo, FRI, status="draft", subject="", signed_by="")
    assert len(sending.issue_problems(repo, fri)) == 2
    beats(repo)
    run(repo, "UPDATE network_issues SET subject = 'S' WHERE id = ?", (fri["id"],))
    assert sending.approve_issue(repo, fri["id"], "Paul") == []
    got = one(repo, "SELECT * FROM network_issues WHERE id = ?", (fri["id"],))
    assert got["status"] == "approved" and got["number"] == 0


def test_the_advice_names_what_is_missing_without_stopping_anything(repo):
    on(repo, *FLAGS)
    i = issue(repo, WED, status="draft")
    tips = " ".join(cadence.advice(i, [], get_settings(repo)))
    assert all(b.name in tips for b in cadence.BEATS.values()) and "next step" in tips
    assert set(cadence.IDEAS) == set(EDITIONS) | {"letter-artist", "letter-venue"}


# ---- the screens ----

def test_every_screen_opens_and_saves(repo, admin):
    import json
    from starlette.testclient import TestClient
    from weeklyamp.web.app import create_app
    on(repo, *FLAGS, "general_dispatch")
    c = admin
    page = c.get("/admin/network/cadence")
    assert page.status_code == 200 and "The Deep Cut" in page.text
    tok = {"csrf_token": "tok"}
    assert c.post("/admin/network/cadence", data={**tok, "do": "modes", "mode_magazine": "three", "mode_fan": "three"}).status_code == 303
    assert json.loads(repo.get_admin_setting("network_settings"))["cadence"] == {"magazine": "three"}
    r = c.post("/admin/network/item/0", data={**tok, "do": "outline", "type": "story", "title": "New", "beat": "story"})
    where = r.headers["location"].split("?")[0]
    assert "[[Before." in c.get(where).text
    r = c.post("/admin/network/issues", data={**tok, "edition": "magazine", "issue_date": MON_D})
    where = r.headers["location"]
    text = c.get(where).text
    assert "The Replay" in text and 'name="next_text"' not in text
    r = c.post("/admin/network/issues", data={**tok, "edition": "magazine", "issue_date": "2027-03-02"})
    assert "Mondays" in r.headers["location"]
    for path in ("", "/issues", "/pool", "/settings"):
        assert c.get("/admin/network" + path).status_code == 200, path
    # Saving a story from a form without the format field keeps the format it had.
    i = item(repo, title="Keep", beat="deep")
    c.post(f"/admin/network/item/{i}", data={**tok, "do": "save", "type": "story", "title": "Keep"})
    assert one(repo, "SELECT beat FROM pool_items WHERE id = ?", (i,))["beat"] == "deep"
    out = TestClient(create_app(), follow_redirects=False)
    assert "Mondays, Wednesdays and Fridays" in out.get("/subscribe").text and out.get("/").status_code == 200
