"""Feature flag system.

Flags resolve in this order (highest priority first):

1. Row in the ``feature_flags`` DB table — runtime-mutable via the
   admin UI at ``/admin/feature-flags``. This is the "rapid rollout"
   path: flip a flag, next request sees the new value.
2. Default in ``config/default.yaml`` under the ``features:`` block —
   the baseline each deploy starts with.
3. Hardcoded ``False`` — safety net if both DB and config miss.

The DB lookup result is cached in-process until :func:`invalidate_cache`
is called (which the admin-UI write path does on every toggle).

Canonical flag names live in :class:`FeatureFlag` so typos fail at
import time instead of silently resolving to the hardcoded ``False``.
"""

from __future__ import annotations

import logging
import threading
from typing import Optional

logger = logging.getLogger(__name__)


class FeatureFlag:
    """Canonical feature flag names. Use these constants, not raw strings."""

    # Revenue
    PAID_TIERS = "paid_tiers"
    WHITE_LABEL = "white_label"
    FRANCHISE = "franchise"
    ADVERTISERS = "advertisers"
    MARKETPLACE = "marketplace"

    # City-license revenue & profit levers (billing: billing/license_extras.py)
    NETWORK_ADS = "network_ads"
    FUNNEL_BOUNTY = "funnel_bounty"
    LAUNCH_FEE = "launch_fee"
    MARKET_PRICING = "market_pricing"
    VENUE_LISTINGS = "venue_listings"
    MANAGED_SALES = "managed_sales"
    TICKET_FEE = "ticket_fee"
    MASTER_LICENSE = "master_license"
    PLATFORM_MINIMUM = "platform_minimum"

    # Content
    AUDIO = "audio"
    PODCAST = "podcast"
    CONTESTS = "contests"
    TRIVIA = "trivia"
    USER_SUBMISSIONS = "user_submissions"
    DAILY_ACTION = "daily_action"
    AMP_MAGAZINE = "amp_magazine"

    # Engagement
    WELCOME_SEQUENCE = "welcome_sequence"
    REENGAGEMENT = "reengagement"
    REFERRALS = "referrals"
    COMMUNITY = "community"
    AB_TESTING = "ab_testing"
    EVENTS = "events"
    CROSS_PROMO = "cross_promo"

    # DISPATCH upgrade (docs/BUILD.md, "Feature flags"). All start off.
    LOCAL_POOL = "local_pool"
    MIXER = "mixer"
    NEW_SCHEDULE = "new_schedule"
    GHL_SENDING = "ghl_sending"
    INTERACTIVE_BLOCKS = "interactive_blocks"
    ARTIST_LETTERS = "artist_letters"
    VENUE_WHATS_ON = "venue_whats_on"
    NETWORK_SPONSORS = "network_sponsors"
    PAID_FRONT_ROW = "paid_front_row"
    PAID_INDUSTRY_PRO = "paid_industry_pro"
    VENUE_BILLING = "venue_billing"
    RESEND_NON_OPENERS = "resend_non_openers"
    SUBSCRIBER_IMPORT = "subscriber_import"
    GENERAL_DISPATCH = "general_dispatch"
    # Reports by email, free guides, welcome words, reuse (BUILD.md growth, reuse, analytics)
    NETWORK_REPORTS = "network_reports"
    FREE_GUIDES = "free_guides"
    WELCOME_WORDS = "welcome_words"
    REUSE_OUTPUTS = "reuse_outputs"
    BACKSTORY_PODCAST = "backstory_podcast"
    NETWORK_PLAYERS = "network_players"
    NETWORK_CADENCE = "network_cadence"

    # Running it safely (docs/BUILD.md, "Running it safely"). All start off.
    SEND_CHECKS = "send_checks"
    SEND_ALERTS = "send_alerts"
    COMPLAINT_PAUSE = "complaint_pause"
    AI_BUDGET = "ai_budget"

    # Integrations
    SPOTIFY = "spotify"
    WEBHOOKS_INBOUND = "webhooks_inbound"
    API_V2 = "api_v2"
    GDPR_EXPORT = "gdpr_export"

    # Internal tooling
    CALENDAR_REBOOK = "calendar_rebook"
    COHORT_RETENTION = "cohort_retention"
    SECTION_HEATMAP = "section_heatmap"


