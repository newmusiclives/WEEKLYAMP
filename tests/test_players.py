"""The two issue players: featured tracks and the TrueFans RADIO station that fits (network/players.py)."""

import httpx
import pytest
from starlette.testclient import TestClient

from tests.test_network import DAYS, Outbox, cfg, item, on, repo, sign, stock, week      # noqa: F401
from weeklyamp.network import cities, players, readers as rd, sending
from weeklyamp.network.editions import one, rows, run

R = "https://radio.example.com"


def st(ref, made, **f):
    return {"id": ref, "name": f.pop("name", ref.title()), "madeFor": made, "url": f"https://{ref}.example.com", "playable": True, **f}


def label(ref="a", **f):
    return {"id": ref, "title": f"Song {ref}", "artist": "Ann Bell", "origin": "human", "signed": True, "consent": True,
            "audioUrl": f"https://media.example.com/{ref}.mp3", "artistUrl": "https://ann.example.com", "bio": "Ann sings.", "genre": "Folk", **f}


def clear(repo, ref="a"):
    t = one(repo, "SELECT * FROM featured_tracks WHERE source_ref = ?", (ref,))
    i, bad = players.save_track(repo, t["id"], {**t, "permission_by": "Ann", "permission_how": "Email"}, ready=True)
    return i, bad


def pick(repo, choice="", artists=(), city="", genres=()):
    got, why = players.pick_station(players.stations(repo), choice, artists=list(artists), city=city, genres=list(genres))
    return got["ref"] if got else "", why


def test_the_station_that_fits_is_picked_artist_then_place_then_genre(repo):
    players.save_stations(repo, [st("ann", "artist", name="Ann Bell Radio", artist="Ann Bell Radio"), st("tucson", "place", city="Tucson, AZ"),
                                 st("folk", "genre", name="Dusty Folk Radio"), st("twang", "genre", name="Twang", sound="late-night country"),
                                 st("hotel", "other", city="Tucson", name="Hotel Folk")])
    assert pick(repo, artists=["Ann Bell"], city="tucson", genres=["Folk"])[0] == "ann"
    assert pick(repo, artists=["Someone"], city="tucson", genres=["Folk"])[0] == "tucson"
    assert pick(repo, city="reno", genres=["Country", "Folk"])[0] == "twang"
    assert pick(repo, genres=["Jazz"]) == ("", "no station fits yet")
    assert pick(repo, "hotel", artists=["Ann Bell"])[0] == "hotel"          # by hand, anything playable
    assert pick(repo, "none", artists=["Ann Bell"])[0] == ""


def test_a_station_that_cannot_play_is_never_used_and_staff_corrections_last(repo):
    players.save_stations(repo, [st("folk", "genre", name="Folk FM"), st("bad", "genre", name="Jazz", url="javascript:alert(1)")])
    assert pick(repo, genres=["Jazz"])[0] == ""
    players.edit_station(repo, "folk", made_for="genre", artist_names="", city="", genres=["Blues"], hidden=False)
    players.save_stations(repo, [st("folk", "genre", name="Folk FM")])
    assert pick(repo, genres=["Folk"])[0] == "" and pick(repo, genres=["Blues"])[0] == "folk"
    players.save_stations(repo, [st("folk", "genre", name="Folk FM", playable=False)])
    assert pick(repo, genres=["Blues"])[0] == "" and pick(repo, "folk")[0] == ""
    players.save_stations(repo, [st("folk", "genre", name="Folk FM")])
    players.save_stations(repo, [])                                         # no longer listed
    assert pick(repo, genres=["Blues"])[0] == ""


