"""Open the whole new DISPATCH on this computer, every new feature on, with full sample issues.

    python3 ops/preview.py [folder]      then http://127.0.0.1:8017

It builds its own throwaway database in `folder`, never the real one, skips the
login, listens only to this computer and cannot send email.

The stories in ops/preview_content/ and the Tucson shows below are real, each
with its sources, gathered on December 20, 2026. Readers, sponsors, numbers and
anything marked "sample" are invented, and every page says so. The show dates
run out in late January 2027; after that, put new ones in SHOWS.
"""

import json
import os
import pathlib
import random
import re
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="dispatch-preview-")).resolve()
HOME.mkdir(parents=True, exist_ok=True)
DB, PORT = HOME / "preview.db", int(os.environ.get("PORT", "8017"))
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)
for key in ("DATABASE_URL", "WEEKLYAMP_DATABASE_URL", "WEEKLYAMP_SMTP_HOST", "GHL_API_KEY", "WEEKLYAMP_GHL_API_KEY", "STRIPE_SECRET_KEY"):
    os.environ.pop(key, None)
os.environ |= {"WEEKLYAMP_DB_PATH": str(DB), "WEEKLYAMP_DB_BACKEND": "sqlite", "WEEKLYAMP_COMING_SOON": "false", "WEEKLYAMP_WORKERS_ENABLED": "false",
               "WEEKLYAMP_SITE_DOMAIN": f"http://127.0.0.1:{PORT}", "WEEKLYAMP_SECRET_KEY": "preview-only-" + "x" * 40}

from weeklyamp.content.daily_action import build_daily_action         # noqa: E402
from weeklyamp.core import feature_flags as ff                       # noqa: E402
from weeklyamp.core.config import load_config                        # noqa: E402
from weeklyamp.core.database import init_database, seed_daily_actions, seed_editions     # noqa: E402
from weeklyamp.db.repository import Repository                       # noqa: E402
from weeklyamp.network import billing, cities, perks, pool, readers as rd, sending, sponsors       # noqa: E402
from weeklyamp.network.editions import EDITIONS, ensure_editions, one, rows, run   # noqa: E402

TODAY = date.today()
NOW = datetime.now(timezone.utc)
MONDAY = TODAY - timedelta(days=TODAY.weekday())
FLAGS = ("new_schedule", "mixer", "interactive_blocks", "local_pool", "artist_letters", "venue_whats_on", "network_sponsors", "referrals", "paid_front_row",
         "paid_industry_pro", "daily_action", "general_dispatch", "advertisers",
         "network_reports", "reuse_outputs", "backstory_podcast", "free_guides", "welcome_words", "welcome_sequence", "network_players")

CONTENT = ROOT / "ops" / "preview_content"
# The newest core pick wins a tie, so each line runs from first choice to last.
STORIES = ("cash", "streamed", "easy-to-keep", "made-to-stick", "tomorrow", "sugar-lime-blue", "sufjan", "kings-of-leon", "wu-tang", "resale", "ai-remix",
           "tucson-rooms", "tucson-festivals", "pollstar", "distrokid", "livenation", "suno", "free-slot", "noise", "door", "fees", "survey", "pulse", "royalty", "licensing", "umg",
           "spotify-q3", "drusky", "roadmap", "portland",
           "a-search", "a-one-name", "a-thank", "a-stage", "a-qr", "b-number", "b-straw", "b-chord", "b-profile", "b-ten")