# Group metadata for the admin UI (key → (label, category, description)).
# Adding a flag here makes it show up in /admin/feature-flags automatically.
FLAG_METADATA: dict[str, tuple[str, str, str]] = {
    FeatureFlag.PAID_TIERS: ("Paid tiers", "Revenue", "Subscription billing via Manifest Financial"),
    FeatureFlag.WHITE_LABEL: ("White-label", "Revenue", "Custom domain/branding per licensee"),
    FeatureFlag.FRANCHISE: ("Franchise / city licensing", "Revenue", "Territory-exclusive city licensees"),
    FeatureFlag.ADVERTISERS: ("Advertiser portal", "Revenue", "Self-serve ad buying + ad campaigns"),
    FeatureFlag.MARKETPLACE: ("Marketplace", "Revenue", "Creator marketplace for cross-promotion"),
    FeatureFlag.NETWORK_ADS: ("Network ad slots", "License revenue", "National sponsors booked across every city; each licensee is credited a cut"),
    FeatureFlag.FUNNEL_BOUNTY: ("Funnel finder's fee", "License revenue", "Credit licensees a bounty per AMP / EDGE / RISE signup from their city"),
    FeatureFlag.LAUNCH_FEE: ("City launch fee", "License revenue", "One-time launch fee on a new licensee's first invoice"),
    FeatureFlag.MARKET_PRICING: ("Market-tier pricing", "License revenue", "License fee multiplier by market size + monthly exclusivity add-on"),
    FeatureFlag.VENUE_LISTINGS: ("Venue listings", "License revenue", "Paid featured-venue listings per city, split with the licensee"),
    FeatureFlag.MANAGED_SALES: ("Managed ad sales", "License revenue", "DISPATCH sells a city's ads for a higher platform share"),
    FeatureFlag.TICKET_FEE: ("Ticket fee", "License revenue", "Per-ticket platform fee on paid registrations for city events"),
    FeatureFlag.MASTER_LICENSE: ("Regional master license", "License revenue", "Master licensee pays a regional fee and earns an override on sub-cities"),
    FeatureFlag.PLATFORM_MINIMUM: ("Platform minimum", "License revenue", "Monthly floor on DISPATCH's take once a licensee is past its ramp-up"),
    FeatureFlag.AUDIO: ("Audio newsletter", "Content", "TTS audio version of each edition"),
    FeatureFlag.PODCAST: ("Podcast generation", "Content", "Podcast feed from newsletter content"),
    FeatureFlag.CONTESTS: ("Contests / giveaways", "Content", "Reader contests + entry tracking"),
    FeatureFlag.TRIVIA: ("Trivia / leaderboard", "Content", "Trivia questions + public leaderboard"),
    FeatureFlag.USER_SUBMISSIONS: ("User submissions", "Content", "Reader-submitted content pipeline"),
    FeatureFlag.DAILY_ACTION: ("Single Daily Action", "Content", "Add-on to the Artist Edition: one short action every morning, in each reader's inbox by 9am their time"),
    FeatureFlag.AMP_MAGAZINE: ("AMP Magazine builder", "Content", "Write the weekly TrueFans AMP in Paul's voice; review desk at /admin/amp"),
    FeatureFlag.WELCOME_SEQUENCE: ("Welcome sequence", "Engagement", "Drip emails for new subscribers"),
    FeatureFlag.REENGAGEMENT: ("Re-engagement", "Engagement", "Win-back emails for inactive readers"),
    FeatureFlag.REFERRALS: ("Referrals", "Engagement", "Subscriber referral rewards"),
    FeatureFlag.COMMUNITY: ("Community forum", "Engagement", "Subscriber-only discussion forum"),
    FeatureFlag.AB_TESTING: ("A/B subject testing", "Engagement", "Split-test subject lines"),
    FeatureFlag.EVENTS: ("Events", "Engagement", "Event registration + public event listing"),
    FeatureFlag.CROSS_PROMO: ("Cross-promotion", "Engagement", "Partner newsletter swaps"),
    FeatureFlag.LOCAL_POOL: ("Local content pool", "Upgrade", "Local item fields and feeds from CONNECT, STAGE and venues"),
    FeatureFlag.MIXER: ("Mixer", "Upgrade", "Per-reader matching, scoring, merging and the weekly cap"),
    FeatureFlag.NEW_SCHEDULE: ("New schedule", "Upgrade", "Tue, Wed, Thu, Sun sends in place of Mon, Wed, Sat"),
    FeatureFlag.GHL_SENDING: ("GHL sending", "Upgrade", "Per-reader sending through GoHighLevel's LC Email"),
    FeatureFlag.INTERACTIVE_BLOCKS: ("Interactive blocks", "Upgrade", "Quizzes, trivia, polls and open questions in every send"),
    FeatureFlag.ARTIST_LETTERS: ("Artist letters", "Upgrade", "Artist newsletters for CONNECT paid-tier artists"),
    FeatureFlag.VENUE_WHATS_ON: ("Venue What's On", "Upgrade", "White-labeled venue newsletters"),
    FeatureFlag.NETWORK_SPONSORS: ("Regional and national sponsors", "Upgrade", "Regional and national sponsor booking"),
    FeatureFlag.PAID_FRONT_ROW: ("Front Row", "Upgrade", "Front Row checkout, perks and ad-free sends"),
    FeatureFlag.PAID_INDUSTRY_PRO: ("Industry Pro", "Upgrade", "Industry Pro checkout, full brief, draw data and early Who's Booking"),
    FeatureFlag.VENUE_BILLING: ("Venue billing", "Upgrade", "The monthly Venue What's On fee"),
    FeatureFlag.RESEND_NON_OPENERS: ("Resend to non-openers", "Upgrade", "The existing resend page. Off for now: repeat sends raise spam complaints"),
    FeatureFlag.SUBSCRIBER_IMPORT: ("Subscriber import", "Upgrade", "The existing CSV import page. Off for now: lists join through opt-in forms"),
    FeatureFlag.GENERAL_DISPATCH: ("General DISPATCH", "Upgrade", "The sister network for towns and businesses: Town and Business editions, its own pages at /general"),
    FeatureFlag.NETWORK_REPORTS: ("Report emails", "Upgrade", "Weekly sponsor and edition health reports, and monthly artist and venue reports, by email"),
    FeatureFlag.FREE_GUIDES: ("Free guides", "Upgrade", "One free guide per edition: show calendar, prompt kit, Who's Booking, show-night checklist, fan guide"),
    FeatureFlag.WELCOME_WORDS: ("Welcome words", "Upgrade", "Ready-written welcome emails for each edition, loaded into the Welcome Sequence on request"),
    FeatureFlag.REUSE_OUTPUTS: ("Reuse outputs", "Upgrade", "Video scripts, quote cards, RADIO segments, quarterly collections and the yearly book"),
    FeatureFlag.BACKSTORY_PODCAST: ("BACKSTORY podcast notes", "Upgrade", "Weekly episode notes for TrueFans BACKSTORY, from featured artist stories"),
    FeatureFlag.NETWORK_PLAYERS: ("Issue players", "Upgrade", "Featured tracks with a bio and link, and the TrueFans RADIO station that fits each issue"),
    FeatureFlag.NETWORK_CADENCE: ("Weekly cadence", "Upgrade", "The Replay, Deep Cut and Story formats, three sends a week for the editions you choose, and promotion weeks"),
    FeatureFlag.SEND_CHECKS: ("Pre-send checks", "Safety", "Checks links, images, the unsubscribe link, sponsor copy and claims before a send, and keeps a test list"),
    FeatureFlag.SEND_ALERTS: ("Alerts by email and text", "Safety", "Failed sends, API errors, late sends, and spikes in bounces, complaints or unsubscribes"),
    FeatureFlag.COMPLAINT_PAUSE: ("Complaint pause", "Safety", "A rising spam-complaint rate pauses that edition's sign-up promos, referral prompts and embed widgets"),
    FeatureFlag.AI_BUDGET: ("AI budget per issue", "Safety", "An AI budget per issue on the Cost Dashboard, a warning at 80%, and GHL sending costs"),
    FeatureFlag.SPOTIFY: ("Spotify integration", "Integrations", "Pull artist data from Spotify"),
    FeatureFlag.WEBHOOKS_INBOUND: ("Inbound webhooks", "Integrations", "Accept webhook POSTs from external systems"),
    FeatureFlag.API_V2: ("Public API v2", "Integrations", "API-key-authenticated JSON API"),
    FeatureFlag.GDPR_EXPORT: ("GDPR data export", "Integrations", "Subscriber data export endpoint"),
    FeatureFlag.CALENDAR_REBOOK: ("Calendar reschedule", "Internal", "Drag-and-drop edition reschedule UI"),
    FeatureFlag.COHORT_RETENTION: ("Cohort retention", "Internal", "Subscriber cohort analysis dashboard"),
    FeatureFlag.SECTION_HEATMAP: ("Section heatmap", "Internal", "Per-section engagement heatmap"),
}


