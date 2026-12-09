"""Launch checklist (/admin/launch): what's set and what's missing on the
running server, read from its live config and environment. Owner only
(team members never reach /admin/launch). Shows whether a secret is set,
never its value.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from weeklyamp.web.deps import get_config, render

router = APIRouter()


def _on(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


def checklist(config, host: str) -> list[dict]:
    """Ordered launch steps: {group, title, ok, detail, how}."""
    from weeklyamp.delivery.ghl_email import ghl_ready, ghl_send_ready
    from weeklyamp.web.security import is_2fa_enabled

    site_host = urlparse(config.site_domain).hostname or ""
    em, ghl = config.email, config.ghl
    smtp_ok = bool(em.enabled and em.smtp_host and em.smtp_user and em.smtp_password and em.from_address)
    ghl_missing = ghl_send_ready(ghl)
    ghl_send_ok = ghl.send_email and not ghl_missing
    try:
        two_fa = is_2fa_enabled()
    except Exception:
        two_fa = False
    items = [
        {"group": "Before launch", "title": "Site on its own domain",
         "ok": bool(site_host) and host == site_host,
         "detail": f"Serving at {host}; links in emails and pages use {config.site_domain or '(not set)'}.",
         "how": "Buy the domain, point an A record at 89.167.23.152, then run "
                "sh ops/hetzner/switch-domain.sh on your Mac."},
        {"group": "Before launch", "title": "GoHighLevel connected (contacts)",
         "ok": ghl_ready(ghl),
         "detail": "Signups and unsubscribes sync to the DISPATCH sub-account." if ghl_ready(ghl)
                   else "Missing: " + ", ".join(k for k, v in (("GHL_API_KEY", ghl.api_key),
                                                               ("GHL_LOCATION_ID", ghl.location_id)) if not v),
         "how": "GHL → DISPATCH sub-account → Settings → Private Integrations: create a token; "
                "add GHL_API_KEY=<token> to /opt/dispatch/dispatch.env."},
        {"group": "Before launch", "title": "Email sending",
         "ok": ghl_send_ok or smtp_ok,
         "detail": ("Sending through GHL campaigns." if ghl_send_ok else
                    "Sending through SMTP." if smtp_ok else
                    "Nothing can send yet. GHL send needs: " + ", ".join(
                        ghl_missing + ([] if ghl.send_email else ["GHL_SEND_EMAIL=true"]))),
         "how": "Add a sending domain in GHL (Settings → Email Services) for the new domain, then set "
                "GHL_FROM_EMAIL, GHL_USER_ID (Settings → My Staff) and GHL_SEND_EMAIL=true. "
                "Send one test to yourself before the list."},
        {"group": "Before launch", "title": "Support email address",
         "ok": bool(config.newsletter.support_email),
         "detail": config.newsletter.support_email or "Not set: the privacy and terms pages show no contact address.",
         "how": "Create the mailbox, then add WEEKLYAMP_SUPPORT_EMAIL=support@<domain> to dispatch.env."},
        {"group": "Before launch", "title": "Two-factor login for the owner",
         "ok": two_fa, "detail": "On." if two_fa else "Off: the admin is protected by the password alone.",
         "how": "Admin Only → Two-Factor Auth."},
        {"group": "Going live", "title": "Background workers (scheduled sends)",
         "ok": _on("WEEKLYAMP_WORKERS_ENABLED"),
         "detail": "Running." if _on("WEEKLYAMP_WORKERS_ENABLED") else "Off: nothing sends on a schedule.",
         "how": "Once a test email has arrived, set WEEKLYAMP_WORKERS_ENABLED=true in dispatch.env."},
        {"group": "Going live", "title": "Coming-soon page off",
         "ok": not _on("WEEKLYAMP_COMING_SOON"),
         "detail": "The public sees the real site." if not _on("WEEKLYAMP_COMING_SOON")
                   else "The public sees the holding page; signups go to the waitlist.",
         "how": "Run sh ops/hetzner/copy-railway-waitlist.sh first, then set WEEKLYAMP_COMING_SOON=false. "
                "Last step."},
        {"group": "After launch", "title": "Payments (paid tiers, advertisers, licences)",
         "ok": bool(config.paid_tiers.manifest_api_key),
         "detail": "Manifest key set." if config.paid_tiers.manifest_api_key else "No Manifest key: nothing can be charged.",
         "how": "Add MANIFEST_API_KEY and MANIFEST_WEBHOOK_SECRET to dispatch.env, then turn on the "
                "paid features under Feature Flags."},
        {"group": "After launch", "title": "Website analytics",
         "ok": bool(config.analytics.plausible_domain),
         "detail": config.analytics.plausible_domain or "Not set.",
         "how": "switch-domain.sh sets it; add the domain as a site in Plausible."},
    ]
    return items


@router.get("/", response_class=HTMLResponse)
async def launch_page(request: Request):
    items = checklist(get_config(), request.url.hostname or "")
    groups: dict[str, list[dict]] = {}
    for it in items:
        groups.setdefault(it["group"], []).append(it)
    done = sum(1 for it in items if it["ok"])
    return HTMLResponse(render("admin_launch.html", groups=groups, done=done, total=len(items)))