DICE, RIALTO, FOX = "https://link.dice.fm/", "https://www.rialtotheatre.com/tm-event/", "https://foxtucson.com/event/"
# (when, title, artist, room, genre, price, tickets, what it is)
SHOWS = [
    ("2026-12-18T19:00", "The Mark Wood Trans-Siberian Experience", "Mark Wood", "Rialto Theatre", "Rock", "", RIALTO + "the-mark-wood-trans-siberian-experience-rialto-theatre/", "Holiday rock at full volume, with reserved seats. Doors at six."),
    ("2026-12-19T20:00", "A Winter's Evening with Ryanhood", "Ryanhood", "Rialto Theatre", "Folk", "$27 to $49.50", RIALTO + "a-winters-evening-with-ryanhood-rialto-theatre/", "Tucson's own acoustic duo come home for their holiday show, built on their record On Christmas. An evening with, so no opener. Doors at seven."),
    ("2026-12-19T19:30", "Jose Hernandez' Merry-Achi Christmas", "Mariachi Sol de Mexico", "Fox Tucson Theatre", "Latin", "", FOX + "jose-hernandez/", "A fifth-generation mariachi and his band, with holiday music from Europe, the US and Latin America. Dancers from Viva Performing Arts join in."),
    ("2026-12-20T14:30", "A Charlie Brown Christmas, live", "Arthur Vint, Angelo Versace, Scott Black", "The Century Room", "Jazz", "Sold out", DICE + "pc535b15fb8e", "Vince Guaraldi's 1965 album, played start to finish by a local trio. All four sittings have sold out, so this one is for next year's calendar."),
    ("2026-12-21T18:30", "Ellington's Nutcracker Suite", "Century Jazz Orchestra", "The Century Room", "Jazz", "", DICE + "Ne95fb17eca8", "Seventeen players and the Duke Ellington and Billy Strayhorn version of Tchaikovsky. Two sittings, 6:30 and 8:30."),
    ("2026-12-22T19:30", "Dom Flemons, with Leila Lopez", "Dom Flemons", "191 Toole", "Folk", "$24 to $33", RIALTO + "dom-flemons-191-toole/", "Seated, 21 and over. Doors at seven."),
    ("2026-12-22T19:30", "First Round", "Laura Jean", "Club Congress", "Singer-Songwriter", "Free", DICE + "Ydf79483db63", "Songwriters play a tune written in four days from a prompt pulled out of a hat. Seven writers this month. All ages."),
    ("2026-12-23T18:30", "Feliz Navidad with Feliz Torralba", "Feliz Torralba", "The Century Room", "Jazz", "$20 to $30", DICE + "k839fb535598", "Christmas songs where jazz meets Latin music, in 70 minutes. Two sittings."),
    ("2026-12-23T19:30", "New Misphoria's holiday show", "New Misphoria", "Club Congress", "Punk", "$5 to $20", DICE + "R9475df4dbe6", "The fourth annual one, with Kaity and thankyoumaxo. Games, prizes, ugly sweaters encouraged. All ages."),
    ("2026-12-24T18:30", "'Twas the Jam Before Christmas", "Max Goldschmid", "The Century Room", "Jazz", "$10 to $15", DICE + "o83481114523", "A short set from the house band, then an open jam. Musicians who sit in get in free."),
    ("2026-12-26T18:30", "Benny Benack III: The Prince of Cool", "Benny Benack III", "The Century Room", "Jazz", "$30 to $40", DICE + "ca7409a240a3", "The trumpeter and singer plays a night for Chet Baker, part of a run at the Century Room. Two sittings, 6:30 and 8:30."),
    ("2026-12-27T16:30", "Juniper Djinn", "Juniper Djinn", "The Century Room", "Jazz", "$10 to $20", DICE + "Sd072ac0246a", "A Bisbee duo who mix early American jazz, waltzes and Balkan folk, with a clarinet out front. An early show, so you can be home for dinner."),
    ("2026-12-27T18:30", "Jazz Jam with Benny Benack III", "Benny Benack III", "The Century Room", "Jazz", "$10 to $15", DICE + "U08f8f9f31a3", "The Sunday jam with a guest in the front line. Runs until 9:30."),
    ("2026-12-29T18:30", "Tucson Jazz Institute alumni reunion", "Tucson Jazz Institute", "The Century Room", "Jazz", "$20 to $30", DICE + "I2c56bc482cc", "Players who learned here come home for a night. Two sittings."),
    ("2026-12-31T20:00", "The Allman Betts Band", "The Allman Betts Band", "Fox Tucson Theatre", "Rock", "$70 to $128", FOX + "allman-betts-2026/", "New Year's Eve at the Fox."),
    ("2026-12-31T20:00", "New Year's Eve at R Bar", "Beth Goodfellow, Vivi, Space Travelers Union", "R Bar", "Indie", "Free", RIALTO + "nye-with-beth-goodfellow-vivi-space-travelers-union-r-bar/", "Three acts, no cover, 21 and over."),
    ("2027-01-02T18:30", "Straight Up! plays Wes Montgomery", "Straight Up!", "The Century Room", "Jazz", "$25 to $35", DICE + "oe71246d41e5", "A Brooklyn guitar trio and saxophonist Nick Hempton take on the songs of a 1962 record, Full House."),
    ("2027-01-16T20:00", "The Mountain Goats, solo", "The Mountain Goats", "Rialto Theatre", "Indie", "", RIALTO + "the-mountain-goats-rialto-theatre/", "John Darnielle on his own. Standing. Doors at seven."),
    ("2027-01-23T20:00", "Trombone Shorty & Orleans Avenue", "Trombone Shorty", "Fox Tucson Theatre", "Funk", "$70 to $174", FOX + "trombone-shorty-2027/", "The big night of the Tucson Jazz Festival."),
]
# The opening note and closing P.S. for each music issue, drafted in Paul's voice for Paul to approve.
NOTES = json.loads((CONTENT / "editor_notes.json").read_text(encoding="utf-8"))
BAND, HALL = "The Paper Lanterns (sample)", "Half Moon Hall (sample)"
GENRES = ("Folk", "Americana", "Soul", "Indie", "Country", "Blues", "Rock", "Pop", "Latin", "Jazz", "Electronic")


def read_story(name):
    head, body = (CONTENT / f"{name}.md").read_text(encoding="utf-8").split("\n\n", 1)
    f = dict(line.split(": ", 1) for line in head.splitlines())
    links = {k: f.pop(k) for k in ("support", "listen", "act") if k in f}
    return {**f, "body": body.strip(), "links": links, "scope": "local" if f.get("city") else "national"}


class Nowhere:
    """Stands in for the mail service, and throws every email away."""
    name = "preview"

    def send(self, reader, message, unsubscribe):
        return f"preview-{random.random()}"


