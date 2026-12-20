"""Every story written once, used many times (docs/BUILD.md, "Archive and content reuse").

Outputs, each saved as a draft in ``reuse_outputs`` for a person to read and approve:

- video scripts, for the lead story and the featured artist, every issue
- quote cards: text only, an exact quote from the story, with its source named
- TrueFans RADIO segments for the DJs, from featured artist stories
- TrueFans BACKSTORY episode notes (behind their own flag)
- quarterly collections of evergreen stories by topic (a free guide)
- the yearly book of the year's best stories

Rules:
- Only DISPATCH's own stories go in (rights_ok, approved, not paid-only).
- An artist feature goes into a book or a paid product only with that artist's
  okay, recorded in ``artist_reuse_okays``. Without it, the story is left out
  and the book says who is missing and why.
- Anything long-lived (book, collection, podcast notes) has its facts checked
  again with the accuracy check before it can be approved.
- With an AI key, the AI writer drafts the words, and they're labelled
  AI-assisted. Without one, a plain version is built from the story's own text.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, datetime
from typing import Optional

from weeklyamp.network import pool
from weeklyamp.network.editions import one, rows, run
from weeklyamp.network.readers import stamp

logger = logging.getLogger(__name__)

KINDS = {
    "video_script": "Video script",
    "quote_card": "Quote card",
    "radio": "TrueFans RADIO segment",
    "podcast": "BACKSTORY episode notes",
    "collection": "Quarterly collection",
    "book": "Yearly book",
}
LONG_LIVED = {"podcast", "collection", "book"}
COVERS = ("books", "paid", "books and paid")

WRITER_SYSTEM = (
    "You turn a TrueFans DISPATCH story into another format. Use only facts that are in the story text you are given. "
    "Never add a name, number, date, place or quote that isn't in it, even if you are sure it is true. "
    "Quote only word for word. Fans 'support' or 'donate to' artists, never 'tip'. Plain, warm, short sentences. No hype words.")


def ai_ready() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


# ---- story text ----

def story_text(item: dict) -> str:
    """The story body without its source list, as plain text."""
    body = re.split(r"\n#{1,3}\s*Sources?\s*\n", item.get("body") or "", maxsplit=1, flags=re.I)[0]
    body = re.sub(r"^#{1,6}\s*", "", body, flags=re.M)
    body = re.sub(r"^\s*[-*]\s+", "", body, flags=re.M)
    body = re.sub(r"\*\*([^*]+)\*\*|\*([^*]+)\*", lambda m: m[1] or m[2], body)
    body = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", body)
    return body.strip()


def source_lines(item: dict) -> list[str]:
    """The story's own source list, plus its card source."""
    parts = re.split(r"\n#{1,3}\s*Sources?\s*\n", item.get("body") or "", maxsplit=1, flags=re.I)
    out = [re.sub(r"^\s*[-*]\s+", "", line).strip() for line in (parts[1].splitlines() if len(parts) > 1 else []) if line.strip()]
    card = " ".join(x for x in (item.get("source_name") or "", item.get("source_url") or "") if x)
    return list(dict.fromkeys(([card] if card else []) + out))


def sentences(text: str) -> list[str]:
    flat = " ".join(p.strip() for p in text.split("\n") if p.strip())
    return [s.strip() for s in re.split(r"(?:(?<=[.!?][\"”’])|(?<=[.!?]))\s+(?=[A-Z\"“])", flat) if len(s.split()) >= 4]


def story_url(config, item: dict, via: str) -> str:
    return f"{config.site_domain.rstrip('/')}/read/story/{item['id']}?from={via}"


def get_item(repo, item_id: int) -> Optional[dict]:
    row = one(repo, "SELECT * FROM pool_items WHERE id = ?", (item_id,))
    return pool.hydrate(row) if row else None


def usable(item: dict) -> bool:
    """DISPATCH's own, published, free stories only."""
    return bool(item and item["rights_ok"] and item["status"] in ("approved", "live", "expired") and not item["paid_only"])


# ---- checking ----

