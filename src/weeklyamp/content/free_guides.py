"""One free guide per edition (docs/BUILD.md, "Sign-up and growth engine").

Two kinds:

- Evergreen guides, written here once: the Music Community Prompt Kit
  (The Setlist), the show-night checklist (Venue Edition) and the fan's guide
  to backing artists (the Magazine). Practical advice in plain words, with no
  facts, names, figures or quotes that would need a source.
- Generated guides, built when someone opens them from what is really in the
  pool: the local show calendar (This Weekend) and the monthly "Who's Booking"
  list (Industry Brief). When the data is thin they say so, plainly.

Each guide is served at /guides/<key>, and the Free Guides page can add it to
the existing Lead Magnets list, so the usual sign-up box sits in front of it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

AI_NOTE = "Written with AI help for TrueFans DISPATCH."


@dataclass
class Guide:
    key: str
    title: str
    edition: str            # newsletter_editions slug
    blurb: str
    kind: str               # evergreen | generated
    intro: list[str] = field(default_factory=list)
    sections: list[dict] = field(default_factory=list)    # {"heading", "paragraphs", "items", "check"}


PROMPT_KIT = Guide(
    "music-community-prompt-kit", "The Music Community Prompt Kit", "artist",
    "Twenty prompts for talking with the people who like your music, and finding the ones who will.",
    "evergreen",
    intro=["Twenty prompts for talking with the people who already like your music, and finding the ones who will.",
           "Use one a week. Each takes a few minutes to write. Change the words until they sound like you, "
           "and fill in the brackets with what's true for you. Nothing here works if it isn't."],
    sections=[
        {"heading": "Get to know your listeners", "items": [
            "\"Which of our songs do you play when nobody else is around? Why that one?\" People answer a story more readily than a question about taste, and you find out which song is doing the work.",
            "\"Where were you the first time you heard us?\" The answers tell you which of your efforts actually reached people.",
            "\"Which town should we play next, and which room there would you bring a friend to?\" Every answer is a routing note.",
            "\"Name one song by someone else you think our listeners would love.\" You get a playlist and a list of artists to get to know.",
            "\"What do you want more of from us this year: shows, recordings, or stories about how the songs got made?\" Then do more of what they pick.",
        ]},
        {"heading": "Bring people to the show", "items": [
            "\"We play [venue] on [date]. Reply with the name of one person you'd bring.\" Only add a guest-list offer if you can really give it.",
            "\"Help us pick the opener: [song] or [song]?\" A vote gives people a reason to come and hear how it turned out.",
            "\"Never been to one of our shows? Here's what the night looks like: [doors, how long we play, what the room is like].\" It takes the guesswork out for a first-timer.",
            "\"Bring this email to the merch table and say hello.\" Meeting the person behind the email address is how a reader becomes a fan.",
            "\"Can't make it? Tell us where you'd like us to play instead.\" A missed show still gets you a useful answer.",
        ]},
        {"heading": "Connect with your local scene", "items": [
            "\"Which local artist should we share a bill with?\" Then write to the one your listeners name most.",
            "To another artist: \"I like [song]. Want to swap support slots? You open for us in our town, we open for you in yours.\"",
            "To a venue: \"Here's what we can bring: [how many people on our list live near you], [a date range], and [a local act who'd open].\" Use your real numbers, even small ones.",
            "\"Which local business would you love to see behind a show: a coffee shop, a record store, a bar?\" Shops, rooms and artists all gain when they promote each other.",
            "\"Who's the person in this town who knows every show?\" Find them, buy them a coffee, and listen.",
        ]},
        {"heading": "Keep them close", "items": [
            "After a show: \"Thank you, [town]. The moment I'll remember is [one real thing].\" Specific beats grand.",
            "\"The story behind [song]\": where it started, one detail nobody knows, and why it stayed in the set.",
            "\"What we're working on this month\": small and honest. Half-finished is fine.",
            "\"Ways to support us\": buy a record straight from us, come to a show, donate on TrueFans CONNECT, tell one friend.",
            "\"We read every reply.\" Only say it if you do, and then answer them.",
        ]},
        {"heading": "A few rules that keep this working", "items": [
            "One prompt per email or post. A short message gets more replies than a long one.",
            "Never add anyone to your list without their yes.",
            "Answer replies within a week, even with one line.",
            "Only offer what you can give: a guest-list spot, a song request, a hello at the merch table.",
        ]},
    ])

SHOW_NIGHT = Guide(
    "show-night-checklist", "The Show-Night Checklist", "venue",
    "Everything to confirm, check and settle on a show night, from the week before to the morning after.",
    "evergreen",
    intro=["A checklist for a show night, from the week before to the morning after. Print it, tick it, "
           "and add what your room needs. Your license, your lease and your local rules come first wherever they say something different."],
    sections=[
        {"heading": "The week before", "check": True, "items": [
            "Line-up and set times confirmed in writing with every act.",
            "The deal confirmed in writing: guarantee, door split or both, and how and when each act is paid.",
            "Load-in time, parking and the name of the person to ask for, sent to every act.",
            "Backline agreed: what the room provides and what each act brings.",
            "Ticket count checked, comps and guest-list deadline set.",
            "The show listed on your site and social pages, and sent to your city's DISPATCH listing.",
            "Staff told who is working, from when, and who is in charge on the night.",
        ]},
        {"heading": "The day of, before doors", "check": True, "items": [
            "Walk the room: exits clear, lights working, toilets stocked, floor dry.",
            "Load-in on time. Greet every act by name.",
            "Soundcheck order and times set and kept. Last act on is usually checked first.",
            "Hospitality ready, as agreed.",
            "Door ready: cash float counted, card reader charged, wristbands or stamps, guest list printed.",
            "A lit table for each act's merch, near the exit.",
            "Your license conditions checked for tonight: capacity, hours, noise.",
        ]},
        {"heading": "Doors and the show", "check": True, "items": [
            "Count people in at the door against your capacity.",
            "Set times posted where people can see them.",
            "Volume watched against your limits, especially near neighbours.",
            "One named person responsible for safety and incidents all night.",
            "Changeovers kept short. Music on between sets.",
        ]},
        {"heading": "After the last song", "check": True, "items": [
            "Settle with each act before they load out, with the door figures written down.",
            "Pay exactly as agreed.",
            "Thank them, and help with load-out.",
            "Cash counted by two people. Room locked.",
        ]},
        {"heading": "The next morning", "check": True, "items": [
            "Write down the headcount, the bar and anything that went wrong.",
            "Thank the acts in public, and tag them.",
            "Ask for their best photo of the night, with the photographer's name.",
            "Decide whether you'd book them again, and note why.",
            "Send next month's calendar to your city's DISPATCH operator.",
        ]},
    ])

FAN_GUIDE = Guide(
    "back-the-artists-you-love", "How to Back the Artists You Love", "magazine",
    "Ten ways to support the artists you care about, most of them free.",
    "evergreen",
    intro=["Ten ways to support the artists you care about. Most of them cost nothing, and every one helps.",
           "Every way here is a way to support an artist or donate to them directly."],
    sections=[
        {"heading": "Ten ways", "items": [
            "Buy straight from the artist when you can: their own shop, their page on a music store that pays them directly, or the merch table.",
            "Come early and see the opener. An opening slot is how an artist reaches people who came for someone else.",
            "Bring one person who's never heard them.",
            "Buy your ticket ahead of time. It tells the venue and the artist that the night is worth putting on.",
            "Join the artist's own email list. Platforms change their rules; a list is the one link to fans an artist keeps.",
            "Donate when you can. On TrueFans CONNECT, fans donate to artists directly, at shows and online.",
            "Say it out loud: a short review, a post, or a message telling the artist what a song meant to you.",
            "Ask for them: request them on local radio, and tell your local venue you'd buy a ticket.",
            "Listen with intent: save the songs, add them to your playlists, and play the whole record.",
            "Be a good audience. Listen during the quiet songs.",
        ]},
        {"heading": "Find your next show", "paragraphs": [
            "This Weekend tells you who's playing in your city every Thursday, where DISPATCH is live. DISPATCH Magazine brings one artist worth knowing every week. Both are free."]},
    ])

EVERGREEN = {g.key: g for g in (PROMPT_KIT, SHOW_NIGHT, FAN_GUIDE)}

GENERATED = {
    "show-calendar": Guide("show-calendar", "Your Local Show Calendar", "fan",
                           "Every show we know about in your city for the next 30 days, with times, prices and ticket links.", "generated"),
    "whos-booking": Guide("whos-booking", "Who's Booking", "industry",
                          "This month's list of which rooms are booking, what they book, and the open calls we know about.", "generated"),
}

ALL = {**EVERGREEN, **GENERATED}
THIN = 5            # fewer than this and the guide says the data is thin


def _now(now: Optional[datetime]) -> datetime:
    return now or datetime.now(timezone.utc)


def friendly(value: str) -> str:
    """'2027-01-16T20:00' as 'Saturday, January 16, 8pm' (the venue's own time)."""
    try:
        d = datetime.fromisoformat(str(value)[:16])
    except ValueError:
        return str(value)
    hour = d.strftime("%I").lstrip("0") + (d.strftime(":%M") if d.minute else "") + d.strftime("%p").lower()
    return f"{d:%A}, {d:%B} {d.day}" + ("" if len(str(value)) <= 10 else f", {hour}")


def show_calendar(repo, city_slug: str, now: Optional[datetime] = None, days: int = 30) -> dict:
    """Shows on file for one city, from today, soonest first. Only real pool items."""
    from weeklyamp.network import pool
    from weeklyamp.network.editions import one, rows
    city = one(repo, "SELECT slug, name, state FROM city_records WHERE slug = ?", (city_slug,)) if city_slug else None
    if not city:
        return {"city": None, "cities": rows(repo, "SELECT slug, name FROM city_records WHERE state != 'setup' ORDER BY name"), "shows": []}
    start = _now(now).replace(tzinfo=None)
    found = rows(repo, "SELECT * FROM pool_items WHERE type = 'show' AND status IN ('approved', 'live') AND city = ? AND paid_only = 0 "
                       "AND event_start >= ? AND event_start < ? ORDER BY event_start, id",
                 (city["slug"], start.strftime("%Y-%m-%d"), (start + timedelta(days=days)).strftime("%Y-%m-%d")))
    shows = []
    for r in found:
        r = pool.hydrate(r)
        shows.append({**r, "when": friendly(r["event_start"]), "day": r["event_start"][:10]})
    note = ""
    if len(shows) < THIN:
        note = (f"This calendar is thin: we have {len(shows)} show{'s' if len(shows) != 1 else ''} on file for {city['name']} in the next {days} days. "
                "That's what venues and artists have shared with us so far, not everything that's on.")
    return {"city": city, "shows": shows, "note": note, "days": days}


def whos_booking(repo, now: Optional[datetime] = None) -> dict:
    """Which rooms have shows on file (the last 30 days and the next 60), and live open calls."""
    from weeklyamp.network import pool
    from weeklyamp.network.editions import rows
    now_ = _now(now).replace(tzinfo=None)
    since, until = (now_ - timedelta(days=30)).strftime("%Y-%m-%d"), (now_ + timedelta(days=60)).strftime("%Y-%m-%d")
    venues: dict = {}
    for r in rows(repo, "SELECT p.*, c.name AS city_name FROM pool_items p LEFT JOIN city_records c ON c.slug = p.city "
                        "WHERE p.type = 'show' AND p.status IN ('approved', 'live', 'expired') AND p.venue_name != '' "
                        "AND p.event_start >= ? AND p.event_start < ? ORDER BY p.event_start", (since, until)):
        key = (r["venue_name"].strip().lower(), r["city"])
        v = venues.setdefault(key, {"venue": r["venue_name"].strip(), "city": r["city_name"] or r["city"] or "", "shows": 0,
                                    "genres": {}, "artists": [], "next": ""})
        v["shows"] += 1
        for g in pool.hydrate(r)["genre_list"]:
            v["genres"][g] = v["genres"].get(g, 0) + 1
        for a in [a.strip() for a in r["artist_names"].split(",") if a.strip()]:
            if a not in v["artists"]:
                v["artists"].append(a)
        if r["event_start"][:10] >= now_.strftime("%Y-%m-%d") and not v["next"]:
            v["next"] = r["event_start"][:10]
    rooms = sorted(venues.values(), key=lambda v: (-v["shows"], v["venue"]))
    for v in rooms:
        v["genres"] = [g for g, _ in sorted(v["genres"].items(), key=lambda kv: -kv[1])][:4]
    calls = [pool.hydrate(r) for r in rows(repo, "SELECT * FROM pool_items WHERE type = 'opportunity' AND status IN ('approved', 'live') "
                                                 "AND paid_only = 0 AND (expiry = '' OR expiry >= ?) ORDER BY expiry, id", (now_.strftime("%Y-%m-%d"),))]
    note = ""
    if len(rooms) < THIN:
        note = (f"This list is thin: only {len(rooms)} room{'s' if len(rooms) != 1 else ''} had shows on file with us between "
                f"{(now_ - timedelta(days=30)):%B %-d} and {(now_ + timedelta(days=60)):%B %-d}. A room missing here may simply not share its calendar with DISPATCH yet.")
    return {"month": f"{now_:%B %Y}", "rooms": rooms, "calls": calls, "note": note}
