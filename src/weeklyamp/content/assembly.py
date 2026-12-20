"""Combine approved drafts into final newsletter HTML."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime

import markdown

from weeklyamp.content.sections import get_section_map
from weeklyamp.web.sanitize import sanitize_html
from weeklyamp.core.models import AppConfig
from weeklyamp.db.repository import Repository
from weeklyamp.delivery.templates import (
    render_guest_section,
    render_newsletter,
    render_section,
    render_sponsor_block,
    render_submission_section,
)

logger = logging.getLogger(__name__)


def _engagement_plain(label: str, poll: dict) -> str:
    """Plain-text rendering of a poll or trivia block.

    The HTML version links each option to a per-recipient vote URL; plain
    text just enumerates them, since there is nothing to click.
    """
    try:
        options = json.loads(poll.get("options_json") or "[]")
    except (ValueError, TypeError):
        options = []
    lines = "\n".join(f"  {i + 1}. {opt}" for i, opt in enumerate(options))
    return f"--- {label}: {poll.get('question_text', '')} ---\n{lines}\n"


def _get_issue_date_context(issue: dict) -> dict:
    """Extract day, date, and week context from an issue."""
    # Try to get the publish date or send_day from the issue
    publish_date = issue.get("publish_date")
    send_day = issue.get("send_day", "")

    if publish_date:
        if isinstance(publish_date, str):
            try:
                dt = datetime.fromisoformat(publish_date.replace("Z", "+00:00"))
            except ValueError:
                dt = datetime.now()
        else:
            dt = publish_date
    else:
        dt = datetime.now()

    # Use the actual date for day name and date string — send_day is only
    # a scheduling hint, not the real calendar day.
    day_name = dt.strftime("%A")
    week_number = dt.isocalendar()[1]
    month_name = dt.strftime("%B")
    year = dt.year
    date_str = dt.strftime("%B %d, %Y")

    return {
        "day_name": day_name,
        "week_number": week_number,
        "month_name": month_name,
        "year": year,
        "date_str": date_str,
    }


def _generate_welcome_intro(
    issue: dict,
    section_summaries: list[dict],
    config: AppConfig,
    edition_name: str = "",
) -> str:
    """Generate an AI-written welcome intro specific to this issue."""
    from weeklyamp.content.generator import generate_draft

    date_ctx = _get_issue_date_context(issue)

    # Build highlights from the first few section summaries
    highlights = []
    for s in section_summaries[:3]:
        highlights.append(f"- {s['display_name']}: {s['summary']}")
    highlights_text = "\n".join(highlights) if highlights else "- A fresh collection of insights and stories"

    audience_note = ""
    if edition_name:
        if "fan" in edition_name.lower():
            audience_note = "Your readers are music fans and listeners who love discovering stories behind the music."
        elif "artist" in edition_name.lower():
            audience_note = "Your readers are independent artists and songwriters looking to level up their craft and career."
        elif "industry" in edition_name.lower():
            audience_note = "Your readers are music industry professionals who need actionable insights and data."

    prompt = f"""Write a warm, engaging welcome intro for the {edition_name + ' of ' if edition_name else ''}{config.newsletter.name}.

This is Issue #{issue['issue_number']}, going out on {date_ctx['day_name']}, {date_ctx['date_str']} (Week {date_ctx['week_number']} of {date_ctx['year']}).
{audience_note}

Here are the highlights from this issue:
{highlights_text}