def _numbers_ok(text: str, source: str) -> list[str]:
    known = set(re.findall(r"\d+", source.replace(",", "")))
    return [n for n in dict.fromkeys(re.findall(r"\d[\d,]*", text)) if not set(re.findall(r"\d+", n.replace(",", ""))) <= known]


def check_short(text: str, item: dict) -> tuple[str, list[str]]:
    """For short-lived outputs: every quote and figure must be in the story itself."""
    from weeklyamp.content import factcheck as fc
    src = "\n".join((item["title"], item["summary_short"], item["artist_names"], item["venue_name"], item["body"], item.get("source_text") or ""))
    text = re.sub(r"https?://\S+", " ", text)                 # links are ours, not claims
    claims = fc.rule_checks(text, [fc.SourceDoc(item["title"], item["source_url"], src)], ref=_written_on(item))
    bad = [f"{c.claim}: {c.detail}" for c in claims if c.blocking] + [f"{n}: this figure isn't in the story." for n in _numbers_ok(text, src)]
    return ("blocked" if bad else "passed"), bad


def _written_on(item: dict) -> date:
    try:
        return datetime.fromisoformat(str(item.get("created_at") or "")[:19]).date()
    except ValueError:
        return date.today()


def recheck(repo, config, item: dict, *, refetch: bool = True) -> dict:
    """The accuracy check again, before a story goes anywhere long-lived.

    The story is checked against its saved source text and, if ``refetch``,
    against its source pages fetched again today. Dates are judged against the
    day the story was written, so a past show in a retrospective isn't flagged.
    With no source to check against, it fails closed.
    """
    from weeklyamp.content import factcheck as fc
    sources = []
    if (item.get("source_text") or "").strip():
        sources.append(fc.SourceDoc(item["title"], item["source_url"], item["source_text"], "research"))
    if refetch:
        urls = [item["source_url"]] if item.get("source_url") else []
        urls += [u for line in source_lines(item) for u in re.findall(r"https?://\S+", line)]
        for url in list(dict.fromkeys(u.rstrip(").,") for u in urls))[:4]:
            try:
                got = fc.fetch_reference(url)
            except Exception:
                got = None
            if got:
                sources.append(got)
    text = story_text(item)
    if not sources:
        return {"status": "blocked", "notes": ["There's no saved source text and the source pages couldn't be fetched, so the facts can't be checked again. Confirm it by hand or leave it out."]}
    claims = fc.rule_checks(text, sources, ref=_written_on(item))
    notes = []
    if ai_ready():
        claims += fc.crosscheck(text, sources, config)
    else:
        notes.append("Automatic tests only (dates, weekdays, quotes, amounts). The independent cross-check needs an AI key.")
    bad = [f"{c.claim}: {c.detail}" if c.detail else c.claim for c in claims if c.blocking]
    return {"status": "blocked" if bad else "passed", "notes": bad + notes, "checked_at": stamp()}


# ---- artists' okays ----

def okays(repo) -> list[dict]:
    return rows(repo, "SELECT * FROM artist_reuse_okays ORDER BY revoked_at != '', artist_name, id DESC")


def record_okay(repo, *, artist_name: str, covers: str, given_by: str, how: str, recorded_by: str) -> tuple[int, str]:
    artist_name, given_by, how = (" ".join(str(x or "").split()) for x in (artist_name, given_by, how))
    if not (artist_name and given_by and how):
        return 0, "An okay needs the artist, who gave it, and how (for example: email of March 3)."
    covers = covers if covers in COVERS else "books"
    return run(repo, "INSERT INTO artist_reuse_okays (artist_ref, artist_name, covers, given_by, how, recorded_by, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)",
               (pool.slugify(artist_name), artist_name[:120], covers, given_by[:120], how[:300], recorded_by[:80], stamp())) or 0, ""


def revoke_okay(repo, okay_id: int) -> None:
    run(repo, "UPDATE artist_reuse_okays SET revoked_at = ? WHERE id = ? AND revoked_at = ''", (stamp(), okay_id))


