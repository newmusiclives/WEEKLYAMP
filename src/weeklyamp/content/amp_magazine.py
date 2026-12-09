"""The TrueFans AMP, Magazine edition, produced by DISPATCH.

The AMP (newmusiclives.beehiiv.com) has run weekly since July 2023 in one
stable shape. This module writes a new issue in that shape, in Paul's
voice, and hands it to a human for approval before anything is sent.

The issue
---------
Since autumn 2026 every Magazine issue has been: tagline, an opening
quote, "In This Issue", then six pieces tied to one weekly theme
(e.g. "Appreciation"):

    TrueFans Recommends   one talk / book / film / podcast worth the time
    Your BIZ              a practical business-building experiment
    In Partnership with   a partner block, shipped verbatim (no AI)
    Greatest Music Artists of All Time   an artist profile
    TrueFans Feature      one recent episode or video from an educator
    P.S. from PS          Paul's personal reflection

Each piece opens with a bold-italic teaser that runs *before* its header,
which is how the AMP hands one section to the next.

How an issue is made
--------------------
1. **Plan** (web search): pick the theme and a subject plus real source
   URLs for each section, avoiding everything the archive already covered
   (``amp_style_pack.json``, built by ``scripts/build_amp_style_pack.py``).
2. **Write** each section (web fetch): the model reads its sources, then
   writes. Every fetched page is kept as *evidence*.
3. **Check** each section two ways. Mechanical checks need no model: every
   link must come from the research, every quoted line must appear
   verbatim in a fetched page, banned phrases and the old 80/20 split are
   caught. Then a separate fact-check call compares every name, date,
   number and claim with the evidence. Both produce *flags*; nothing is
   blocked, but the review desk shows them all before approval.
4. **Render** twice: an AMP-styled email for a DISPATCH send, and a plain
   body for a Beehiiv draft. Which delivery path wins is Paul's call after
   testing both (see ``weeklyamp.delivery.beehiiv``).

No fabrication: the AMP is heavily sourced, so this is the risk that
matters. The prompts forbid unsourced facts and quotes, and the checks
above exist because prompts alone don't guarantee it.
"""

from __future__ import annotations

import difflib
import html as _html
import json
import logging
import re
import threading
import unicodedata
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from weeklyamp.core.models import AppConfig
from weeklyamp.db.repository import Repository

logger = logging.getLogger(__name__)

STYLE_PACK_PATH = Path(__file__).with_name("amp_style_pack.json")

SECTION_ORDER = ["recommends", "your_biz", "partner", "greatest", "feature", "ps"]
AI_SECTIONS = ["recommends", "your_biz", "greatest", "feature", "ps"]
SECTION_NAMES = {
    "recommends": "TrueFans Recommends",
    "your_biz": "Your BIZ",
    "partner": "In Partnership with",
    "greatest": "Greatest Music Artists of All Time",
    "feature": "TrueFans Feature",
    "ps": "P.S. from PS",
}

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

# Words per printed page and per minute, fitted to the archive: issue 171
# was 4,766 words, "18 pages (about 27ish minutes to read)".
_WORDS_PER_PAGE = 265
_WORDS_PER_MINUTE = 176

# Phrases Paul's voice file bans, plus AI tells. Matched case-insensitively
# on word boundaries; each hit is a medium flag, not a block.
BANNED_PHRASES = [
    "game-changer", "game changer", "unlock", "unleash", "skyrocket", "level up",
    "crush it", "secret sauce", "10x", "passive income", "fast-paced world",
    "let's dive in", "dive in", "delve", "elevate", "empower", "rockstar", "guru",
    "limited time only", "act now", "don't miss out", "the music industry is broken",
]

# Per-section brief. Word ranges come from the last three months of issues.
SECTION_SPECS: dict[str, dict] = {
    "recommends": {
        "words": (420, 700),
        "brief": (
            "One resource worth a Music Artist's time this week: a talk, film, "
            "documentary, book, podcast episode, video or website. Tie it to the theme. "
            "Shape: open with a question that makes the reader curious; say exactly what "
            "it is and who made it (only details your sources confirm); what to watch or "
            "listen for; the lesson for a Music Artist; a plain call to watch, read or "
            "listen. Put the link on its own line in the form "
            "'• Tap here to watch [Name of the thing](url)', using a URL you fetched."
        ),
    },
    "your_biz": {
        "words": (650, 1050),
        "brief": (
            "A practical business-building piece on the theme. Name the mechanism and its "
            "consequence, then give a concrete 'TrueFans Business Building Experiment for "
            "this week' with numbered or bulleted steps the reader can do in the next "
            "seven days, with no money required. Use two to four bold mini-heads. Avoid "
            "statistics unless a fetched source states them, and then link it. End on one "
            "memorable bold-italic line, then the line 'New Music Lives™. ...' with a short "
            "closing phrase."
        ),
    },
    "greatest": {
        "words": (1100, 1650),
        "brief": (
            "A profile of one Music Artist who has NOT been covered before (see the "
            "covered list) and whose life or music speaks to the theme. Start with an "
            "italic line under the title giving their years (only if your sources give "
            "them) and a short tagline. Then: where they came from; what made their music "
            "matter; a list of four to seven signature songs as "
            "'• ***Song Title*** **(year)** — one line on why it matters' (years from your "
            "sources); a '**Some of Their Many Hits & Honors...**' list (only honours your "
            "sources confirm); a '**The <Name> Listening & Learning Experience.**' list of "
            "three or four links to real recordings, performances or documentaries you "
            "fetched or found in search; and '**The TrueFans Takeaway.**' on what a working "
            "Music Artist can learn. Include two or three short pull quotes about or by the "
            "artist, each copied word for word from a page you fetched. Also return an "
            "'opening_quote' for the top of the issue: something the artist said, word for "
            "word from a fetched page, that fits the theme."
        ),
        "opening_quote": True,
    },
    "feature": {
        "words": (650, 1050),
        "brief": (
            "Built on ONE specific, recent episode, video or article by a music-business "
            "or songwriting educator, ideally the current partner. Fetch its page (show "
            "notes or transcript) and report faithfully what THEY said, attributed by name. "
            "Then add a 'What's Possible Today?' mini-head taking the idea further for "
            "Music Artists, in Paul's voice. Quote them only with words that appear on the "
            "page you fetched. End with a link line "
            "'[Tap HERE to watch or listen to <title>.](url)'."
        ),
    },
    "ps": {
        "words": (320, 600),
        "brief": (
            "Paul's personal reflection on the theme, first person, as if talking to a "
            "Music Artist after a show. It may draw on Paul's confirmed true stories (given "
            "below) and on nothing else from his life: never invent an anecdote, a person, "
            "a date or a place. If a story would help and none fits, write the reflection "
            "without one. Close with one or two questions for the reader to sit with this "
            "week, then a line beginning 'New Music Lives.'. Do not sign it; the signature "
            "is added for you."
        ),
    },
}


SECTION_SPECS["ps"]["research"] = False

# ---------------------------------------------------------------------
# The Saturday issue (planned to replace POSTED)
# ---------------------------------------------------------------------
#
# Shorter and practical: Wednesday's magazine gives the idea, Saturday
# gives the working Music Artist something to do with it this weekend.
# Same voice, same truth rules, same shell; its own sections, title and
# numbering. "From the Group" is never written by the model: it's the
# editor's own picks from the New Music Lives Facebook group, pasted in.

SAT_ORDER = ["move", "script", "tool", "numbers", "checklist", "group"]
SAT_AI = ["move", "script", "tool", "numbers", "checklist"]
SECTION_NAMES.update({
    "move": "This Week's Move",
    "script": "The Script",
    "tool": "Tool Check",
    "numbers": "By the Numbers",
    "checklist": "Saturday Checklist",
    "group": "From the Group",
})
SECTION_SPECS.update({
    "move": {
        "words": (350, 650),
        "brief": (
            "ONE concrete task a working Music Artist can finish this weekend in under two hours, "
            "putting Wednesday's theme into practice. Say why it matters in two or three short "
            "paragraphs, then numbered steps, each one an action (a verb first), then a "
            "'**What Done Looks Like.**' mini-head with the finished result in one or two lines. "
            "No money required. No statistics unless a fetched source states them, linked."
        ),
    },
    "script": {
        "words": (180, 420),
        "brief": (
            "Words the reader can copy and use today, for the Move or the theme: a DM to a Fan, "
            "a thank-you email, a venue or curator pitch, a stage announcement, a mailing-list ask. "
            "One short line on when to use it, then the script itself with [square-bracket] blanks "
            "to fill in, then 'Make it yours:' with two or three bullets on adapting it. Plain, "
            "warm, human; nothing a Fan would recognise as a template."
        ),
        "research": False,
    },
    "tool": {
        "words": (250, 480),
        "brief": (
            "One free or low-cost tool, platform feature or setting a Music Artist can set up this "
            "weekend (for example a Spotify for Artists, Bandcamp, YouTube or mailing-list "
            "feature). Fetch its official page or help article first. Say what it does, who it's "
            "for, and how to set it up in numbered steps taken from that page; name the plan or "
            "price only if the page states it. End with the link: '[Tap here for <name>.](url)'. "
            "Never present an opinion as the maker's claim."
        ),
    },
    "numbers": {
        "words": (150, 350),
        "brief": (
            "One number that matters to a working Music Artist this week, from a named, fetched "
            "source published in the last year or two (a report, a platform's own figures, a "
            "survey). State the number exactly as the source does, with who published it and "
            "when, linked. Then what it means for the reader in practice, and one thing to do "
            "about it. If you cannot find a solid, sourced number, say so plainly instead."
        ),
    },
    "checklist": {
        "words": (70, 200),
        "brief": (
            "Five to seven bullets the reader can tick off this weekend, drawn from the Move, the "
            "Script and the Tool Check in this issue: each a short action starting with '• [ ] '. "
            "No new facts. Close with one bold-italic line to remember."
        ),
        "research": False,
    },
})
KINDS = {"magazine": (SECTION_ORDER, AI_SECTIONS), "saturday": (SAT_ORDER, SAT_AI)}


def issue_kind(issue: Optional[dict]) -> str:
    kind = ((issue or {}).get("kind") or "magazine").lower()
    return kind if kind in KINDS else "magazine"


def section_order(kind: str) -> list[str]:
    return KINDS.get(kind, KINDS["magazine"])[0]


def ai_sections(kind: str) -> list[str]:
    return KINDS.get(kind, KINDS["magazine"])[1]


# ---------------------------------------------------------------------
# Original articles: pieces a human team member writes for an issue.
# Stored in sections_json under "orig_<n>" with a label (its name in the
# contents), a byline and the section it follows. The AI never writes or
# rewrites them, and regenerating the issue keeps them.
# ---------------------------------------------------------------------

ORIGINAL_PREFIX = "orig_"


def is_original(key: str) -> bool:
    return key.startswith(ORIGINAL_PREFIX)


def section_label(key: str, sec: Optional[dict] = None) -> str:
    if is_original(key):
        return ((sec or {}).get("label") or "").strip() or "TrueFans Original"
    return SECTION_NAMES.get(key, key)


def originals(sections: dict) -> list[str]:
    """Original-article keys, oldest first."""
    keys = [k for k in sections if is_original(k)]
    return sorted(keys, key=lambda k: int(k[len(ORIGINAL_PREFIX):]) if k[len(ORIGINAL_PREFIX):].isdigit() else 0)


def default_after(kind: str) -> str:
    """Where a new original goes by default: just before the closing piece."""
    order = section_order(kind)
    return order[-2] if len(order) > 1 else order[0]


def display_order(kind: str, sections: dict) -> list[str]:
    """The issue's section order with any original articles slotted in."""
    order = list(section_order(kind))
    for key in originals(sections):
        after = (sections.get(key) or {}).get("after") or default_after(kind)
        if after not in order:
            after = default_after(kind)
        i = order.index(after) + 1
        # Several originals after the same section keep the order they were added.
        while i < len(order) and is_original(order[i]):
            i += 1
        order.insert(i, key)
    return order


def group_section(links_text: str) -> Optional[dict]:
    """'From the Group' from the editor's pasted lines: 'Title | url | note'
    (note optional), one per line. Bare URLs are kept as their own label."""
    items = []
    for line in (links_text or "").splitlines():
        parts = [p.strip() for p in line.split("|")]
        if not parts or not parts[0]:
            continue
        url = next((p for p in parts if re.match(r"https?://\S+$", p)), "")
        label = next((p for p in parts if p and p != url), "") or url
        note = next((p for p in parts[parts.index(label) + 1:] if p and p != url), "") if label in parts else ""
        if not url and not label:
            continue
        item = f"• [{label}]({url})" if url else f"• {label}"
        items.append(item + (f" — {note}" if note else ""))
    if not items:
        return None
    return {"title": "Worth Your Time from the New Music Lives Group", "teaser": [], "subtitle": "",
            "body": "Picked from the conversation in the group this week:\n\n" + "\n".join(items),
            "editor": True}


# ---------------------------------------------------------------------
# Style pack and small helpers
# ---------------------------------------------------------------------

@lru_cache(maxsize=1)
def load_style_pack() -> dict:
    if not STYLE_PACK_PATH.exists():
        logger.warning("amp: style pack missing at %s", STYLE_PACK_PATH)
        return {"sections": {}, "partners": [], "covered": {}, "voice": "",
                "stories": "", "ps_voice": [], "last_issue_number": 0}
    return json.loads(STYLE_PACK_PATH.read_text())


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _iso(d: date) -> str:
    return d.isoformat()


def next_send_date(config: AppConfig, today: Optional[date] = None, kind: str = "magazine") -> date:
    """The next send weekday on or after tomorrow."""
    today = today or date.today()
    day = config.amp.saturday.send_weekday if kind == "saturday" else config.amp.send_weekday
    target = _WEEKDAYS.index((day or ("saturday" if kind == "saturday" else "wednesday")).lower())
    d = today + timedelta(days=1)
    while d.weekday() != target:
        d += timedelta(days=1)
    return d


# ---------------------------------------------------------------------
# Special editions
# ---------------------------------------------------------------------