def general(repo, first: str, last: str, far: str, add, people: list) -> tuple[dict, dict]:
    """The General DISPATCH sample: Corrales, its real sourced stories and shows, sample offers and readers.
    Returns ({edition: (subject, intro)}, {edition: lead item id})."""
    folder = CONTENT / "general"
    if not (folder / "extras.json").exists():
        return {}, {}
    extras = json.loads((folder / "extras.json").read_text(encoding="utf-8"))
    cities.save_city(repo, name="Corrales", timezone="America/Denver", state="live", masthead="This Weekend in Corrales",
                     operator_name="Sample Operator", operator_email="operator@example.com", price_list="Top slot $120 a week. Middle $80. Bottom $50.")
    from weeklyamp.network.editions import save_settings
    save_settings(repo, {"sample_town": "corrales"})
    made = {}
    for n, path in enumerate(sorted(folder.glob("*.md"))):
        head, body = path.read_text(encoding="utf-8").split("\n\n", 1)
        f = dict(line.split(": ", 1) for line in head.splitlines())
        f["scope"] = "local" if f.get("city") else "national"
        if "effort_minutes" in f:
            f["effort_minutes"] = int(f["effort_minutes"])
        made[path.stem] = add(expiry=far, core_pick=1, **{"source_name": "", **f, "body": body.strip()})
        run(repo, "UPDATE pool_items SET created_at = ? WHERE id = ?", (str(NOW.replace(tzinfo=None) - timedelta(days=6, minutes=n))[:19], made[path.stem]))
    for sh in extras.get("shows", []):
        i = add(False, type="show", title=sh["title"], artist_names=sh.get("artist", ""), venue_name=f"{sh['venue']}, {sh['town']}", core_pick=1,
                event_start=sh["when"], price=sh.get("price", ""), body=sh.get("what", ""), audience="fan", summary_short=" ".join(sh.get("what", "").split()[:25]),
                links={"tickets": sh["link"]} if sh.get("link") else {}, source_name=sh["venue"], source_url=sh.get("source") or sh.get("link", ""),
                city="corrales", scope="local")
        pool.update_item(repo, i, {"status": "approved", "review_reason": ""})
    # Offers on the cross-promotion board. These are invented, so every one says sample.
    for title, body, aud in (
            ("Sample offer: a free coffee with any bike tune-up", "A sample of what a business posts. A bike shop and a cafe send each other's customers over, all month.", "residents,owners"),
            ("Sample offer: host a Saturday afternoon set", "A sample. A restaurant with a patio is looking for a local duo for two hours, and will feed the band and share the bill.", "owners"),
            ("Sample offer: ten percent off for Village volunteers", "A sample. A garden center thanks anyone who shows a volunteer badge, through January.", "residents")):
        add(type="offer", title=title, summary_short=body[:200], body=body, audience=aud, city="corrales", scope="local", expiry=far,
            source_name="Sample business", links={"act": "https://example.com/offer"})
    q = "INSERT INTO trivia_polls (question_type, question_text, options_json, correct_option_index, explanation, edition_slug, status) VALUES (?, ?, ?, ?, ?, ?, ?)"
    for ed in ("gd-town", "gd-business"):
        z = extras.get("quiz", {}).get(ed)
        if z:
            run(repo, q, ("trivia", z["question"], json.dumps(z["options"]), z["correct"], z["explanation"], ed, "active"))
        for key, status in (("poll", "active"), ("closed_poll", "closed")):
            z = extras.get(key, {}).get(ed)
            if z:
                run(repo, q, ("poll", z["question"], json.dumps(z["options"]), -1, "", ed, status))
    from weeklyamp.network.sponsors import CONNECT
    for ed in ("gd-town", "gd-business"):
        c = CONNECT["industry" if ed == "gd-business" else "fan"]
        for f in (dict(sponsor_name="The Long Way Home", category="books", position="top", price_cents=20000, link="https://paulksaunders.com", button="Read a preview",
                       headline="A book and an album, written together",
                       body="Sixteen truths about building a career that lasts, with sixteen songs by Storm & Star, one for each chapter."),
                  dict(sponsor_name="TrueFans CONNECT", category="artist platform", position="mid", price_cents=30000, link="https://truefansconnect.com", button=c[2],
                       headline=c[0], body=c[1])):
            i, why = sponsors.book(repo, starts_on=first, ends_on=last, edition=ed, tier="national", **f)
            assert i, why
            run(repo, "UPDATE sponsor_placements SET staff_ok = 1, sponsor_ok = 1, operator_ok = 1 WHERE id = ?", (i,))
    for k in range(18):
        home = ("gd-town", "gd-business")[k % 3 == 0]
        i, _ = rd.sign_up(repo, email=f"towns{k}@example.com", city="corrales", home=home, source="website", zone="America/Denver")
        if k % 4 == 0:
            rd.set_editions(repo, i, ["gd-town", "gd-business"], among=["gd-town", "gd-business"])
        for ed, pattern in (("gd-town", (0, 1, 1, 2, 0, 1)), ("gd-business", (1, 0, 2, 1, 1, 0))):
            run(repo, "INSERT INTO trivia_poll_votes (trivia_poll_id, subscriber_id, selected_option_index) "
                      "SELECT id, ?, ? FROM trivia_polls WHERE status = 'closed' AND edition_slug = ?", (i, pattern[k % 6], ed))
        people.append(i)
    words = {ed: (v["subject"], v["text"]) for ed, v in extras.get("intro", {}).items()}
    leads = {ed: made.get(name, 0) for ed, name in extras.get("lead", {}).items()}
    return words, leads