def has_okay(repo, artist_ref: str, use: str) -> bool:
    """use is 'books' or 'paid'."""
    for o in rows(repo, "SELECT covers FROM artist_reuse_okays WHERE artist_ref = ? AND revoked_at = ''", (artist_ref,)):
        if use in o["covers"]:
            return True
    return False


def is_feature(item: dict) -> bool:
    return bool(item["featured"] and item["artists"])


def missing_okays(repo, item: dict, use: str) -> list[str]:
    if not is_feature(item):
        return []
    names = dict(zip(item["artists"], [n.strip() for n in item["artist_names"].split(",")]))
    return [names.get(a, a) for a in item["artists"] if not has_okay(repo, a, use)]


# ---- the AI writer, or the plain version ----

def _ai(config, prompt: str, tokens: int = 1200) -> str:
    if not ai_ready():
        return ""
    from weeklyamp.content.generator import generate_draft
    try:
        text, _model = generate_draft(prompt, config, max_tokens_override=tokens, system_prompt=WRITER_SYSTEM)
    except Exception:
        logger.exception("Reuse writer failed")
        return ""
    return (text or "").strip()


def _story_for_prompt(item: dict) -> str:
    return f"TITLE: {item['title']}\nARTISTS: {item['artist_names']}\nSTORY:\n{story_text(item)[:9000]}"


def video_script(config, item: dict, angle: str) -> tuple[str, bool]:
    url = story_url(config, item, "video")
    made = _ai(config, f"{_story_for_prompt(item)}\n\nWrite a 45-second vertical video script about this {angle}. "
                       "Sections: HOOK (one line, first 3 seconds), SAY (4 to 6 short spoken lines), ON SCREEN (text overlays), "
                       f"CLOSE (send viewers to read the whole story at {url}). Plain text only.")
    if made:
        return made, True
    lines = sentences(story_text(item))[:4] or [item["summary_short"]]
    who = item["artist_names"] or item["venue_name"]
    return "\n".join([
        f"HOOK (the first few seconds): {item['title']}", "",
        "SAY:", *[f"- {s}" for s in lines], "",
        "ON SCREEN:", f"- {who}" if who else "- DISPATCH", f"- {item['summary_short']}" if item["summary_short"] else "", "",
        f"CLOSE: The whole story is in DISPATCH. Link in the description: {url}",
    ]).replace("\n\n\n", "\n\n"), False


def radio_segment(config, item: dict) -> tuple[str, bool]:
    url = story_url(config, item, "radio")
    support = item["links"].get("support", "")
    made = _ai(config, f"{_story_for_prompt(item)}\n\nWrite a TrueFans RADIO segment for a DJ to read on air: about 60 seconds "
                       "spoken, warm and conversational. Introduce the artist, give two or three facts from the story, then "
                       f"tell listeners where to support them ({support or 'the link in the story'}) and that the full story is at {url}.")
    if made:
        return made, True
    lines = sentences(story_text(item))[:3] or [item["summary_short"]]
    artist = item["artist_names"] or item["title"]
    return "\n\n".join(filter(None, [
        "About a minute. For the DJ to read as it is or put in their own words.",
        f"INTRO: Here's an artist we featured in DISPATCH this week: {artist}.",
        " ".join(lines),
        f"OUTRO: You can support {artist} directly at {support}." if support else f"OUTRO: Look up {artist} and back them where you can.",
        f"The full story is on the DISPATCH website: {url}",
    ])), False