# Flag dependency graph — declares which flags require other flags to be
# on before they can do anything useful. Surfaced in the admin UI as a
# "Requires X" badge and as a warning when a flag is toggled on while
# its prerequisites are still off. NOT enforced as a hard block — the
# operator can still flip a flag with unmet deps if they want to stage
# the rollout (e.g. enable PODCAST first, AUDIO seconds later in the
# same toggle session).
#
# Keep this list minimal: only declare a dep when the dependent feature
# genuinely cannot function without the prerequisite. Soft synergies
# (REFERRALS pairs nicely with REENGAGEMENT) do NOT belong here.
FLAG_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    FeatureFlag.MARKETPLACE: (FeatureFlag.ADVERTISERS,),
    FeatureFlag.PODCAST: (FeatureFlag.AUDIO,),
    FeatureFlag.FRANCHISE: (FeatureFlag.WHITE_LABEL,),
    # Both read licensee territory fields (market_tier, parent_franchise_id)
    # that only mean something once territories are being sold.
    FeatureFlag.MARKET_PRICING: (FeatureFlag.FRANCHISE,),
    FeatureFlag.MASTER_LICENSE: (FeatureFlag.FRANCHISE,),
    # The mixer plans the new schedule's sends; nothing sends without both.
    FeatureFlag.MIXER: (FeatureFlag.NEW_SCHEDULE,),
    FeatureFlag.INTERACTIVE_BLOCKS: (FeatureFlag.NEW_SCHEDULE,),
    # Ticket fees are charged on event registrations.
    FeatureFlag.TICKET_FEE: (FeatureFlag.EVENTS,),
    # Podcast notes are one of the reuse outputs.
    FeatureFlag.BACKSTORY_PODCAST: (FeatureFlag.REUSE_OUTPUTS,),
    FeatureFlag.NETWORK_PLAYERS: (FeatureFlag.NEW_SCHEDULE,),
    FeatureFlag.NETWORK_CADENCE: (FeatureFlag.NEW_SCHEDULE,),
}