AMP_FIRST_ISSUE = date(2023, 7, 27)   # Issue 01 went out on Thursday 27 July 2023


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def thanksgiving(year: int) -> date:
    """US Thanksgiving: the fourth Thursday of November."""
    d = date(year, 11, 1)
    d += timedelta(days=(3 - d.weekday()) % 7)
    return d + timedelta(weeks=3)


def special_window(rule: str, d: date) -> bool:
    """Does send date ``d`` fall in the special's week? Each window is
    seven days long, so exactly one weekly issue claims it."""
    if rule == "christmas":
        return d.month == 12 and 19 <= d.day <= 25
    if rule == "new_year":
        return (d.month == 12 and d.day >= 26) or (d.month == 1 and d.day == 1)
    if rule == "thanksgiving":
        tg = thanksgiving(d.year)
        return tg - timedelta(days=6) <= d <= tg
    if rule == "anniversary":
        return d.month == 7 and 24 <= d.day <= 30 and d.year > AMP_FIRST_ISSUE.year
    return False


def _fill_special(sp, d: date) -> dict:
    years = max(1, d.year - AMP_FIRST_ISSUE.year)
    fill = {"years": years, "ordinal": _ordinal(years)}
    return {"key": sp.key, "name": sp.name, "rule": sp.rule,
            "title_suffix": sp.title_suffix.format(**fill).strip(),
            "brief": sp.brief.format(**fill).strip()}


def special_for(config: AppConfig, d: date) -> Optional[dict]:
    """The enabled special edition whose week contains send date ``d``."""
    for sp in config.amp.specials:
        if sp.enabled and special_window(sp.rule, d):
            return _fill_special(sp, d)
    return None


def special_for_request(config: AppConfig, d: date, choice: str = "auto") -> Optional[dict]:
    """The editor's choice on the desk: 'auto' (by date), 'none', or a key."""
    choice = (choice or "auto").strip().lower()
    if choice == "none":
        return None
    if choice == "auto":
        return special_for(config, d)
    for sp in config.amp.specials:
        if sp.key == choice:
            return _fill_special(sp, d)
    return None


def upcoming_specials(config: AppConfig, today: Optional[date] = None, weeks: int = 60) -> list[dict]:
    """Send dates in the coming ``weeks`` that claim a special, soonest first."""
    d = next_send_date(config, (today or date.today()) - timedelta(days=1))
    out = []
    for _ in range(weeks):
        sp = special_for(config, d)
        if sp:
            out.append({**sp, "date": d})
        d += timedelta(days=7)
    return out


def special_brief(special: Optional[dict], issue_date: date) -> str:
    if not special:
        return ""
    return (f"<special_edition name=\"{special['name']}\">\n"
            f"This is a special edition for {special['name']}, going out {issue_date.strftime('%A %d %B %Y')}.\n"
            f"{special['brief']}\n"
            "Everything else holds: every fact sourced, every Greatest artist new, Paul's voice, the usual sections.\n"
            "</special_edition>")


def word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9’']+", text or ""))


def reading_stats(words: int) -> tuple[int, int]:
    """(pages, minutes) as the AMP prints them in "In This Issue"."""
    return max(1, round(words / _WORDS_PER_PAGE)), max(1, round(words / _WORDS_PER_MINUTE))


def _norm_url(url: str) -> str:
    url = (url or "").strip().rstrip(").,;")
    url = re.sub(r"[?&]utm_[^=&]+=[^&]*", "", url)
    url = url.replace("://www.", "://").rstrip("/?&")
    return url.lower()


# Our own sites: the editor links to these on purpose, so the "never seen in
# research" link check doesn't apply to them.
HOUSE_DOMAINS = ("truefansconnect.com", "paulksaunders.com", "newmusiclives.com",
                 "newmusiclives.beehiiv.com")
# truefansdispatch.com is not live yet: add it here once it is.


def _is_house_url(url: str) -> bool:
    host = re.sub(r"^https?://", "", (url or "").strip().lower()).split("/")[0]
    host = host.removeprefix("www.")
    return any(host == d or host.endswith("." + d) for d in HOUSE_DOMAINS)


def _norm_text(text: str) -> str:
    text = (text or "").lower()
    text = text.translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'",
                                         "—": "-", "–": "-", "…": "..."}))
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_json(text: str) -> Optional[dict]:
    """Pull the last JSON object out of a model reply.

    The write calls run with web tools and citations on, which rules out
    structured outputs, so the reply is prose plus a fenced JSON block.
    """
    if not text:
        return None
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidates = list(reversed(fenced))
    if not candidates:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            candidates = [text[start:end + 1]]
    for cand in candidates:
        try:
            data = json.loads(cand)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue
    return None


def pick_partner(config: AppConfig, issue_number: int, override: str = "") -> Optional[dict]:
    """The partner block for this issue: an override, else a rotation."""
    pack = load_style_pack()
    partners = [p for p in pack.get("partners", []) if re.search(r"[A-Za-z]", p.get("name", ""))]
    by_name = {p["name"].lower(): p for p in partners}
    if override:
        return by_name.get(override.lower())
    rotation = [n for n in (config.amp.partner_rotation or []) if n.lower() in by_name]
    if not rotation:
        rotation = [p["name"] for p in partners[:8]]
    if not rotation:
        return None
    return by_name[rotation[issue_number % len(rotation)].lower()]


# ---------------------------------------------------------------------
# Claude calls
# ---------------------------------------------------------------------

class AmpCall:
    """One model call's results: the text, plus everything it read."""

    def __init__(self) -> None:
        self.text = ""
        self.evidence: list[dict] = []        # pages fetched: {url, title, text}
        self.search_urls: list[dict] = []     # search hits: {url, title}
        self.input_tokens = 0
        self.cache_read_tokens = 0      # billed at a tenth of the input rate
        self.output_tokens = 0
        self.searches = 0
        self.fetches = 0
        self.model = ""
        self.error = ""
        self.stop_reason = ""


