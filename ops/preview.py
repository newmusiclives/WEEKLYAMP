"""Open the whole new DISPATCH on this computer, every new feature on, with sample data.

    python3 ops/preview.py [folder]      then http://127.0.0.1:8017

It builds its own throwaway database in `folder`, never the real one, skips the
login, listens only to this computer and cannot send email. Everything in it is
invented except the Johnny Cash story, so every page says so.
"""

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

from weeklyamp.core import feature_flags as ff                       # noqa: E402
from weeklyamp.core.config import load_config                        # noqa: E402
from weeklyamp.core.database import init_database, seed_editions     # noqa: E402
from weeklyamp.db.repository import Repository                       # noqa: E402
from weeklyamp.network import cities, pool, readers as rd, sending, sponsors       # noqa: E402
from weeklyamp.network.editions import EDITIONS, ensure_editions, one, rows, run   # noqa: E402

TODAY = date.today()
NOW = datetime.now(timezone.utc)
MONDAY = TODAY - timedelta(days=TODAY.weekday())
FLAGS = ("new_schedule", "mixer", "interactive_blocks", "local_pool", "artist_letters", "venue_whats_on", "network_sponsors", "referrals", "paid_front_row", "daily_action")

CASH = """Cash traditionally began his concerts by introducing himself with "Hello, I'm Johnny Cash."

He was one of the most famous men in American music. Everybody in the room knew exactly who he was. He told them anyway.

And the name itself was a choice. He was born J. R. Cash in Kingsland, Arkansas, in 1932. His mother wanted John, his father wanted Ray, so they settled on the initials. The Air Force wouldn't accept initials as a first name, so he became John R. Cash. In 1955, signing with Sun Records, he began using the name Johnny Cash.

Then came January 13, 1968. Folsom State Prison. Before Cash walked out, the MC, Hugh Cherry, told the inmates not to cheer until Cash introduced himself. They obliged.

The band had rehearsed for two days beforehand. One focus was learning "Greystone Chapel," a song written by a Folsom inmate named Glen Sherley. Cash ended both shows with it. He played for that audience. Then he sang one of their own songs back to them.

Say your name at your next show. At the top of the set and again before the last song. Slowly. Streams only prove a song was played. Being remembered means somebody thinks of you tomorrow."""

# (title, minutes, body): the Setlist's five, and spares for next week.
ACTIONS = [
    ("Ask one fan how they found you", 5, "Pick one person who commented this week. Send them a short message: thank you, and how did you find my music?\n\nWrite the answer down. Ten of those tell you more than a month of stream counts."),
    ("Put your sign-up link where people look", 10, "Open your profile on the app you use most. Make your email sign-up the first link, above the streaming ones.\n\nSay what they get: \"New songs first, one email a month.\""),
    ("Pitch one venue with one line", 15, "Choose a room you could honestly half fill. Find who books it. Write three sentences: who you are, how many people came last time, and the dates you want."),
    ("Play a request back", 10, "Find the last song somebody asked you for. Film a verse on your phone. Post it and say who asked."),
    ("Write the next line", 20, "Open the song you left unfinished. Add one line. Not a verse. One line, then close the notebook."),
    ("Say your name on stage", 5, "Once at the top of the set, once before the last song. Practise it out loud now."),
    ("Price your merch table", 15, "Write every price on one card, big enough to read from six feet. Put a card reader next to it."),
    ("Thank the sound engineer by name", 5, "Find out their name before load-in. Use it from the stage."),
    ("Send your set list to three fans", 10, "Ask what they'd swap. They'll come to see if you listened."),
    ("Record one voice memo", 10, "One idea, no edits, dated. Put it in a folder you'll open on Friday."),
]
BANDS = [("The Paper Lanterns", "Folk"), ("Dry River Choir", "Americana"), ("Marlo Vance", "Soul"), ("Night Bus Home", "Indie"), ("Copper & Pine", "Country"),
         ("Delia Roan", "Blues"), ("Static Orchard", "Rock"), ("Juno Field", "Pop"), ("Los Faroles", "Latin"), ("Tin Roof Radio", "Rock"), ("Ada Quill", "Jazz"), ("Low Desert Hum", "Electronic")]
ROOMS = ["The Saguaro Room", "Half Moon Hall", "Fourth Street Social", "The Tin Cup"]


class Nowhere:
    """Stands in for the mail service, and throws every email away."""
    name = "preview"

    def send(self, reader, message, unsubscribe):
        return f"preview-{random.random()}"


