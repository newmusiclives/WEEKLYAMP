"""Jinja2 template renderer for newsletter HTML."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from weeklyamp.web.sanitize import sanitize_html


def _get_template_dir() -> Path:
    """Find the templates directory."""
    # Walk up from this file to find templates/
    current = Path(__file__).parent.parent.parent.parent
    templates_dir = current / "templates"
    if templates_dir.exists():
        return templates_dir
    # Fallback: check cwd
    cwd_templates = Path.cwd() / "templates"
    if cwd_templates.exists():
        return cwd_templates
    raise FileNotFoundError("Cannot find templates/ directory")


def _postal_address() -> str:
    """The mailing address every newsletter footer must carry (CAN-SPAM)."""
    try:
        from weeklyamp.core.config import load_config
        return load_config().newsletter.postal_address
    except Exception:
        from weeklyamp.core.models import NewsletterConfig
        return NewsletterConfig().postal_address


def for_web(html: str) -> str:
    """Stored email HTML, made safe to show on a web page.

    Emails keep ``{{ unsubscribe_url }}`` / ``{{ preferences_url }}`` as
    literal tokens for the sender to fill per recipient. On the web there
    is no recipient, so both point at the page explaining how to leave.
    """
    if not html:
        return html
    return (html.replace("{{ unsubscribe_url }}", "/unsubscribe")
                .replace("{{ preferences_url }}", "/unsubscribe"))


def get_env() -> Environment:
    """Return a Jinja2 environment configured for newsletter templates."""
    env = Environment(
        loader=FileSystemLoader(str(_get_template_dir())),
        autoescape=False,  # We handle HTML ourselves
    )
    env.globals["postal_address"] = _postal_address()
    return env


def render_section(
    display_name: str,
    content_html: str,
    headline: str = "",
    byline: str = "",
    sources: list[dict] | None = None,
    segment_content: dict[str, str] | None = None,
) -> str:
    """Render a single section block."""
    env = get_env()
    template = env.get_template("section.html.j2")
    return template.render(
        display_name=display_name, content=content_html,
        headline=headline, byline=byline, sources=sources or [],
    )


def render_newsletter(
    newsletter_name: str,
    tagline: str,
    issue_number: int,
    title: str,
    sections: list[dict],
    css: str = "",
    header_image_url: str = "",
    intro_copy: str = "",
    footer_html: str = "",
    ps_closing: str = "",
    edition_slug: str = "",
    issue_date: str = "",
    preheader_text: str = "",
) -> str:
    """Render the full newsletter HTML.

    sections: list of {"html": str} dicts in order.
    edition_slug: if provided, uses edition-specific template (fan/artist/industry).
    issue_date: formatted date string for display in the header.
    preheader_text: hidden snippet for email inbox previews (Gmail, Outlook, etc.).
    """
    env = get_env()

    # Use edition-specific template if available, fall back to generic
    edition_template = f"edition_{edition_slug}.html.j2" if edition_slug else ""
    if edition_template:
        try:
            template = env.get_template(edition_template)
        except Exception:
            template = env.get_template("newsletter.html.j2")
    else:
        template = env.get_template("newsletter.html.j2")

    if not css:
        css_path = _get_template_dir() / "styles.css"
        if css_path.exists():
            css = css_path.read_text()

    return template.render(
        newsletter_name=newsletter_name,
        tagline=tagline,
        issue_number=issue_number,
        title=title,
        sections=sections,
        css=css,
        header_image_url=header_image_url,
        intro_copy=intro_copy,
        footer_html=footer_html,
        ps_closing=ps_closing,
        issue_date=issue_date,
        preheader_text=preheader_text,
    )


def render_daily_action_email(
    subject: str = "",
    preheader: str = "",
    pillar_name: str = "",
    pillar_color: str = "#7c5cfc",
    pillar_question: str = "",
    date_str: str = "",
    hook: str = "",
    action_text: str = "",
    why_it_works: str = "",
    time_minutes: int = 15,
    cta_label: str = "Mark it done",
    cta_url: str = "#",
    streak: int = 0,
    newsletter_name: str = "",
    footer_html: str = "",
    preferences_url: str = "#",
) -> str:
    """Render one TrueFans Single Daily Action email.

    Copy fields are sanitized because they can come back from the model
    (or from an admin editing a draft), and this HTML is stored and sent
    verbatim. The unsubscribe link is intentionally *not* resolved here —
    the template emits the ``{{ unsubscribe_url }}`` token literally and
    :class:`weeklyamp.delivery.smtp_sender.SMTPSender` substitutes a
    per-recipient URL at send time.
    """
    env = get_env()
    template = env.get_template("daily_action.html.j2")
    return template.render(
        subject=sanitize_html(subject),
        preheader=sanitize_html(preheader),
        pillar_name=sanitize_html(pillar_name),
        pillar_color=pillar_color,
        pillar_question=sanitize_html(pillar_question),
        date_str=sanitize_html(date_str),
        hook=sanitize_html(hook),
        action_text=sanitize_html(action_text),
        why_it_works=sanitize_html(why_it_works),
        time_minutes=int(time_minutes or 0),
        cta_label=sanitize_html(cta_label),
        cta_url=cta_url,
        streak=int(streak or 0),
        newsletter_name=sanitize_html(newsletter_name),
        footer_html=footer_html,
        preferences_url=preferences_url,
    )


def render_guest_section(content_html: str, author_name: str = "", author_bio: str = "", original_url: str = "") -> str:
    """Render a guest column section with attribution block."""
    env = get_env()
    template = env.get_template("guest_section.html.j2")
    return template.render(
        content=sanitize_html(content_html),
        author_name=sanitize_html(author_name),
        author_bio=sanitize_html(author_bio),
        original_url=original_url,
    )


def render_submission_section(
    content_html: str,
    section_title: str = "ARTIST SPOTLIGHT",
    artist_name: str = "",
    artist_website: str = "",
    artist_social: str = "",
) -> str:
    """Render an artist submission section with artist info block."""
    env = get_env()
    template = env.get_template("submission_section.html.j2")
    return template.render(
        content=sanitize_html(content_html),
        section_title=sanitize_html(section_title),
        artist_name=sanitize_html(artist_name),
        artist_website=artist_website,
        artist_social=sanitize_html(artist_social),
    )


def render_promo_block(target, cta_url: str) -> str:
    """Render the ecosystem cross-sell promo block (AMP / RISE / EDGE).

    *target* is a :class:`weeklyamp.core.models.PromoTarget`; *cta_url* is
    the fully-built, UTM-tagged destination. Copy is sanitized here; the
    URL is caller-constructed and passed through as-is.
    """
    env = get_env()
    template = env.get_template("promo_block.html.j2")
    return template.render(
        label=sanitize_html(target.label or ""),
        headline=sanitize_html(target.headline or ""),
        body_html=sanitize_html(target.body_html or ""),
        cta_text=sanitize_html(target.cta_text or "Learn more"),
        cta_url=cta_url,
    )


def render_sponsor_block(block: dict) -> str:
    """Render a single sponsor ad block for email."""
    env = get_env()
    template = env.get_template("sponsor_block.html.j2")
    sanitized = dict(block)
    if sanitized.get("body_html"):
        sanitized["body_html"] = sanitize_html(sanitized["body_html"])
    if sanitized.get("headline"):
        sanitized["headline"] = sanitize_html(sanitized["headline"])
    return template.render(block=sanitized)