def _as_dict(block: Any) -> dict:
    for attr in ("to_dict", "model_dump"):
        fn = getattr(block, attr, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                continue
    return block if isinstance(block, dict) else {}


def _collect(block: Any, call: AmpCall) -> None:
    d = _as_dict(block)
    btype = d.get("type", "")
    if btype == "text":
        call.text += d.get("text", "")
    elif btype == "web_search_tool_result":
        content = d.get("content")
        if isinstance(content, list):
            for r in content:
                if r.get("url"):
                    call.search_urls.append({"url": r["url"], "title": r.get("title", "")})
    elif btype == "web_fetch_tool_result":
        content = d.get("content") or {}
        if content.get("type") == "web_fetch_result":
            doc = content.get("content") or {}
            source = doc.get("source") or {}
            # PDFs come back base64-encoded; only plain text is usable evidence.
            text = source.get("data") if source.get("type") == "text" and isinstance(source.get("data"), str) else ""
            if not text and isinstance(source.get("content"), list):
                text = " ".join(c.get("text", "") for c in source["content"] if isinstance(c, dict))
            call.evidence.append({
                "url": content.get("url", ""),
                "title": doc.get("title", ""),
                "text": text or "",
            })
    elif btype == "server_tool_use":
        if d.get("name") == "web_search":
            call.searches += 1
        elif d.get("name") == "web_fetch":
            call.fetches += 1


def call_claude(
    config: AppConfig,
    system: str,
    prompt: str,
    *,
    model: str = "",
    effort: str = "",
    web_search: int = 0,
    web_fetch: int = 0,
    max_tokens: int = 0,
) -> AmpCall:
    """Run one request, resuming ``pause_turn`` until the turn ends.

    Server-side web tools run their own loop on Anthropic's side and can
    pause; the paused response goes back unchanged as the assistant turn
    and the request is repeated. New request fields (effort, fallbacks)
    go through ``extra_body`` so they work on the pinned SDK version.
    """
    import anthropic

    amp = config.amp
    call = AmpCall()
    call.model = model or amp.model
    tools: list[dict] = []
    if web_search:
        tools.append({"type": "web_search_20260318", "name": "web_search", "max_uses": web_search})
    if web_fetch:
        tools.append({"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": web_fetch,
                      "citations": {"enabled": True}, "max_content_tokens": 12000})

    extra_body: dict = {"output_config": {"effort": effort or amp.effort}}
    extra_headers: dict = {}
    if amp.refusal_fallbacks:
        extra_body["fallbacks"] = "default"
        extra_headers["anthropic-beta"] = "server-side-fallback-2026-07-01"

    messages: list[dict] = [{"role": "user", "content": prompt}]
    container_id = ""
    client = anthropic.Anthropic()
    try:
        for _ in range(8):
            kwargs: dict = dict(
                model=call.model,
                max_tokens=max_tokens or amp.max_tokens,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=messages,
                extra_body=dict(extra_body, **({"container": container_id} if container_id else {})),
            )
            if tools:
                kwargs["tools"] = tools
            if extra_headers:
                kwargs["extra_headers"] = extra_headers
            with client.messages.stream(**kwargs) as stream:
                response = stream.get_final_message()
            usage = getattr(response, "usage", None)
            if usage is not None:
                call.input_tokens += int(getattr(usage, "input_tokens", 0) or 0)
                call.input_tokens += int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
                call.cache_read_tokens += int(getattr(usage, "cache_read_input_tokens", 0) or 0)
                call.output_tokens += int(getattr(usage, "output_tokens", 0) or 0)
            container = getattr(response, "container", None)
            if container is not None and getattr(container, "id", None):
                container_id = container.id
            for block in response.content or []:
                _collect(block, call)
            call.stop_reason = response.stop_reason or ""
            if response.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": response.content})
        if call.stop_reason == "refusal":
            call.error = "The model declined this request."
        elif call.stop_reason == "max_tokens":
            call.error = "The reply hit max_tokens and was cut off."
        elif call.stop_reason == "pause_turn":
            call.error = "Research did not finish after 8 resumes."
    except anthropic.APIStatusError as e:
        call.error = f"API error {e.status_code}: {getattr(e, 'message', e)}"
        logger.exception("amp: Claude call failed")
    except anthropic.APIConnectionError as e:
        call.error = f"Could not reach the API: {e}"
        logger.exception("amp: Claude connection failed")
    return call


def estimate_cost_cents(calls: list[AmpCall], config: AppConfig) -> int:
    amp = config.amp
    dollars = 0.0
    for c in calls:
        dollars += c.input_tokens / 1e6 * amp.price_input_per_m
        dollars += c.cache_read_tokens / 1e6 * amp.price_input_per_m * 0.1
        dollars += c.output_tokens / 1e6 * amp.price_output_per_m
        dollars += c.searches * amp.price_per_search
    return int(round(dollars * 100))


# ---------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------

def system_prompt(config: AppConfig) -> str:
    """Shared by every call in an issue, so it caches across them."""
    pack = load_style_pack()
    spelling = "American" if (config.amp.spelling or "us").lower() == "us" else "British"
    return f"""You write the TrueFans AMP, a weekly magazine-style newsletter for independent Music Artists, published since 2023 as "for MUSIC ARTISTS the TrueFans AMP". Its promise: helping Music Artists earn a great living, without selling their soul.

Every word is in the voice of Paul Saunders, who publishes it. His voice guide, from his own files, follows. Where it mentions PKS products, offers, Fair Copy, OPERATOR or the Fan Ledger, ignore that part: the AMP does not sell or price anything.

<voice_guide>
{pack.get("voice", "")}
</voice_guide>

How the AMP differs from Paul's other writing:
- {spelling} spelling.
- Write as "I" in the P.S. Elsewhere "I" and "we" (Paul and the TrueFans community) both work; never an anonymous editorial "we" that hides who is talking.
- Paul is the one talking, everywhere, teasers included. Never refer to Paul in the third person ("Paul's found...", "Paul takes...").
- House capitalisation the readers know: Music Artist(s), TrueFans, Fans, Songwriter(s), and the AMP's key ideas when used as ideas: Connection, Conversation, Appreciation.
- Short paragraphs, often two short lines that answer each other. Questions to the reader. Bold mini-heads that end with a full stop. Bold-italic lines for the sentence you want remembered.
- Do not name, describe or price any product, plan, platform split or offer, TrueFans' own included.

Truth rules. These matter more than style.
- Every name, date, year, number, title, award, chart position and event must come from a page you fetched or a search result you saw in this conversation. If you can't confirm a detail, leave it out; a shorter true piece beats a longer invented one.
- A quotation (anything in quote marks, or a pull quote) must be copied word for word from a page you fetched, and attributed to whoever the page says said it. Never paraphrase inside quote marks. No well-known quotes from memory.
- Links: only URLs you fetched or saw in search results. Never build or guess a URL.
- Never invent a story about Paul, a fan, an artist Paul worked with, or a conversation.

Formatting (the AMP's own markup, used in the "body" you return):
- Paragraphs separated by a blank line; a single line break inside a paragraph is allowed.
- **Bold Mini-Head.** alone on a line, followed by the paragraph on the next line.
- ***bold italic*** for lines to remember; *italic* for titles of works.
- A pull quote is two lines: > "Quote text, word for word."  then  > — Speaker
- Bullets: lines starting with "• ".
- Links: [label](url).
- A line that is only ***bold italic*** is shown centred: use it for the line to remember. Pull quotes with a speaker stay left; a > quote with no speaker line is centred.
- No images: the Greatest piece's photo of the artist is added for you from Wikimedia Commons.
- No # headings, tables or HTML.
"""


# ---------------------------------------------------------------------
# Never repeat a Greatest artist
# ---------------------------------------------------------------------
#
# The archive list (style pack, rebuilt after each AMP sync) plus every
# issue DISPATCH has written. Entries are titles ("Being Bill Withers",
# "Carol King" as one issue spelled it), so matching is by name tokens
# with a little give for spelling, not by exact string.

_NAME_STOP = {"the", "and", "of", "a", "an", "&", "his", "her", "their"}


def _name_tokens(s: str) -> list[str]:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return [t for t in re.findall(r"[a-z0-9']+", s.replace("'", "")) if t not in _NAME_STOP]


REVIEWED_GREATEST_PATH = Path(__file__).with_name("amp_greatest_reviewed.json")


@lru_cache(maxsize=1)
def reviewed_greatest() -> dict:
    """The hand-checked list of every Greatest artist in the archive (Issues
    16-171 and the specials). Rebuild by reading new issues; the style pack's
    automatic list is kept alongside it as a second net."""
    try:
        return json.loads(REVIEWED_GREATEST_PATH.read_text())
    except (OSError, ValueError):
        return {"profiled": [], "listed_not_profiled": []}


def covered_greatest(repo: Optional[Repository] = None, exclude_issue_id: Optional[int] = None) -> list[str]:
    """Every artist already profiled: reviewed names first, then the style
    pack's titles, then every issue DISPATCH has written except
    ``exclude_issue_id`` (so rewriting an issue doesn't count its own pick,
    while an archive feature of the same artist still does)."""
    reviewed = reviewed_greatest()
    covered = [e["name"] for e in reviewed.get("profiled", [])]
    # The style pack's automatic list adds only issues newer than the hand
    # review: its parser also catches stray lines ("From Bob Dylan to Joni
    # Mitchell...") that would block artists never profiled.
    through = reviewed.get("through_date", "")
    pack = load_style_pack()
    if "greatest_dated" in pack or not covered:
        covered += [g["title"] for g in pack.get("greatest_dated", [])
                    if not covered or g.get("date", "") > through]
    else:
        covered += [t for t in pack.get("covered", {}).get("greatest", []) if t not in covered]
    if repo is None:
        return covered
    conn = repo._conn()
    try:
        rows = conn.execute("SELECT sections_json, plan_json FROM amp_issues WHERE status != 'failed' AND id != ?",
                            (exclude_issue_id or -1,)).fetchall()
    finally:
        conn.close()
    for r in rows:
        r = dict(r)
        g = (json.loads(r.get("sections_json") or "{}") or {}).get("greatest") or {}
        p = ((json.loads(r.get("plan_json") or "{}") or {}).get("sections") or {}).get("greatest") or {}
        covered += [x for x in (g.get("artist_name"), g.get("title"), p.get("subject")) if x]
    return covered


def first_profiled(name: str, repo: Optional[Repository] = None) -> str:
    """The date (YYYY-MM-DD) an artist was first profiled in the archive, or ''."""
    dates = [d for e in reviewed_greatest().get("profiled", []) if repeat_of(name, [e["name"]])
             for d in e.get("dates", [])]
    return min(dates) if dates else ""


def revisit_brief(name: str, first: str) -> str:
    when = datetime.strptime(first, "%Y-%m-%d").strftime("%B %d, %Y") if first else "an earlier issue"
    return (f"This Greatest piece is a deliberate REVISIT: {name} was first profiled in the AMP on {when}. "
            "Say so plainly near the top, in a line like 'We first featured ... in ...; this week, a deeper look.' "
            "Don't retell the first piece's career summary: go deeper into one part of the story or the music that "
            "speaks to this issue's theme, with new sources, new songs where possible, and a new TrueFans Takeaway.")


def listed_only(name: str) -> str:
    """Where ``name`` was only named in a list (Issue 16's eleven), or ''."""
    for e in reviewed_greatest().get("listed_not_profiled", []):
        if repeat_of(name, [e["name"]]):
            return f'{e["name"]}, {e["where"]} ({e["date"]})'
    return ""


def repeat_of(name: str, covered: list[str]) -> str:
    """The covered entry that ``name`` repeats, or ''."""
    want = _name_tokens(name)
    if not want:
        return ""
    for entry in covered:
        have = _name_tokens(entry)
        if not have:
            continue
        cutoff = 1.0 if len(want) == 1 else 0.84  # "Prince" must be exact
        if all(any(t == h or difflib.SequenceMatcher(None, t, h).ratio() >= cutoff for h in have) for t in want):
            return entry
    return ""


# ---------------------------------------------------------------------
# Never recommend the same thing twice
# ---------------------------------------------------------------------
#
# Recommends, Features, the Saturday Tool Check and By the Numbers all point
# the reader at something. Each pick is checked in code against every earlier
# one: the archive's headers (style pack) and every issue DISPATCH has
# written, magazine and Saturday alike, so a book recommended on a Wednesday
# can't come back as a Saturday tool. A repeat is replanned before writing,
# and anything that still gets through is flagged. A maker who keeps coming
# up is flagged too (partners and our own brands are meant to recur).

RECOMMEND_KEYS = ("recommends", "feature", "tool", "numbers")

# Words that say nothing about which work is meant: "a great TED Talk" and
# "Your Music and People" must not match on "music" alone.
_GENERIC = _NAME_STOP | {
    "to", "in", "on", "for", "with", "by", "from", "at", "is", "it", "your", "you", "my", "our", "this",
    "that", "what", "how", "why", "who", "we", "i", "be", "are", "and", "or", "not", "no", "all", "more",
    "music", "musical", "musician", "musicians", "song", "songs", "songwriting", "songwriter", "songwriters",
    "singer", "singers", "artist", "artists", "business", "great", "free", "ted", "talk", "talks", "book",
    "books", "film", "movie", "documentary", "podcast", "episode", "video", "series", "again", "new",
    "best", "full", "part", "guide", "tips", "ways", "free", "youtube", "netflix", "pbs", "amp", "truefans",
}

# Brands that recur on purpose: our own, and the house names.
HOUSE_MAKERS = ("TrueFans", "TrueFans CONNECT", "Paul Saunders", "Paul K Saunders", "New Music Lives",
                "John Fogg")


def _norm_url(url: str) -> str:
    u = re.sub(r"^https?://(www\.)?", "", (url or "").strip().lower())
    u = re.sub(r"[?#].*$", "", u).rstrip("/")
    return u if "/" in u else ""  # a bare domain names a site, not one work


def _work_core(label: str) -> str:
    """The work's own name: "Made to Stick by Chip and Dan Heath" -> "Made to Stick"."""
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", label or "")
    s = re.split(r"\s+(?:by|from|with|featuring|feat\.)\s+|\s[—–-]\s|[:(|]", s, maxsplit=1)[0]
    return s.strip(" .,!…\"'“”‘’")


def _sig_tokens(s: str) -> list[str]:
    return [t for t in _name_tokens(s) if t not in _GENERIC and len(t) > 1]


def _tok_in(t: str, have: list[str]) -> bool:
    return any(t == h or (len(t) >= 5 and difflib.SequenceMatcher(None, t, h).ratio() >= 0.88) for h in have)


def _makers(label: str) -> list[str]:
    """Who made it, from "... by X", "... from X", "... with X"."""
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", label or "")
    out = []
    for m in re.finditer(r"\b(?:by|from|with)\s+((?:[A-Z][\w'’.\-]*\s*(?:&\s*|and\s+)?){1,4})", s):
        name = re.sub(r"\s+(?:&|and)\s*$", "", m.group(1)).strip(" .")
        if len(_sig_tokens(name)) >= 2:
            out.append(name)
    return out


def _is_house_maker(name: str, partners: list[str]) -> bool:
    toks = _sig_tokens(name)
    for h in list(HOUSE_MAKERS) + partners:
        have = _sig_tokens(h)
        if have and all(_tok_in(t, have) for t in toks):
            return True
    return False


def past_picks(repo: Optional[Repository] = None, exclude_issue_id: Optional[int] = None) -> list[dict]:
    """Everything the AMP has pointed readers at, oldest first:
    ``{"key", "label", "url", "date", "where"}``."""
    cov = load_style_pack().get("covered", {})
    picks = [{"key": k, "label": t, "url": "", "date": "", "where": "the AMP archive"}
             for k in ("recommends", "feature") for t in cov.get(k, [])]
    if repo is None:
        return picks
    conn = repo._conn()
    try:
        rows = conn.execute(
            "SELECT issue_date, issue_number, kind, sections_json, plan_json FROM amp_issues "
            "WHERE status != 'failed' AND id != ? ORDER BY issue_date", (exclude_issue_id or -1,)).fetchall()
    finally:
        conn.close()
    for r in rows:
        r = dict(r)
        secs = json.loads(r.get("sections_json") or "{}") or {}
        plan = (json.loads(r.get("plan_json") or "{}") or {}).get("sections") or {}
        where = f'{"Saturday" if r.get("kind") == "saturday" else "Issue"} {r.get("issue_number")} ({r.get("issue_date")})'
        for k in RECOMMEND_KEYS + ("move",):
            p, s = plan.get(k) or {}, secs.get(k) or {}
            if not (p or s):
                continue
            src = [x.get("url", "") for x in (s.get("sources") or []) if isinstance(x, dict)]
            url = ((p.get("source_urls") or []) + src + [""])[0]
            for label in dict.fromkeys(x for x in (p.get("subject"), s.get("title")) if x):
                picks.append({"key": k, "label": label, "url": url, "date": r.get("issue_date", ""), "where": where})
    return picks


def pick_repeat(subject: str, url: str, picks: list[dict]) -> Optional[dict]:
    """The earlier pick that ``subject`` (or its main ``url``) repeats, or None."""
    nurl = "" if _is_house_url(url) else _norm_url(url)
    core = _work_core(subject)
    want = _sig_tokens(core)
    exact = " ".join(_name_tokens(core))
    for p in picks:
        if p["key"] not in RECOMMEND_KEYS:
            continue
        if nurl and _norm_url(p.get("url", "")) == nurl:
            return p
        if len(want) >= 2:
            if all(_tok_in(t, _name_tokens(p["label"])) for t in want):
                return p
        elif want and exact and (exact == " ".join(_name_tokens(_work_core(p["label"])))
                        or (len(exact.split()) >= 2 and f" {exact} " in f' {" ".join(_name_tokens(p["label"]))} ')):
            return p
    return None


def maker_history(subject: str, picks: list[dict], partners: Optional[list[str]] = None) -> Optional[dict]:
    """A maker in ``subject`` who has been recommended before: ``{"maker", "count", "last"}``."""
    partners = partners if partners is not None else [p.get("name", "") for p in load_style_pack().get("partners", [])]
    for maker in _makers(subject):
        if _is_house_maker(maker, partners):
            continue
        toks = _sig_tokens(maker)
        hits = [p for p in picks if p["key"] in RECOMMEND_KEYS and all(_tok_in(t, _name_tokens(p["label"])) for t in toks)]
        if hits:
            return {"maker": maker, "count": len(hits), "last": hits[-1]}
    return None


def editor_asked(subject: str, hint: str) -> bool:
    """True when the editor's note for the section names this pick."""
    return bool(hint and subject and pick_repeat(subject, "", [{"key": "recommends", "label": hint, "url": ""}]))


def repeat_flags(key: str, subject: str, title: str, url: str, picks: list[dict],
                 hint: str = "") -> list[dict]:
    """Flags for a written section that repeats an earlier pick or maker."""
    out = []
    hit = pick_repeat(subject, url, picks) or (pick_repeat(title, "", picks) if title else None)
    if hit:
        asked = editor_asked(subject or title, hint)
        out.append({"severity": "medium" if asked else "high", "excerpt": subject or title, "check": "repeat",
                    "problem": (f'Already recommended in {hit["where"]} ("{hit["label"]}"). '
                                + ("You asked for it, so it stays: say it's a return visit."
                                   if asked else "Rewrite this section to pick something new."))})
    else:
        mk = maker_history(subject, picks) or (maker_history(title, picks) if title else None)
        if mk:
            n = mk["count"]
            out.append({"severity": "medium", "excerpt": mk["maker"], "check": "repeat",
                        "problem": f'{mk["maker"]} has been recommended {n} time{"s" if n != 1 else ""} before '
                                   f'(latest: {mk["last"]["where"]}, "{mk["last"]["label"]}"). Your call.'})
    return out


def _picks_line(picks: list[dict], keys: tuple) -> str:
    return "; ".join(dict.fromkeys(p["label"] for p in picks if p["key"] in keys)) or "none yet"


def _covered_block(pack: dict, recent_themes: list[str], greatest: Optional[list[str]] = None,
                   picks: Optional[list[dict]] = None) -> str:
    cov = pack.get("covered", {})
    picks = picks if picks is not None else past_picks()

    def tail(key: str, n: int) -> str:
        return "; ".join(cov.get(key, [])[-n:])

    return f"""<already_covered>
Greatest Music Artists already profiled (never repeat one): {"; ".join(greatest if greatest is not None else cov.get("greatest", []))}
Named once in a list but never profiled (avoid unless the editor asks): {"; ".join(e["name"] for e in reviewed_greatest().get("listed_not_profiled", []))}
Everything the AMP has already recommended or featured, including Saturday tools and sources (never recommend one again; a different work by the same maker is fine only if they haven't come up lately): {_picks_line(picks, RECOMMEND_KEYS)}
Recent P.S. titles: {tail("ps", 40)}
Recent opening-quote speakers: {tail("quote_speakers", 40)}
Themes of recent DISPATCH-made issues: {"; ".join(recent_themes) or "none yet"}
</already_covered>"""


def plan_prompt(issue_date: date, issue_number: int, partner: Optional[dict],
                theme_hint: str, section_hints: dict, recent_themes: list[str],
                greatest_covered: Optional[list[str]] = None, special: Optional[dict] = None,
                picks: Optional[list[dict]] = None) -> str:
    pack = load_style_pack()
    hints = "\n".join(f"- {SECTION_NAMES[k]}: {v}" for k, v in section_hints.items() if v)
    partner_line = (f"This issue's partner is {partner['name']}. The TrueFans Feature should, "
                    f"if you can find a suitable recent episode or video, come from them."
                    if partner else "There is no partner this week.")
    return f"""Plan Magazine Issue {issue_number} of the TrueFans AMP, going out on {issue_date.strftime("%A %d %B %Y")}.

{_covered_block(pack, recent_themes, greatest_covered, picks)}
{special_brief(special, issue_date) if special else ""}
{"The editor asked for this theme: " + theme_hint if theme_hint else "Choose one theme for the whole issue: a single word or short phrase a Music Artist can live by for a week (past AMP themes include Appreciation, Your Voice, Deliberate Practice, Different). Don't reuse a recent theme."}
{partner_line}
{("Editor's notes per section:" + chr(10) + hints) if hints else ""}

Use web search to find real, specific subjects and their best source pages for each section:
- recommends: one talk, film, book, podcast episode, video or site that fits the theme.
- your_biz: a practical angle on the theme. Sources are optional.
- greatest: one Music Artist not in the covered list, whose life or music speaks to the theme, with two to four solid sources (official site, an encyclopedia entry, a hall of fame page, a substantial interview or obituary).
- feature: one specific episode, video or article, ideally recent, by a music-business or songwriting educator.
- ps: an angle for Paul's personal reflection on the theme. No sources.

Each section needs its own subject from a different source: Recommends and the Feature must not come from the same organisation or author, and only the Feature should come from the partner.

Reply with a short note on your choices, then one fenced JSON block exactly in this shape:
```json
{{"theme": "...", "theme_line": "one sentence on why this theme matters to a Music Artist this week",
  "sections": {{
    "recommends": {{"subject": "...", "angle": "...", "source_urls": ["..."]}},
    "your_biz": {{"subject": "...", "angle": "...", "source_urls": []}},
    "greatest": {{"subject": "Artist Name", "angle": "...", "source_urls": ["..."]}},
    "feature": {{"subject": "Episode or video title, and who made it", "angle": "...", "source_urls": ["..."]}},
    "ps": {{"subject": "...", "angle": "...", "source_urls": []}}
  }}}}
```"""


def replan_pick_prompt(key: str, plan: dict, rejected: list[str], picks: list[dict]) -> str:
    spec = SECTION_SPECS.get(key, {}).get("brief", "")
    return f"""The {SECTION_NAMES[key]} pick for this issue has already been recommended in the AMP: {"; ".join(rejected)}.

The theme is {plan.get("theme", "")}: {plan.get("theme_line", "")}
What this section needs: {spec}

Choose something different that fits the theme and is not in this list of everything the AMP has already recommended or featured:
{_picks_line(picks, RECOMMEND_KEYS)}

Reply with one fenced JSON block:
```json
{{"subject": "...", "angle": "...", "source_urls": ["..."]}}
```"""


def replan_greatest_prompt(plan: dict, rejected: list[str], greatest_covered: list[str]) -> str:
    return f"""The Greatest Music Artists pick for this issue has already been profiled in the AMP: {"; ".join(rejected)}.

The theme is {plan.get("theme", "")}: {plan.get("theme_line", "")}

Choose a different Music Artist, not in this list, whose life or music speaks to the theme, with two to four solid sources:
{"; ".join(greatest_covered)}

Reply with one fenced JSON block:
```json
{{"subject": "Artist Name", "angle": "...", "source_urls": ["..."]}}
```"""


def write_prompt(key: str, plan: dict, issue_number: int, partner: Optional[dict]) -> str:
    pack = load_style_pack()
    spec = SECTION_SPECS[key]
    sec_plan = (plan.get("sections") or {}).get(key, {})
    lo, hi = spec["words"]
    examples = pack.get("sections", {}).get(key, [])
    example_text = "\n\n".join(
        f'<structure_example issue="{e["issue"]}">\n{e["text"]}\n</structure_example>' for e in examples
    )
    voice_text = "\n\n".join(
        f'<paul_voice_example issue="{e["issue"]}">\n{e["text"]}\n</paul_voice_example>'
        for e in pack.get("ps_voice", [])[:3]
    )
    stories = pack.get("stories", "") if key == "ps" else ""
    sources = sec_plan.get("source_urls") or []
    other = "; ".join(
        f"{SECTION_NAMES[k]}: {v.get('subject', '')}" for k, v in (plan.get("sections") or {}).items() if k != key
    )
    quote_field = (',\n  "opening_quote": {"text": "word for word", "speaker": "...", "source_url": "..."}'
                   if spec.get("opening_quote") else "")
    if key == "greatest":
        quote_field += (',\n  "artist_name": "the artist\'s name as Wikipedia titles it",'
                        '\n  "wikipedia_url": "the artist\'s English Wikipedia page, if you fetched or saw it, else empty"')
    special = plan.get("special_brief", "")
    if key == "greatest" and plan.get("greatest_revisit_brief"):
        special = (special + chr(10) + chr(10) if special else "") + plan["greatest_revisit_brief"]
    return f"""{special + chr(10) + chr(10) if special else ""}Write the **{SECTION_NAMES[key]}** piece for Magazine Issue {issue_number}.

Theme of the issue: {plan.get("theme", "")}. {plan.get("theme_line", "")}
This piece: {sec_plan.get("subject", "")}. Angle: {sec_plan.get("angle", "")}
Other pieces in this issue (for a light cross-reference, never repetition): {other}
{("This week's partner: " + partner["name"]) if partner and key == "feature" else ""}

The brief: {spec["brief"]}
Length: {lo}-{hi} words of body.

Planned sources: {", ".join(sources) or "none"}.
{"Fetch each planned source before writing, and search for more if they don't support the piece. If a planned source turns out wrong or unusable, find a better one." if sources else "If you state any fact about the outside world, fetch a source for it first."}

The two examples below show the AMP's structure for this section. They were written by the AMP's previous writer, so take the shape from them and NOT the voice, and never reuse their sentences.
{example_text}

These are Paul's own P.S. pieces. Take the voice from them.
{voice_text}
{("Paul's confirmed true stories. These are the only stories about Paul's life you may use, and only as written:" + chr(10) + stories) if stories else ""}

The piece is introduced by a teaser: one to three short bold-italic paragraphs that appear before the section header and lead the reader in from the previous piece, mentioning the theme.

Before you reply, reread every sentence that states a fact about the world (a name, number, year, title, event, or something someone said or did). Keep it only if a page you fetched in this conversation states it. Things you remember but didn't read here go, however sure you are of them: they can't be checked, and the fact-checker will flag them.

When you're done researching, reply with one fenced JSON block, and nothing after it:
```json
{{"teaser": ["paragraph", "paragraph"],
  "title": "the headline after the section name",
  "subtitle": "optional italic line under the headline, or empty",
  "body": "the piece, in the AMP markup",
  "sources": [{{"url": "...", "used_for": "what this source confirms"}}]{quote_field}
}}
```"""


SATURDAY_NOTE = """This is the TrueFans AMP SATURDAY issue, the AMP's second weekly issue, which replaces POSTED. Wednesday's magazine gives the idea; Saturday gives a working Music Artist something to do with it this weekend. It is short, practical and tactical: steps, words to use, a tool to set up, a number that matters. Less reflection, more doing, in Paul's same voice and under the same truth rules."""


def saturday_plan_prompt(issue_date: date, issue_number: int, wednesday: Optional[dict],
                         theme_hint: str, recent_subjects: list[str],
                         picks: Optional[list[dict]] = None) -> str:
    wed_plan = json.loads((wednesday or {}).get("plan_json") or "{}")
    wed = ""
    if wed_plan:
        subjects = "; ".join(f'{SECTION_NAMES.get(k, k)}: {v.get("subject", "")}'
                             for k, v in (wed_plan.get("sections") or {}).items() if isinstance(v, dict))
        wed = (f"Wednesday's magazine (Issue {wednesday['issue_number']}, {wednesday['issue_date']}) had the theme "
               f"\"{wed_plan.get('theme', '')}\": {wed_plan.get('theme_line', '')}\nIts pieces: {subjects}\n"
               "Build this issue on that theme, so a reader who read Wednesday knows exactly what to do now. "
               "Don't repeat Wednesday's pieces; put them to work.")
    else:
        wed = "There is no Wednesday issue to build on this week: choose one practical theme yourself."
    return f"""{SATURDAY_NOTE}

Plan Saturday Issue {issue_number}, going out on {issue_date.strftime("%A %d %B %Y")}.

{wed}
{"The editor asked for this focus: " + theme_hint if theme_hint else ""}
Earlier Saturday subjects (don't repeat them): {"; ".join(recent_subjects) or "none yet"}
Everything the AMP has already recommended, featured or set up as a tool (never pick one of these again for the Tool Check or By the Numbers): {_picks_line(picks if picks is not None else past_picks(), RECOMMEND_KEYS)}

Use web search to find real, specific, current subjects:
- move: one task to finish this weekend in under two hours. Sources optional.
- script: the situation the copy-ready words are for. No sources.
- tool: one free or low-cost tool, feature or setting, with its official page or help article.
- numbers: one recent, named, sourced figure that matters to working Music Artists, with the page that states it.
- checklist: no subject; it's built from the others.

Reply with a short note on your choices, then one fenced JSON block exactly in this shape:
```json
{{"theme": "the theme, usually Wednesday's", "theme_line": "one sentence on what the reader will do this weekend",
  "sections": {{
    "move": {{"subject": "...", "angle": "...", "source_urls": []}},
    "script": {{"subject": "...", "angle": "...", "source_urls": []}},
    "tool": {{"subject": "...", "angle": "...", "source_urls": ["..."]}},
    "numbers": {{"subject": "...", "angle": "...", "source_urls": ["..."]}},
    "checklist": {{"subject": "This weekend's checklist", "angle": "", "source_urls": []}}
  }}}}
```"""


def saturday_write_prompt(key: str, plan: dict, issue_number: int, done: Optional[dict] = None) -> str:
    pack = load_style_pack()
    spec = SECTION_SPECS[key]
    sec_plan = (plan.get("sections") or {}).get(key, {})
    lo, hi = spec["words"]
    sources = sec_plan.get("source_urls") or []
    other = "; ".join(f"{SECTION_NAMES[k]}: {v.get('subject', '')}"
                      for k, v in (plan.get("sections") or {}).items() if k != key and isinstance(v, dict))
    written = ""
    if key == "checklist" and done:
        written = "\n\n".join(f'<written section="{SECTION_NAMES.get(k, k)}">\n{v.get("body", "")}\n</written>'
                               for k, v in done.items() if k in SAT_AI and v.get("body"))
    voice_text = "\n\n".join(f'<paul_voice_example issue="{e["issue"]}">\n{e["text"]}\n</paul_voice_example>'
                              for e in pack.get("ps_voice", [])[:2])
    research = spec.get("research", True)
    return f"""{SATURDAY_NOTE}

Write the **{SECTION_NAMES[key]}** piece for Saturday Issue {issue_number}.

Theme: {plan.get("theme", "")}. {plan.get("theme_line", "")}
This piece: {sec_plan.get("subject", "")}. Angle: {sec_plan.get("angle", "")}
Other pieces in this issue: {other}

The brief: {spec["brief"]}
Length: {lo}-{hi} words of body.

{("Planned sources: " + ", ".join(sources) + ". Fetch each before writing; if one is wrong or unusable, find a better one.") if sources and research else ""}
{"If you state any fact about the outside world, fetch a source for it first." if research else "Don't state facts about the outside world in this piece: it's advice and words to use."}
{written}

Paul's own writing, for the voice:
{voice_text}

The piece may open with a teaser: at most one short bold-italic line leading in from the previous piece. Saturday is brisk; often no teaser is best.

Before you reply, reread every sentence that states a fact about the world. Keep it only if a page you fetched in this conversation states it.

Reply with one fenced JSON block, and nothing after it:
```json
{{"teaser": [],
  "title": "the headline after the section name",
  "subtitle": "",
  "body": "the piece, in the AMP markup",
  "sources": [{{"url": "...", "used_for": "what this source confirms"}}]
}}
```"""


def verify_prompt(key: str, section: dict, evidence: list[dict], partner_name: str = "") -> str:
    ev = []
    # Whole pages, up to the 40k chars stored per page: a quote 20k chars
    # into a biography was flagged as missing when this was cut at 20k.
    budget = 200000
    for e in evidence:
        chunk = (e.get("text") or "")[:40000]
        if budget <= 0:
            break
        budget -= len(chunk)
        ev.append(f'<source url="{e.get("url", "")}" title="{e.get("title", "")}">\n{chunk}\n</source>')
    draft = json.dumps({k: section.get(k) for k in ("teaser", "title", "subtitle", "body", "opening_quote")},
                       ensure_ascii=False, indent=1)
    return f"""You are fact-checking one piece of a newsletter before a human approves it. Below are the source pages the writer fetched, then the draft.

{chr(10).join(ev) or "(The writer fetched no sources.)"}

<draft section="{SECTION_NAMES[key]}">
{draft}
</draft>

{("Known context, not a claim to check: this week's AMP partner is " + partner_name + ".") if partner_name else ""}

Check every factual claim in the draft about the world outside the piece: names, dates, years, numbers, song and album titles, awards, places, events, who said what, and what a linked page contains. Opinions, advice and Paul's reflections don't need sources. Paul's own life stories are checked elsewhere; skip them.

For each claim the sources do not support, or contradict, report a flag. A quotation that isn't word for word in a source is always "high". A specific fact absent from the sources is "medium" unless it's common knowledge at the level of "The Beatles were from Liverpool", which is "low".

Reply with only this JSON:
{{"flags": [{{"severity": "high|medium|low", "excerpt": "the exact words from the draft", "problem": "what's wrong and what the sources say instead"}}]}}
An empty list means everything checks out."""


# ---------------------------------------------------------------------
# Mechanical checks
# ---------------------------------------------------------------------

_LINK_RX = re.compile(r"(?<!!)\[([^\]]+)\]\((https?://[^)\s]+)\)")
_IMG_RX = re.compile(r"!\[([^\]]*)\]\((https?://[^)\s]+)\)")
_QUOTE_RX = re.compile(r'^>\s*["“](.+?)["”]\s*$', re.M)


def _section_text(section: dict) -> str:
    parts = list(section.get("teaser") or []) + [section.get("title", ""), section.get("subtitle", ""),
                                                  section.get("body", "")]
    return "\n".join(p for p in parts if p)


def mechanical_checks(key: str, section: dict, evidence: list[dict], allowed_urls: set[str],
                      check_links: bool = False) -> list[dict]:
    """Flags that need no model. ``allowed_urls`` are normalised."""
    flags: list[dict] = []
    text = _section_text(section)
    body = section.get("body", "") or ""

    def flag(sev: str, excerpt: str, problem: str) -> None:
        flags.append({"severity": sev, "excerpt": excerpt[:300], "problem": problem, "check": "mechanical"})

    if not body.strip():
        flag("high", "", "The section is empty.")
        return flags

    for label, url in _LINK_RX.findall(text):
        if _norm_url(url) not in allowed_urls and not _is_house_url(url):
            flag("high", f"[{label}]({url})",
                 "This link wasn't fetched or found during research, so it may be invented.")

    evidence_norm = " ".join(_norm_text(e.get("text", "")) for e in evidence)
    evidence_raw = " ".join(e.get("text", "") for e in evidence)
    images = _IMG_RX.findall(body)
    for alt, url in images:
        if _norm_url(url) not in allowed_urls and url not in evidence_raw:
            flag("high", f"![{alt}]({url})",
                 "This image URL wasn't in any page fetched during research, so it may be invented.")
    if len(images) > 1:
        flag("low", f"{len(images)} images", "The AMP uses at most one image in a piece.")
    quotes = [q for q in _QUOTE_RX.findall(body)]
    oq = section.get("opening_quote") or {}
    if oq.get("text"):
        quotes.append(oq["text"])
    for q in quotes:
        qn = _norm_text(q)
        if len(qn) >= 12 and qn not in evidence_norm:
            flag("high", q, "This quotation does not appear word for word in any fetched source.")

    lowered = text.lower()
    for phrase in BANNED_PHRASES:
        if re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", lowered):
            flag("medium", phrase, "Banned by Paul's voice guide.")
    if re.search(r"\b80\s*/\s*20\b|\b80\s*%|\beighty percent", lowered):
        flag("high", "80/20", "Looks like the old 80/20 artist split. CONNECT is 92/8, and the AMP shouldn't quote splits.")
    if re.search(r"connect[^.]{0,60}\btip", lowered):
        flag("high", "tip", "TrueFans CONNECT is a donation, never a tip.")
    if "[story needed" in lowered:
        flag("high", "[STORY NEEDED]", "The writer needs a true story from Paul here.")

    lo, hi = SECTION_SPECS[key]["words"]
    wc = word_count(body)
    if wc < lo * 0.8 or wc > hi * 1.25:
        flag("low", f"{wc} words", f"Outside the usual {lo}-{hi} words for this section.")

    if check_links:
        for label, url in _LINK_RX.findall(text) + images:
            status = _link_status(url)
            if status in (401, 403, 429):
                flag("low", url, f"The site refused an automated check (HTTP {status}). Open it to confirm it works.")
            elif status and status >= 400:
                flag("high", url, f"Link returns HTTP {status}.")
    return flags


def _link_status(url: str) -> int:
    import httpx
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True,
                          headers={"User-Agent": "Mozilla/5.0 (DISPATCH link check)"}) as c:
            r = c.head(url)
            if r.status_code in (403, 405, 501):
                r = c.get(url)
            return r.status_code
    except Exception:
        return 0  # network trouble isn't proof the link is dead