def test_label_tracks_need_a_signed_artist_who_agreed_and_then_a_person(repo):
    got = players.save_label_tracks(repo, [label("a"), label("b", signed=False), label("c", consent="yes"), label("d", origin="ai", signed=False, consent=False),
                                           label("e", origin=""), label("f", audioUrl="ftp://x")])
    assert got == {"added": 2, "skipped": 4, "withdrawn": 0}
    assert {t["status"] for t in rows(repo, "SELECT status FROM featured_tracks")} == {"review"}
    t = one(repo, "SELECT * FROM featured_tracks WHERE source_ref = 'a'")
    issue = {"track_ids": str(t["id"])}
    assert players.save_track(repo, t["id"], dict(t), ready=True)[1] and players.tracks_for(repo, issue) == []       # no permission recorded
    assert clear(repo)[1] == [] and len(players.tracks_for(repo, issue)) == 1
    ai = one(repo, "SELECT * FROM featured_tracks WHERE source_ref = 'd'")
    players.save_track(repo, ai["id"], {**ai, "origin": "human"}, ready=False)
    assert one(repo, "SELECT origin FROM featured_tracks WHERE id = ?", (ai["id"],))["origin"] == "ai"              # AI can't be relabelled
    assert players.save_label_tracks(repo, [label("a", consent=False), label("d", origin="ai")])["withdrawn"] == 1
    assert players.tracks_for(repo, issue) == [] and players.issue_problems(repo, issue)
    players.save_label_tracks(repo, [label("a"), label("d", origin="ai")])                                           # back, but not cleared
    back = one(repo, "SELECT * FROM featured_tracks WHERE source_ref = 'a'")
    assert back["status"] == "review" and back["permission_by"] == ""


def test_a_feed_that_fails_keeps_the_last_list_and_the_token_goes_nowhere_else(repo, monkeypatch):
    monkeypatch.setenv("DISPATCH_RADIO_URL", R + "/api/public/stations.json")
    monkeypatch.setenv("DISPATCH_RADIO_TOKEN", "secret-token")
    players.save_stations(repo, [st("folk", "genre")])
    asked = []

    def answer(code, body=None):
        def get(url, **kw):
            asked.append((url, kw))
            return httpx.Response(code, json=body, request=httpx.Request("GET", url))
        monkeypatch.setattr(httpx, "get", get)

    for code, body in ((403, {}), (302, {}), (200, {"stations": "no"}), (200, [1])):
        answer(code, body)
        with pytest.raises(players.FeedError) as err:
            players.sync(repo, "RADIO")
        assert "secret-token" not in str(err.value)
    assert pick(repo, "folk")[0] == "folk"
    assert all(not kw.get("follow_redirects") and kw["headers"]["Authorization"] == "Bearer secret-token" for _, kw in asked)
    answer(200, {"stations": [st("jazz", "genre"), "junk", {"id": 5}]})
    assert "1 station read" in players.sync(repo, "RADIO")
    assert pick(repo, "folk")[0] == "" and pick(repo, genres=["Jazz"])[0] == "jazz"
    assert players.sync_all(repo) == []                                      # LABEL was never connected, so it isn't a problem


def test_email_gets_cards_and_the_web_page_plays(repo, cfg):
    from weeklyamp.web.app import create_app
    on(repo, "new_schedule", "mixer")
    stock(repo, genres="Folk")
    sign(repo, "magazine")
    players.save_stations(repo, [st("folk", "genre", name="Folk FM"), st("tucson", "place", name="Tucson Town", city="Tucson")])
    players.save_label_tracks(repo, [label("a", bio="<b>Ann</b> sings."), label("d", origin="ai", artist="Vela")])
    ids = [str(clear(repo, r)[0]) for r in ("a", "d")]
    run(repo, "UPDATE network_issues SET track_ids = ?, issue_date = '2026-01-07'", (",".join(ids),))
    issue = lambda: one(repo, "SELECT * FROM network_issues")               # noqa: E731
    path, c = "/read/issue/magazine/2026-01-07", TestClient(create_app())

    off = sending.web_issue(repo, cfg, issue())
    assert "TrueFans RADIO</div>" not in off["html"] and "Ann Bell" not in off["html"] and off["players"] == {}
    page = c.get(path)
    assert "<audio" not in page.text and "media-src" not in page.headers["content-security-policy"]

    on(repo, "network_players")
    made = sending.web_issue(repo, cfg, issue())
    for words in ("Song a", "Folk FM", "(AI artist)", path + "#listen", "&lt;b&gt;Ann"):
        assert words in made["html"], words
    assert "<audio" not in made["html"] and "<iframe" not in made["html"]
    assert "Folk FM" in made["text"] and "Song d (AI artist)" in made["text"]
    assert "Tucson Town" in sending.web_issue(repo, cfg, issue(), "tucson")["html"]     # a reader's own town comes before the genre
    page = c.get(path)
    assert 'src="https://media.example.com/a.mp3"' in page.text and 'src="https://folk.example.com/widget?' in page.text
    rule = page.headers["content-security-policy"]
    assert "media-src 'self' https://media.example.com;" in rule and "frame-src 'self' https://folk.example.com" in rule
    assert "media.example.com" not in c.get("/read").headers["content-security-policy"]

    run(repo, "UPDATE network_issues SET station_ref = 'none', track_ids = ''")
    assert "Folk FM" not in sending.web_issue(repo, cfg, issue())["html"]