def build(repo, config):
    for f in FLAGS:
        repo.set_feature_flag(f, True)
    repo.set_feature_flag("amp_magazine", False)      # the AMP desk is put away once the new editions are on
    ff.invalidate_cache()
    cities.save_city(repo, name="Tucson", timezone="America/Phoenix", state="live", masthead="This Weekend in Tucson", operator_name="Sample Operator",
                     operator_email="operator@example.com", price_list="Top slot $150 a week. Middle $100. Bottom $60.")
    cities.save_city(repo, name="Santa Fe", timezone="America/Denver", state="warm-up", operator_name="", operator_email="")
    cities.save_city(repo, name="Sampleville", timezone="America/Phoenix", state="setup", operator_name="", operator_email="")
    far = (TODAY + timedelta(days=60)).isoformat()

    def add(approve=True, source="staff", **f):
        i, _ = pool.add_item(repo, {"rights_ok": 1, "audience": "fan,artist,industry,venue", "source_name": "Sample data", **f}, source)
        if approve and (why := pool.approve(repo, i)):
            raise SystemExit(f"{f['title']}: {why}")
        return i

    made = {}
    for n, name in enumerate(STORIES):
        made[name] = add(expiry=far, core_pick=1, **{"source_name": "", **read_story(name)})
        run(repo, "UPDATE pool_items SET created_at = ? WHERE id = ?", (str(NOW.replace(tzinfo=None) - timedelta(days=8, minutes=n))[:19], made[name]))
    lead = made["cash"]
    for n, (when, title, who, room, genre, price, link, what) in enumerate(SHOWS):
        host = {"link.dice.fm": "Hotel Congress", "www.rialtotheatre.com": "Rialto Theatre", "foxtucson.com": "Fox Tucson Theatre"}[link.split("/")[2]]
        i = add(False, type="show", title=title, artist_names=who, venue_name=room, genres=genre, core_pick=1, event_start=when, price=price, body=what, audience="fan",
                summary_short=" ".join(what.split()[:25]), links={"tickets": link}, source_name=host, source_url="https://hotelcongress.com/calendar/" if "dice" in link else link, city="tucson", scope="local")
        pool.update_item(repo, i, {"status": "approved", "review_reason": ""})              # this week's may already be over
        run(repo, "UPDATE pool_items SET created_at = ? WHERE id = ?", (str(NOW.replace(tzinfo=None) - timedelta(days=8, hours=2, minutes=n))[:19], i))

    # The artist and venue letters need an owner who signs them off, so theirs are made up.
    add(type="release", title="The Paper Lanterns have a new single", artist_names=BAND, genres="Folk", expiry=far, audience="fan", links={"listen": "https://example.com/listen", "support": "https://example.com/support"},
        summary_short="A sample of an artist's own letter. The band is invented.",
        body="Hello from the van.\n\nThe new single is called \"Borrowed Coats.\" We recorded it in one room over two nights, all of us playing at once, and kept the take where the chair creaks.\n\n"
             "It started as a joke about the coat rack at our first regular gig. By the second verse it wasn't a joke. It's about the people who lend you things when you can't give anything back.\n\n"
             "## What we'd love from you\n\n- Play it once, all the way through, with the lights off.\n- Tell one person who'd like it.\n- Come and say hello at the show. We remember names.\n\nThank you for reading these. We write them ourselves.")
    run(repo, "UPDATE pool_items SET created_at = '2026-11-01 09:00:00' WHERE title LIKE ?", ("The Paper Lanterns have%",))      # below the real stories
    for days, title in ((6, "The Paper Lanterns play Half Moon Hall"), (13, "Open mic at Half Moon Hall"), (20, "Songwriters in the round")):
        add(type="show", title=title, artist_names=BAND if days == 6 else "", venue_name=HALL, genres="Folk", event_start=f"{TODAY + timedelta(days=days)}T19:30", price="$10", audience="fan",
            summary_short="A sample listing. The band and the room are invented.", links={"tickets": "https://example.com/tickets"}, city="sampleville", scope="local")
    add(type="story", title="Backstage with The Paper Lanterns", summary_short="A sample members' story: the set list, and the song that didn't make it.", artist_names=BAND, paid_only=1, core_pick=1, expiry=far, audience="fan")
    i = add(False, source="artist", type="release", title="Night Bus Home (sample) announce an EP", artist_names="Night Bus Home (sample)", genres="Indie", expiry=far, summary_short="Sent in by the artist. One in ten gets a spot check, and this is one.")
    pool.update_item(repo, i, {"status": "review", "review_reason": "Spot check: one in ten."})
    bad = add(False, source="research", type="story", title="A tour story the checker stopped (sample)", summary_short="Drafted by AI; one figure isn't in the source.", source_url="https://example.com/a", expiry=far)
    pool.update_item(repo, bad, {"review_reason": "Unverified: 48,213 tickets"})

    for kind, name, color in (("artist", BAND, "#7A3B2E"), ("venue", HALL, "#24405E")):
        run(repo, "INSERT INTO owner_letters (kind, ref, name, token, city, active, first_approved, color, send_day, question) VALUES (?, ?, ?, ?, 'sampleville', 1, 1, ?, 4, ?)",
            (kind, pool.slugify(name), name, f"preview-{kind}-owner-page", color, "Which song should we open with?" if kind == "artist" else ""))

    q = "INSERT INTO trivia_polls (question_type, question_text, options_json, correct_option_index, explanation, edition_slug, status) VALUES (?, ?, ?, ?, ?, ?, ?)"
    run(repo, q, ("trivia", "Which inmate wrote the song Johnny Cash closed both Folsom shows with?", '["Hugh Cherry", "Glen Sherley", "Peter La Farge"]', 1, "Glen Sherley wrote Greystone Chapel. Source: https://en.wikipedia.org/wiki/At_Folsom_Prison", "magazine", "active"))
    run(repo, q, ("poll", "How did you find the last artist you paid to see?", '["A friend", "A support slot", "A playlist", "The venue"]', -1, "", "magazine", "active"))
    run(repo, q, ("poll", "What gets you out on a weeknight?", '["An early finish", "A cheap ticket", "A friend asking"]', -1, "", "magazine", "closed"))
    # One quiz, one poll and last issue's poll for every edition. Each quiz answer has its source.
    for ed, quiz, poll, closed in (
        ("fan", ("trivia", "Since what year has Club Congress hosted live music in downtown Tucson?", '["1975", "1985", "1995"]', 1, "Since 1985. Source: https://hotelcongress.com/venues/club-congress/"),
                ("How do you pick a show for the weekend?", '["A friend is going", "I know the band", "I trust the venue", "The ticket price"]'),
                ("How far will you drive for a show?", '["Under 15 minutes", "Up to half an hour", "An hour or more"]')),
        ("artist", ("trivia", "How many users does DistroKid say it has, in its answer to Universal's lawsuit?", '["400,000", "4 million", "40 million"]', 1, "4 million. Source: https://www.yahoo.com/entertainment/music/articles/distrokid-seeks-dismissal-universal-music-181559693.html"),
                   ("Which job do you put off the longest?", '["Fixing my bios", "Emailing venues", "Posting", "Thanking fans"]'),
                   ("Where do you play most often?", '["Bars and cafes", "Clubs", "House shows", "Festivals"]')),
        ("industry", ("trivia", "In Pollstar's 2026 year-end numbers, how many tickets a show did the smallest venue group average?", '["158", "258", "358"]', 1, "258, the same as last year. Source: https://news.pollstar.com/2026/12/11/year-end-business-analysis-2026/"),
                     ("Which number do you check first on an offer?", '["The guarantee", "The ticket price", "The capacity", "The last draw"]'),
                     ("Will you book more small rooms next year?", '["More", "About the same", "Fewer"]')),
        ("venue", ("trivia", "Under the federal rule in force since May 12, 2025, which price must stand out most in a show listing?", '["The face value", "The total price", "The lowest price"]', 1, "The total price, with every fee a buyer can't avoid. Source: https://www.govinfo.gov/content/pkg/FR-2025-01-10/html/2024-30293.htm"),
                  ("Which deal do you offer a new act most often?", '["A guarantee", "A door split", "A versus deal"]'),
                  ("Do you hold a license from all four performing rights organizations?", '["Yes, all four", "Some of them", "None yet", "Not sure"]'))):
        run(repo, q, (*quiz, ed, "active"))
        run(repo, q, ("poll", *poll, -1, "", ed, "active"))
        run(repo, q, ("poll", *closed, -1, "", ed, "closed"))

    from weeklyamp.network.editions import save_settings
    save_settings(repo, {"sample_venue": "The Sandia Bar, Corrales", "limits": {"magazine": 8}})     # five of the Magazine's stories are long reads

    random.seed(7)
    band, hall = pool.slugify(BAND), pool.slugify(HALL)
    liked = ("sugar-lime-blue", "sufjan-stevens", "kings-of-leon", "ryanhood", band)
    people = []
    for k in range(48):
        home = ("magazine", "fan", "artist", "venue", "industry")[(0, 0, 1, 1, 2, 2, 3, 4)[k % 8]]
        src, ref = (("website", ""), ("artist", band), ("venue", hall), ("city", "tucson"))[k % 4]
        i, _ = rd.sign_up(repo, email=f"reader{k}@example.com", city="tucson" if k % 3 else "", home=home, genres=[GENRES[k % 11]], source=src, source_ref=ref, zone="America/Phoenix")
        if k % 4 == 0:
            rd.set_editions(repo, i, list(dict.fromkeys([home, "magazine", "fan" if k % 3 else "artist"])))
        if k % 5 == 0:
            rd.sign_up(repo, email=f"reader{k}@example.com", letter=f"letter:artist:{band}", source="artist", source_ref=band)
        rd.follow(repo, i, "artist", liked[k % 5])
        people.append(i)
        run(repo, "INSERT INTO trivia_poll_votes (trivia_poll_id, subscriber_id, selected_option_index) VALUES (3, ?, ?)", (i, (0, 0, 1, 2, 2, 2)[k % 6]))
        for ed, pattern in (("fan", (0, 1, 1, 2, 1, 0)), ("artist", (0, 0, 2, 1, 3, 0)), ("industry", (1, 0, 0, 1, 2, 1)), ("venue", (1, 0, 2, 3, 1, 1))):
            run(repo, "INSERT INTO trivia_poll_votes (trivia_poll_id, subscriber_id, selected_option_index) "
                      "SELECT id, ?, ? FROM trivia_polls WHERE status = 'closed' AND edition_slug = ?", (i, pattern[k % 6], ed))

    paid_perks(repo, people, band)

    first = MONDAY.isoformat()
    # Every edition: The Long Way Home at the top, TrueFans CONNECT in the middle, and the bottom
    # left unsold so it shows the ad that looks for a sponsor. Prices are sample numbers.
    from weeklyamp.network.sponsors import CONNECT
    for ed in ("magazine", "fan", "artist", "industry", "venue"):
        c = CONNECT[ed]
        for f in (dict(sponsor_name="The Long Way Home", category="books", position="top", price_cents=20000, link="https://paulksaunders.com", button="Read a preview",
                       headline="A book and an album, written together",
                       body="Sixteen truths about building a music career that lasts, with sixteen songs by Storm & Star, one for each chapter."),
                  dict(sponsor_name="TrueFans CONNECT", category="artist platform", position="mid", price_cents=30000, link="https://truefansconnect.com", button=c[2],
                       headline=c[0], body=c[1])):
            i, why = sponsors.book(repo, starts_on=first, ends_on=(MONDAY + timedelta(days=13)).isoformat(), edition=ed, tier="national", **f)
            assert i, why
            run(repo, "UPDATE sponsor_placements SET staff_ok = 1, sponsor_ok = 1, operator_ok = 1 WHERE id = ?", (i,))

    tracks = sample_players(repo)
    words = {ed: (n["subject"], n["intro"]) for ed, n in NOTES.items()}
    gwords, gleads = general(repo, first, (MONDAY + timedelta(days=13)).isoformat(), far, add, people)
    words.update(gwords)
    later = {"gd-town": "Next week's Town Edition (draft)", "gd-business": "Next week's Business Edition (draft)", "magazine": "Next week's Magazine (draft)", "fan": "Christmas weekend in Tucson", "artist": "Next week's five (draft)", "industry": "Next week's Brief (draft)", "venue": "Next week's Venue Edition (draft)"}
    for e in EDITIONS.values():
        if e.slug not in words:
            continue
        for week in (0, 7):
            day = MONDAY + timedelta(days=e.weekday + week)
            note = NOTES.get(e.slug, {}) if not week else {}
            run(repo, "INSERT INTO network_issues (edition, issue_date, subject, intro, intro_title, ps, lead_item_id) VALUES (?, ?, ?, ?, ?, ?, ?)", (e.slug, day.isoformat(), *(words[e.slug] if not week else (later[e.slug], "")), note.get("title", ""), note.get("ps", ""), lead if e.slug == "magazine" else gleads.get(e.slug, 0) if not week else 0))
            i = one(repo, "SELECT id FROM network_issues ORDER BY id DESC LIMIT 1")["id"]
            if week == 0 and e.brand == "music":
                run(repo, "UPDATE network_issues SET track_ids = ? WHERE id = ?", (tracks, i))
            if week == 0 and day <= TODAY:
                bad = sending.approve_issue(repo, i, "Sample Editor", datetime.combine(day - timedelta(days=1), datetime.min.time(), timezone.utc))
                print(e.name, day, "signed" if not bad else bad)

    t, sent = datetime.combine(MONDAY, datetime.min.time(), timezone.utc), 0
    while t < NOW:                                        # last week's sends, as they would have gone
        sent += sending.run_due(repo, config, t, Nowhere())["sent"]
        t += timedelta(hours=4)
    for s in rows(repo, "SELECT * FROM network_sends WHERE status = 'sent'"):
        if random.random() < .46:
            rd.opened(repo, s)
            if random.random() < .3:
                item = one(repo, "SELECT * FROM pool_items WHERE id = ?", (int(s["item_ids"].split(",")[0]),))
                rd.clicked(repo, {**s, "opened_at": "x"}, item, "read")
    print(f"{len(people)} sample readers, {sent} pretend sends")
    extras(repo, config)
    safety_samples(repo)


