"""The words of each edition's welcome series (docs/BUILD.md: "Welcome series per
edition in the existing Welcome Sequence, ending with an invitation to a second edition").

Three emails per edition: on the day, after three days, after a week. The last
one invites the reader to a second edition. Paul signs the Magazine's.

Send days and times come from ``network/editions.py``, so the words stay true if
the schedule changes. Every email goes out with one button, "Choose what you get",
which opens the reader's preferences, where they can tick a second edition.

Artist letters and Venue What's On have no welcome series: their readers join
one artist's or one venue's letter, not an edition, and the network's welcome
run only follows a reader's home edition.
"""

from __future__ import annotations

from weeklyamp.network.editions import EDITIONS

PAUL = "Paul Saunders\nEditor, TrueFans DISPATCH"
TEAM = "TrueFans DISPATCH"
DELAYS = (0, 72, 168)     # hours after sign-up


def _when(slug: str) -> str:
    e = EDITIONS[slug]
    part = "morning" if e.hour < 12 else "afternoon" if e.hour < 17 else "evening"
    return f"every {e.day_name} {part}"


def _line(slug: str, note: str = "") -> str:
    e = EDITIONS[slug]
    return f"{e.name}{f' ({note})' if note else ''}, {_when(slug)}: {e.job}"


def steps() -> list[dict]:
    """Every step, ready for welcome_sequence_steps: edition_slug, step_number, delay_hours, subject, plain_text."""
    w = {s: _when(s) for s in EDITIONS}
    words = {
        "magazine": [
            ("Welcome to DISPATCH", [
                "Hello, and thank you for signing up.",
                f"DISPATCH Magazine comes {w['magazine']}. It's the weekly read: what happened in music, why it matters to artists and fans, and one thing you can do about it.",
                "We write it with AI help. A person reads every issue and signs it before it goes out, and every fact has to trace back to a source.",
                "If you spot something wrong, reply and tell us. Corrections go on the web copy.",
                f"Your first issue is on its way.\n\n{PAUL}"]),
            ("How to make DISPATCH yours", [
                "A few days in, here's how to get more of what you like.",
                "When an artist in an issue catches your ear, tap Follow. Their shows and releases come to you first.",
                "If something isn't for you, tap Less like this. We'll take the hint.",
                "Your city, your editions and how often we write are all in your preferences. Change them whenever you like.",
                f"Thanks for reading.\n\n{PAUL}"]),
            ("One more edition you might like", [
                "DISPATCH is a few newsletters, each with its own job:",
                _line("fan", "in cities where we're live"),
                _line("artist"),
                _line("industry"),
                _line("venue"),
                "If one of those sounds like you, tap Choose what you get below and tick it. They're all free.",
                PAUL]),
        ],
        "fan": [
            ("You're in for This Weekend", [
                "Welcome.",
                f"This Weekend lands {w['fan']}. It's short on purpose: who's playing near you this weekend, one artist worth knowing, and one song. About two minutes.",
                "Shows come from venue calendars and from artists themselves, each with a link to tickets.",
                f"See you this week.\n\n{TEAM}"]),
            ("Never miss the ones you love", [
                "Here's the best way to use This Weekend.",
                "Tap Follow on any artist or venue. Their shows come to you first, before the rest of the list.",
                "When you go to a show because of us, tell the artist where you heard about them. Artists like knowing what's working.",
                "And if you can, buy from the merch table. It's one of the most direct ways to support an artist.",
                TEAM]),
            ("A second edition, if you'd like one", [
                "You already get This Weekend and DISPATCH Magazine. There's more, if it fits you:",
                _line("artist") + " For anyone who makes music.",
                _line("venue") + " For people who run rooms.",
                _line("industry"),
                "Tap Choose what you get below to add one. It's free.",
                TEAM]),
        ],
        "artist": [
            ("Welcome to The Setlist", [
                "Welcome. Glad you're here.",
                f"The Setlist comes {w['artist']}: five actions for the week ahead, each one thirty minutes at most, with links and templates.",
                "Do one. Do all five. Skip the ones that don't fit where you are. Next week brings five more.",
                TEAM]),
            ("Getting the most from The Setlist", [
                "A habit that helps: pick one action on Sunday night, before the week fills up, and do it on Monday.",
                "Keep what works. If something did nothing for you, drop it. Your time is the most valuable thing you have.",
                "Stuck on something? Reply and tell us.",
                TEAM]),
            ("Want to know who's booking?", [
                "Two other editions are useful to artists:",
                _line("industry") + " It's a good way to learn which rooms book your kind of music.",
                _line("fan") + " See who's on the bills in your city, and who you might share one with.",
                "Tap Choose what you get below to add one. It's free.",
                TEAM]),
        ],
        "industry": [
            ("Welcome to the Industry Brief", [
                "Welcome.",
                f"The Industry Brief comes {w['industry']}: who's drawing, who's breaking and who's booking.",
                "We put the sources under the figures, so you can check them yourself.",
                TEAM]),
            ("Reading the Brief", [
                "Two ways to get more from it.",
                "Follow the artists and venues you track. Their news gets priority in what we send you.",
                "Tell us what you'd like covered: reply to this email.",
                TEAM]),
            ("A second edition for people in the business", [
                "Two more editions you might find useful:",
                _line("venue"),
                _line("artist") + " Handy if you work with artists who are building their own audience.",
                "Tap Choose what you get below to add one. It's free.",
                TEAM]),
        ],
        "venue": [
            ("Welcome to the Venue Edition", [
                "Welcome.",
                f"The Venue Edition comes {w['venue']}: booking, door deals, production, licensing and filling the room.",
                "Put your venue's name in your preferences and it goes on the cover of your copy.",
                TEAM]),
            ("Make it yours", [
                "A few things that help.",
                "Follow the artists you book, or would like to. Their news comes to you first.",
                "If your venue publishes a calendar online, reply with the link. Once your city is live, your shows can appear in This Weekend.",
                TEAM]),
            ("A second edition for venues", [
                "Two more editions people who run rooms tend to like:",
                _line("industry"),
                _line("fan") + " See what the rest of your city is putting on.",
                "Tap Choose what you get below to add one. It's free.",
                TEAM]),
        ],
    }
    out = []
    for slug, emails in words.items():
        for n, (subject, paras) in enumerate(emails):
            text = "\n\n".join(paras)
            out.append({"edition_slug": slug, "step_number": n + 1, "delay_hours": DELAYS[n], "subject": subject,
                        "plain_text": text, "html_content": "".join(f"<p>{_esc(p)}</p>" for p in text.split("\n\n"))})
    return out


def _esc(text: str) -> str:
    from html import escape
    return escape(text).replace("\n", "<br>")


def load(repo) -> int:
    """Add any step not already there (same edition and subject). Returns how many were added."""
    from weeklyamp.network.editions import one, run
    added = 0
    for s in steps():
        if one(repo, "SELECT id FROM welcome_sequence_steps WHERE edition_slug = ? AND subject = ? AND is_active = 1",
               (s["edition_slug"], s["subject"])):
            continue
        run(repo, "INSERT INTO welcome_sequence_steps (edition_slug, step_number, delay_hours, subject, html_content, plain_text, is_active) "
                  "VALUES (?, ?, ?, ?, ?, ?, 1)", (s["edition_slug"], s["step_number"], s["delay_hours"], s["subject"], s["html_content"], s["plain_text"]))
        added += 1
    return added