def podcast_notes(config, item: dict) -> tuple[str, bool]:
    url = story_url(config, item, "backstory")
    links = [f"{k.title()}: {v}" for k, v in item["links"].items() if v]
    made = _ai(config, f"{_story_for_prompt(item)}\n\nWrite episode notes for TrueFans BACKSTORY, a podcast built on this featured "
                       "artist story: a one-line episode title, a three-sentence summary, five talking points for the host, and "
                       "three questions the host could ask the artist. Plain text.", 1500)
    body = made
    if not made:
        heads = re.findall(r"^#{2,3}\s*(.+)$", item["body"] or "", flags=re.M)
        points = [h for h in heads if not re.match(r"sources?$", h.strip(), re.I)] or sentences(story_text(item))[:5]
        body = "\n".join([f"EPISODE: {item['artist_names'] or item['title']}: {item['title']}", "",
                          "SUMMARY:", item["summary_short"] or (sentences(story_text(item))[:1] or [""])[0], "",
                          "TALKING POINTS (from the story's own sections):", *[f"- {p}" for p in points[:6]]])
    tail = ["", "LINKS:", *[f"- {x}" for x in links], f"- The story: {url}", "", "SOURCES:", *[f"- {s}" for s in source_lines(item)]]
    return body + "\n" + "\n".join(tail), bool(made)


# ---- quote cards ----

_QUOTE = re.compile(r"[\"“]([^\"“”]{20,260}?)[\"”]")
_SPEECH = r"(?:said|says|told|tells|explains|explained|wrote|writes|recalls|recalled|put it)"
_NAME = r"[A-Z][\w'.-]+(?:\s+[A-Z][\w'.-]+){1,3}"


def _speaker(before: str, after: str) -> str:
    """Who said a quote, only when the sentence around it says so. Otherwise ''."""
    last = re.split(r"(?<=[.!?])\s+", before.strip())[-1] if before.strip() else ""
    if last.endswith(":") or re.search(rf"\b{_SPEECH}\b", last):
        names = re.findall(_NAME, last)
        if names:
            return names[-1].rstrip(".")
        single = re.match(rf"([A-Z][\w'.-]+)\s+{_SPEECH}\b", last)
        if single:
            return single[1].rstrip(".")
    m = re.match(rf"\W*,?\s*({_NAME}|[A-Z][\w'.-]+)\s+{_SPEECH}\b", after) or re.match(rf"\W*,?\s*{_SPEECH}\s+({_NAME})", after)
    return m[1].rstrip(".") if m else ""


def quotes(item: dict) -> list[dict]:
    """Exact quotes in the story, with who said them when the sentence says so."""
    out = []
    for para in story_text(item).split("\n"):
        for m in _QUOTE.finditer(para):
            q = m.group(1).strip()
            who = _speaker(para[:m.start()], para[m.end():m.end() + 80])
            # A short quoted phrase with nobody saying it is usually a title or a tag, not a quote.
            if len(q.split()) >= 4 and (who or len(q.split()) >= 8):
                out.append({"quote": q, "speaker": who})
    return out


def card_attribution(item: dict, speaker: str) -> str:
    src = item["source_name"] or (item["source_url"].split("/")[2] if item["source_url"].startswith("http") else "")
    bits = [speaker] if speaker else []
    bits.append(f"source: {src}" if src else "from DISPATCH")
    return ", ".join(bits)


def card_svg(output: dict) -> str:
    """A text-only card, 1080 by 1350. No pictures of anyone."""
    from html import escape
    words, lines, line = output["body"].split(), [], ""
    width = 26 if len(output["body"]) < 140 else 32
    for w in words:
        if len(line) + len(w) + 1 > width and line:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    lines.append(line)
    size = 64 if width == 26 else 52
    top = 300
    text = "".join(f'<tspan x="96" y="{top + n * int(size * 1.25)}">{escape(("“" if n == 0 else "") + ln + ("”" if n == len(lines) - 1 else ""))}</tspan>'
                   for n, ln in enumerate(lines))
    y = top + len(lines) * int(size * 1.25) + 60
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1350" viewBox="0 0 1080 1350">'
            f'<rect width="1080" height="1350" fill="#15140F"/><rect y="0" width="1080" height="18" fill="#E3B23C"/>'
            f'<text x="96" y="170" font-family="Arial Narrow, Impact, sans-serif" font-weight="800" font-size="54" fill="#E3B23C">TrueFans DISPATCH</text>'
            f'<text font-family="Georgia, serif" font-size="{size}" fill="#F1F0EC">{text}</text>'
            f'<text x="96" y="{y}" font-family="Helvetica, Arial, sans-serif" font-size="34" fill="#BFE8D2">{escape("— " + output["attribution"])}</text>'
            f'<text x="96" y="1270" font-family="Helvetica, Arial, sans-serif" font-size="30" fill="#A6A396">{escape(output["title"][:70])}</text></svg>')