Requirements:
- Write exactly 2 short paragraphs (3-4 sentences total)
- First paragraph: greet readers warmly, reference the specific day and time of week naturally (not robotically)
{f'- Mention this is the {edition_name} so readers know which edition they are reading' if edition_name else ''}
- Second paragraph: tease 1-2 highlights from this issue to hook the reader
- Tone: friendly, conversational, energetic — like a trusted friend who's excited to share
- Do NOT use generic filler. Be specific to THIS issue.
- Do NOT include any heading or title — just the two paragraphs
- Write in plain text (no markdown formatting)"""

    try:
        content, _ = generate_draft(prompt, config, max_tokens_override=300)
        return content.strip()
    except Exception:
        logger.warning("Failed to generate welcome intro — using fallback", exc_info=True)
        ed_label = f" ({edition_name})" if edition_name else ""
        return f"Welcome to Issue #{issue['issue_number']} of {config.newsletter.name}{ed_label}! Here's what we've got for you this {date_ctx['day_name']}."


def _generate_ps_closing(
    issue: dict,
    section_summaries: list[dict],
    config: AppConfig,
    edition_name: str = "",
) -> str:
    """Generate an AI-written PS closing from Paul Saunders, unique to this issue."""
    from weeklyamp.content.generator import generate_draft

    date_ctx = _get_issue_date_context(issue)

    # Provide section context for the PS to reference
    sections_context = []
    for s in section_summaries:
        sections_context.append(f"- {s['display_name']}: {s['summary']}")
    sections_text = "\n".join(sections_context) if sections_context else "- General music industry coverage"

    edition_context = f" ({edition_name})" if edition_name else ""

    audience_note = ""
    if edition_name:
        if "fan" in edition_name.lower():
            audience_note = "Your audience is music fans and listeners — speak to their passion and curiosity."
        elif "artist" in edition_name.lower():
            audience_note = "Your audience is independent artists and songwriters — speak to their creative journey and career growth."
        elif "industry" in edition_name.lower():
            audience_note = "Your audience is music industry professionals — speak to business insights and staying ahead."

    prompt = f"""Write a brief, personal PS closing note from Paul Saunders, Founder of TrueFans CONNECT, for this specific issue of {config.newsletter.name}{edition_context}.

This is Issue #{issue['issue_number']}, {date_ctx['day_name']} {date_ctx['date_str']}.
{audience_note}

The sections covered in this issue:
{sections_text}

