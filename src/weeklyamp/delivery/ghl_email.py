"""DISPATCH ↔ GoHighLevel: keep subscribers in the GHL sub-account and send
issues through GHL's own email service.

Every helper here is best-effort for the website: a GHL outage must never
break a signup or an unsubscribe, so callers get False/None instead of an
exception, and the reason is logged.
"""

from __future__ import annotations

import logging
from typing import Optional

from weeklyamp.core.models import AppConfig, GHLConfig
from weeklyamp.delivery.ghl import GHLClient

logger = logging.getLogger(__name__)


def ghl_ready(ghl: GHLConfig) -> bool:
    """True when DISPATCH can talk to the sub-account at all."""
    return bool(ghl.api_key and ghl.location_id)


def ghl_send_ready(ghl: GHLConfig) -> list[str]:
    """What's still missing before issues can be sent through GHL (empty = ready)."""
    missing = []
    if not ghl.api_key:
        missing.append("GHL_API_KEY")
    if not ghl.location_id:
        missing.append("GHL_LOCATION_ID")
    if not ghl.from_email:
        missing.append("GHL_FROM_EMAIL")
    if not ghl.user_id:
        missing.append("GHL_USER_ID")
    return missing


def tags_for_editions(ghl: GHLConfig, edition_slugs: list[str]) -> list[str]:
    return [ghl.edition_tags[s] for s in edition_slugs if s in ghl.edition_tags]


def subscriber_edition_slugs(repo, subscriber_id: int) -> list[str]:
    conn = repo._conn()
    rows = conn.execute(
        "SELECT ne.slug FROM subscriber_editions se "
        "JOIN newsletter_editions ne ON ne.id = se.edition_id "
        "WHERE se.subscriber_id = ?",
        (subscriber_id,),
    ).fetchall()
    conn.close()
    return [r["slug"] for r in rows]


def push_subscriber(repo, ghl: GHLConfig, subscriber_id: int) -> Optional[str]:
    """Create/update the subscriber's GHL contact with their edition tags and
    DISPATCH token. Returns the GHL contact id, or None if GHL is off or failed."""
    if not ghl_ready(ghl):
        return None
    conn = repo._conn()
    row = conn.execute("SELECT * FROM subscribers WHERE id = ?", (subscriber_id,)).fetchone()
    conn.close()
    sub = dict(row) if row else None
    if not sub or not sub.get("email"):
        return None
    tags = tags_for_editions(ghl, subscriber_edition_slugs(repo, subscriber_id))
    fields = {}
    if sub.get("unsubscribe_token"):
        fields[ghl.token_field] = sub["unsubscribe_token"]
    client = GHLClient(ghl)
    try:
        contact = client.upsert_contact(
            email=sub["email"],
            first_name=sub.get("first_name", "") or "",
            tags=tags,
            custom_fields=fields,
        )
        contact_id = contact.get("id", "")
        if contact_id and contact_id != sub.get("ghl_contact_id"):
            repo.update_subscriber_ghl_id(subscriber_id, contact_id)
        return contact_id or None
    except Exception as exc:
        logger.exception("GHL push failed for subscriber %s", subscriber_id)
        from weeklyamp.delivery.safety import api_error
        api_error("GoHighLevel", f"contact update failed: {exc}", repo=repo)
        return None
    finally:
        client.close()


def drop_subscriber_tags(repo, ghl: GHLConfig, unsubscribe_token: str) -> bool:
    """On unsubscribe, take every newsletter tag off the GHL contact so no
    GHL campaign reaches them. Returns True if GHL was updated."""
    if not ghl_ready(ghl) or not unsubscribe_token:
        return False
    conn = repo._conn()
    row = conn.execute(
        "SELECT ghl_contact_id FROM subscribers WHERE unsubscribe_token = ?",
        (unsubscribe_token,),
    ).fetchone()
    conn.close()
    contact_id = (row["ghl_contact_id"] if row else "") or ""
    if not contact_id:
        return False
    client = GHLClient(ghl)
    try:
        client.remove_tags(contact_id, list(ghl.edition_tags.values()))
        return True
    except Exception as exc:
        logger.exception("GHL tag removal failed for contact %s", contact_id)
        from weeklyamp.delivery.safety import api_error
        api_error("GoHighLevel", f"tag removal failed: {exc}", repo=repo)
        return False
    finally:
        client.close()


def fill_links_for_ghl(html: str, site_domain: str, token_field: str) -> str:
    """Swap DISPATCH's per-recipient tokens for links GHL personalises itself,
    using the contact's DISPATCH token field (GHL Handlebars merge syntax)."""
    from weeklyamp.delivery.smtp_sender import fill_recipient_links
    site = (site_domain or "").rstrip("/")
    merge = "{{contact.%s}}" % token_field
    return fill_recipient_links(
        html,
        f"{site}/unsubscribe?token={merge}",
        f"{site}/preferences/{merge}",
    )


def send_issue_via_ghl(
    cfg: AppConfig,
    *,
    name: str,
    subject: str,
    html: str,
    edition_slug: str = "",
    preview_text: str = "",
) -> dict:
    """Create a GHL email campaign from the assembled issue and send it now to
    the edition's tag (or every newsletter tag when the issue has no edition).

    Returns {"campaign_id", "tags"}. Raises on any GHL error so the admin sees it.
    """
    ghl = cfg.ghl
    missing = ghl_send_ready(ghl)
    if missing:
        raise RuntimeError("GHL sending is not configured: set " + ", ".join(missing))
    wanted = tags_for_editions(ghl, [edition_slug]) if edition_slug else list(ghl.edition_tags.values())
    if not wanted:
        raise RuntimeError(f"No GHL tag is mapped to edition '{edition_slug}'")
    client = GHLClient(ghl)
    try:
        by_name = {t.get("name", "").lower(): t.get("id") for t in client.get_location_tags()}
        tag_ids = [by_name[t.lower()] for t in wanted if t.lower() in by_name]
        if not tag_ids:
            raise RuntimeError(
                "None of these tags exist in the GHL sub-account yet: " + ", ".join(wanted)
                + ". They appear once subscribers are pushed to GHL."
            )
        body = fill_links_for_ghl(html, cfg.site_domain, ghl.token_field)
        campaign = client.create_email_campaign(name, body)
        campaign_id = campaign.get("id", "")
        if not campaign_id:
            raise RuntimeError(f"GHL did not return a campaign id: {campaign}")
        client.schedule_email_campaign(campaign_id, subject, tag_ids, preview_text=preview_text)
        return {"campaign_id": campaign_id, "tags": wanted}
    finally:
        client.close()