def extras(repo, config):
    """Report emails, free guides, welcome words and reuse drafts. The sponsor
    contact and owner addresses are sample ones; no email can send here, so
    every report shows in the log as "couldn't send"."""
    from weeklyamp.content import welcome_words
    from weeklyamp.content.lead_magnets import LeadMagnetManager
    from weeklyamp.content.free_guides import ALL as GUIDES
    from weeklyamp.network import report_mail, reuse
    welcome_words.load(repo)
    sid = run(repo, "INSERT INTO sponsors (name, contact_name, contact_email, notes) VALUES (?, ?, ?, ?)",
              ("Sample Guitar Shop", "Sample Contact", "shop@example.com", "Sample sponsor for the preview"))
    run(repo, "UPDATE sponsor_placements SET sponsor_id = ? WHERE sponsor_name = 'Sample Guitar Shop'", (sid,))
    run(repo, "UPDATE owner_letters SET reply_to = 'owner@example.com' WHERE token LIKE 'preview-%'")
    mgr = LeadMagnetManager(repo, config.lead_magnets)
    for key, g in GUIDES.items():
        mgr.create_magnet(title=g.title, slug="", description=g.blurb, edition_slug=g.edition, file_url=f"/resources/guide/{key}")
    issue = one(repo, "SELECT * FROM network_issues WHERE edition = 'magazine' ORDER BY issue_date LIMIT 1")
    made = reuse.make_issue_pack(repo, config, issue, podcast=True) if issue else []
    for kind, ref in [("sponsor", f"id:{sid}"), ("health", "network"), ("health", "city:tucson")] + \
            [("owner", str(x["id"])) for x in rows(repo, "SELECT id FROM owner_letters")]:
        report_mail.send_one(repo, config, kind, ref, sent_by="Preview")
    print(f"{len(GUIDES)} free guides, {len(made)} reuse drafts, welcome words loaded")


