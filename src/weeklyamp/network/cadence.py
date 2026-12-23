"""The weekly cadence: three formats that repeat, and a promotion week now and then.

From Daniel Bustamante's "The 6-Figure Newsletter Cadence", fitted to DISPATCH's own rules:

* Three formats, called beats. The Replay brings back something good, the Deep Cut takes one idea
  all the way down, and the Story is one person's before and after.
* An edition on "one" (the default) carries all three in its weekly issue. An edition on "three"
  keeps that issue, led by the Deep Cut, and sends the Replay two days before and the Story two
  days after. Those two are short: no sponsors, no quiz, no poll.
* The reader's weekly cap still decides. The extra sends are the first to give way.
* A promotion week changes the closing line. It never adds an email, and an edition gets one at
  most every four weeks.

Everything here is behind ``network_cadence``. With it off, nothing changes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from weeklyamp.network.editions import EDITIONS, Edition, get_settings, save_settings

ONE, THREE = "one", "three"
REPLAY, DEEP, STORY = "replay", "deep", "story"
SHORT = (REPLAY, STORY)
PROMO_GAP_DAYS = 28
# This Weekend is a two-minute look at shows and The Setlist is five actions, so both stay weekly.
SPLITTABLE = ("magazine", "industry", "venue", "gd-town", "gd-business")


@dataclass(frozen=True)
class Beat:
    slug: str
    name: str
    job: str
    ask: str
    words: tuple[int, int]
    limit: int
    outline: str
    writer: str


BEATS: dict[str, Beat] = {b.slug: b for b in (
    Beat(REPLAY, "The Replay", "Bring back something good that already exists, and say why it's worth their time now.",
         "None. This one only gives.", (40, 180), 3,
         "[[Why this is worth reading now: what happened this week, or what a reader asked.]]\n\n"
         "[[What it is and who made it, in one or two sentences.]]\n\n"
         "**The part to notice:** [[the one line, minute or idea you'd point a friend to.]]",
         "Introduce something that already exists. Say why it is worth reading now, what it is, and the one part to notice. "
         "40 to 180 words. Ask the reader for nothing."),
    Beat(DEEP, "The Deep Cut", "Take one idea all the way down, so a reader could do it without you.",
         "One soft next step: do it yourself, or here's help.", (500, 1500), 1,
         "[[The problem, as a reader would say it out loud.]]\n\n[[Why it keeps happening. One cause, not five.]]\n\n"
         "## [[Step one, starting with a verb]]\n\n[[What to do, and the exact words or numbers to use.]]\n\n"
         "## [[Step two]]\n\n[[What to do, and the mistake most people make here.]]\n\n"
         "## [[Step three]]\n\n[[What to do, and how you'll know it worked.]]\n\n"
         "***[[The one line to stop on]]***\n\n## Sources\n\n- [[Name and link for every fact above]]",
         "Take one idea and break it down step by step, completely enough that a reader could do it alone. Open with the problem, "
         "give the cause, then the steps under ## headings, each with what to do. 400 to 900 words, only as long as the facts allow. No sales line."),
    Beat(STORY, "The Story", "One real person's before and after, told so the reader sees themselves in it.",
         "One soft next step, the same one as the Deep Cut.", (300, 900), 1,
         "[[Before. Where they were, and one detail you could photograph.]]\n\n[[What wasn't working, and what it cost them.]]\n\n"
         "[[The turn. The one thing they changed, and when.]]\n\n> [[Their own words, exactly as said]]\n> — [[Name]]\n\n"
         "[[After. What's different now, with a number they've confirmed.]]\n\n[[What a reader can take from it this week.]]\n\n"
         "## Sources\n\n- [[Who told us, when, and that they agreed to be featured]]",
         "Tell one person's before and after: where they were, what wasn't working, the one thing they changed, and what is different now. "
         "Use only facts and quotes on the card; never invent a feeling, a quote or a result. 300 to 700 words. No sales line."),
)}

# What each beat is for each newsletter's readers. The letters send on their owner's day, so theirs is a guide only.
IDEAS: dict[str, dict[str, str]] = {
    "magazine": {REPLAY: "One piece from the archive and one song, tied to something that happened this week.",
                 DEEP: "One way artists earn, reach fans or keep their rights, step by step.",
                 STORY: "An independent artist, before and after one decision."},
    "fan": {REPLAY: "A live recording or an earlier discovery, by someone playing nearby.",
            DEEP: "One artist to discover: who they are, where to start, what to listen for.",
            STORY: "A night at a show, told by a fan who was there."},
    "artist": {REPLAY: "A past action that readers said worked.",
               DEEP: "The big task in the middle: thirty minutes, with a template.",
               STORY: "The closer: what one artist did last week, and what came back."},
    "industry": {REPLAY: "A deal, figure or opportunity we covered, and what has happened since.",
                 DEEP: "How one kind of deal or booking works, with the numbers.",
                 STORY: "A booker, manager or label that changed how it works."},
    "venue": {REPLAY: "The Door lesson readers asked about most.",
              DEEP: "One lesson on running a room, from the door to the bar.",
              STORY: "A room that filled a slow night, and how."},
    "gd-town": {REPLAY: "A place or person we featured, and what's new there.",
                DEEP: "One local question, answered properly.",
                STORY: "A neighbor who started something."},
    "gd-business": {REPLAY: "A tip owners told us they used.",
                    DEEP: "One job in the business, step by step.",
                    STORY: "A local owner, before and after one change."},
    "letter-artist": {REPLAY: "An older song, and the story behind it.", DEEP: "How one song was made.",
                      STORY: "A fan, a show or a night that changed something."},
    "letter-venue": {REPLAY: "A photo or recording from a past night here.", DEEP: "How a night gets booked, or how the room gets its sound.",
                     STORY: "A regular, or an act that came back."},
}


# ---- which day is which ----

def on(settings: dict) -> bool:
    return bool(settings.get("cadence_on"))


def is_three(ed: Edition, settings: dict) -> bool:
    return on(settings) and ed.slug in SPLITTABLE and (settings.get("cadence") or {}).get(ed.slug) == THREE


def beat_on(ed: Edition, weekday: int, settings: dict) -> str | None:
    """What this edition sends on a weekday: a beat, '' for the weekly issue, or None for nothing."""
    if weekday == ed.weekday:
        return DEEP if is_three(ed, settings) else ""
    if is_three(ed, settings):
        return {(ed.weekday - 2) % 7: REPLAY, (ed.weekday + 2) % 7: STORY}.get(weekday)
    return None


def beat_of(issue: dict, settings: dict) -> str:
    """The beat of an issue already made. One left over from a changed cadence counts as the weekly issue."""
    return beat_on(EDITIONS[issue["edition"]], date.fromisoformat(issue["issue_date"]).weekday(), settings) or ""


def is_short(beat: str) -> bool:
    return beat in SHORT


def days_text(ed: Edition, settings: dict, plural: bool = True) -> str:
    """'Wednesdays', or 'Mondays, Wednesdays and Fridays'."""
    names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    got = [n + ("s" if plural else "") for d, n in enumerate(names) if beat_on(ed, d, settings) is not None]
    return got[0] if len(got) == 1 else ", ".join(got[:-1]) + " and " + got[-1]


def fits(item: dict, beat: str) -> bool:
    """Whether an item can go in a send. Replays and Stories wait for their own day when there is one."""
    mine = item.get("beat") or ""
    if is_short(beat):
        return mine == beat and item["type"] in ("story", "release", "venue news")
    return not (beat == DEEP and is_short(mine))


# ---- promotion weeks and the closing line ----

def campaign_for(edition: str, day: str, settings: dict) -> dict | None:
    if not on(settings):
        return None
    d = date.fromisoformat(day)
    return next((c for c in settings.get("campaigns") or [] if edition in c["editions"]
                 and date.fromisoformat(c["start"]) <= d < date.fromisoformat(c["start"]) + timedelta(days=7)), None)


def next_step(issue: dict, settings: dict) -> dict | None:
    """The one line an issue closes with: the promotion's in its week, else the issue's own. A Replay has none."""
    if not on(settings) or not issue.get("edition") or beat_of(issue, settings) == REPLAY:
        return None
    c = campaign_for(issue["edition"], issue["issue_date"], settings)
    if c:
        return {"text": c["text"], "url": c["url"], "label": c["label"], "campaign": c["name"]}
    if (issue.get("next_text") or "").strip():
        return {"text": issue["next_text"].strip(), "url": issue.get("next_url") or "", "label": issue.get("next_label") or "Take a look", "campaign": ""}
    return None


def add_campaign(repo, *, name: str, start: str, editions: list[str], text: str, url: str, label: str) -> str:
    """Book a promotion week. Returns what's wrong, or ''."""
    from weeklyamp.network.pool import safe_url
    name, text, label = " ".join(name.split())[:80], " ".join(text.split())[:300], " ".join(label.split())[:40]
    editions = [e for e in editions if e in EDITIONS]
    try:
        first = date.fromisoformat(start)
    except ValueError:
        return "Pick the week it runs."
    first -= timedelta(days=first.weekday())
    if not (name and text and label):
        return "Give it a name, the line readers see, and the words on the button."
    if not editions:
        return "Pick at least one newsletter."
    if not safe_url(url):
        return "The link has to start with https://."
    booked = get_settings(repo)["campaigns"]
    for c in booked:
        shared = [EDITIONS[e].name for e in editions if e in c["editions"]]
        if shared and abs((date.fromisoformat(c["start"]) - first).days) < PROMO_GAP_DAYS:
            return (f"{' and '.join(shared)} already {'has' if len(shared) == 1 else 'have'} \"{c['name']}\" in the week of {c['start']}. "
                    "Leave at least four weeks between promotions.")
    new = {"id": max((c["id"] for c in booked), default=0) + 1, "name": name, "start": first.isoformat(), "editions": editions,
           "text": text, "url": safe_url(url), "label": label}
    save_settings(repo, {"campaigns": sorted([*booked, new], key=lambda c: c["start"])})
    return ""