# ---- saving ----

def save(repo, *, kind: str, title: str, body: str, issue_id: int = 0, item_id: int = 0, item_ids: str = "", period: str = "",
         attribution: str = "", ai: bool = False, check: tuple[str, list] = ("", []), checks: Optional[dict] = None) -> int:
    payload = json.dumps(checks if checks is not None else {"notes": check[1]})
    return run(repo, "INSERT INTO reuse_outputs (kind, issue_id, item_id, item_ids, period, title, body, attribution, ai_assisted, "
                     "check_status, checks_json, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?)",
               (kind, issue_id, item_id, item_ids, period, title[:200], body, attribution[:300], int(ai), check[0], payload, stamp(), stamp())) or 0


def get(repo, output_id: int) -> Optional[dict]:
    o = one(repo, "SELECT * FROM reuse_outputs WHERE id = ?", (output_id,))
    if o:
        o["checks"] = json.loads(o["checks_json"] or "{}")
    return o


def issue_items(repo, issue: dict) -> tuple[Optional[dict], Optional[dict]]:
    """(lead story, featured artist story) for an issue."""
    from weeklyamp.network import sending
    picks = [p for p in sending.candidates(repo, issue) if usable(p)]
    lead = next((p for p in picks if p["id"] == issue["lead_item_id"]), None) or next((p for p in picks if p["type"] == "story"), None)
    featured = next((p for p in picks if is_feature(p)), None)
    return lead, featured


def make_issue_pack(repo, config, issue: dict, *, podcast: bool = False) -> list[int]:
    """Everything an issue's lead story and featured artist give, as drafts.
    Running it again adds fresh drafts; nothing is overwritten."""
    lead, featured = issue_items(repo, issue)
    made = []
    for item, angle in ((lead, "story"), (featured, "featured artist")):
        if not item or (angle == "featured artist" and lead and featured and lead["id"] == featured["id"] and made):
            continue
        text, ai = video_script(config, item, angle)
        made.append(save(repo, kind="video_script", title=f"Video: {item['title']}", body=text, issue_id=issue["id"], item_id=item["id"],
                         ai=ai, check=check_short(text, item)))
    seen = set()
    for item in (lead, featured):
        if not item or item["id"] in seen:
            continue
        seen.add(item["id"])
        for q in quotes(item)[:3]:
            made.append(save(repo, kind="quote_card", title=item["title"], body=q["quote"], issue_id=issue["id"], item_id=item["id"],
                             attribution=card_attribution(item, q["speaker"]), check=check_short(f"“{q['quote']}”", item)))
    if featured:
        text, ai = radio_segment(config, featured)
        made.append(save(repo, kind="radio", title=f"RADIO: {featured['artist_names']}", body=text, issue_id=issue["id"], item_id=featured["id"],
                         ai=ai, check=check_short(text, featured)))
        if podcast:
            text, ai = podcast_notes(config, featured)
            made.append(save(repo, kind="podcast", title=f"BACKSTORY: {featured['artist_names']}", body=text, issue_id=issue["id"],
                             item_id=featured["id"], ai=ai, check=("unchecked", ["Run the accuracy check before approving."])))
    return made


# ---- collections and the book ----

def quarter_bounds(label: str) -> Optional[tuple[str, str]]:
    m = re.fullmatch(r"(\d{4})-Q([1-4])", label or "")
    if not m:
        return None
    y, q = int(m[1]), int(m[2])
    start = date(y, 3 * q - 2, 1)
    end = date(y + (q == 4), 1 if q == 4 else 3 * q + 1, 1)
    return start.isoformat(), end.isoformat()


def evergreen_in(repo, start: str, end: str) -> list[dict]:
    return [pool.hydrate(r) for r in rows(repo, "SELECT * FROM pool_items WHERE type = 'story' AND evergreen = 1 AND created_at >= ? AND created_at < ? "
                                                "ORDER BY created_at, id", (start, end))]