def sample_players(repo) -> str:
    """Pretend feeds from TrueFans RADIO and TrueFans LABEL. The artists and stations are invented and
    the audio is a soft test tone made below. Returns the track ids for this week's issues."""
    from weeklyamp.network import players
    here = f"http://127.0.0.1:{PORT}/preview-sample"
    station = lambda ref, name, slogan, **f: {"id": ref, "name": name, "slogan": slogan, "url": f"{here}/{ref}", "playable": True, **f}      # noqa: E731
    players.save_stations(repo, [
        station("tucson", "Tucson Radio (sample)", "A sample town station.", madeFor="place", city="Tucson"),
        station("corrales", "Corrales Radio (sample)", "A sample town station.", madeFor="place", city="Corrales"),
        station("folk", "Folk Radio (sample)", "A sample genre station.", madeFor="genre"),
        station("americana", "Americana Radio (sample)", "A sample genre station.", madeFor="genre"),
        station("hotel", "Hotel Radio (sample)", "A sample business station. Never chosen automatically.", madeFor="other"),
        {**station("lanterns", "The Paper Lanterns (sample) Radio", "A sample artist station, not open yet.", madeFor="artist", artist=BAND), "playable": False}])
    label = {"signed": True, "consent": True, "artistUrl": "https://example.com/artist", "audioUrl": f"{here}/tone.wav"}
    players.save_label_tracks(repo, [
        {**label, "id": "s1", "title": "Half Moon Hall (sample)", "artist": BAND, "origin": "human", "genre": "Folk", "bio": "A sample bio. The Paper Lanterns are an invented band, here to show how a featured artist looks."},
        {**label, "id": "s2", "title": "Glass Weather (sample)", "artist": "Vela Marsh (sample)", "origin": "ai", "genre": "Electronic", "bio": "A sample bio for an invented AI artist. Every AI artist is labelled."},
        {**label, "id": "s3", "title": "Waiting for review (sample)", "artist": "Night Bus Home (sample)", "origin": "human", "genre": "Indie", "bio": "A sample track nobody has cleared yet."}])
    ready = []
    for t in rows(repo, "SELECT * FROM featured_tracks WHERE source_ref IN ('s1', 's2') ORDER BY id"):
        i, bad = players.save_track(repo, t["id"], {**t, "permission_by": "Sample data", "permission_how": "Invented for the preview"}, ready=True)
        assert not bad, bad
        ready.append(str(i))
    return ",".join(ready)