# ---------------------------------------------------------------------
# Free artist photo (Greatest Music Artists)
# ---------------------------------------------------------------------
#
# The Greatest piece always carries a photo of the artist. It is the lead
# image of the artist's English Wikipedia page, used only when that file
# lives on Wikimedia Commons (which hosts free files only: Wikipedia's own
# non-free album covers and promo shots are skipped) under a licence we can
# name. The credit the licence asks for is printed under the photo.

_WIKI_API = "https://en.wikipedia.org/w/api.php"
_COMMONS_API = "https://commons.wikimedia.org/w/api.php"
_FREE_LICENCE_RX = re.compile(r"^(cc0|cc[ -]by|public domain|pd\b|pdm)", re.I)
_MUSIC_DESC_RX = re.compile(
    r"singer|musician|songwriter|rapper|band|composer|guitarist|pianist|drummer|bassist|vocalist|"
    r"saxophonist|trumpeter|violinist|fiddler|music|record producer|dj\b|duo|group|orchestra|conductor", re.I)
_WIKI_UA = {"User-Agent": "DISPATCH-newsletter/1.0 (artist photo lookup; https://github.com)"}


def _wiki_get(client, url: str, **params) -> dict:
    r = client.get(url, params={"format": "json", "formatversion": "2", **params})
    r.raise_for_status()
    return r.json()