def test_players_reach_real_sends_and_never_an_artists_letter(repo, cfg):
    on(repo, "new_schedule", "mixer", "artist_letters", "network_players")
    stock(repo, genres="Folk")
    sign(repo, "magazine")
    players.save_stations(repo, [st("folk", "genre", name="Folk FM")])
    rd.sign_up(repo, email="a@x.com")
    box = Outbox()
    week(repo, cfg, box)
    assert any("Folk FM" in m["html"] for m in box.to("a@x.com"))


def test_staff_choose_and_clear_from_the_admin_pages(repo, cfg, monkeypatch):
    from weeklyamp.web import security, team
    from weeklyamp.web.app import create_app
    from weeklyamp.web.routes import network_admin
    monkeypatch.setattr(security, "is_authenticated", lambda request: True)
    monkeypatch.setattr(security, "get_actor", lambda request: team.OWNER)
    monkeypatch.setattr(network_admin, "get_actor", lambda request: team.OWNER)
    on(repo, "new_schedule", "network_players")
    stock(repo, genres="Folk")
    run(repo, "INSERT INTO network_issues (edition, issue_date, subject) VALUES ('magazine', ?, 'S')", (DAYS["magazine"],))
    players.save_stations(repo, [st("folk", "genre", name="Folk FM")])
    c = TestClient(create_app(), follow_redirects=False)
    c.get("/admin/network/players")
    post = lambda url, **d: c.post(url, data={"csrf_token": c.cookies.get("_csrf", ""), **d})        # noqa: E731
    track = dict(artist_name="Ann Bell", title="Song", bio="Ann sings.", artist_url="https://ann.example.com", audio_url="https://m.example.com/s.mp3", origin="human")
    assert "not+cleared" in post("/admin/network/players/track/0", ready="1", **track).headers["location"]
    t = one(repo, "SELECT id FROM featured_tracks")["id"]
    assert "Cleared" in post(f"/admin/network/players/track/{t}", ready="1", permission_by="Ann", permission_how="Email", **track).headers["location"]
    page = c.get("/admin/network/players")
    assert "cleared to run" in page.text and "https://m.example.com" in page.headers["content-security-policy"]
    i = one(repo, "SELECT id FROM network_issues")["id"]
    page = c.get(f"/admin/network/issues/{i}").text
    assert "most readers, Folk FM (made for Folk)" in page
    post(f"/admin/network/issues/{i}", do="save", subject="S", track_ids=str(t), station_ref="folk")
    got = one(repo, "SELECT track_ids, station_ref FROM network_issues")
    assert (got["track_ids"], got["station_ref"]) == (str(t), "folk")
    post(f"/admin/network/issues/{i}", do="save", subject="S", station_ref="made-up")
    assert one(repo, "SELECT station_ref FROM network_issues")["station_ref"] == ""