def sample_media(path: str) -> tuple[bytes, bytes]:
    """The pretend stations' widget, and the test tone."""
    if path.endswith("/tone.wav"):
        import io
        import math
        import struct
        import wave
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
            w.writeframes(b"".join(struct.pack("<h", int(2500 * math.sin(k * 2 * math.pi * 220 / 8000))) for k in range(8000 * 4)))
        return b"audio/wav", buf.getvalue()
    return b"text/html; charset=utf-8", (b'<!doctype html><title>Sample station</title><body style="margin:0;font:600 16px/1.4 sans-serif;color:#15140F"><div style="border:1px solid #ccc;'
                                         b'border-radius:16px;padding:16px;background:#fff">Sample station<br><span style="font-weight:400">The live TrueFans RADIO player sits here.</span></div>')


def paid_perks(repo, people, band):
    """Front Row and Industry Pro, with invented members, codes, a draw, a reply and a silent stand-in for a voice note."""
    import io
    import wave
    billing.set_status(repo, people[0], "front_row", "active")
    billing.set_status(repo, people[4], "front_row", "active")      # follows the band
    billing.set_status(repo, people[7], "industry_pro", "active")
    show = one(repo, "SELECT id FROM pool_items WHERE title = 'The Paper Lanterns play Half Moon Hall'")
    perks.add_code(repo, code="LANTERNS-SAMPLE", item_id=show["id"], ends_at=f"{TODAY + timedelta(days=5)}T10:00", note="A sample code. The band is invented.",
                   added_by="artist:" + band)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:                     # two seconds of silence: there is no real recording in the preview
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 16000)
    perks.add_voice_note(repo, artist_name=BAND, artist_ref=band, title="Sample voice note (silent stand-in)", data=buf.getvalue(), added_by="sample", live=True)
    perks.run_draw(repo, "guest_list", TODAY.strftime("%Y-%m"), "Two guest-list spots at Half Moon Hall (sample)", item_id=show["id"], drawn_by="Sample Editor")
    i, _ = pool.add_item(repo, {"type": "opportunity", "title": "Half Moon Hall (sample) has open Tuesdays next month", "summary_short": "A sample Who's Booking item. The room is invented.",
                                "rights_ok": 1, "audience": "industry", "core_pick": 1, "expiry": (TODAY + timedelta(days=40)).isoformat(), "source_name": "Sample data"}, "staff")
    pool.approve(repo, i)
    q = run(repo, "INSERT INTO trivia_polls (question_type, question_text, options_json, correct_option_index, edition_slug, status) VALUES ('poll', ?, '[]', -1, 'magazine', 'active')",
            ("What show changed your life?",))
    r, _ = perks.add_reply(repo, q, "A sample reply. A small room, a borrowed coat, and a song I still sing in the car.", first_name="Sample reader", place="Sampleville")
    perks.pick_reply(repo, r, "Sample data: no real reader", (MONDAY + timedelta(days=EDITIONS["magazine"].weekday)).isoformat())