def _strip_tags(s: str) -> str:
    return _html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def find_free_artist_image(name: str, wikipedia_url: str = "") -> Optional[dict]:
    """A freely licensed photo of the artist, or None.

    Returns {url, page_url, alt, author, license, license_url, credit}.
    """
    import httpx
    from urllib.parse import unquote

    title = ""
    m = re.match(r"https?://en\.(?:m\.)?wikipedia\.org/wiki/([^?#]+)", wikipedia_url or "")
    if m:
        title = unquote(m.group(1)).replace("_", " ")
    try:
        with httpx.Client(timeout=15.0, headers=_WIKI_UA, follow_redirects=True) as c:
            def page_for(t: str) -> Optional[dict]:
                pages = _wiki_get(c, _WIKI_API, action="query", prop="pageimages|pageprops|description",
                                  piprop="name", titles=t, redirects=1).get("query", {}).get("pages", [])
                p = pages[0] if pages else {}
                if p.get("missing") or "disambiguation" in (p.get("pageprops") or {}):
                    return None
                # "Prince" is a page about the royal title: only a page
                # whose short description says music is the artist's.
                if not _MUSIC_DESC_RX.search(p.get("description") or ""):
                    return None
                return p

            page = page_for(title) if title else None
            # The artist's own page by exact title first: a search for
            # "Johnny Cash" ranks his son's page above his.
            if page is None and (name or "").strip():
                page = page_for(name.strip())
            if page is None and (name or "").strip():
                want = name.strip().lower()
                hits = _wiki_get(c, _WIKI_API, action="query", list="search",
                                 srsearch=f"{name} musician", srlimit=5).get("query", {}).get("search", [])
                for h in hits:  # the artist's own page: "Name" or "Name (musician)"
                    t = h["title"].lower()
                    if t == want or t.startswith(want + " ("):
                        page = page_for(h["title"])
                        break
            if page is None:
                return None
            pages = [page]
            file_name = (pages[0].get("pageimage") if pages else "") or ""
            if not file_name or file_name.lower().endswith((".svg", ".gif")):
                return None
            info_pages = _wiki_get(c, _COMMONS_API, action="query", titles=f"File:{file_name}",
                                   prop="imageinfo", iiprop="url|extmetadata",
                                   iiurlwidth=900).get("query", {}).get("pages", [])
    except Exception as e:  # a lookup failure is a flag, never a failed issue
        logger.warning("amp: artist photo lookup failed for %r: %s", name or title, e)
        return None
    if not info_pages or info_pages[0].get("missing") or not info_pages[0].get("imageinfo"):
        return None  # not on Commons, so not a free file
    ii = info_pages[0]["imageinfo"][0]
    meta = ii.get("extmetadata") or {}
    licence = _strip_tags((meta.get("LicenseShortName") or {}).get("value", ""))
    if not _FREE_LICENCE_RX.match(licence):
        return None
    author = _strip_tags((meta.get("Artist") or {}).get("value", "")) or "Unknown author"
    author = re.sub(r"\s+", " ", author)[:120]
    who = (name or title).strip()
    return {
        "url": ii.get("thumburl") or ii.get("url"),
        "page_url": ii.get("descriptionurl", ""),
        "alt": who,
        "author": author,
        "license": licence,
        "license_url": (meta.get("LicenseUrl") or {}).get("value", ""),
        "credit": f"Photo: {author}, {licence}, via Wikimedia Commons",
    }


def attach_artist_image(sec: dict, plan: dict) -> Optional[dict]:
    """Set sec["image"] for the Greatest piece; return a flag if none found."""
    name = sec.get("artist_name") or ((plan.get("sections") or {}).get("greatest") or {}).get("subject", "")
    img = find_free_artist_image(name, sec.get("wikipedia_url", ""))
    if img:
        sec["image"] = img
        return None
    sec.pop("image", None)
    return {"severity": "medium", "excerpt": name, "check": "image",
            "problem": "No freely licensed photo of the artist was found on Wikimedia Commons. "
                       "Add one under Edit this section (image URL and credit)."}


# ---------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------
#
# Both renders follow the AMP as Paul's Beehiiv theme sends it (read from
# Issue 171): Verdana 15px / 1.5 in #222222, 10px above and below every
# paragraph, bold blue links, a 2px #4c4c4c rule at half width between
# pieces. Teasers and stand-alone bold-italic lines are centred; quotes
# with a speaker, mini-heads and lists are left.

_IMG_LINE_RX = re.compile(r"^!\[([^\]]*)\]\((https?://[^)\s]+)\)$")
_BI_LINE_RX = re.compile(r"^\*\*\*[^*].*\*\*\*[.!?…]?$")


