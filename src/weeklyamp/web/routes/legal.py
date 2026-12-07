"""Privacy policy and terms of use."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from weeklyamp.web.deps import get_config, render

router = APIRouter()

# Both pages carry a visible "Draft" notice until the copy has had legal
# review. Set to False once it has.
LEGAL_DRAFT = True
LEGAL_UPDATED = "December 7, 2026"


def _context() -> dict:
    nl = get_config().newsletter
    return {
        "legal_draft": LEGAL_DRAFT,
        "updated": LEGAL_UPDATED,
        "postal_address": nl.postal_address,
        # Shown only once a real inbox is configured.
        "contact_email": nl.support_email,
    }


@router.get("/privacy", response_class=HTMLResponse)
async def privacy_page():
    return HTMLResponse(render("privacy.html", **_context()))


@router.get("/terms", response_class=HTMLResponse)
async def terms_page():
    return HTMLResponse(render("terms.html", **_context()))