def missing_dependencies(flag_name: str, *, repo=None) -> list[str]:
    """Return the list of prerequisite flags that are NOT enabled for the
    given flag. Empty list means all deps are satisfied (or the flag has
    no declared deps).

    Used by the admin UI to render warnings and by code paths that want
    to gate functionality more strictly than the flag itself."""
    deps = FLAG_DEPENDENCIES.get(flag_name, ())
    return [d for d in deps if not enabled(d, repo=repo)]


# Launch Set — the ten flags recommended ON for the minimum-viable public
# launch. Rendered as a pinned group at the top of /admin/feature-flags so
# operators can confirm/toggle them without scrolling past the full list.
# Membership here is a UI-only signal; it does not change a flag's default
# or behavior.
LAUNCH_SET: tuple[str, ...] = (
    FeatureFlag.WELCOME_SEQUENCE,
    FeatureFlag.REENGAGEMENT,
    FeatureFlag.REFERRALS,
    FeatureFlag.AB_TESTING,
    FeatureFlag.CROSS_PROMO,
    FeatureFlag.WEBHOOKS_INBOUND,
    FeatureFlag.GDPR_EXPORT,
    FeatureFlag.SECTION_HEATMAP,
    FeatureFlag.COHORT_RETENTION,
    FeatureFlag.CALENDAR_REBOOK,
)