def stories_in_year(repo, year: int) -> list[dict]:
    """The year's stories, with how many readers clicked each, most first: a starting point for 'best'."""
    found = [pool.hydrate(r) for r in rows(repo, "SELECT * FROM pool_items WHERE type = 'story' AND created_at >= ? AND created_at < ? ORDER BY id",
                                           (f"{year}-01-01", f"{year + 1}-01-01"))]
    clicks = {r["item_id"]: r["n"] for r in rows(repo, "SELECT item_id, COUNT(DISTINCT subscriber_id) AS n FROM network_events "
                                                       "WHERE event = 'clicked' AND created_at >= ? AND created_at < ? GROUP BY item_id",
                                                 (f"{year}-01-01", f"{year + 1}-01-01"))}
    for f in found:
        f["clicks"] = clicks.get(f["id"], 0)
    return sorted(found, key=lambda f: (-f["clicks"], f["id"]))


def build_collection(repo, config, *, kind: str, period: str, title: str, item_ids: list[int], refetch: bool = True) -> tuple[int, str]:
    """A quarterly collection (kind 'collection') or the yearly book (kind 'book').

    Each story is checked again. A book leaves out any artist feature without
    the artist's okay, and says so."""
    if kind not in ("collection", "book"):
        return 0, "Unknown kind."
    if not title.strip():
        return 0, "Give it a title."
    items = [i for i in (get_item(repo, n) for n in dict.fromkeys(item_ids)) if i]
    if not items:
        return 0, "Pick at least one story."
    checks: dict = {"stories": {}}
    for item in items:
        entry = {"title": item["title"]}
        if not usable(item):
            entry |= {"status": "left out", "notes": ["Not DISPATCH's to reuse: it needs rights, approval and to be free to read."]}
        elif kind == "book" and (missing := missing_okays(repo, item, "books")):
            entry |= {"status": "left out", "notes": [f"No okay on file from {', '.join(missing)} for books."]}
        else:
            entry |= recheck(repo, config, item, refetch=refetch)
        checks["stories"][str(item["id"])] = entry
    status = overall(checks)
    new = save(repo, kind=kind, title=title.strip(), body="", period=period, item_ids=",".join(str(i["id"]) for i in items),
               check=(status, []), checks=checks)
    return new, ""


def overall(checks: dict) -> str:
    states = [s["status"] for s in checks.get("stories", {}).values()]
    if not any(s in ("passed", "confirmed") for s in states):
        return "blocked"
    return "blocked" if "blocked" in states else "passed"


def confirm_story(repo, output_id: int, item_id: int, *, by: str, how: str) -> str:
    """A person confirms a story's facts by hand, and says how."""
    o = get(repo, output_id)
    if not o or str(item_id) not in o["checks"].get("stories", {}):
        return "No such story in this collection."
    if not (by.strip() and how.strip()):
        return "Say who checked it and how."
    entry = o["checks"]["stories"][str(item_id)]
    if entry["status"] == "left out":
        return "This story is left out for a reason a check can't fix."
    entry |= {"status": "confirmed", "notes": entry.get("notes", []) + [f"Confirmed by hand by {by.strip()[:80]}: {how.strip()[:300]}"]}
    _update_checks(repo, o["id"], o["checks"])
    return ""


