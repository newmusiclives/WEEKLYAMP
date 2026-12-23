"""One email template for every edition and every artist or venue letter."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Optional

from markupsafe import Markup, escape

from weeklyamp.network import cadence
from weeklyamp.network.editions import EDITIONS, one, rows
from weeklyamp.network.mixer import Pick, Send, is_local


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]


def _inline(text: str, strong: str = "b", em: str = "i") -> Markup:
    """**bold**, *italic* and [words](https://link), everything else escaped."""
    out = str(escape(text))
    out = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", r'<a href="\2" rel="noopener" style="color:#17624A;">\1</a>', out)
    out = re.sub(r"\*\*(\S(?:[^*\n]*[^*\s])?)\*\*", rf"<{strong}>\1</{strong}>", out)
    out = re.sub(r"(?<![*\w])\*(\S(?:[^*\n]*[^*\s])?)\*(?![*\w])", rf"<{em}>\1</{em}>", out)
    return Markup(out.replace("\n", "<br>"))


def blocks(text: str) -> list[dict]:
    """A story body as blocks: 'p', 'h' (## Heading), 'quote' (> words, then
    > — who), 'big' (***a line to stop on***), 'list' (- or 1.) and
    'sources' (the list under ## Sources). Plain paragraphs need no marks."""
    out: list[dict] = []
    sources = False
    for part in _paragraphs(text):
        lines = [x.strip() for x in part.split("\n") if x.strip()]
        if lines[0].startswith("## "):
            title = lines.pop(0)[3:]
            sources = title.lower() == "sources"
            out.append({"kind": "label" if sources else "h", "html": _inline(title)})
            if not lines:
                continue
        numbered = all(re.match(r"\d+\. ", x) for x in lines)
        if numbered or all(x.startswith("- ") for x in lines):
            items = [_inline(x.split(" ", 1)[1]) for x in lines]
            if out and out[-1]["kind"] == "list" and out[-1]["numbered"] == numbered and not sources:
                out[-1]["items"] += items             # a blank line between items doesn't restart the list
            else:
                out.append({"kind": "sources" if sources else "list", "numbered": numbered, "items": items,
                            "start": int(lines[0].split(".")[0]) if numbered else 1})
        elif all(x.startswith(">") for x in lines):
            said = [x[1:].strip() for x in lines]
            who = said.pop()[1:].strip() if len(said) > 1 and said[-1].startswith("—") else ""
            out.append({"kind": "quote", "html": _inline("\n".join(said)), "who": _inline(who)})
        elif len(lines) == 1 and re.fullmatch(r"\*\*\*[^*]+\*\*\*", lines[0]):
            out.append({"kind": "big", "html": _inline(lines[0][3:-3])})
        else:
            out.append({"kind": "p", "html": _inline("\n".join(lines))})
    return out


def plain(text: str) -> str:
    """A story body for the text version of an email."""
    text = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", r"\1 (\2)", text or "")
    text = re.sub(r"(?m)^(## |> ?)", "", text)
    return re.sub(r"\*{1,3}(\S(?:[^*\n]*[^*\s])?)\*{1,3}", r"\1", text).strip()


def _reading(text: str) -> int:
    """Words a reader reads: not the source list, not the web addresses."""
    return len(re.sub(r"\(https?://\S+\)", "", re.split(r"(?m)^## Sources", text or "")[0]).split())


def _when(item: dict) -> str:
    if not item["event_start"]:
        return ""
    t = datetime.fromisoformat(item["event_start"])
    clock = t.strftime("%I:%M%p").lstrip("0").replace(":00", "").lower()
    return f"{t.strftime('%a, %b')} {t.day}, {clock}"


def long_date(d) -> str:
    return f"{d.strftime('%A, %B')} {d.day}, {d.year}"


def _take(left: list[Pick], test, n: int = 99) -> list[Pick]:
    got = [p for p in left if test(p)][:n]
    for p in got:
        left.remove(p)
    return got


def sections(edition: str, picks: list[Pick], reader: dict, lead_id: int = 0, city_name: str = "", beat: str = "",
             beats: bool = False) -> list[dict]:
    """Sort a send's items into its edition's fixed sections. Empty ones are dropped.
    With the cadence on, the three formats get their own: Deep Cut and Story first, the Replay last."""
    if cadence.is_short(beat):
        b = cadence.BEATS[beat]
        return [{"title": b.name, "picks": list(picks), "style": "card", "full": True}] if picks else []
    if beats and edition in cadence.SPLITTABLE:
        if beat == cadence.DEEP and edition in ("magazine", "gd-town", "gd-business") and lead_id not in {p.item["id"] for p in picks}:
            lead_id = next((p.item["id"] for p in picks if p.item.get("beat") == cadence.DEEP), lead_id)     # three a week: the Deep Cut leads
        mine = {b: [p for p in picks if p.item.get("beat") == b and p.item["id"] != lead_id] for b in cadence.BEATS}
        tagged = [p for got in mine.values() for p in got]
        out = sections(edition, [p for p in picks if p not in tagged], reader, lead_id, city_name)
        made = {b: [{"title": cadence.BEATS[b].name, "picks": got, "style": "card", "full": b != cadence.REPLAY}] if got else []
                for b, got in mine.items()}
        at = 1 if out and out[0]["style"] == "lead" else 0      # after the lead story, which stays on top
        return [*out[:at], *made["deep"], *made["story"], *out[at:], *made["replay"]]
    left = list(picks)
    out: list[dict] = []
    # This Weekend is a quick look, so only its shows and its one artist print in full.
    whole = edition != "fan"

    def add(title: str, got: list[Pick], style: str = "card", full: bool = whole) -> None:
        if got:
            # Shows read in date order, after any stories.
            got = sorted(got, key=lambda p: p.item["event_start"] or "") if edition != "artist" else got
            out.append({"title": title, "picks": got, "style": style, "full": full and style != "line"})

    kind = lambda *t: (lambda p: p.item["type"] in t)     # noqa: E731
    here = city_name or "town"
    if edition == "gd-town":
        lead = _take(left, lambda p: p.item["id"] == lead_id, 1) or _take(left, kind("story"), 1)
        add("", lead, "lead")
        add(f"Around {here}", _take(left, lambda p: p.item["type"] == "story" and is_local(p.item, reader["city"])))
        add("Local deals", _take(left, kind("offer")))
        add("Live music nearby", _take(left, kind("show")), "line")
        add("Worth knowing", left)
        return out
    if edition == "gd-business":
        lead = _take(left, lambda p: p.item["id"] == lead_id, 1) or _take(left, kind("story"), 1)
        add("", lead, "lead")
        add(f"In {city_name}" if city_name else "Near you", _take(left, lambda p: p.item["type"] in ("story", "venue news") and is_local(p.item, reader["city"])))
        add("One thing to do this week", _take(left, kind("action")), "action")
        add("Cross-promotion board", _take(left, kind("offer", "opportunity")))
        add("Music means business", _take(left, kind("show")), "line")
        add("The business this week", left)
        return out
    if edition == "artist":
        add("Five actions for this week", left, "action")
        return out
    if edition == "fan":
        shows = [p for p in left if p.item["type"] == "show"]
        add("Top shows this weekend", _take(left, lambda p: p in shows[:3]), full=True)
        add("One artist to discover", _take(left, lambda p: p.item["featured"] and p.item["artists"], 1) or _take(left, kind("release", "story"), 1), "feature", True)
        add("The rest of the weekend", _take(left, kind("show")), "line")
        add("Also worth your time", left)
        return out
    if edition == "industry":
        add("Who's drawing", _take(left, kind("show")))
        add("Who's booking", _take(left, kind("opportunity")))
        add("Who's breaking", _take(left, kind("release")))
        add("The business this week", left)
        return out
    if edition == "venue":
        add(f"In {city_name}" if city_name else "Near you", _take(left, lambda p: is_local(p.item, reader["city"])))
        add("The Door", _take(left, kind("story"), 1), "feature")
        add("Booking Desk", _take(left, kind("show", "release", "opportunity")))
        add("Packed House", left)
        return out
    # The Magazine
    lead = _take(left, lambda p: p.item["id"] == lead_id, 1) or _take(left, kind("story"), 1)
    add("", lead, "lead")
    add("Featured artist", _take(left, lambda p: p.item["featured"], 1), "feature")
    add("From your follows", _take(left, lambda p: any(r.startswith("follows the") for r in p.reasons)))
    if reader["city_live"]:
        add(f"In {city_name}", _take(left, lambda p: is_local(p.item, reader["city"])))
    add("New releases", _take(left, kind("release")))
    add("Shows coming up", _take(left, kind("show")), "line")
    add("More this week", left)
    return out


def blocks_for(repo, edition: str) -> tuple[list[dict], list[dict]]:
    """(questions to ask now, results to show). Built on the Trivia & Polls module."""
    want = EDITIONS[edition].blocks
    active = rows(repo, "SELECT * FROM trivia_polls WHERE status = 'active' AND edition_slug IN (?, '') "
                        "ORDER BY edition_slug DESC, id DESC", (edition,))
    # A quiz states a fact, so it needs the link that proves it. Older ones have none and wait for one.
    active = [p for p in active if p["question_type"] != "trivia" or "http" in (p["explanation"] or "")]
    chosen: list[dict] = []
    if want >= 2:                                     # one quiz, one poll
        for kind in ("trivia", "poll"):
            chosen += [p for p in active if p["question_type"] == kind][:1]
    else:
        chosen = active[:want]
    done = rows(repo, "SELECT * FROM trivia_polls WHERE status = 'closed' AND edition_slug = ? ORDER BY id DESC LIMIT 1", (edition,))
    for p in chosen + done:
        p["options"] = json.loads(p["options_json"] or "[]")
    for p in done:
        votes = {r["o"]: r["n"] for r in rows(repo, "SELECT selected_option_index AS o, COUNT(*) AS n FROM trivia_poll_votes "
                                                    "WHERE trivia_poll_id = ? GROUP BY selected_option_index", (p["id"],))}
        total = sum(votes.values())
        p["total"] = total
        p["bars"] = [{"text": o, "pct": round(100 * votes.get(i, 0) / total) if total else 0,
                      "right": i == p["correct_option_index"]} for i, o in enumerate(p["options"])]
    return chosen, [p for p in done if p["total"]]


def edition_first_of_month(slot) -> bool:
    return slot.edition in EDITIONS and slot.when.day <= 7


def render_send(repo, config, send: Send, reader: dict, *, issues: dict, ads: dict, settings: dict,
                token: str = "", flags: Optional[dict] = None, corrections: Optional[list[dict]] = None,
                referral: Optional[dict] = None, upgrade: bool = False) -> dict:
    """Returns {'subject', 'html', 'text', 'from_name', 'reply_to'}."""
    from jinja2 import Environment, FileSystemLoader
    from weeklyamp.delivery.templates import _get_template_dir

    flags = flags or {}
    site = config.site_domain.rstrip("/")
    personal = reader.get("unsubscribe_token") or ""
    city = one(repo, "SELECT * FROM city_records WHERE slug = ?", (reader["city"],)) if reader["city"] else None
    city_name = city["name"] if city else ""

    def link(item: dict, kind: str) -> str:
        url = item["links"].get(kind) or (item["source_url"] if kind == "read" else "") or \
            (item["template_link"] if kind == "template" else "")
        if kind == "read":
            url = f"{site}/read/story/{item['id']}"
        if not url:
            return ""
        return f"{site}/d/c/{token}/{item['id']}/{kind}" if token else url

    def ad_link(ad: dict) -> str:
        url = ad["link"] if ad["link"].startswith("http") else site + ad["link"]
        return f"{site}/d/s/{token}/{ad['id']}" if token and ad["id"] else url

    parts, first = [], send.parts[0][0]
    questions, results = [], []
    for slot, picks in send.parts:
        if slot.letter:
            parts.append({"letter": slot.letter, "name": slot.letter["name"],
                          "sections": [{"title": "", "picks": picks, "style": "card", "full": True}]})
            if slot.letter.get("question") and slot.letter["kind"] == "artist":
                parts[-1]["question"] = slot.letter["question"]
            continue
        issue = issues.get((slot.edition, slot.key.split(":")[1])) or {}
        parts.append({"edition": EDITIONS[slot.edition], "name": EDITIONS[slot.edition].name, "issue": issue,
                      "sections": sections(slot.edition, picks, reader, issue.get("lead_item_id", 0), city_name,
                                           slot.beat, cadence.on(settings))})
        if flags.get("interactive_blocks") and not cadence.is_short(slot.beat):
            q, r = blocks_for(repo, slot.edition)
            questions += [x for x in q if x["id"] not in {y["id"] for y in questions}]
            results += r

    suggest = []
    if token and not first.letter and not reader["follows"]["artist"]:
        # A reader who follows nobody gets three artists to start with.
        found: dict = {}
        for r in rows(repo, "SELECT artist_ids, artist_names FROM pool_items WHERE status IN ('approved', 'live') AND artist_ids != '' "
                            "AND (city = '' OR city = ?) ORDER BY featured DESC, id DESC LIMIT 30", (reader["city"],)):
            found.setdefault(r["artist_ids"].split(",")[0], r["artist_names"].split(",")[0].strip())
        suggest = [{"name": n, "url": f"{site}/d/f/{token}/{a}"} for a, n in list(found.items())[:3]]
    another = None
    if token and edition_first_of_month(first):
        nxt = {"magazine": "fan", "fan": "magazine", "artist": "industry", "industry": "venue", "venue": "industry",
               # the General DISPATCH points town readers at the music, and owners at their town
               "gd-town": "fan" if reader["city_live"] else "gd-business", "gd-business": "gd-town"}.get(first.edition, "")
        if nxt and nxt not in reader["editions"] and (EDITIONS[nxt].per_city is False or reader["city_live"]):
            another = EDITIONS[nxt]

    letter = first.letter
    edition = EDITIONS.get(first.edition)
    issue = parts[0].get("issue") or {}
    lead = send.picks()[0].item if send.picks() else None
    for part in parts:
        for sec in part["sections"]:
            if sec["style"] == "lead":
                lead = sec["picks"][0].item
    words = sum(_reading(p.item["body"] if s["full"] and p.item["body"] and not p.teaser else p.item["summary_short"])
                for part in parts for s in part["sections"] for p in s["picks"])
    subject = (issue.get("subject") or (lead["title"] if lead else "")
               or f"{parts[0]['name']}: {long_date(send.when)}")
    if letter:
        subject = lead["title"] if lead else f"News from {letter['name']}"
    # Quiz, middle sponsor, last issue's answers, poll and a note from TrueFans sit between
    # the stories, one after each, in this order. What doesn't fit goes after the last story.
    from weeklyamp.network.sponsors import FROM_TRUEFANS, FROM_TRUEFANS_GENERAL
    general = bool(edition and edition.brand == "general")
    quiz = [q for q in questions if q["question_type"] == "trivia"][:1]
    breaks = [{"kind": "question", "q": q} for q in quiz]
    if ads.get("mid"):
        breaks.append({"kind": "ad", "ad": ads["mid"]})
    breaks += [{"kind": "result", "r": r} for r in results]
    breaks += [{"kind": "question", "q": q} for q in questions if q not in quiz]
    if ads:
        breaks.append({"kind": "ad", "ad": {**(FROM_TRUEFANS_GENERAL if general else FROM_TRUEFANS), "id": 0, "sponsor_name": "", "image_url": "", "label": "From TrueFans"}})
    # The players: a card here, the real thing on the web page. A letter belongs to its owner, so it has none.
    play = {}
    if flags.get("network_players") and issue.get("id") and not letter and not cadence.is_short(first.beat):
        from weeklyamp.network import players
        play = players.for_issue(repo, issue, [p.item for p in send.picks()], reader["city"])
        base = "general/issue" if general else "read/issue"
        play["url"] = f"{site}/{base}/{first.edition}/{issue['issue_date']}" + (f"?city={reader['city']}" if reader["city"] else "") + "#listen"
        if play["tracks"]:
            breaks.insert(0, {"kind": "tracks"})
        if play["station"]:
            breaks.insert(min(len(breaks), 3), {"kind": "station"})
    # Music editions open with the editor's note and an "In this issue" list, and
    # close with the editor's P.S. Letters and the General DISPATCH keep their own shape.
    music = bool(edition and edition.brand == "music" and not letter)
    toc: list[dict] = []
    if music and not (cadence.is_short(first.beat) and len(parts) == 1):      # one short piece needs no contents list
        issue_parts = [x for x in parts if x.get("edition")]
        for part in issue_parts:
            for sec in part["sections"]:
                if not sec["picks"]:
                    continue
                title = sec["title"] or ("Lead story" if sec["style"] == "lead" else part["name"])
                if len(issue_parts) > 1 and part is not issue_parts[0]:
                    title = f"{part['name']}: {title}"
                toc.append({"title": title, "line": sec["style"] == "line", "count": len(sec["picks"]),
                            "items": [{"id": p.item["id"], "title": p.item["title"]} for p in sec["picks"]]})
        heard = [{"id": "tracks", "title": f"{t['artist_name']}: {t['title']}"} for t in play.get("tracks", [])]
        if play.get("station"):
            heard.append({"id": "station", "title": f"{play['station']['name']}, on TrueFans RADIO"})
        if heard:
            toc.append({"title": "Listen", "line": False, "count": len(heard), "items": heard})
    ps = (issue.get("ps") or "").strip() if music else ""
    # The P.S. is always the editor's, whoever approved the issue. The drawn signature is Paul's, so it only goes under his name.
    ps_by = (settings.get("editor_name") or "").strip() if ps else ""
    ps_sig = config.amp.signature_url if ps_by == "Paul Saunders" else ""
    note_title = f"A note from {((settings.get('editor_name') or '').split() or ['the editor'])[0]}" if music else ""
    ctx = dict(
        step=cadence.next_step(issue, settings) if not letter else None,
        play=play, note_title=note_title, toc=toc, ps=ps, ps_by=ps_by, ps_sig=ps_sig,
        breaks=breaks, brand_name="General DISPATCH" if general else "TrueFans DISPATCH",
        subject=subject, parts=parts, letter=letter, edition=edition, issue=issue, lead=lead, reader=reader,
        when=long_date(send.when), minutes=max(1, round(words / 176)), ads=ads, questions=questions, results=results,
        folded=send.folded, corrections=corrections or [], site=site, token=token, city_name=city_name, city=city,
        link=link, ad_link=ad_link, show_when=_when, paragraphs=_paragraphs, blocks=blocks, plain=plain, referral=referral, upgrade=upgrade,
        suggest=suggest, another=another,
        accent=(letter["color"] if letter else edition.color), editor=issue.get("signed_by") or "",
        made_for=(reader.get("venue_name") or "" if any(x.get("edition") and x["edition"].slug == "venue" for x in parts) else ""),
        masthead=(city["masthead"] if city and first.edition == "fan" else ""),
        unsubscribe=f"{site}/unsubscribe?token={personal}", preferences=f"{site}/d/me/{personal}",
        postal=config.newsletter.postal_address,
        less=(lambda i: f"{site}/d/less/{token}/{i['id']}") if token else (lambda i: ""),
        answer=(lambda q, n: f"{site}/d/a/{token}/{q['id']}/{n}") if token else (lambda q, n: "#"),
    )
    from weeklyamp.network.perks import for_send
    ctx["perks"] = for_send(repo, send, reader, flags, site=site)
    env = Environment(loader=FileSystemLoader(str(_get_template_dir())), autoescape=True)
    html = env.get_template("general_email.html.j2" if general else "network_email.html.j2").render(**ctx)
    text = env.get_template("network_email.txt.j2").render(**ctx)
    return {"subject": subject, "html": html, "text": re.sub(r"\n{3,}", "\n\n", text).strip(),
            "from_name": f"{letter['name']} via DISPATCH" if letter else ("General DISPATCH" if general else "TrueFans DISPATCH"),
            "reply_to": letter["reply_to"] if letter else "", "players": play}