# ---- In-process cache ----

_cache: dict[str, bool] = {}
_cache_lock = threading.Lock()
_config_defaults: dict[str, bool] = {}


def set_config_defaults(defaults: dict[str, bool]) -> None:
    """Call at app startup with the parsed `features:` block from
    config/default.yaml. Subsequent :func:`enabled` calls fall back to
    these values when no DB row exists for the flag."""
    global _config_defaults
    _config_defaults = dict(defaults)


def invalidate_cache(key: Optional[str] = None) -> None:
    """Drop the in-process cache for a single flag (on toggle) or all
    flags (on restart/reset). Admin UI calls this after every write."""
    with _cache_lock:
        if key is None:
            _cache.clear()
        else:
            _cache.pop(key, None)


def enabled(name: str, *, repo=None) -> bool:
    """Return True if the named feature flag is on.

    Parameters:
        name: flag name (use :class:`FeatureFlag` constants, not raw strings)
        repo: optional Repository instance. If None, we attempt to get
              one from ``weeklyamp.web.deps.get_repo`` — this lets route
              handlers call ``enabled(FeatureFlag.PAID_TIERS)`` without
              plumbing a repo through every dependency.
    """
    with _cache_lock:
        cached = _cache.get(name)
    if cached is not None:
        return cached

    # 1. DB override
    if repo is None:
        try:
            from weeklyamp.web.deps import get_repo
            repo = get_repo()
        except Exception:
            logger.debug("could not acquire repo for flag lookup: %s", name)
            repo = None

    if repo is not None:
        try:
            db_value = repo.get_feature_flag(name)
        except Exception:
            logger.debug("DB lookup failed for flag %s", name, exc_info=True)
            db_value = None
        if db_value is not None:
            with _cache_lock:
                _cache[name] = db_value
            return db_value

    # 2. Config default
    default = _config_defaults.get(name, False)
    with _cache_lock:
        _cache[name] = default
    return default


def require_feature(flag_name: str):
    """FastAPI dependency that 404s when the named flag is off.

    Usage::

        from weeklyamp.core.feature_flags import require_feature, FeatureFlag

        @router.get("/pricing", dependencies=[Depends(require_feature(FeatureFlag.PAID_TIERS))])
        async def pricing_page(): ...

    We return 404 rather than 403 so the feature is indistinguishable
    from "endpoint doesn't exist" — no info leak to anonymous probers
    about what features exist behind the flag.
    """
    from fastapi import HTTPException

    async def _check() -> None:
        if not enabled(flag_name):
            raise HTTPException(status_code=404)

    return _check


def seed_from_config(repo, config_features: dict[str, bool]) -> None:
    """Write any missing flags to the DB with their config defaults.

    Called once at app startup. Idempotent — existing rows are not
    overwritten. Ensures the admin UI always has a complete list of
    flags to toggle, even for features added in a new release.
    """
    for key, default_value in config_features.items():
        try:
            if repo.get_feature_flag(key) is None:
                meta = FLAG_METADATA.get(key, (key, "", ""))
                _label, category, description = meta
                repo.set_feature_flag(key, default_value, description=description, category=category)
        except Exception:
            logger.warning("Failed to seed feature flag %s", key, exc_info=True)