Requirements:
- Start with "PS —" (the signature sign-off)
- Sign off as "Paul Saunders, Founder — TrueFans CONNECT"
- Write 2-3 sentences maximum between the opening PS and the sign-off
- Make it feel personal and specific to THIS issue — reference or reflect on one thing from the content
- Can include: a personal thought, a call to action, a question for readers, or a behind-the-scenes note
- Tone: genuine, warm, slightly informal — like a handwritten note at the bottom of a letter
- Each issue's PS must feel different and unique — never generic
- Do NOT repeat the section titles verbatim
- Write in plain text (no markdown)"""

    try:
        content, _ = generate_draft(prompt, config, max_tokens_override=200)
        # Ensure it starts with "PS"
        content = content.strip()
        if not content.upper().startswith("PS"):
            content = "PS — " + content
        return content
    except Exception:
        logger.warning("Failed to generate PS closing — using fallback", exc_info=True)
        return f"PS — Thanks for reading Issue #{issue['issue_number']}{edition_context}. See you next time."


def assemble_newsletter(
    repo: Repository, issue_id: int, config: AppConfig,
    subscriber_id: int | None = None,
    preheader_text: str = "",
) -> tuple[str, str]:
    """Assemble approved drafts into final HTML.

    When ``subscriber_id`` is provided AND
    ``config.genre_preferences.weight_sections_by_genre`` is on, sections
    are reordered by the subscriber's combined genre + click affinity
    via :class:`GenreEngine.rank_sections_for_subscriber`. Otherwise the
    static editorial ``sort_order`` is used. Per-subscriber assembly is
    cheap (~one GenreEngine call) but only worth doing in delivery code
    paths that already loop per-subscriber (e.g. SMTP single-send) —
    bulk-sender APIs that fan out one HTML to many recipients can stick
    with the unpersonalized form.

    Returns (html_content, plain_text).
    """
    issue = repo.get_issue(issue_id)
    if not issue:
        raise ValueError(f"Issue {issue_id} not found")

    # Resolve edition name for edition-aware prompts
    edition_slug = issue.get("edition_slug", "")
    edition_name = ""
    edition_audience = ""
    if edition_slug:
        edition = repo.get_edition_by_slug(edition_slug)
        if edition:
            edition_name = edition.get("name", "")
            edition_audience = edition.get("audience", "") or ""

    drafts = repo.get_drafts_for_issue(issue_id)
    section_map = get_section_map(repo)

    # Sort drafts by section sort_order
    def sort_key(d: dict) -> int:
        sec = section_map.get(d["section_slug"], {})
        return sec.get("sort_order", 99)

    drafts.sort(key=sort_key)

    # Per-subscriber reranking layered on top of the editorial sort.
    # The genre engine is a no-op when its config flag is off, so this
    # branch is safe to keep enabled even before the feature is rolled
    # out.
    if subscriber_id and getattr(config, "genre_preferences", None) and config.genre_preferences.weight_sections_by_genre:
        from weeklyamp.content.genre_engine import GenreEngine
        engine = GenreEngine(repo, config.genre_preferences)
        # Wrap drafts in dicts the ranker can read by slug, preserving the
        # full draft objects through the reorder.
        ranked = engine.rank_sections_for_subscriber(
            [{"slug": d["section_slug"], "_draft": d} for d in drafts],
            subscriber_id,
        )
        drafts = [item["_draft"] for item in ranked]

    # Render each section and collect summaries for intro/PS generation
    sections_html: list[dict] = []
    plain_parts: list[str] = []
    section_summaries: list[dict] = []

    for draft in drafts:
        if draft["status"] not in ("approved", "revised"):
            continue

        slug = draft["section_slug"]
        sec = section_map.get(slug, {})
        display_name = sec.get("display_name", slug.upper())

        # Collect a short summary for the welcome intro and PS
        content_text = draft["content"] or ""
        # First 100 chars of content as a summary
        summary = " ".join(content_text.split()[:20])
        if len(content_text.split()) > 20:
            summary += "..."
        section_summaries.append({"display_name": display_name, "summary": summary})

        # Extract headline from content (first markdown heading) and body
        raw_content = draft["content"] or ""
        headline = ""
        body_content = raw_content
        # Look for a markdown heading on the first non-empty line
        for line in raw_content.split("\n"):
            stripped = line.strip()
            if not stripped:
                continue
            heading_match = re.match(r"^#{1,3}\s+(.+)$", stripped)
            if heading_match:
                headline = heading_match.group(1).strip()
                # Remove the heading line from body
                body_content = raw_content.replace(line, "", 1).strip()
            break  # Only check the first non-empty line

        # Convert markdown body to HTML (sanitized against XSS)
        content_html = sanitize_html(markdown.markdown(body_content, extensions=["extra"]))
        # Safety: also strip any leading HTML heading that slipped through
        content_html = re.sub(r"^\s*<h[1-3][^>]*>.*?</h[1-3]>\s*", "", content_html, count=1)

        # Check if this draft came from a guest article or artist submission
        guest = repo.get_guest_article_by_draft(draft["id"])
        submission = repo.get_submission_by_draft(draft["id"])

        if guest:
            section_html = render_guest_section(
                content_html,
                author_name=guest.get("author_name", ""),
                author_bio=guest.get("author_bio", ""),
                original_url=guest.get("original_url", ""),
            )
        elif submission:
            section_html = render_submission_section(
                content_html,
                section_title=display_name,
                artist_name=submission.get("artist_name", ""),
                artist_website=submission.get("artist_website", ""),
                artist_social=submission.get("artist_social", ""),
            )
        else:
            # Look up the writer or editor who produced this section
            writer = repo.get_writer_for_section(slug)
            if writer:
                # Our writers are AI personas; the byline says so plainly.
                byline = f"Written by {writer['name']}, AI {writer['agent_type'].replace('_', ' ').title()}"
            else:
                byline = ""

            # Gather source citations from editorial inputs and raw content
            sources: list[dict] = []
            editorial_inputs = repo.get_editorial_inputs(issue_id, section_slug=slug)
            for ei in editorial_inputs:
                for url in (ei.get("reference_urls") or "").split("\n"):
                    url = url.strip()
                    if url:
                        sources.append({"title": url, "url": url, "author": ""})
            # Cite what the writer was actually given (content/factcheck.py
            # saves it with the draft). This used to list research items that
            # were still *unused*, i.e. not the ones the section was written from.
            from weeklyamp.content.factcheck import cite_sources
            seen_urls = {s["url"] for s in sources}
            for src in cite_sources(repo, draft["id"]):
                if src["url"] not in seen_urls:
                    seen_urls.add(src["url"])
                    sources.append(src)

            section_html = render_section(
                display_name, content_html, headline=headline,
                byline=byline, sources=sources,
            )

        sections_html.append({"html": section_html})

        # Plain text version
        headline_plain = f" — {headline}" if headline else ""
        plain_parts.append(f"=== {display_name}{headline_plain} ===\n\n{draft['content']}\n")

    # Generate AI welcome intro and PS closing (edition-aware)
    welcome_intro = _generate_welcome_intro(issue, section_summaries, config, edition_name)
    ps_closing = _generate_ps_closing(issue, section_summaries, config, edition_name)

    # Convert welcome intro to HTML
    welcome_html = sanitize_html(markdown.markdown(welcome_intro, extensions=["extra"]))

    # Inject engagement blocks — one poll and one trivia question.
    #
    # This runs *before* the sponsor pass so that ads still bracket the
    # finished newsletter at top/mid/bottom rather than landing inside the
    # engagement units. Config-driven via `trivia_polls.enabled`;
    # TriviaManager guards on the same flag, so a disabled config renders
    # nothing even if rows exist.
    trivia_cfg = getattr(config, "trivia_polls", None)
    if trivia_cfg is not None and trivia_cfg.enabled:
        from weeklyamp.content.trivia_polls import TriviaManager

        manager = TriviaManager(repo, trivia_cfg)
        try:
            candidates = repo.get_trivia_for_issue(issue_id)
        except Exception:
            # Engagement is a nice-to-have; never fail assembly over it.
            logger.exception("Could not load trivia/polls for issue %s", issue_id)
            candidates = []

        def _first_open(kind: str) -> dict | None:
            return next(
                (
                    c for c in candidates
                    if c.get("question_type") == kind
                    and c.get("status", "open") != "closed"
                ),
                None,
            )

        # The poll lands a third of the way in and the trivia question at the
        # end: early enough to catch attention, late enough to reward readers
        # who finish. insert() clamps out-of-range indices, so a short issue
        # simply places the poll near the front.
        poll = _first_open("poll")
        if poll:
            poll_html = manager.render_trivia_email_html(poll, config.site_domain, issue_id)
            if poll_html:
                sections_html.insert(max(1, len(sections_html) // 3), {"html": poll_html})
                plain_parts.append(_engagement_plain("POLL", poll))

        trivia = _first_open("trivia")
        if trivia:
            trivia_html = manager.render_trivia_email_html(trivia, config.site_domain, issue_id)
            if trivia_html:
                sections_html.append({"html": trivia_html})
                plain_parts.append(_engagement_plain("TRIVIA", trivia))

    # Fetch and inject sponsor blocks (issue-level + edition-level)
    sponsor_blocks = repo.get_sponsor_blocks_for_issue(issue_id)

    # Also pull edition-level sponsor blocks if this is an edition issue
    if edition_slug:
        send_day = issue.get("send_day", "")
        day_to_number = {"monday": 1, "wednesday": 2, "saturday": 3}
        ed_number = day_to_number.get(send_day, 1)
        edition_blocks = repo.get_sponsor_blocks_for_edition(edition_slug, ed_number)
        # Merge: edition blocks fill in positions not already taken by issue blocks
        existing_positions = {b["position"] for b in sponsor_blocks}
        for eb in edition_blocks:
            if eb["position"] not in existing_positions:
                sponsor_blocks.append(eb)

    if sponsor_blocks:
        top_blocks = [b for b in sponsor_blocks if b["position"] == "top"]
        mid_blocks = [b for b in sponsor_blocks if b["position"] == "mid"]
        bottom_blocks = [b for b in sponsor_blocks if b["position"] == "bottom"]

        # Render sponsor block HTML
        top_html = [{"html": render_sponsor_block(b)} for b in top_blocks]
        mid_html = [{"html": render_sponsor_block(b)} for b in mid_blocks]
        bottom_html = [{"html": render_sponsor_block(b)} for b in bottom_blocks]

        # Inject: top before first section, mid at midpoint, bottom after last
        midpoint = len(sections_html) // 2
        injected: list[dict] = []
        injected.extend(top_html)
        injected.extend(sections_html[:midpoint])
        injected.extend(mid_html)
        injected.extend(sections_html[midpoint:])
        injected.extend(bottom_html)
        sections_html = injected

        # Add sponsor text to plain text
        for b in sponsor_blocks:
            plain_parts.append(f"--- SPONSORED: {b['sponsor_name']} ---\n{b['headline']}\n{b['cta_url']}\n")

    # Inject the ecosystem cross-sell promo block (AMP / RISE / EDGE).
    # Config-driven and disabled by default; renders one positioned CTA
    # routed by edition. Licensee/city editions inherit it automatically
    # since they flow through this same assembly path.
    promo_cfg = getattr(config, "promo", None)
    from weeklyamp.delivery.safety import growth_paused
    if promo_cfg is not None and not growth_paused(repo, edition_slug):   # paused for spam complaints
        import os
        from weeklyamp.content.promo import build_promo_block, effective_promo_config
        # Overlay any runtime admin edits (copy/routing/targets) stored in
        # admin_settings; env kill-switch still wins on `enabled`.
        env_forced = os.getenv("WEEKLYAMP_PROMO_ENABLED", "").lower() in ("1", "true", "yes")
        promo_cfg = effective_promo_config(repo, promo_cfg, env_forced=env_forced)
        click_base = config.site_domain if promo_cfg.track_clicks else ""
        promo = build_promo_block(
            promo_cfg, edition_slug, audience=edition_audience,
            campaign=edition_slug or "dispatch", click_base=click_base,
        )
        if promo:
            entry = {"html": promo["html"]}
            if promo["position"] == "top":
                sections_html.insert(0, entry)
            elif promo["position"] == "mid":
                sections_html.insert(len(sections_html) // 2, entry)
            else:  # bottom
                sections_html.append(entry)
            plain_parts.append(promo["plain"])

    # "What we couldn't verify": claims taken out by the fact-check, stated
    # rather than silently dropped (content/factcheck.py).
    try:
        from weeklyamp.content.factcheck import gaps_for_issue, gaps_html
        gaps = gaps_for_issue(repo, issue_id)
    except Exception:
        gaps = []
    if gaps:
        sections_html.append({"html": render_section("WHAT WE COULDN'T VERIFY", gaps_html(gaps))})
        plain_parts.append("=== WHAT WE COULDN'T VERIFY ===\n\n" + "\n".join(f"- {g['claim']}" for g in gaps))

    # Render full newsletter (using edition-specific template if available)
    from datetime import date as _date
    issue_date = issue.get("send_date", "") or _date.today().strftime("%B %d, %Y")
    html = render_newsletter(
        newsletter_name=config.newsletter.name,
        tagline=config.newsletter.tagline,
        issue_number=issue["issue_number"],
        title=issue.get("title", ""),
        sections=sections_html,
        header_image_url=config.newsletter.header_image_url,
        intro_copy=welcome_html,
        footer_html=config.newsletter.footer_html,
        ps_closing=ps_closing,
        edition_slug=edition_slug,
        issue_date=issue_date,
        preheader_text=preheader_text,
    )

    # Build plain text with intro and PS
    plain_intro = f"{welcome_intro}\n\n{'=' * 40}\n"
    plain_ps = f"\n{'=' * 40}\n\n{ps_closing}\n"
    plain_text = plain_intro + "\n\n".join(plain_parts) + plain_ps

    return html, plain_text


def get_subscriber_segments(repo) -> dict:
    """Group subscribers into segments by genre preference and engagement level.

    Returns a dict mapping segment_name -> list of subscriber dicts.
    Infrastructure for future per-segment content personalization.
    """
    conn = repo._conn()

    # Get subscribers with genre preferences
    rows = conn.execute(
        """SELECT s.id, s.email, sg.genre, sg.priority,
                  COALESCE(sip.engagement_score, 0) as engagement
           FROM subscribers s
           LEFT JOIN subscriber_genres sg ON sg.subscriber_id = s.id
           LEFT JOIN subscriber_interest_profiles sip ON sip.subscriber_id = s.id
           WHERE s.status = 'active'
           ORDER BY s.id, sg.priority"""
    ).fetchall()
    conn.close()

    segments: dict[str, list[dict]] = {}
    for row in rows:
        row_dict = dict(row)
        genre = row_dict.get("genre", "general") or "general"
        engagement = row_dict.get("engagement", 0) or 0
        level = "high" if engagement >= 50 else "medium" if engagement >= 20 else "low"
        segment_key = f"{level}-{genre}"
        segments.setdefault(segment_key, []).append(row_dict)

    return segments


def get_personalized_section_order(repo, subscriber_id: int, sections: list[dict]) -> list[dict]:
    """Reorder sections based on subscriber's engagement history.

    Higher-engagement sections appear first. Falls back to default order
    if no engagement data exists.
    """
    if not subscriber_id:
        return sections

    conn = repo._conn()
    rows = conn.execute(
        """SELECT section_slug, engagement_score
           FROM subscriber_interest_profiles
           WHERE subscriber_id = ?
           ORDER BY engagement_score DESC""",
        (subscriber_id,),
    ).fetchall()
    conn.close()

    if not rows:
        return sections

    # Build score map
    scores = {dict(r)["section_slug"]: dict(r)["engagement_score"] for r in rows}

    # Sort sections by engagement score (higher first), preserving order for unscored
    def sort_key(section):
        slug = section.get("section_slug", "")
        return -scores.get(slug, 0)  # negative for descending

    return sorted(sections, key=sort_key)


def wrap_share_gated_section(section_html: str, share_url: str, teaser_lines: int = 3) -> str:
    """Wrap a section's HTML with a share-to-unlock gate.

    Shows the first few lines as a teaser, then a "Share to unlock" CTA.
    In email, this links to the web archive version. On web, JS handles unlock.
    """
    # Extract teaser (first N paragraphs)
    paragraphs = re.findall(r'<p[^>]*>.*?</p>', section_html, re.DOTALL)
    teaser = ''.join(paragraphs[:teaser_lines]) if paragraphs else section_html[:300]

    gated_html = f'''
    <div class="share-gated">
        <div class="share-teaser">{teaser}</div>
        <div style="text-align:center;padding:24px;margin:16px 0;background:linear-gradient(180deg, rgba(255,255,255,0) 0%, #f9fafb 30%);border-radius:8px;">
            <div style="font-size:15px;font-weight:700;color:#1a1a1a;margin-bottom:8px;">Want to read the full article?</div>
            <div style="font-size:13px;color:#666;margin-bottom:16px;">Share this issue with a friend to unlock the rest</div>
            <a href="https://twitter.com/intent/tweet?text=Great%20read%20from%20TrueFans%20DISPATCH&url={share_url}" target="_blank" style="display:inline-block;padding:10px 24px;background:#1a1a1a;color:#fff;text-decoration:none;border-radius:6px;font-weight:600;font-size:13px;margin:0 4px;">Share on Twitter</a>
            <a href="https://www.linkedin.com/sharing/share-offsite/?url={share_url}" target="_blank" style="display:inline-block;padding:10px 24px;background:#0a66c2;color:#fff;text-decoration:none;border-radius:6px;font-weight:600;font-size:13px;margin:0 4px;">Share on LinkedIn</a>
        </div>
    </div>
    '''
    return gated_html