def remove_campaign(repo, campaign_id: int) -> None:
    save_settings(repo, {"campaigns": [c for c in get_settings(repo)["campaigns"] if c["id"] != campaign_id]})


def set_modes(repo, modes: dict) -> None:
    save_settings(repo, {"cadence": {e: THREE for e in SPLITTABLE if modes.get(e) == THREE}})


# ---- help for the editor ----

def unfinished(body: str) -> bool:
    """An outline prompt nobody has replaced yet."""
    return "[[" in (body or "")


def words(body: str) -> int:
    text = re.split(r"(?m)^## Sources", body or "")[0]
    return len(re.sub(r"\(https?://\S+\)", "", text).split())


def advice(issue: dict, items: list[dict], settings: dict) -> list[str]:
    """What would make this issue fit the cadence better. None of it stops an issue being signed."""
    if not on(settings):
        return []
    ed, beat, out = EDITIONS[issue["edition"]], beat_of(issue, settings), []
    have = {i.get("beat") or "" for i in items}
    wanted = [beat] if beat else ([DEEP, STORY, REPLAY] if ed.slug in SPLITTABLE else [])
    for b in wanted:
        if b not in have:
            out.append(f"No item is marked as {BEATS[b].name}. {IDEAS[ed.slug][b]}")
    for i in items:
        b = BEATS.get(i.get("beat") or "")
        if b and b.slug in wanted:
            n = words(i["body"]) or words(i["summary_short"])
            if n < b.words[0]:
                out.append(f"\"{i['title']}\" is {n} words. {b.name} usually needs {b.words[0]} or more.")
            elif n > b.words[1]:
                out.append(f"\"{i['title']}\" is {n} words. {b.name} is best under {b.words[1]:,}.")
    if beat != REPLAY and not next_step(issue, settings):
        out.append("There's no next step yet. One soft line at the close is enough.")
    return out