def build(repo, config):
    for f in FLAGS:
        repo.set_feature_flag(f, True)
    ff.invalidate_cache()
    cities.save_city(repo, name="Tucson", timezone="America/Phoenix", state="live", masthead="This Weekend in Tucson", operator_name="Sample Operator",
                     operator_email="operator@example.com", price_list="Top slot $150 a week. Middle $100. Bottom $60.")
    cities.save_city(repo, name="Santa Fe", timezone="America/Denver", state="warm-up", operator_name="", operator_email="")
    city = {"city": "tucson", "scope": "local"}
    far = (TODAY + timedelta(days=60)).isoformat()

    def add(approve=True, source="staff", **f):
        i, _ = pool.add_item(repo, {"rights_ok": 1, "audience": "fan,artist,industry,venue", "source_name": "Sample data", **f}, source)
        if approve and (why := pool.approve(repo, i)):
            raise SystemExit(f"{f['title']}: {why}")
        return i

    links = {"listen": "https://example.com/listen", "support": "https://example.com/support"}
    lead = add(type="story", title="Hello, I'm Johnny Cash", artist_names="Johnny Cash", genres="Country", core_pick=1, body=CASH, expiry=far,
               summary_short="He told every room his name. Then he gave them reasons to keep it.", source_name="",
               media_credit="CBS Television, public domain, via Wikimedia Commons",
               media_url="https://commons.wikimedia.org/wiki/Special:FilePath/Johnny_Cash_1977.jpg?width=1280")
    for n, week in ((0, -7), (4, 0), (8, 7)):
        for k in range(4):
            name, genre = BANDS[n + k]
            add(type="release", title=f"{name} release a new {'album' if k % 2 else 'single'}", artist_names=name, genres=genre, core_pick=int(k != 3), expiry=far,
                featured=int(k == 0), links=links, summary_short="Recorded live in one room, over two nights.",
                body="Sample feature. The real one is written from the artist's own words and checked against its sources.\n\nIt says who they are, what the record is about, and gives readers one button: support the artist.")
    for d in range(-6, 13):
        for k in range(2):
            (name, genre), room = BANDS[(d * 2 + k) % len(BANDS)], ROOMS[(d + k * 2) % 4]
            day = TODAY + timedelta(days=d)
            if day.weekday() >= 3:
                i = add(False, source="connect", type="show", title=f"{name} at {room}", artist_names=name, venue_name=room, genres=genre, core_pick=int(k == 0),
                    event_start=f"{day}T{19 + k}:30", price=f"${10 + 5 * k}", summary_short=f"{genre} night. Doors an hour before.",
                    links={"tickets": "https://example.com/tickets", "listen": "https://example.com/listen"}, **city)
                pool.update_item(repo, i, {"status": "approved", "review_reason": ""})      # last week's shows are past approving
    for t, s in (("The Tin Cup adds an all-ages Sunday", "Doors at four, last song by eight."), ("Half Moon Hall has a new booker", "Local openers get first call for spring."),
                 ("A street-long open mic returns in January", "Eleven doors, one sign-up sheet.")):
        add(type="venue news", title=t, summary_short=s, body=s, expiry=far, audience="fan,venue,industry", **city)
    for t, s, a in (("Four rooms sold out on a Tuesday. Here's what they share", "Early shows, one genre a night, and a list they own.", "venue,industry"),
                    ("The fan list is the new demo", "Three bookers on what they ask for first.", "industry,venue,artist"), ("Why the second show matters more", "First nights bring friends. Second nights bring fans.", "fan,artist,industry")):
        add(type="story", title=t, summary_short=s, body=s + "\n\nSample story, to show the shape of the page.", expiry=far, audience=a, core_pick=1)
    for t in ("Support slots open for spring", "Showcase applications close soon"):
        add(type="opportunity", title=t, summary_short="Who it suits, what it pays, and how to apply.", expiry=far, audience="industry,artist,venue", links={"act": "https://example.com/apply"})
    for t, m, b in ACTIONS:
        add(type="action", core_pick=1, title=t, effort_minutes=m, body=b, summary_short=b.split("\n")[0][:150], audience="artist", genres="Closer" if "line" in t else "", source_name="")
    add(type="story", title="Backstage with The Paper Lanterns", summary_short="The set list, and the song that didn't make it.", artist_names="The Paper Lanterns", paid_only=1, core_pick=1, expiry=far)
    i = add(False, source="artist", type="release", title="Night Bus Home announce an EP", artist_names="Night Bus Home", genres="Indie", expiry=far, summary_short="Sent in by the artist. One in ten gets a spot check, and this is one.")
    pool.update_item(repo, i, {"status": "review", "review_reason": "Spot check: one in ten."})
    bad = add(False, source="research", type="story", title="A tour story the checker stopped", summary_short="Drafted by AI; one figure isn't in the source.", source_url="https://example.com/a", expiry=far)
    pool.update_item(repo, bad, {"review_reason": "Unverified: 48,213 tickets"})

    for kind, name, color in (("artist", "The Paper Lanterns", "#7A3B2E"), ("venue", "Half Moon Hall", "#24405E")):
        run(repo, "INSERT INTO owner_letters (kind, ref, name, token, city, active, first_approved, color, send_day, question) VALUES (?, ?, ?, ?, 'tucson', 1, 1, ?, 4, ?)",
            (kind, pool.slugify(name), name, f"preview-{kind}-owner-page", color, "Which song should we open with?" if kind == "artist" else ""))

    q = "INSERT INTO trivia_polls (question_type, question_text, options_json, correct_option_index, explanation, edition_slug, status) VALUES (?, ?, ?, ?, ?, ?, ?)"
    run(repo, q, ("trivia", "Which inmate wrote the song Johnny Cash closed both Folsom shows with?", '["Hugh Cherry", "Glen Sherley", "Peter La Farge"]', 1, "Sample quiz. Source: https://example.com/source", "magazine", "active"))
    run(repo, q, ("poll", "How did you find the last artist you paid to see?", '["A friend", "A support slot", "A playlist", "The venue"]', -1, "", "magazine", "active"))
    run(repo, q, ("poll", "What gets you out on a weeknight?", '["An early finish", "A cheap ticket", "A friend asking"]', -1, "", "magazine", "closed"))

    random.seed(7)
    people = []
    for k in range(48):
        home = ("magazine", "fan", "artist", "venue", "industry")[(0, 0, 1, 1, 2, 2, 3, 4)[k % 8]]
        src, ref = (("website", ""), ("artist", "the-paper-lanterns"), ("venue", "half-moon-hall"), ("city", "tucson"))[k % 4]
        i, _ = rd.sign_up(repo, email=f"reader{k}@example.com", city="tucson" if k % 3 else "", home=home, genres=[BANDS[k % 12][1]], source=src, source_ref=ref, zone="America/Phoenix")
        if k % 4 == 0:
            rd.set_editions(repo, i, list(dict.fromkeys([home, "magazine", "fan" if k % 3 else "artist"])))
        if k % 5 == 0:
            rd.sign_up(repo, email=f"reader{k}@example.com", letter="letter:artist:the-paper-lanterns", source="artist", source_ref="the-paper-lanterns")
        rd.follow(repo, i, "artist", pool.slugify(BANDS[k % 12][0]))
        people.append(i)
        run(repo, "INSERT INTO trivia_poll_votes (trivia_poll_id, subscriber_id, selected_option_index) VALUES (3, ?, ?)", (i, (0, 0, 1, 2, 2, 2)[k % 6]))

    first = MONDAY.isoformat()
    for f in (dict(sponsor_name="Sample Guitar Shop", category="music shop", edition="magazine", position="top", cities="tucson", price_cents=15000, headline="Free setup with any new strings."),
              dict(sponsor_name="Sample Guitar Shop", category="music shop", edition="fan", position="mid", cities="tucson", price_cents=10000, headline="Restring before the weekend", body="Bring it in by Friday noon. Pick it up before doors."),
              dict(sponsor_name="Sample Drinks Co.", category="drinks", edition="magazine", position="mid", tier="national", price_cents=60000, headline="Something cold for the second set", body="A sample national sponsor. Runs in every city, and each operator gets a share.")):
        i, why = sponsors.book(repo, starts_on=first, ends_on=(MONDAY + timedelta(days=13)).isoformat(), link="https://example.com", button="Take a look", **f)
        assert i, why
        run(repo, "UPDATE sponsor_placements SET staff_ok = 1, sponsor_ok = 1, operator_ok = 1 WHERE id = ?", (i,))
    sponsors.book(repo, starts_on=first, ends_on=(MONDAY + timedelta(days=13)).isoformat(), link="https://example.com", sponsor_name="Sample Studio", category="studio", edition="artist",
                  position="mid", cities="tucson", price_cents=8000, headline="Half-day rates for first recordings")

    words = {"magazine": ("Hello, I'm Johnny Cash", "How do you make yourself impossible to forget? Cash had an answer. And it wasn't luck."),
             "fan": ("Your weekend, sorted", "Three shows worth leaving the house for, and one new name."), "artist": ("Five things, about an hour", "Do them in order. The last one is the fun one."),
             "industry": ("Who's drawing, who's booking", "The week in five minutes."), "venue": ("What filled the room", "One idea to steal, and who's free to play.")}
    for e in EDITIONS.values():
        for week in (0, 7):
            day = MONDAY + timedelta(days=e.weekday + week)
            run(repo, "INSERT INTO network_issues (edition, issue_date, subject, intro, lead_item_id) VALUES (?, ?, ?, ?, ?)", (e.slug, day.isoformat(), *words[e.slug], lead if e.slug == "magazine" else 0))
            i = one(repo, "SELECT id FROM network_issues ORDER BY id DESC LIMIT 1")["id"]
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


def serve(config):
    import uvicorn
    from weeklyamp.web import security, team
    from weeklyamp.web.app import create_app
    from weeklyamp.web.routes import network_admin
    security.is_authenticated = lambda request: True      # this computer only; see HOST below
    security.get_actor = network_admin.get_actor = lambda request: team.OWNER
    app = create_app()
    note = (b'<div style="background:#B3261E;color:#fff;font:600 14px/1.4 sans-serif;padding:8px 16px;text-align:center">'
            b'Preview on this computer. Artists, venues, shows, sponsors and numbers are invented samples. No email can send. '
            b'<a href="/" style="color:#fff">Site</a> &nbsp; <a href="/admin/network" style="color:#fff">Admin</a></div>')

    async def labelled(scope, receive, send):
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
    print(f"http://127.0.0.1:{PORT}")
    if "--build-only" not in sys.argv:
        serve(cfg)
