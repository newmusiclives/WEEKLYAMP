"""Don't recommend the same thing twice: the DISPATCH editions' past-use guard.

The AMP checks every pick against its archive (amp_magazine.pick_repeat). The
daily editions get the same treatment here, for the sections whose job is to
point the reader at something: a book, a film, an artist, an album, a track,
a piece of gear. Before a draft is written, the writer is told everything the
section (and its sister sections, across every edition: Fan, Artist, Venue,
Industry and the local/genre/artist cuts) has already featured. After it is
written, the draft's picks are checked in code; a repeat gets one rewrite with
the repeats named, the same way a repeated Greatest artist is replanned.

Picks are read from earlier drafts: the headline, **bold** names and linked
titles. Run-in labels ("**Listen first:**") and the section's own prompt
labels are template, not picks, and are ignored.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from weeklyamp.content.amp_magazine import _name_tokens, _sig_tokens, pick_repeat
from weeklyamp.db.repository import Repository

logger = logging.getLogger(__name__)

# Sister sections share one memory: an artist profiled in Greatest shouldn't
# turn up as next week's Spotlight. ``days`` = how far back a repeat counts
# (None = for good). New tracks and albums churn, so music picks rest a
# season rather than for ever.
GROUPS: dict[str, dict] = {
    "works": {"slugs": ("recommends", "music_movies", "gear_garage"), "days": None},
    "artists": {"slugs": ("greatest_songwriters", "artist_spotlight"), "days": None},
    "music": {"slugs": ("hidden_tracks", "vinyl_vault", "weekend_playlist", "playlist_picks", "music_discovery",
                        "reader_picks", "album_countdown", "throwback_thursday", "new_music_friday",
                        "cover_stories", "lyrics_unpacked"), "days": 120},
    "spotlights": {"slugs": ("fan_spotlight", "startup_spotlight", "venue_spotlight"), "days": None},
}
_GROUP_OF = {slug: name for name, g in GROUPS.items() for slug in g["slugs"]}

MAX_DRAFTS = 400        # per group, newest first
MAX_LISTED = 200        # labels shown to the writer
# Run-in labels the prompts ask for; never a pick.
TEMPLATE_LABELS = {"listen first", "start here", "who this is for", "next step", "why it matters", "the takeaway",
                   "try this", "your move", "bottom line", "fun fact", "deep cut", "essential listening"}

_HEADLINE = re.compile(r"^\s*#{1,3}\s+(.+?)\s*$", re.M)
_BOLD = re.compile(r"\*\*([^*\n]{3,90})\*\*")
_CTA = re.compile(r"(?i)^(get|click|tap|read|listen|watch|buy|learn|check|visit|see|stream|download|order|grab|"
                  r"find|start|sign|join|try|here|more|link|this)\b")
_LINK = re.compile(r"\[([^\]\n]{3,120})\]\((https?://[^)\s]+)\)")


def is_tracked(section_slug: str) -> bool:
    return section_slug in _GROUP_OF


def _clean(label: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*_`#>]", "", label)).strip(" .,:;!?-–—\"'“”")


def _template_labels(section_slug: str) -> set[str]:
    try:
        from weeklyamp.core.config import get_prompt_template
        text = get_prompt_template(section_slug) or ""
    except Exception:
        text = ""
    return TEMPLATE_LABELS | {" ".join(_name_tokens(b)) for b in _BOLD.findall(text)} | \
        {" ".join(_name_tokens(section_slug.replace("_", " ")))}


def extract_picks(content: str, section_slug: str = "") -> list[tuple[str, str]]:
    """(label, url) for every candidate pick in a draft."""
    out: list[tuple[str, str]] = []
    m = _HEADLINE.search(content or "")
    if m:
        out.append((_clean(m.group(1)), ""))
    for b in _BOLD.findall(content or ""):
        b = b.strip()
        if b.endswith(":") or len(b.split()) > 10:
            continue  # a run-in label or a whole sentence, not a name
        out.append((_clean(b), ""))
    for text, url in _LINK.findall(content or ""):
        # "Get it here" names nothing: such links count by their address alone.
        out.append((url if _CTA.match(text.strip()) else _clean(text), url))
    skip = _template_labels(section_slug)
    return [(lbl, url) for lbl, url in out
            if lbl and (_sig_tokens(lbl) or url) and " ".join(_name_tokens(lbl)) not in skip]


def section_history(repo: Repository, section_slug: str, exclude_issue_id: Optional[int] = None) -> list[dict]:
    """Earlier picks for this section's group, newest first, in the AMP pick
    shape: ``{"key", "label", "url", "date", "where"}``."""
    group = _GROUP_OF.get(section_slug)
    if not group:
        return []
    slugs = GROUPS[group]["slugs"]
    days = GROUPS[group]["days"]
    sql = ("SELECT d.issue_id, d.section_slug, d.content, d.created_at, i.issue_number, i.edition_slug "
           "FROM drafts d LEFT JOIN issues i ON i.id = d.issue_id "
           f"WHERE d.section_slug IN ({', '.join('?' * len(slugs))}) AND d.status != 'rejected' AND d.issue_id != ?")
    params: list = [*slugs, exclude_issue_id or -1]
    if days:
        sql += " AND d.created_at >= ?"
        params.append((datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S"))
    sql += " ORDER BY d.created_at DESC, d.id DESC LIMIT ?"
    params.append(MAX_DRAFTS)
    conn = repo._conn()
    try:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()

    picks: list[dict] = []
    for r in rows:
        labels = dict.fromkeys(extract_picks(r.get("content") or "", r["section_slug"]))
        edition = (r.get("edition_slug") or "").replace("_", " ").title()
        where = f'{edition + " " if edition else ""}Issue {r.get("issue_number") or r.get("issue_id")} ' \
                f'({str(r.get("created_at") or "")[:10]}, {r["section_slug"].replace("_", " ")})'
        for lbl, url in labels:
            picks.append({"key": "recommends", "label": lbl, "url": url,
                          "date": str(r.get("created_at") or "")[:10], "where": where})
    return picks


def history_note(picks: list[dict]) -> str:
    labels = list(dict.fromkeys(p["label"] for p in picks))[:MAX_LISTED]
    if not labels:
        return ""
    return ("\n\nALREADY FEATURED in earlier TrueFans DISPATCH issues (this section and its sister sections, every "
            "edition). Do NOT recommend, feature or profile any of these again; choose something new:\n"
            + "\n".join(f"- {lbl}" for lbl in labels))


def find_repeats(content: str, picks: list[dict], section_slug: str = "") -> list[tuple[str, dict]]:
    """(label in the new draft, the earlier pick it repeats)."""
    out = []
    for lbl, url in extract_picks(content, section_slug):
        hit = pick_repeat("" if lbl.startswith("http") else lbl, url, picks)
        if hit and not any(lbl == o[0] for o in out):
            out.append((lbl, hit))
    return out


def draft_without_repeats(repo: Repository, section_slug: str, issue_id: Optional[int], prompt: str,
                          generate: Callable[[str], tuple]) -> tuple[tuple, str]:
    """Run ``generate(prompt)`` with the section's history added; if the draft
    still repeats an earlier pick, rewrite it once with the repeats named.
    Returns ``(generate's result, the prompt actually used)``. Sections that
    don't recommend anything pass straight through."""
    if not is_tracked(section_slug):
        return generate(prompt), prompt
    try:
        picks = section_history(repo, section_slug, issue_id)
    except Exception:  # never let the guard stop a draft
        logger.exception("Past-use history failed for %s", section_slug)
        picks = []
    if not picks:
        return generate(prompt), prompt
    prompt = prompt + history_note(picks)
    result = generate(prompt)
    repeats = find_repeats((result or ("",))[0] or "", picks, section_slug)
    if not repeats:
        return result, prompt
    named = "\n".join(f'- "{lbl}" (already featured in {hit["where"]})' for lbl, hit in repeats)
    logger.info("Draft for %s repeated %d earlier pick(s); rewriting once", section_slug, len(repeats))
    retry_prompt = (prompt + "\n\nYOUR FIRST DRAFT REPEATED EARLIER PICKS:\n" + named +
                    "\nWrite the whole section again with new picks in their place. Everything else stays the same.")
    retry = generate(retry_prompt)
    if not (retry or ("",))[0] or not str(retry[0]).strip():
        return result, prompt
    left = find_repeats(retry[0], picks, section_slug)
    if left:
        logger.warning("Draft for %s still repeats after rewrite: %s", section_slug, "; ".join(l for l, _h in left))
    return retry, retry_prompt