def safety_samples(repo):
    """The Safety page with sample settings, one sample alert and one sample pause.
    Switched on after the pretend sends, so building the preview never checks a link."""
    from weeklyamp.delivery import safety
    for f in safety.FLAGS:
        repo.set_feature_flag(f, True)
    ff.invalidate_cache()
    safety.save_settings(repo, {"test_list": "sample-phone@example.com\nsample-desktop@example.com\nsample-dark-mode@example.com"})
    run(repo, "INSERT INTO safety_alerts (kind, dedupe_key, title, message, email_status, text_status, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("spike", "sample", "Sample alert: a spike in unsubscribes", "Sample only. 14 unsubscribes in the last 24 hours; a usual day this past week had 2.0.",
         "not sent: no alert email addresses on the Safety page", "not sent: no alert phone numbers on the Safety page", safety.stamp()))
    safety.pause_edition(repo, "venue", "Sample only: a pretend rise in spam complaints, to show what a pause looks like. Clear it on this page.",
                         by="sample")


def serve(config):
    import uvicorn
    from weeklyamp.web import security, team
    from weeklyamp.web.app import create_app
    from weeklyamp.web.routes import network_admin
    security.is_authenticated = lambda request: True      # this computer only; see HOST below
    security.get_actor = network_admin.get_actor = lambda request: team.OWNER
    app = create_app()
    note = (b'<div style="background:#B3261E;color:#fff;font:600 14px/1.4 sans-serif;padding:8px 16px;text-align:center">'
            b'Preview on this computer. The stories and the Tucson and Corrales shows are real, with their sources. Sponsors, readers, numbers and anything marked sample are invented. No email can send. '
            b'<a href="/" style="color:#fff">Site</a> &nbsp; <a href="/admin/network" style="color:#fff">Admin</a></div>')

    async def labelled(scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/preview-sample/"):
            kind, data = sample_media(scope["path"])
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", kind), (b"content-length", str(len(data)).encode())]})
            return await send({"type": "http.response.body", "body": data})
        if scope["type"] != "http" or scope["path"].endswith("/email"):
            return await app(scope, receive, send)
        scope = {**scope, "headers": [h for h in scope["headers"] if h[0] != b"accept-encoding"]}     # the note can't go into a zipped page
        start, body = {}, []

        async def hold(m):
            if m["type"] == "http.response.start":
                start.update(m)
            elif m["type"] == "http.response.body":
                body.append(m.get("body", b""))
                if not m.get("more_body"):
                    out, heads = b"".join(body), [h for h in start["headers"] if h[0].lower() != b"content-length"]
                    if any(h[0].lower() == b"content-type" and b"text/html" in h[1] for h in heads):
                        out = re.sub(rb"(<body[^>]*>)", lambda x: x[1] + note, out, count=1)
                    await send({**start, "headers": [*heads, (b"content-length", str(len(out)).encode())]})
                    await send({"type": "http.response.body", "body": out})
        await app(scope, receive, hold)

    async def entry(scope, receive, send):
        await (app if scope["type"] == "lifespan" else labelled)(scope, receive, send)

    uvicorn.run(entry, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    cfg = load_config()
    if not DB.exists():
        init_database(str(DB))
        seed_editions(str(DB))
        r = Repository(str(DB))
        ensure_editions(r)
        build(r, cfg)
        seed_daily_actions(str(DB))
        for n in range(8):
            build_daily_action(r, cfg, TODAY + timedelta(days=n))
    print(f"http://127.0.0.1:{PORT}")
    if "--build-only" not in sys.argv:
        serve(cfg)