def _marks(t: str) -> str:
    t = re.sub(r"\*\*\*(.+?)\*\*\*", r"<strong><em>\1</em></strong>", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    return re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", t)


def _inline(text: str, link_style: str = "") -> str:
    """AMP markup inline marks -> HTML. Escapes first; links http(s) only.

    Links are cut out before the bold/italic pass so a URL containing
    asterisks or underscores can't be mangled, then put back.
    """
    t = _html.escape(text or "", quote=False)
    links: list[str] = []

    def keep_link(m: re.Match) -> str:
        label, url = m.group(1), _html.unescape(m.group(2))
        style = f' style="{link_style}"' if link_style else ""
        links.append(f'<a href="{_html.escape(url, quote=True)}"{style}>{_marks(label)}</a>')
        return f"\x00{len(links) - 1}\x00"

    t = re.sub(r"(?<!!)\[([^\]]+)\]\((https?://[^)\s]+)\)", keep_link, t)
    t = _marks(t)
    return re.sub(r"\x00(\d+)\x00", lambda m: links[int(m.group(1))], t)


def _image_html(alt: str, url: str, styles: dict) -> str:
    return (f'<p style="{styles["center"]}"><img src="{_html.escape(url, quote=True)}" '
            f'alt="{_html.escape(alt, quote=True)}" width="450" '
            f'style="display:block;margin:0 auto;width:450px;max-width:100%;height:auto;border:0;"></p>')


def amp_markup_to_html(markup: str, p_style: str = "", link_style: str = "",
                       center_style: str = "", styles: Optional[dict] = None) -> str:
    """Render the AMP markup the writer returns to a run of <p> blocks.

    A block whose every line is ***bold italic*** (and not a bullet) is a
    line to remember and is centred, as is a pull quote with no speaker.
    A line that is only ``![alt](url)`` is an image.
    """
    if styles is not None:
        p_style, link_style, center_style = styles["p"], styles["a"], styles["center"]
    img_styles = {"center": center_style or p_style}
    blocks = re.split(r"\n\s*\n", (markup or "").strip())
    out = []
    pst = f' style="{p_style}"' if p_style else ""
    cst = f' style="{center_style}"' if center_style else pst
    for block in blocks:
        lines = [ln.rstrip() for ln in block.strip().splitlines() if ln.strip()]
        if not lines:
            continue
        if all(ln.lstrip().startswith(">") for ln in lines):
            inner, has_speaker = [], False
            for ln in lines:
                s = ln.lstrip()[1:].strip()
                if s.startswith(("—", "-")):
                    has_speaker = True
                    inner.append(_inline(s))
                else:
                    inner.append(f"<strong><em>{_inline(s)}</em></strong>")
            out.append(f"<p{pst if has_speaker else cst}>" + "<br>".join(inner) + "</p>")
            continue
        run: list[str] = []

        def flush() -> None:
            if not run:
                return
            centred = all(_BI_LINE_RX.match(ln.strip()) and not ln.lstrip().startswith("•") for ln in run)
            out.append(f"<p{cst if centred else pst}>" + "<br>".join(_inline(ln, link_style) for ln in run) + "</p>")
            run.clear()

        for ln in lines:
            m = _IMG_LINE_RX.match(ln.strip())
            if m:
                flush()
                out.append(_image_html(m.group(1), m.group(2), img_styles))
            else:
                run.append(ln)
        flush()
    return "\n".join(out)


def _header_line(key: str, title: str, partner: Optional[dict] = None) -> str:
    if key == "partner" and partner:
        return f"• in partnership with {partner['name']}"
    return f"• {section_label(key)} — {title}"


def issue_title(config: AppConfig, number: int, issue: Optional[dict] = None) -> str:
    """The issue's title; a special edition's suffix comes from its plan."""
    template = (config.amp.saturday.title_template if issue_kind(issue) == "saturday"
                else config.amp.title_template)
    title = template.format(number=number)
    if issue:
        try:
            suffix = (json.loads(issue.get("plan_json") or "{}") or {}).get("special_title", "")
        except ValueError:
            suffix = ""
        if suffix:
            title = f"{title} {suffix}"
    return title


def build_render_context(config: AppConfig, issue: dict) -> dict:
    """Everything both renders need, from the stored issue row."""
    sections = json.loads(issue.get("sections_json") or "{}")
    plan = json.loads(issue.get("plan_json") or "{}")
    partner = json.loads(issue.get("partner_json") or "null")
    amp = config.amp
    quote = (sections.get("greatest") or {}).get("opening_quote") or {}
    kind = issue_kind(issue)
    order = display_order(kind, sections)

    words = 0
    toc = []
    for key in order:
        if key == "partner":
            if partner:
                toc.append({"label": f"In Partnership with {partner['name']}", "title": "", "italic": True})
                words += word_count(partner.get("text", ""))
            continue
        sec = sections.get(key)
        if not sec:
            continue
        words += word_count(_section_text(sec))
        toc.append({"label": section_label(key, sec), "title": sec.get("title", ""), "italic": False})
    pages, minutes = reading_stats(words)
    issue_day = datetime.strptime(issue["issue_date"], "%Y-%m-%d")
    return {
        "title": issue_title(config, issue["issue_number"], issue),
        "issue_number": issue["issue_number"],
        "kind": kind,
        "order": order,
        "wednesday_theme": plan.get("wednesday_theme", ""),
        "theme": plan.get("theme", issue.get("theme", "")),
        "date_str": issue_day.strftime("%B %d, %Y"),
        "year": issue_day.year,
        "tagline": amp.tagline,
        "tagline_2": amp.tagline_2,
        "quote": quote,
        "pages": pages,
        "minutes": minutes,
        "toc": toc,
        "sections": sections,
        "partner": partner,
        "words": words,
        "logo_url": amp.logo_url,
        "masthead_url": amp.masthead_url,
        "masthead_link": amp.masthead_link,
        "signature_url": amp.signature_url,
        "facebook_group_url": amp.facebook_group_url,
        "twitter_url": amp.twitter_url,
        "instagram_url": amp.instagram_url,
        "playlist_url": amp.playlist_url,
        "read_online_url": amp.read_online_url,
        "footer_line": amp.footer_line,
        "copyright_name": amp.copyright_name,
        "address_lines": list(amp.address_lines),
    }


def _section_html(key: str, sec: dict, ctx: dict, styles: dict) -> str:
    out = []
    for para in sec.get("teaser") or []:
        out.append(f'<p style="{styles["center"]}"><strong><em>{_inline(para)}</em></strong></p>')
    sub = f'<br><em>{_inline(sec["subtitle"])}</em>' if sec.get("subtitle") else ""
    out.append(f'<p style="{styles["p"]}"><strong>• {_html.escape(section_label(key, sec))} — </strong>'
               f'<strong><em>{_inline(sec.get("title", ""))}</em></strong>{sub}</p>')
    if sec.get("byline"):
        out.append(f'<p style="{styles["p"]}"><em>By {_html.escape(sec["byline"])}</em></p>')
    body = sec.get("body", "")
    img = sec.get("image") if key == "greatest" else None
    if img and img.get("url"):
        parts = re.split(r"\n\s*\n", body.strip(), maxsplit=1)
        out.append(amp_markup_to_html(parts[0], styles=styles))
        out.append(_artist_image_html(img, styles))
        if len(parts) > 1:
            out.append(amp_markup_to_html(parts[1], styles=styles))
    else:
        out.append(amp_markup_to_html(body, styles=styles))
    if key == "ps" and ctx.get("signature_url"):
        out.append(f'<p style="{styles["p"]}padding-top:30px;"><img src="{_html.escape(ctx["signature_url"])}" '
                   f'alt="Paul" width="189" style="display:block;width:189px;max-width:40%;height:auto;border:0;"></p>')
    return "\n".join(out)


def _artist_image_html(img: dict, styles: dict) -> str:
    e = _html.escape
    credit = e(img.get("credit") or "")
    if img.get("page_url") and credit:
        credit = f'<a href="{e(img["page_url"], quote=True)}" style="{styles["caption_a"]}">{credit}</a>'
    cap = f'<p style="{styles["caption"]}">{credit}</p>' if credit else ""
    return (f'<p style="{styles["center"]}padding-bottom:4px;"><img src="{e(img["url"], quote=True)}" '
            f'alt="{e(img.get("alt") or "", quote=True)}" width="450" '
            f'style="display:block;margin:0 auto;width:450px;max-width:100%;height:auto;border:0;"></p>' + cap)


def _partner_html(partner: dict, styles: dict) -> str:
    text = re.sub(r"^\s*\*?•\*?\s*\*{0,3}in partnership with.*$", "", partner.get("text", ""),
                  count=1, flags=re.I | re.M)
    text = text.replace("❝", "").strip()
    head = (f'<p style="{styles["p"]}"><strong><em>• in partnership with {_html.escape(partner["name"])}'
            f'</em></strong></p>\n')
    # The partner's copy sits in the AMP's pale-yellow box, links in ink.
    inner = amp_markup_to_html(text, styles={**styles, "a": styles["box_a"]})
    return head + styles["box"].format(inner=inner)


_FONT = "font-family:Verdana,Geneva,sans-serif;"
_P = (f"margin:0;padding:10px 0;mso-margin-top-alt:10px;mso-margin-bottom-alt:10px;{_FONT}"
      "font-size:15px;line-height:1.5;font-weight:400;color:#222222;")
EMAIL_STYLES = {
    "p": _P,
    "center": _P + "text-align:center;",
    "a": "color:#0075ff;text-decoration:underline;font-weight:bold;word-break:break-word;",
    "rule": ('<table role="presentation" width="50%" align="center" cellpadding="0" cellspacing="0" border="0" '
             'style="margin:10px auto;"><tr><td style="border-top:2px solid #4c4c4c;font-size:0;line-height:0;'
             'height:1px;">&nbsp;</td></tr></table>'),
    # Partner box, as Issue 171: 14px/24px inset, #ffea96 on a 1px #ffcc00
    # border, 10px corners, 15px inner padding.
    "box": ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
            '<td style="padding:14px 24px;"><table role="presentation" width="100%" cellpadding="0" '
            'cellspacing="0" border="0" style="background-color:#ffea96;border:1px solid #ffcc00;'
            'border-radius:10px;"><tr><td valign="top" style="padding:15px;">\n{inner}\n'
            '</td></tr></table></td></tr></table>'),
    "box_a": "color:#222222;text-decoration:underline;font-weight:bold;word-break:break-word;",
    "caption": (f"margin:0;padding:0 0 10px;{_FONT}font-size:12px;line-height:1.4;color:#595959;"
                "text-align:center;"),
    "caption_a": "color:#595959;text-decoration:none;",
}
# Beehiiv's editor brings its own theme, so only alignment and the
# partner box travel.
BEEHIIV_STYLES = {
    "p": "", "center": "text-align:center;", "a": "", "rule": "<hr>",
    "box": ('<div style="margin:14px 24px;padding:15px;background-color:#ffea96;border:1px solid #ffcc00;'
            'border-radius:10px;">\n{inner}\n</div>'),
    "box_a": "color:#222222;",
    "caption": "text-align:center;font-size:12px;",
    "caption_a": "",
}


def render_body_html(ctx: dict, styles: dict) -> str:
    """The issue body shared by both renders (no masthead, no footer)."""
    out = []
    sp, sc, rule = styles["p"], styles["center"], styles["rule"]
    underscores = f'<p style="{sc}"><strong>___________________</strong></p>'
    out.append(f'<p style="{sc}"><strong><em>{_html.escape(ctx["tagline"])}</em></strong><br>'
               f'<strong><em>{_html.escape(ctx["tagline_2"])}</em></strong></p>')
    out.append(underscores)
    q = ctx.get("quote") or {}
    if q.get("text"):
        out.append(f'<p style="{sp}"><strong><em>"{_inline(q["text"])}"</em></strong><br>'
                   f'— {_html.escape(q.get("speaker", ""))}</p>')
    if ctx.get("kind") == "saturday" and (ctx.get("wednesday_theme") or ctx.get("theme")):
        out.append(f'<p style="{sc}"><strong><em>Wednesday was {_html.escape(ctx.get("wednesday_theme") or ctx["theme"])}. '
                   f'This weekend, put it to work.</em></strong></p>')
    out.append(rule)
    toc = [f'In This Issue... {ctx["pages"]} pages (about {ctx["minutes"]}ish minutes to read) You\'ll Get...']
    out.append(f'<p style="{sp}">{toc[0]}</p>')
    for item in ctx["toc"]:
        if item["italic"]:
            out.append(f'<p style="{sp}"><strong><em>• {_html.escape(item["label"])}</em></strong></p>')
        else:
            out.append(f'<p style="{sp}"><strong>• {_html.escape(item["label"])} — </strong>'
                       f'<strong><em>{_inline(item["title"])}</em></strong></p>')
    out.append(rule)
    if ctx.get("playlist_url"):
        out.append(f'<p style="{sc}"><a href="{_html.escape(ctx["playlist_url"])}" style="{styles["a"]}">'
                   f"Here’s the playlist</a></p>")
        out.append(rule)
    first = True
    for key in ctx.get("order") or SECTION_ORDER:
        if key == "partner":
            if ctx.get("partner"):
                out.append(rule)
                out.append(_partner_html(ctx["partner"], styles))
                out.append(rule)
                first = True  # the next piece follows the partner's closing rule
            continue
        sec = ctx["sections"].get(key)
        if not sec:
            continue
        if key == "ps":
            out.append(underscores)
        elif not first:
            out.append(rule)
        first = False
        out.append(_section_html(key, sec, ctx, styles))
    out.append(rule)
    out.append(f'<p style="{sp}">Thanks for reading. Give us your feedback.</p>')
    out.append(f'<p style="{sp}">And PLEASE, if you\'ve got any Music Artist friends, pass the TrueFans AMP™ on, '
               f'because...<strong> It’s Time... for a Change. Big Time. Past Time...</strong></p>')
    return "\n".join(out)


def render_issue(config: AppConfig, issue: dict) -> tuple[str, str, str]:
    """(email_html, beehiiv_body_html, plain_text) for a stored issue."""
    from weeklyamp.delivery.templates import get_env

    ctx = build_render_context(config, issue)
    body_email = render_body_html(ctx, EMAIL_STYLES)
    body_beehiiv = render_body_html(ctx, BEEHIIV_STYLES)
    email_html = get_env().get_template("amp_magazine.html.j2").render(
        body_html=body_email, preheader=ctx["theme"] and f"This week's theme: {ctx['theme']}",
        social=[(u, SOCIAL_ICONS[k], k) for k, u in (("facebook", ctx["facebook_group_url"]),
                                                     ("x", ctx["twitter_url"]),
                                                     ("instagram", ctx["instagram_url"])) if u],
        **{k: v for k, v in ctx.items() if k not in ("sections", "partner", "quote", "toc")},
    )
    return email_html, body_beehiiv, render_text(ctx)


# White social icons on the footer's black bar, as the Beehiiv theme sends.
SOCIAL_ICONS = {
    "facebook": "https://media.beehiiv.com/cdn-cgi/image/fit=scale-down,format=auto,onerror=redirect,quality=80/static_assets/facebook_light.png",
    "x": "https://media.beehiiv.com/cdn-cgi/image/fit=scale-down,format=auto,onerror=redirect,quality=80/static_assets/x_light.png",
    "instagram": "https://media.beehiiv.com/cdn-cgi/image/fit=scale-down,format=auto,onerror=redirect,quality=80/static_assets/instagram_light.png",
}


def render_text(ctx: dict) -> str:
    def plain(s: str) -> str:
        s = re.sub(r"^!\[[^\]]*\]\([^)]*\)\s*$", "", s or "", flags=re.M)
        s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", s)
        return re.sub(r"\*+", "", s).replace("> ", "")

    out = [ctx["title"], f'{ctx["tagline"]} {ctx["tagline_2"]}', ""]
    q = ctx.get("quote") or {}
    if q.get("text"):
        out += [f'"{q["text"]}"', f'— {q.get("speaker", "")}', ""]
    for key in ctx.get("order") or SECTION_ORDER:
        if key == "partner":
            if ctx.get("partner"):
                out += [f"IN PARTNERSHIP WITH {ctx['partner']['name'].upper()}",
                        plain(ctx["partner"].get("text", "")), ""]
            continue
        sec = ctx["sections"].get(key)
        if not sec:
            continue
        out += [plain(p) for p in sec.get("teaser") or []]
        out += ["", f"{section_label(key, sec).upper()} — {plain(sec.get('title', ''))}"]
        if sec.get("subtitle"):
            out.append(plain(sec["subtitle"]))
        if sec.get("byline"):
            out.append(f"By {sec['byline']}")
        out += ["", plain(sec.get("body", "")), ""]
    out += ["Thanks for reading.", "It's Time... for a Change. Big Time. Past Time...",
            "", "Unsubscribe: {{ unsubscribe_url }}"]
    return "\n".join(out)


# ---------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------