def recheck_output(repo, config, output_id: int, *, refetch: bool = True) -> str:
    """Run the checks again. In a collection or book, every story is looked at
    again, including whether it may still be used; hand confirmations stand."""
    o = get(repo, output_id)
    if not o:
        return "Not found."
    if o["kind"] in ("collection", "book"):
        stories = o["checks"].setdefault("stories", {})
        for sid in list(stories):
            item, entry = get_item(repo, int(sid)), stories[sid]
            if not item or not usable(item):
                stories[sid] = {"title": item["title"] if item else "(gone)", "status": "left out",
                                "notes": ["The story isn't available to reuse any more."]}
            elif o["kind"] == "book" and (missing := missing_okays(repo, item, "books")):
                stories[sid] = {"title": item["title"], "status": "left out", "notes": [f"No okay on file from {', '.join(missing)} for books."]}
            elif entry.get("status") != "confirmed":
                stories[sid] = {"title": item["title"], **recheck(repo, config, item, refetch=refetch)}
        _update_checks(repo, o["id"], o["checks"])
        return ""
    item = get_item(repo, o["item_id"])
    if not item:
        return "Its story is gone."
    status, notes = check_short(o["body"], item)
    if o["kind"] in LONG_LIVED:
        r = recheck(repo, config, item, refetch=refetch)
        status, notes = ("blocked" if "blocked" in (r["status"], status) else "passed"), notes + r["notes"]
    run(repo, "UPDATE reuse_outputs SET check_status = ?, checks_json = ?, updated_at = ? WHERE id = ?",
        (status, json.dumps({"notes": notes}), stamp(), o["id"]))
    return ""


def _update_checks(repo, output_id: int, checks: dict) -> None:
    run(repo, "UPDATE reuse_outputs SET checks_json = ?, check_status = ?, updated_at = ? WHERE id = ?",
        (json.dumps(checks), overall(checks), stamp(), output_id))


def edit(repo, config, output_id: int, *, body: str, attribution: str = "") -> str:
    """Change the words. The check runs again on the new words."""
    o = get(repo, output_id)
    if not o or o["kind"] in ("collection", "book"):
        return "Collections are made from their stories; edit the stories."
    if o["status"] == "approved":
        return "It's approved. Take it back to draft to change it."
    if o["kind"] == "quote_card":
        item = get_item(repo, o["item_id"])
        if not item or body.strip() not in [q["quote"] for q in quotes(item)]:
            return "A quote card has to be an exact quote from the story."
    run(repo, "UPDATE reuse_outputs SET body = ?, attribution = ?, check_status = 'unchecked', updated_at = ? WHERE id = ?",
        (body.strip(), (attribution or o["attribution"]).strip()[:300], stamp(), output_id))
    return recheck_output(repo, config, output_id, refetch=False) if o["kind"] not in LONG_LIVED else ""


def approve(repo, output_id: int, by: str) -> str:
    o = get(repo, output_id)
    if not o:
        return "Not found."
    if o["check_status"] != "passed":
        return "It hasn't passed the accuracy check. Fix what it found, confirm by hand, or re-check it."
    if o["kind"] == "book":
        for sid, entry in o["checks"].get("stories", {}).items():
            item = get_item(repo, int(sid))
            if entry["status"] in ("passed", "confirmed") and item and missing_okays(repo, item, "books"):
                return f"{item['artist_names']} withdrew their okay. Re-check the book."
    if not by.strip():
        return "Say who approved it."
    run(repo, "UPDATE reuse_outputs SET status = 'approved', approved_by = ?, updated_at = ? WHERE id = ?", (by.strip()[:80], stamp(), output_id))
    return ""


def unapprove(repo, output_id: int) -> None:
    run(repo, "UPDATE reuse_outputs SET status = 'draft', approved_by = '', updated_at = ? WHERE id = ?", (stamp(), output_id))


def collection_stories(repo, o: dict) -> list[dict]:
    """The stories a collection prints: only those that passed or were confirmed."""
    out = []
    for sid in (o["item_ids"] or "").split(","):
        entry = o["checks"].get("stories", {}).get(sid)
        item = get_item(repo, int(sid)) if sid.isdigit() else None
        if item and entry and entry["status"] in ("passed", "confirmed") and usable(item):
            if o["kind"] == "book" and missing_okays(repo, item, "books"):
                continue                                   # an okay withdrawn after the check still counts
            out.append(item)
    return out


def recent(repo, limit: int = 80) -> list[dict]:
    found = rows(repo, f"SELECT * FROM reuse_outputs ORDER BY id DESC LIMIT {int(limit)}")
    for o in found:
        o["checks"] = json.loads(o["checks_json"] or "{}")
    return found