def get_issue(repo: Repository, issue_id: int) -> Optional[dict]:
    conn = repo._conn()
    try:
        row = conn.execute("SELECT * FROM amp_issues WHERE id = ?", (issue_id,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def get_issue_for_date(repo: Repository, on_date: date) -> Optional[dict]:
    conn = repo._conn()
    try:
        row = conn.execute("SELECT * FROM amp_issues WHERE issue_date = ?", (_iso(on_date),)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def list_issues(repo: Repository, limit: int = 30) -> list[dict]:
    conn = repo._conn()
    try:
        rows = conn.execute("SELECT * FROM amp_issues ORDER BY issue_date DESC LIMIT ?", (limit,)).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


_UPDATABLE = {
    "status", "progress", "theme", "plan_json", "sections_json", "partner_json", "flags_json",
    "flag_count", "html_content", "beehiiv_html", "text_content", "model", "input_tokens",
    "output_tokens", "web_searches", "cost_cents", "error", "beehiiv_post_id", "beehiiv_url",
    "beehiiv_pushed_at", "recipients", "sent_at", "approved_at", "updated_at",
}


def update_issue(repo: Repository, issue_id: int, **fields) -> None:
    fields = {k: v for k, v in fields.items() if k in _UPDATABLE}
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn = repo._conn()
    try:
        conn.execute(f"UPDATE amp_issues SET {cols} WHERE id = ?", (*fields.values(), issue_id))
        conn.commit()
    finally:
        conn.close()


def next_issue_number(repo: Repository, kind: str = "magazine", config: Optional[AppConfig] = None) -> int:
    """Each kind counts on its own: the magazine carries on from the archive,
    the Saturday issue from ``amp.saturday.first_number``."""
    conn = repo._conn()
    try:
        row = conn.execute("SELECT MAX(issue_number) AS n FROM amp_issues WHERE kind = ?", (kind,)).fetchone()
    finally:
        conn.close()
    db_last = int((dict(row) if row else {}).get("n") or 0)
    if kind == "saturday":
        first = config.amp.saturday.first_number if config else 1
        return max(first - 1, db_last) + 1
    pack_last = int(load_style_pack().get("last_issue_number") or 0)
    return max(pack_last, db_last) + 1


def issue_request(theme_hint: str = "", partner_name: str = "", hints: Optional[dict] = None,
                  special: str = "auto", group_links: str = "", greatest_revisit: str = "") -> str:
    return json.dumps({"theme_hint": theme_hint, "partner": partner_name, "hints": hints or {},
                       "special": special or "auto", "group_links": group_links,
                       "greatest_revisit": greatest_revisit})


def set_request(repo: Repository, issue_id: int, **changes) -> None:
    """Change some of an issue's request fields (the editor's choices)."""
    issue = get_issue(repo, issue_id)
    req = json.loads((issue or {}).get("request_json") or "{}")
    req.update(changes)
    conn = repo._conn()
    try:
        conn.execute("UPDATE amp_issues SET request_json = ? WHERE id = ?", (json.dumps(req), issue_id))
        conn.commit()
    finally:
        conn.close()


def create_issue(repo: Repository, on_date: date, issue_number: int = 0,
                 theme_hint: str = "", partner_name: str = "", hints: Optional[dict] = None,
                 kind: str = "magazine", special: str = "auto", group_links: str = "",
                 config: Optional[AppConfig] = None, greatest_revisit: str = "") -> dict:
    """Insert a queued row for ``on_date`` (or return the existing one)."""
    existing = get_issue_for_date(repo, on_date)
    if existing:
        return existing
    kind = kind if kind in KINDS else "magazine"
    number = issue_number or next_issue_number(repo, kind, config)
    request = issue_request(theme_hint, partner_name, hints, special, group_links, greatest_revisit)
    conn = repo._conn()
    try:
        conn.execute(
            """INSERT INTO amp_issues (issue_date, issue_number, status, progress, request_json, kind)
               VALUES (?, ?, 'queued', 'Waiting to start', ?, ?)""",
            (_iso(on_date), number, request, kind),
        )
        conn.commit()
    finally:
        conn.close()
    return get_issue_for_date(repo, on_date)


def latest_magazine_before(repo: Repository, on_date: date) -> Optional[dict]:
    """The most recent written magazine issue on or before ``on_date``: the
    Wednesday a Saturday issue puts to work."""
    conn = repo._conn()
    try:
        row = conn.execute(
            """SELECT * FROM amp_issues WHERE kind = 'magazine' AND issue_date <= ?
               AND plan_json != '' AND status != 'failed' ORDER BY issue_date DESC LIMIT 1""",
            (_iso(on_date),)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def recent_saturday_subjects(repo: Repository, limit: int = 200) -> list[str]:
    conn = repo._conn()
    try:
        rows = conn.execute(
            """SELECT plan_json FROM amp_issues WHERE kind = 'saturday' AND plan_json != ''
               ORDER BY issue_date DESC LIMIT ?""", (limit,)).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        try:
            secs = (json.loads(dict(r)["plan_json"] or "{}").get("sections") or {})
        except ValueError:
            continue
        out += [f'{SECTION_NAMES.get(k, k)}: {v.get("subject", "")}' for k, v in secs.items()
                if isinstance(v, dict) and k in ("move", "tool", "numbers")]
    return out


def recent_themes(repo: Repository, limit: int = 20) -> list[str]:
    conn = repo._conn()
    try:
        rows = conn.execute(
            "SELECT theme FROM amp_issues WHERE theme != '' AND kind = 'magazine' ORDER BY issue_date DESC LIMIT ?",
            (limit,)
        ).fetchall()
    finally:
        conn.close()
    return [dict(r)["theme"] for r in rows]


# ---------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------

def _allowed_urls(calls: list[AmpCall], stored: Optional[list[str]] = None) -> set[str]:
    """URLs the research actually saw: fetched pages and search hits."""
    urls: set[str] = set(stored or [])
    for c in calls:
        urls.update(_norm_url(e["url"]) for e in c.evidence if e.get("url"))
        urls.update(_norm_url(s["url"]) for s in c.search_urls if s.get("url"))
    return urls


def generate_issue(repo: Repository, config: AppConfig, issue_id: int,
                   sections_only: Optional[list[str]] = None) -> dict:
    """Plan, write, check and render one issue. Safe to call in a thread.

    ``sections_only`` rewrites just those sections of an existing draft,
    reusing its plan (the "regenerate this section" button).
    """
    issue = get_issue(repo, issue_id)
    if not issue:
        return {"error": "Issue not found"}
    if issue["status"] == "sent":
        return {"error": "Already sent"}
    request = json.loads(issue.get("request_json") or "{}")
    amp = config.amp
    calls: list[AmpCall] = []
    issue_date = datetime.strptime(issue["issue_date"], "%Y-%m-%d").date()
    number = issue["issue_number"]
    kind = issue_kind(issue)

    def progress(msg: str, status: str = "generating") -> None:
        update_issue(repo, issue_id, status=status, progress=msg)

    try:
        system = system_prompt(config)
        partner = json.loads(issue.get("partner_json") or "null") if sections_only else None
        greatest_seen = covered_greatest(repo, issue_id)
        picks_seen = past_picks(repo, issue_id)
        hints = request.get("hints") or {}
        revisit = (request.get("greatest_revisit") or "").strip() if kind == "magazine" else ""
        if revisit:  # the editor chose to revisit this artist on purpose
            greatest_seen = [g for g in greatest_seen if not repeat_of(revisit, [g])]
        wednesday = latest_magazine_before(repo, issue_date) if kind == "saturday" else None
        if not sections_only:
            if kind == "saturday":
                partner, special = None, None
                prompt = saturday_plan_prompt(issue_date, number, wednesday, request.get("theme_hint", ""),
                                              recent_saturday_subjects(repo), picks_seen)
            else:
                partner = pick_partner(config, number, request.get("partner", ""))
                special = special_for_request(config, issue_date, request.get("special", "auto"))
                prompt = plan_prompt(issue_date, number, partner, request.get("theme_hint", ""),
                                     hints, recent_themes(repo), greatest_seen, special, picks_seen)
            progress("Planning the issue: theme, subjects and sources")
            pcall = call_claude(config, system, prompt, web_search=amp.plan_web_searches, max_tokens=amp.max_tokens)
            calls.append(pcall)
            plan = extract_json(pcall.text) if not pcall.error else None
            if not plan or not plan.get("sections"):
                raise RuntimeError(pcall.error or "The plan came back without usable JSON.")
            if wednesday:
                plan["wednesday_theme"] = wednesday.get("theme", "")
                plan["wednesday_issue"] = wednesday.get("issue_number")
            if special:
                plan.update({"special": special["key"], "special_name": special["name"],
                             "special_title": special["title_suffix"],
                             "special_brief": special_brief(special, issue_date)})
            update_issue(repo, issue_id, theme=plan.get("theme", ""),
                         plan_json=json.dumps(plan, ensure_ascii=False),
                         partner_json=json.dumps(partner, ensure_ascii=False))
            # A fresh plan replaces every AI section, but the team's own
            # articles (and their flags) stay.
            old_sections = json.loads(issue.get("sections_json") or "{}")
            old_flags = json.loads(issue.get("flags_json") or "{}")
            sections: dict = {k: v for k, v in old_sections.items() if is_original(k)}
            flags: dict = {k: v for k, v in old_flags.items() if is_original(k)}
            evidence_store: dict = {}
        else:
            plan = json.loads(issue.get("plan_json") or "{}")
            sections = json.loads(issue.get("sections_json") or "{}")
            flags = json.loads(issue.get("flags_json") or "{}")
            evidence_store = json.loads(issue.get("evidence_json") or "{}")

        def ensure_new_greatest() -> None:
            """Hard guard: the plan's pick is checked in code, not just trusted."""
            rejected: list[str] = []
            for _ in range(2):
                g = (plan["sections"].get("greatest") or {})
                hit = repeat_of(g.get("subject", ""), greatest_seen)
                if not hit:
                    break
                rejected.append(f'{g.get("subject")} (covered as "{hit}")')
                progress("Greatest pick was already covered; choosing another")
                rcall = call_claude(config, system, replan_greatest_prompt(plan, rejected, greatest_seen),
                                    web_search=4, max_tokens=4000)
                calls.append(rcall)
                new = extract_json(rcall.text) if not rcall.error else None
                if new and new.get("subject"):
                    plan["sections"]["greatest"] = new
            update_issue(repo, issue_id, plan_json=json.dumps(plan, ensure_ascii=False))

        def ensure_new_picks(keys: list[str]) -> None:
            """Same hard guard for everything the issue recommends. A pick the
            editor named in their notes is theirs to repeat."""
            changed = False
            for key in keys:
                rejected: list[str] = []
                for _ in range(2):
                    p = (plan["sections"].get(key) or {})
                    hit = pick_repeat(p.get("subject", ""), ((p.get("source_urls") or []) + [""])[0], picks_seen)
                    if not hit or editor_asked(p.get("subject", ""), hints.get(key, "")):
                        break
                    rejected.append(f'{p.get("subject")} (recommended in {hit["where"]} as "{hit["label"]}")')
                    progress(f"{SECTION_NAMES[key]} pick was already recommended; choosing another")
                    rcall = call_claude(config, system, replan_pick_prompt(key, plan, rejected, picks_seen),
                                        web_search=4, max_tokens=4000)
                    calls.append(rcall)
                    new = extract_json(rcall.text) if not rcall.error else None
                    if new and new.get("subject"):
                        plan["sections"][key] = new
                        changed = True
            if changed:
                update_issue(repo, issue_id, plan_json=json.dumps(plan, ensure_ascii=False))

        todo = sections_only or ai_sections(kind)
        if revisit and "greatest" in todo:
            g = plan.setdefault("sections", {}).setdefault("greatest", {})
            if not repeat_of(g.get("subject", ""), [revisit]):
                g.update({"subject": revisit, "angle": "", "source_urls": []})
            first = first_profiled(revisit)
            plan.update({"greatest_revisit": revisit, "greatest_first": first,
                         "greatest_revisit_brief": revisit_brief(revisit, first)})
            update_issue(repo, issue_id, plan_json=json.dumps(plan, ensure_ascii=False))
        elif "greatest" in todo:
            for k in ("greatest_revisit", "greatest_first", "greatest_revisit_brief"):
                plan.pop(k, None)
        if "greatest" in todo and (plan.get("sections") or {}).get("greatest"):
            ensure_new_greatest()
        ensure_new_picks([k for k in todo if k in RECOMMEND_KEYS and (plan.get("sections") or {}).get(k)])
        for n, key in enumerate(todo, start=1):
            progress(f"Writing {SECTION_NAMES[key]} ({n} of {len(todo)})")
            research = SECTION_SPECS[key].get("research", True)
            wprompt = (saturday_write_prompt(key, plan, number, sections) if kind == "saturday"
                       else write_prompt(key, plan, number, partner))
            wcall = call_claude(
                config, system, wprompt,
                web_search=amp.write_web_searches if research else 0,
                web_fetch=amp.write_web_fetches if research else 0,
                max_tokens=amp.max_tokens,
            )
            calls.append(wcall)
            sec = extract_json(wcall.text) if not wcall.error else None
            if not sec or not sec.get("body"):
                sections[key] = {"title": (plan.get("sections", {}).get(key, {}) or {}).get("subject", ""),
                                 "teaser": [], "subtitle": "", "body": ""}
                flags[key] = [{"severity": "high", "excerpt": "", "check": "generation",
                               "problem": wcall.error or "The writer didn't return a usable section. Regenerate it."}]
                continue
            sec.setdefault("teaser", [])
            if isinstance(sec["teaser"], str):
                sec["teaser"] = [sec["teaser"]]
            if key == "greatest" and plan.get("greatest_revisit"):
                sec["revisit"] = {"name": plan["greatest_revisit"], "first": plan.get("greatest_first", "")}
                if "revisit" not in sec.get("title", "").lower():
                    sec["title"] = f'{sec.get("title", "").rstrip()} (Revisited)'.strip()
            sections[key] = sec
            evidence = [{"url": e["url"], "title": e["title"], "text": e["text"][:40000]} for e in wcall.evidence]
            evidence_store[key] = evidence

            progress(f"Fact-checking {SECTION_NAMES[key]} ({n} of {len(todo)})")
            allowed = _allowed_urls(calls, evidence_store.get("_allowed"))
            evidence_store["_allowed"] = sorted(allowed)
            sec_flags = mechanical_checks(key, sec, evidence, allowed, check_links=amp.check_links)
            if key == "greatest":
                hit = repeat_of(sec.get("artist_name") or sec.get("title", ""), greatest_seen) or \
                    repeat_of(((plan.get("sections") or {}).get("greatest") or {}).get("subject", ""), greatest_seen)
                listed = "" if hit else listed_only(sec.get("artist_name") or
                                                    ((plan.get("sections") or {}).get("greatest") or {}).get("subject", ""))
                if listed:
                    sec_flags.append({"severity": "medium", "excerpt": listed, "check": "repeat",
                                      "problem": "This artist was named once in a list, never profiled. "
                                                 "Fine to profile, but it's your call."})
                if hit:
                    sec_flags.append({"severity": "high", "excerpt": sec.get("artist_name") or sec.get("title", ""),
                                      "check": "repeat",
                                      "problem": f'This artist has already been profiled in the AMP ("{hit}"). '
                                                 "Rewrite this section to pick someone new."})
            if key in RECOMMEND_KEYS:
                p = (plan.get("sections") or {}).get(key) or {}
                main_url = ((p.get("source_urls") or []) +
                            [x.get("url", "") for x in (sec.get("sources") or []) if isinstance(x, dict)] + [""])[0]
                sec_flags += repeat_flags(key, p.get("subject", ""), sec.get("title", ""), main_url,
                                          picks_seen, hints.get(key, ""))
            if key == "greatest" and amp.artist_images:
                progress(f"Finding a free photo for {SECTION_NAMES[key]}")
                img_flag = attach_artist_image(sec, plan)
                if img_flag:
                    sec_flags.append(img_flag)
            if research or evidence:
                vcall = call_claude(config, "You are a careful, literal fact-checker.",
                                    verify_prompt(key, sec, evidence, (partner or {}).get("name", "")),
                                    model=amp.verify_model or amp.model, effort=amp.verify_effort,
                                    max_tokens=8000)
                calls.append(vcall)
                verdict = extract_json(vcall.text) or {}
                if vcall.error:
                    sec_flags.append({"severity": "medium", "excerpt": "", "check": "fact-check",
                                      "problem": f"Fact-check didn't run: {vcall.error}"})
                for f in verdict.get("flags") or []:
                    if isinstance(f, dict) and f.get("problem"):
                        f["check"] = "fact-check"
                        sec_flags.append(f)
            flags[key] = sec_flags

        if kind == "saturday":
            group = group_section(request.get("group_links", ""))
            if group:
                sections["group"] = group
            else:
                sections.pop("group", None)

        prev = {"input_tokens": issue.get("input_tokens") or 0, "output_tokens": issue.get("output_tokens") or 0,
                "web_searches": issue.get("web_searches") or 0, "cost_cents": issue.get("cost_cents") or 0} \
            if sections_only else {"input_tokens": 0, "output_tokens": 0, "web_searches": 0, "cost_cents": 0}
        flag_count = sum(1 for fl in flags.values() for f in fl if f.get("severity") in ("high", "medium"))
        update_issue(
            repo, issue_id,
            sections_json=json.dumps(sections, ensure_ascii=False),
            flags_json=json.dumps(flags, ensure_ascii=False),
            flag_count=flag_count,
            model=amp.model,
            input_tokens=prev["input_tokens"] + sum(c.input_tokens + c.cache_read_tokens for c in calls),
            output_tokens=prev["output_tokens"] + sum(c.output_tokens for c in calls),
            web_searches=prev["web_searches"] + sum(c.searches for c in calls),
            cost_cents=prev["cost_cents"] + estimate_cost_cents(calls, config),
        )
        _save_evidence(repo, issue_id, evidence_store)
        rerender(repo, config, issue_id)
        progress("Ready for review", status="draft")
        update_issue(repo, issue_id, error="")
        return {"ok": True, "flags": flag_count}
    except Exception as e:  # keep the row honest about what happened
        logger.exception("amp: generation failed for issue %s", issue_id)
        update_issue(repo, issue_id, status="failed", progress="Failed", error=str(e)[:500],
                     cost_cents=(issue.get("cost_cents") or 0) + estimate_cost_cents(calls, config))
        return {"error": str(e)}


def _save_evidence(repo: Repository, issue_id: int, evidence: dict) -> None:
    conn = repo._conn()
    try:
        conn.execute("UPDATE amp_issues SET evidence_json = ? WHERE id = ?",
                     (json.dumps(evidence, ensure_ascii=False), issue_id))
        conn.commit()
    finally:
        conn.close()


def rerender(repo: Repository, config: AppConfig, issue_id: int) -> None:
    issue = get_issue(repo, issue_id)
    if not issue or not issue.get("sections_json"):
        return
    email_html, beehiiv_html, text = render_issue(config, issue)
    update_issue(repo, issue_id, html_content=email_html, beehiiv_html=beehiiv_html, text_content=text)


def save_section_edit(repo: Repository, config: AppConfig, issue_id: int, key: str,
                      title: str, subtitle: str, teaser: str, body: str,
                      image_url: Optional[str] = None, image_credit: str = "",
                      edited_by: str = "") -> list[dict]:
    """Store a human edit, re-run the mechanical checks, re-render.

    The model fact-check isn't re-run on an edit: the editor is the
    fact-checker now. Earlier fact-check flags are kept for reference.
    """
    issue = get_issue(repo, issue_id)
    if not issue or issue["status"] == "sent" or key not in ai_sections(issue_kind(issue)):
        return []
    sections = json.loads(issue.get("sections_json") or "{}")
    flags = json.loads(issue.get("flags_json") or "{}")
    store = json.loads(issue.get("evidence_json") or "{}")
    evidence = store.get(key, [])
    sec = dict(sections.get(key) or {})
    sec.update({"title": title.strip(), "subtitle": subtitle.strip(), "body": body.replace("\r\n", "\n").strip(),
                "teaser": [t.strip() for t in re.split(r"\n\s*\n", teaser.replace("\r\n", "\n")) if t.strip()]})
    if edited_by:
        sec["edited_by"], sec["edited_at"] = edited_by, _now()
    if key == "greatest" and image_url is not None:
        url = image_url.strip()
        old = sec.get("image") or {}
        if not url:
            sec.pop("image", None)
        elif url != old.get("url") or image_credit.strip() != old.get("credit", ""):
            same = url == old.get("url")
            sec["image"] = {**(old if same else {}), "url": url, "alt": old.get("alt") or sec.get("artist_name", ""),
                            "credit": image_credit.strip()}
            if not same:
                sec["image"].pop("page_url", None)
    sections[key] = sec
    allowed = set(store.get("_allowed") or [])
    mech = mechanical_checks(key, sec, evidence, allowed, check_links=False)
    if key == "greatest" and not (sec.get("image") or {}).get("url"):
        mech.append({"severity": "medium", "excerpt": "", "check": "image",
                     "problem": "The Greatest piece has no photo of the artist."})
    # Keep a fact-check flag only while the words it was about are still
    # there: an edit that cuts the line has dealt with it.
    now = _norm_text(_section_text(sec))
    kept = [f for f in flags.get(key, []) if f.get("check") == "fact-check"
            and (not f.get("excerpt") or _norm_text(f["excerpt"]) in now)]
    for f in kept:
        f["note"] = "Raised before your edit."
    flags[key] = mech + kept
    flag_count = sum(1 for fl in flags.values() for f in fl if f.get("severity") in ("high", "medium"))
    update_issue(repo, issue_id, sections_json=json.dumps(sections, ensure_ascii=False),
                 flags_json=json.dumps(flags, ensure_ascii=False), flag_count=flag_count,
                 status="draft" if issue["status"] == "approved" else issue["status"])
    rerender(repo, config, issue_id)
    return flags[key]


def original_checks(section: dict) -> list[dict]:
    """The house-rule checks that apply to a human-written piece.

    No evidence or word-count checks: the writer is the source, and an
    original runs as long as it needs to.
    """
    flags: list[dict] = []
    text = _section_text(section).lower()

    def flag(sev: str, excerpt: str, problem: str) -> None:
        flags.append({"severity": sev, "excerpt": excerpt[:300], "problem": problem, "check": "mechanical"})

    if not (section.get("body") or "").strip():
        flag("high", "", "The article is empty.")
    for phrase in BANNED_PHRASES:
        if re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", text):
            flag("low", phrase, "On the voice guide's banned list. Fine if it's deliberate.")
    if re.search(r"\b80\s*/\s*20\b|\b80\s*%|\beighty percent", text):
        flag("high", "80/20", "Looks like the old 80/20 artist split. CONNECT is 92/8, and the AMP shouldn't quote splits.")
    if re.search(r"connect[^.]{0,60}\btip", text):
        flag("high", "tip", "TrueFans CONNECT is a donation, never a tip.")
    return flags


def save_original(repo: Repository, config: AppConfig, issue_id: int, key: str = "", *,
                  label: str, title: str, subtitle: str = "", teaser: str = "", body: str = "",
                  byline: str = "", after: str = "", author_id: int = 0, edited_by: str = "") -> str:
    """Add an original article (blank ``key``) or update one. Returns its key."""
    issue = get_issue(repo, issue_id)
    if not issue or issue["status"] in ("sent", "queued", "generating"):
        return ""
    kind = issue_kind(issue)
    sections = json.loads(issue.get("sections_json") or "{}")
    flags = json.loads(issue.get("flags_json") or "{}")
    if key:
        if not is_original(key) or key not in sections:
            return ""
        sec = dict(sections[key])
    else:
        n = max([int(k[len(ORIGINAL_PREFIX):]) for k in originals(sections)
                 if k[len(ORIGINAL_PREFIX):].isdigit()] or [0]) + 1
        key = f"{ORIGINAL_PREFIX}{n}"
        sec = {"original": True, "author_id": author_id, "created_by": edited_by, "created_at": _now()}
    sec.update({
        "label": label.strip() or "TrueFans Original",
        "title": title.strip(), "subtitle": subtitle.strip(), "byline": byline.strip(),
        "body": body.replace("\r\n", "\n").strip(),
        "teaser": [t.strip() for t in re.split(r"\n\s*\n", teaser.replace("\r\n", "\n")) if t.strip()],
        "after": after if after in section_order(kind) else default_after(kind),
    })
    if edited_by:
        sec["edited_by"], sec["edited_at"] = edited_by, _now()
    sections[key] = sec
    flags[key] = original_checks(sec)
    flag_count = sum(1 for fl in flags.values() for f in fl if f.get("severity") in ("high", "medium"))
    update_issue(repo, issue_id, sections_json=json.dumps(sections, ensure_ascii=False),
                 flags_json=json.dumps(flags, ensure_ascii=False), flag_count=flag_count,
                 status="draft" if issue["status"] == "approved" else issue["status"])
    rerender(repo, config, issue_id)
    return key


def remove_original(repo: Repository, config: AppConfig, issue_id: int, key: str) -> bool:
    issue = get_issue(repo, issue_id)
    if not issue or issue["status"] in ("sent", "queued", "generating") or not is_original(key):
        return False
    sections = json.loads(issue.get("sections_json") or "{}")
    flags = json.loads(issue.get("flags_json") or "{}")
    if key not in sections:
        return False
    sections.pop(key)
    flags.pop(key, None)
    flag_count = sum(1 for fl in flags.values() for f in fl if f.get("severity") in ("high", "medium"))
    update_issue(repo, issue_id, sections_json=json.dumps(sections, ensure_ascii=False),
                 flags_json=json.dumps(flags, ensure_ascii=False), flag_count=flag_count,
                 status="draft" if issue["status"] == "approved" else issue["status"])
    rerender(repo, config, issue_id)
    return True


def _is_stale(issue: dict, minutes: int = 30) -> bool:
    """A 'generating' row nobody has touched for a while was orphaned by a
    restart (the work runs in a thread inside the web process)."""
    try:
        ts = datetime.fromisoformat(issue.get("updated_at") or "")
    except ValueError:
        return True
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - ts > timedelta(minutes=minutes)


def start_generation(repo: Repository, config: AppConfig, issue_id: int,
                     sections_only: Optional[list[str]] = None) -> bool:
    """Run :func:`generate_issue` in a background thread.

    An issue takes several minutes (research is slow), far longer than a
    web request should hang. The row's ``status``/``progress`` columns are
    the progress report the review desk polls.
    """
    issue = get_issue(repo, issue_id)
    if not issue or issue["status"] == "sent":
        return False
    if issue["status"] == "generating" and not _is_stale(issue):
        return False
    update_issue(repo, issue_id, status="generating", progress="Starting", error="")
    t = threading.Thread(target=generate_issue, args=(repo, config, issue_id, sections_only),
                         name=f"amp-issue-{issue_id}", daemon=True)
    t.start()
    return True


# ---------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------

def approve(repo: Repository, issue_id: int) -> bool:
    issue = get_issue(repo, issue_id)
    if not issue or issue["status"] not in ("draft",):
        return False
    update_issue(repo, issue_id, status="approved", approved_at=_now())
    return True


def push_to_beehiiv(repo: Repository, config: AppConfig, issue_id: int) -> dict:
    """Create the issue as a *draft* post in Beehiiv. Never sends."""
    from weeklyamp.delivery.beehiiv import BeehiivClient, BeehiivError

    issue = get_issue(repo, issue_id)
    if not issue or not issue.get("beehiiv_html"):
        return {"error": "Nothing rendered yet."}
    if not config.amp.beehiiv_api_key:
        return {"error": "BEEHIIV_API_KEY isn't set."}
    plan = json.loads(issue.get("plan_json") or "{}")
    try:
        post = BeehiivClient(config.amp.beehiiv_api_key, config.amp.beehiiv_publication_id).create_draft(
            title=issue_title(config, issue["issue_number"], issue),
            subtitle=plan.get("theme_line", "") or f"This week's theme: {issue.get('theme', '')}",
            body_html=issue["beehiiv_html"],
        )
    except BeehiivError as e:
        return {"error": str(e)}
    update_issue(repo, issue_id, beehiiv_post_id=post.get("id", ""), beehiiv_url=post.get("web_url", ""),
                 beehiiv_pushed_at=_now())
    return {"ok": True, "post_id": post.get("id", "")}


def send_test(repo: Repository, config: AppConfig, issue_id: int, emails: list[str]) -> dict:
    """Send the DISPATCH render to test addresses through DISPATCH's SMTP."""
    from weeklyamp.delivery.smtp_sender import SMTPSender

    issue = get_issue(repo, issue_id)
    if not issue or not issue.get("html_content"):
        return {"error": "Nothing rendered yet."}
    if not config.email.enabled:
        return {"error": "Email sending is off in DISPATCH (email.enabled / SMTP settings), so tests can't go out yet."}
    sender = SMTPSender(config.email)
    subject = f"[TEST] {issue_title(config, issue['issue_number'], issue)}"
    html = issue["html_content"].replace("{{ unsubscribe_url }}", "#").replace("{{ preferences_url }}", "#")
    ok = sum(1 for e in emails if sender.send_single(e, subject, html, issue["text_content"]))
    return {"ok": ok == len(emails), "sent": ok, "failed": len(emails) - ok}


def send_issue(repo: Repository, config: AppConfig, issue_id: int) -> dict:
    """Send an approved issue to the DISPATCH AMP edition's subscribers."""
    from weeklyamp.delivery.smtp_sender import SMTPSender

    issue = get_issue(repo, issue_id)
    if not issue:
        return {"skipped": "not found"}
    if issue["status"] == "sent":
        return {"skipped": "already sent"}
    if issue["status"] != "approved":
        return {"skipped": "approve it first"}
    if issue_kind(issue) == "saturday":
        if not config.amp.saturday.enabled:
            return {"skipped": "amp.saturday.enabled is false in config"}
        edition = config.amp.saturday.edition_slug
    else:
        if not config.amp.enabled:
            return {"skipped": "amp.enabled is false in config"}
        edition = config.amp.edition_slug
    recipients = repo.get_subscribers_for_edition(edition)
    if not recipients:
        return {"skipped": f"no subscribers on the '{edition}' edition"}
    sender = SMTPSender(config.email)
    result = sender.send_bulk(
        recipients=recipients,
        subject=issue_title(config, issue["issue_number"], issue),
        html_body=issue["html_content"],
        plain_text=issue["text_content"],
        site_domain=config.site_domain,
    )
    sent = int(result.get("sent", 0))
    if sent:
        update_issue(repo, issue_id, status="sent", recipients=sent, sent_at=_now())
    return result
