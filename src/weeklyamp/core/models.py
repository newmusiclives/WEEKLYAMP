"""Pydantic models for the WEEKLYAMP platform."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class DraftStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVISED = "revised"


class IssueStatus(str, Enum):
    PLANNING = "planning"
    DRAFTING = "drafting"
    REVIEWING = "reviewing"
    ASSEMBLED = "assembled"
    PUBLISHED = "published"


class ContentSourceType(str, Enum):
    RSS = "rss"
    SCRAPE = "scrape"
    MANUAL = "manual"


class AIProvider(str, Enum):
    ANTHROPIC = "anthropic"
    OPENAI = "openai"


# --- Word Count ---

class WordCountLabel(str, Enum):
    SHORT = "short"
    MEDIUM = "medium"
    LONG = "long"


WORD_COUNT_RANGES: dict[str, tuple[int, int]] = {
    "short": (100, 200),
    "medium": (300, 500),
    "long": (600, 1000),
}

WORD_COUNT_MAX_TOKENS: dict[str, int] = {
    "short": 600,
    "medium": 1500,
    "long": 3000,
}


# --- Section Type ---

class SectionType(str, Enum):
    CORE = "core"
    ROTATING = "rotating"
    SUGGESTED = "suggested"


class SectionCategory(str, Enum):
    MUSIC_INDUSTRY = "music_industry"
    ARTIST_DEVELOPMENT = "artist_development"
    TECHNOLOGY = "technology"
    BUSINESS = "business"
    INSPIRATION = "inspiration"
    COMMUNITY = "community"
    GUEST_CONTENT = "guest_content"


class SeriesType(str, Enum):
    ONGOING = "ongoing"
    SHORT = "short"
    MEDIUM = "medium"
    LONG = "long"


# --- AI Agents ---

class AgentType(str, Enum):
    EDITOR_IN_CHIEF = "editor_in_chief"
    EDITOR = "editor"
    WRITER = "writer"
    RESEARCHER = "researcher"
    SALES = "sales"
    PROMOTION = "promotion"
    GROWTH = "growth"
    MARKETING = "marketing"


class AgentTaskState(str, Enum):
    IDLE = "idle"
    ASSIGNED = "assigned"
    WORKING = "working"
    REVIEW = "review"
    COMPLETE = "complete"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AutonomyLevel(str, Enum):
    MANUAL = "manual"
    SUPERVISED = "supervised"
    SEMI_AUTO = "semi_auto"
    AUTONOMOUS = "autonomous"


# --- Guest Articles ---

class PermissionState(str, Enum):
    REQUESTED = "requested"
    RECEIVED = "received"
    APPROVED = "approved"
    PUBLISHED = "published"
    DECLINED = "declined"


class DisplayMode(str, Enum):
    FULL = "full"
    SUMMARY = "summary"
    EXCERPT = "excerpt"


# --- Submissions ---

class SubmissionType(str, Enum):
    NEW_RELEASE = "new_release"
    TOUR_PROMO = "tour_promo"
    ARTIST_FEATURE = "artist_feature"


class SubmissionReviewState(str, Enum):
    SUBMITTED = "submitted"
    REVIEWED = "reviewed"
    APPROVED = "approved"
    REJECTED = "rejected"
    SCHEDULED = "scheduled"
    PUBLISHED = "published"


class IntakeMethod(str, Enum):
    WEB_FORM = "web_form"
    EMAIL = "email"
    API = "api"


# --- Social ---

class SocialPlatform(str, Enum):
    TWITTER = "twitter"
    INSTAGRAM = "instagram"
    LINKEDIN = "linkedin"
    THREADS = "threads"
    BLUESKY = "bluesky"
    OTHER = "other"


class SocialPostStatus(str, Enum):
    DRAFT = "draft"
    SCHEDULED = "scheduled"
    POSTED = "posted"
    FAILED = "failed"


class CalendarStatus(str, Enum):
    DRAFT = "draft"
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"


# --- Tracking ---

class TrackingEventType(str, Enum):
    OPEN = "open"
    CLICK = "click"
    UNSUBSCRIBE = "unsubscribe"


# --- A/B Testing ---

class ABTestType(str, Enum):
    SUBJECT = "subject"
    CONTENT = "content"
    SEND_TIME = "send_time"


class ABTestStatus(str, Enum):
    DRAFT = "draft"
    RUNNING = "running"
    MEASURING = "measuring"
    COMPLETE = "complete"
    CANCELLED = "cancelled"


# --- Bounce ---

class BounceType(str, Enum):
    HARD = "hard"
    SOFT = "soft"
    COMPLAINT = "complaint"


# --- Scheduled Send ---

class ScheduledSendStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    SENT = "sent"
    CANCELLED = "cancelled"
    FAILED = "failed"


# --- Webhook ---

class WebhookDirection(str, Enum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class WebhookEventType(str, Enum):
    ISSUE_PUBLISHED = "issue.published"
    SUBSCRIBER_NEW = "subscriber.new"
    SUBSCRIBER_UNSUBSCRIBED = "subscriber.unsubscribed"
    BOUNCE_RECEIVED = "bounce.received"
    SUBMISSION_RECEIVED = "submission.received"


# --- Content Frequency ---

class ContentFrequency(str, Enum):
    ALL = "all"
    WEEKLY_DIGEST = "weekly_digest"
    HIGHLIGHTS_ONLY = "highlights_only"


# --- Reusable Block ---

class ReusableBlockType(str, Enum):
    SPONSOR = "sponsor"
    CONTENT = "content"
    CTA = "cta"
    HEADER = "header"
    FOOTER = "footer"


# --- User Role ---

class UserRole(str, Enum):
    ADMIN = "admin"
    EDITOR = "editor"
    REVIEWER = "reviewer"
    VIEWER = "viewer"


# --- Re-engagement ---

class ReengagementType(str, Enum):
    WINBACK = "winback"
    SURVEY = "survey"
    LAST_CHANCE = "last_chance"


# --- Export ---

class ExportType(str, Enum):
    SUBSCRIBERS = "subscribers"
    CONTENT = "content"
    CONFIG = "config"
    FULL_BACKUP = "full_backup"


# --- Day of Week ---

class DayOfWeek(str, Enum):
    MONDAY = "monday"
    TUESDAY = "tuesday"
    WEDNESDAY = "wednesday"
    THURSDAY = "thursday"
    FRIDAY = "friday"
    SATURDAY = "saturday"
    SUNDAY = "sunday"


# --- Sponsor ---

class SponsorBlockPosition(str, Enum):
    TOP = "top"
    MID = "mid"
    BOTTOM = "bottom"


class BookingStatus(str, Enum):
    INQUIRY = "inquiry"
    BOOKED = "booked"
    CONFIRMED = "confirmed"
    DELIVERED = "delivered"
    INVOICED = "invoiced"
    PAID = "paid"


# --- Section ---

class SectionDefinition(BaseModel):
    id: Optional[int] = None
    slug: str
    display_name: str
    sort_order: int
    prompt_template: str = ""
    is_active: bool = True
    section_type: SectionType = SectionType.CORE
    target_word_count: int = 300
    word_count_label: WordCountLabel = WordCountLabel.MEDIUM
    suggested_at: Optional[datetime] = None
    suggested_reason: str = ""
    last_used_issue_id: Optional[int] = None
    category: str = ""
    series_type: str = "ongoing"
    series_length: int = 0
    series_current: int = 0
    description: str = ""
    created_at: Optional[datetime] = None


class SectionRotationLog(BaseModel):
    id: Optional[int] = None
    issue_id: int
    section_slug: str
    was_included: bool = True
    created_at: Optional[datetime] = None


# --- Issue ---

class Issue(BaseModel):
    id: Optional[int] = None
    issue_number: int
    title: str = ""
    status: IssueStatus = IssueStatus.PLANNING
    publish_date: Optional[datetime] = None
    week_id: str = ""
    send_day: str = ""
    edition_slug: str = ""
    issue_template: str = ""
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


# --- Content Source ---

class ContentSource(BaseModel):
    id: Optional[int] = None
    name: str
    source_type: ContentSourceType
    url: str
    target_sections: str = ""  # comma-separated slugs
    is_active: bool = True
    last_fetched: Optional[datetime] = None


# --- Raw Content ---

class RawContent(BaseModel):
    id: Optional[int] = None
    source_id: Optional[int] = None
    title: str = ""
    url: str = ""
    author: str = ""
    summary: str = ""
    full_text: str = ""
    published_at: Optional[datetime] = None
    fetched_at: Optional[datetime] = None
    relevance_score: float = 0.0
    matched_sections: str = ""  # comma-separated slugs
    is_used: bool = False


# --- Editorial Input ---

class EditorialInput(BaseModel):
    id: Optional[int] = None
    issue_id: Optional[int] = None
    section_slug: str
    topic: str = ""
    notes: str = ""
    reference_urls: str = ""
    created_at: Optional[datetime] = None


# --- Draft ---

class Draft(BaseModel):
    id: Optional[int] = None
    issue_id: int
    section_slug: str
    version: int = 1
    content: str = ""
    ai_model: str = ""
    prompt_used: str = ""
    status: DraftStatus = DraftStatus.PENDING
    reviewer_notes: str = ""
    created_at: Optional[datetime] = None


# --- Assembled Issue ---

class AssembledIssue(BaseModel):
    id: Optional[int] = None
    issue_id: int
    html_content: str = ""
    plain_text: str = ""
    ghl_campaign_id: str = ""
    assembled_at: Optional[datetime] = None
    published_at: Optional[datetime] = None


# --- Subscriber ---

class Subscriber(BaseModel):
    id: Optional[int] = None
    email: str
    ghl_contact_id: str = ""
    status: str = "active"
    subscribed_at: Optional[datetime] = None
    synced_at: Optional[datetime] = None


# --- Engagement ---

class EngagementMetric(BaseModel):
    id: Optional[int] = None
    issue_id: int
    ghl_campaign_id: str = ""
    sends: int = 0
    opens: int = 0
    clicks: int = 0
    open_rate: float = 0.0
    click_rate: float = 0.0
    fetched_at: Optional[datetime] = None


# --- Sponsor Block ---

class SponsorBlock(BaseModel):
    id: Optional[int] = None
    issue_id: int
    position: SponsorBlockPosition = SponsorBlockPosition.MID
    sponsor_name: str = ""
    headline: str = ""
    body_html: str = ""
    cta_url: str = ""
    cta_text: str = "Learn More"
    image_url: str = ""
    is_active: bool = True
    edition_slug: str = ""
    edition_number: int = 1
    created_at: Optional[datetime] = None


# --- Sponsor (CRM) ---

class Sponsor(BaseModel):
    id: Optional[int] = None
    name: str
    contact_name: str = ""
    contact_email: str = ""
    website: str = ""
    notes: str = ""
    is_active: bool = True
    created_at: Optional[datetime] = None


class EditionSponsor(BaseModel):
    id: Optional[int] = None
    edition_slug: str = ""
    edition_number: int = 1
    sponsor_id: Optional[int] = None
    sponsor_name: str = ""
    logo_url: str = ""
    tagline: str = ""
    website_url: str = ""
    notes: str = ""
    is_active: bool = True
    created_at: Optional[datetime] = None


class SponsorBooking(BaseModel):
    id: Optional[int] = None
    sponsor_id: int
    issue_id: Optional[int] = None
    position: SponsorBlockPosition = SponsorBlockPosition.MID
    status: BookingStatus = BookingStatus.INQUIRY
    rate_cents: int = 0
    notes: str = ""
    booked_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


# --- Send Schedule ---

class SendSchedule(BaseModel):
    id: Optional[int] = None
    day_of_week: str
    edition_slug: str = ""
    label: str = ""
    section_slugs: str = ""  # comma-separated
    is_active: bool = True
    created_at: Optional[datetime] = None


# --- AI Agent ---

class AIAgent(BaseModel):
    id: Optional[int] = None
    agent_type: AgentType = AgentType.WRITER
    name: str = ""
    persona: str = ""
    system_prompt: str = ""
    autonomy_level: AutonomyLevel = AutonomyLevel.MANUAL
    config_json: str = "{}"
    is_active: bool = True
    created_at: Optional[datetime] = None


class AgentTask(BaseModel):
    id: Optional[int] = None
    agent_id: int = 0
    task_type: str = ""
    state: AgentTaskState = AgentTaskState.IDLE
    priority: int = 5
    input_json: str = "{}"
    output_json: str = "{}"
    issue_id: Optional[int] = None
    section_slug: str = ""
    human_override: bool = False
    human_notes: str = ""
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class AgentOutputLog(BaseModel):
    id: Optional[int] = None
    task_id: int = 0
    agent_id: int = 0
    output_type: str = ""
    content: str = ""
    metadata_json: str = "{}"
    tokens_used: int = 0
    created_at: Optional[datetime] = None


# --- Guest Articles ---

class GuestContact(BaseModel):
    id: Optional[int] = None
    name: str = ""
    email: str = ""
    organization: str = ""
    role: str = ""
    website: str = ""
    notes: str = ""
    created_at: Optional[datetime] = None


class GuestArticle(BaseModel):
    id: Optional[int] = None
    contact_id: Optional[int] = None
    title: str = ""
    author_name: str = ""
    author_bio: str = ""
    original_url: str = ""
    content_full: str = ""
    content_summary: str = ""
    display_mode: DisplayMode = DisplayMode.FULL
    permission_state: PermissionState = PermissionState.REQUESTED
    target_issue_id: Optional[int] = None
    target_section_slug: str = ""
    draft_id: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


# --- Artist Submissions ---

class ArtistSubmission(BaseModel):
    id: Optional[int] = None
    artist_name: str = ""
    artist_email: str = ""
    artist_website: str = ""
    artist_social: str = ""
    submission_type: SubmissionType = SubmissionType.NEW_RELEASE
    intake_method: IntakeMethod = IntakeMethod.WEB_FORM
    title: str = ""
    description: str = ""
    release_date: str = ""
    genre: str = ""
    links_json: str = "[]"
    attachments_json: str = "[]"
    review_state: SubmissionReviewState = SubmissionReviewState.SUBMITTED
    target_issue_id: Optional[int] = None
    target_section_slug: str = ""
    draft_id: Optional[int] = None
    api_source: str = ""
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


# --- Editorial Calendar ---

class EditorialCalendar(BaseModel):
    id: Optional[int] = None
    issue_id: Optional[int] = None
    planned_date: str = ""
    theme: str = ""
    notes: str = ""
    section_assignments: str = "{}"
    agent_assignments: str = "{}"
    status: CalendarStatus = CalendarStatus.DRAFT
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


# --- Growth Metrics ---

class GrowthMetric(BaseModel):
    id: Optional[int] = None
    metric_date: str = ""
    total_subscribers: int = 0
    new_subscribers: int = 0
    churned_subscribers: int = 0
    open_rate_avg: float = 0.0
    click_rate_avg: float = 0.0
    referral_count: int = 0
    social_impressions: int = 0
    created_at: Optional[datetime] = None


# --- Social Posts ---

class SocialPost(BaseModel):
    id: Optional[int] = None
    platform: SocialPlatform = SocialPlatform.TWITTER
    content: str = ""
    issue_id: Optional[int] = None
    status: SocialPostStatus = SocialPostStatus.DRAFT
    scheduled_at: Optional[datetime] = None
    posted_at: Optional[datetime] = None
    agent_task_id: Optional[int] = None
    created_at: Optional[datetime] = None


# --- Config models ---

class AIConfig(BaseModel):
    """Model selection and per-issue generation limits.

    Two models, split by task. ``model`` writes the prose that ships to
    readers. ``review_model`` runs the cheap, high-volume passes that only
    have to produce a score or a short critique — the editor's per-draft
    review is one call per draft, so it is the single largest call count in
    the pipeline and the least deserving of a flagship model.

    ``max_sections_per_issue`` caps how many sections a drafting run will
    generate. Without it every run drafts the entire section library (74
    active sections as of 2026-08), which is where most of the per-issue
    cost goes. See :mod:`weeklyamp.core.cost_model`.
    """
    provider: AIProvider = AIProvider.ANTHROPIC
    model: str = "claude-sonnet-5"
    # Empty string = fall back to `model` (single-model operation).
    review_model: str = "claude-haiku-4-5"
    max_tokens: int = 2000
    temperature: float = 0.7
    # Thinking mode for models that support it ("disabled" | "adaptive").
    # Only sent to models that run thinking by default; max_tokens is a
    # single budget covering thinking and response, so leaving it on
    # spends part of every section's budget on reasoning nobody reads.
    thinking: str = "disabled"
    # 0 = uncapped (the old behaviour: draft the whole library).
    max_sections_per_issue: int = 15


class FactCheckConfig(BaseModel):
    """Accuracy guardrails (``weeklyamp.content.factcheck``).

    ``enforce`` makes failed or unsupported claims block approval, assembly
    and sending. ``model`` is the independent checker: deliberately not the
    writer's model, so the draft is checked by something that didn't write it.
    """
    enforce: bool = True
    ai_check: bool = True
    model: str = "claude-sonnet-5-5"
    max_tokens: int = 6000
    presend_refetch: bool = True


class GHLConfig(BaseModel):
    api_key: str = ""
    location_id: str = ""
    base_url: str = "https://services.leadconnectorhq.com"
    edition_tags: dict[str, str] = Field(default_factory=lambda: {
        "fan": "newsletter-fan",
        "artist": "newsletter-artist",
        "venue": "newsletter-venue",
        "industry": "newsletter-industry",
    })
    # Send newsletters through GHL's own email service (Email Campaigns API)
    # instead of SMTP. from_email must be on a sending domain set up in the
    # sub-account; user_id is the GHL user the campaign is created as.
    send_email: bool = False
    from_email: str = ""
    from_name: str = "TrueFans DISPATCH"
    user_id: str = ""
    # Contact custom field holding the subscriber's DISPATCH token, used to
    # build per-recipient unsubscribe / preference links in GHL sends.
    token_field: str = "dispatch_token"


class NewsletterConfig(BaseModel):
    name: str = "TrueFans DISPATCH"
    tagline: str = "for Industry Professionals, Music Artists and Fans"
    from_name: str = "PS"
    reply_to: str = ""
    header_image_url: str = ""
    intro_copy: str = ""
    footer_html: str = ""
    # Public contact address. Left empty deliberately: the previous
    # hardcoded support@truefansnewsletters.com sat on an unregistered
    # domain, so anything sent there was silently lost. Pages that offer
    # a contact address hide it until this is set to a real inbox.
    support_email: str = ""
    # Physical mailing address. US CAN-SPAM requires one in every
    # commercial email, so the newsletter footers always print it.
    postal_address: str = "4101 Corrales Road, Unit 1776, Corrales, NM 87048 USA"


class ScheduleConfig(BaseModel):
    frequency: int = 1
    send_days: list[str] = Field(default_factory=lambda: ["tuesday"])


class SponsorSlotsConfig(BaseModel):
    max_per_issue: int = 2
    available_positions: list[str] = Field(default_factory=lambda: ["top", "mid", "bottom"])


class AgentsConfig(BaseModel):
    default_autonomy: str = "supervised"
    review_required: bool = True
    max_concurrent_tasks: int = 3


class SubmissionsConfig(BaseModel):
    api_key: str = ""
    auto_acknowledge: bool = True
    require_email: bool = True


class EmailConfig(BaseModel):
    enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    from_address: str = ""
    from_name: str = "TrueFans DISPATCH"


class AnalyticsConfig(BaseModel):
    plausible_domain: str = ""
    tracking_enabled: bool = False
    utm_auto_tag: bool = False
    utm_source: str = "truefans_newsletter"
    utm_medium: str = "email"


class PromoTarget(BaseModel):
    """A single call-to-action destination for the ecosystem promo block.

    ``url`` is the bare destination; UTM params are appended at render time
    by :func:`weeklyamp.content.promo.build_promo_block`. An empty ``url``
    means "not configured yet" — the block is skipped rather than rendered
    with a dead link.
    """
    label: str = ""            # small eyebrow, e.g. "For artists"
    headline: str = ""
    body_html: str = ""
    cta_text: str = "Learn more"
    url: str = ""


class PromoConfig(BaseModel):
    """Cross-sell "promo block" that routes each edition's readers to the
    right next step in the TrueFans ecosystem (AMP / RISE / EDGE).

    Rendered by :func:`weeklyamp.content.promo.build_promo_block` and
    injected into every assembled edition — including licensee/city
    editions, which flow through the same assembly path. Disabled by
    default so it stays dark until real destination URLs are set and it is
    explicitly enabled.

    ``routing`` maps an ``edition_slug`` (or the edition's ``audience``) to
    a key in ``targets``; unmapped editions fall back to ``default_target``.
    """
    enabled: bool = False
    position: str = "bottom"           # top | mid | bottom
    track_clicks: bool = True          # wrap CTA via /t/promo for first-party clicks
    utm_source: str = "dispatch"
    utm_medium: str = "newsletter"
    routing: dict[str, str] = Field(default_factory=lambda: {
        "fan": "amp",
        "industry": "amp",
        # Venue operators are a trade audience, not artists — RISE's
        # artist-crew ladder does not apply, so they route to AMP.
        "venue": "amp",
        "artist": "rise",
    })
    default_target: str = "edge"
    targets: dict[str, PromoTarget] = Field(default_factory=lambda: {
        "amp": PromoTarget(
            label="Go deeper",
            headline="Meet TrueFans AMP",
            body_html="A monthly letter from editor John Milton Fogg — the writing behind the signal, plus one EDGE Move each issue. Depth an algorithm can't give you.",
            cta_text="Subscribe to AMP — $20/mo",
            url="https://newmusiclives.beehiiv.com/subscribe",
        ),
        "rise": PromoTarget(
            label="For artists",
            headline="Start your Crew — free",
            body_html="Every artist starts with a Soundcheck. Create your free Crew and begin the climb toward your own Team.",
            cta_text="Create your free Crew",
            url="",
        ),
        "edge": PromoTarget(
            label="Coming soon",
            headline="TrueFans EDGE — 48 Moves",
            body_html="A working toolkit for the whole artist journey. Join the waitlist and be first through the door.",
            cta_text="Join the EDGE waitlist",
            url="https://truefans-playbook.netlify.app/",
        ),
    })


class TrackingConfig(BaseModel):
    open_tracking: bool = False
    click_tracking: bool = False
    tracking_domain: str = ""  # e.g. "trk.truefansdispatch.com"


class ABTestConfig(BaseModel):
    enabled: bool = False
    default_sample_percent: int = 20
    default_measurement_hours: int = 4
    auto_send_winner: bool = True


class DeliverabilityConfig(BaseModel):
    bounce_handling: bool = False
    hard_bounce_threshold: int = 1
    soft_bounce_threshold: int = 3
    auto_suppress: bool = False
    warmup_enabled: bool = False
    warmup_daily_start: int = 50
    warmup_ramp_increment: int = 50


class SchedulerConfig(BaseModel):
    enabled: bool = False
    check_interval_seconds: int = 60
    default_send_hour: int = 9
    default_timezone: str = "America/New_York"


class WebhookConfig(BaseModel):
    enabled: bool = False
    inbound_secret: str = ""
    max_retries: int = 3
    timeout_seconds: int = 10


class ReferralConfig(BaseModel):
    enabled: bool = False
    reward_threshold: int = 3
    code_prefix: str = "TF"


class WelcomeSequenceConfig(BaseModel):
    enabled: bool = False
    default_steps: int = 3


class ReengagementConfig(BaseModel):
    enabled: bool = False
    inactive_days: int = 30
    suppress_after_days: int = 60


class RolesConfig(BaseModel):
    enabled: bool = False
    require_login: bool = True


class SpotifyConfig(BaseModel):
    enabled: bool = False
    client_id: str = ""
    client_secret: str = ""
    cache_ttl_hours: int = 24
    auto_lookup_submissions: bool = False


class ArtistProfilesConfig(BaseModel):
    enabled: bool = False
    allow_self_service: bool = False
    require_approval: bool = True


class GenrePreferencesConfig(BaseModel):
    enabled: bool = False
    available_genres: list[str] = Field(default_factory=lambda: [
        "Alternative", "Americana", "Blues", "Classical", "Country",
        "Electronic", "Folk", "Funk", "Gospel", "Hip-Hop", "Indie",
        "Jazz", "Latin", "Metal", "Pop", "Punk", "R&B", "Reggae",
        "Rock", "Singer-Songwriter", "Soul", "Tribute/Cover Band",
        "World", "Other",
    ])
    weight_sections_by_genre: bool = False
    max_genres_per_subscriber: int = 5


class SectionEngagementConfig(BaseModel):
    enabled: bool = False
    score_decay_days: int = 90
    min_events_for_profile: int = 5
    reorder_by_engagement: bool = False


class TriviaPollsConfig(BaseModel):
    enabled: bool = False
    max_options: int = 6
    show_results_in_next_issue: bool = True
    leaderboard_size: int = 25


class DailyActionConfig(BaseModel):
    """TrueFans Single Daily Action — one tactical action per day, emailed
    to artists who opt into the ``daily-action`` edition.

    The format is deliberately tiny: subject, one-line hook, one action,
    one reason it works. Anything longer stops being daily-doable, which
    is the whole product.

    Actions come from the seeded ``daily_action_library`` and rotate by
    pillar on a fixed weekday cycle (see :data:`PILLAR_BY_WEEKDAY` in
    ``weeklyamp.content.daily_action``), so Monday always lands on the
    same theme. The AI only rewrites copy around a library row it was
    handed — it never invents the action, which keeps this edition inside
    the same no-fabrication rule as the verified-facts pipeline.

    ``require_approval`` is on by default: a draft is generated ahead of
    time and waits in /admin/daily-action until a human approves it.
    Turning it off makes the daily send fully autonomous.
    """
    enabled: bool = False
    send_days: list[str] = Field(default_factory=lambda: [
        "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    ])
    send_hour: int = 7                 # reader's local hour sending starts
    deliver_by_hour: int = 9           # nothing starts going out after this local hour
    draft_hour: int = 5                # hour the next action is drafted
    draft_days_ahead: int = 7          # how far ahead to keep drafts queued
    require_approval: bool = True
    subject_prefix: str = "Today's TrueFans action"
    max_tokens: int = 600              # short by design — keeps cost per send low
    ai_rewrite: bool = True            # False = ship library copy verbatim, zero AI cost
    show_streak: bool = True
    cta_label: str = "Mark it done"


class LeadMagnetsConfig(BaseModel):
    enabled: bool = False


class SponsorPortalConfig(BaseModel):
    enabled: bool = False
    public_rates_visible: bool = False
    base_cpm: float = 35.0
    premium_position_multiplier: float = 1.43
    weekly_discount: float = 0.9
    monthly_discount: float = 0.8


class ContestsConfig(BaseModel):
    enabled: bool = False
    max_active: int = 3


class ReaderContentConfig(BaseModel):
    enabled: bool = False
    auto_approve: bool = False
    max_per_issue: int = 2


class PaidTiersConfig(BaseModel):
    enabled: bool = False
    payment_provider: str = "manifest"
    manifest_api_key: str = ""
    manifest_webhook_secret: str = ""
    dunning_enabled: bool = False
    dunning_grace_days: int = 3


class WhiteLabelConfig(BaseModel):
    enabled: bool = False
    custom_domain_support: bool = False


class I18nConfig(BaseModel):
    enabled: bool = False
    target_languages: list[str] = Field(default_factory=lambda: ["es", "pt", "fr"])
    auto_translate: bool = False


class PodcastConfig(BaseModel):
    enabled: bool = False
    intro_text: str = "Welcome to TrueFans DISPATCH, the podcast."
    outro_text: str = "Thanks for listening to TrueFans DISPATCH."
    rss_enabled: bool = False


class FranchiseConfig(BaseModel):
    enabled: bool = False
    territory_exclusive: bool = True
    market_tiers: list[str] = Field(default_factory=lambda: ["small", "medium", "large", "major"])


class DataProductConfig(BaseModel):
    enabled: bool = False
    api_metered_billing: bool = False


class AudioConfig(BaseModel):
    enabled: bool = False
    tts_provider: str = "openai"
    voice_id: str = ""
    output_format: str = "mp3"


class CommunityConfig(BaseModel):
    enabled: bool = False
    require_verified_email: bool = True
    moderation_enabled: bool = True


class EditionMarketsConfig(BaseModel):
    enabled: bool = False

class ArtistNewslettersConfig(BaseModel):
    enabled: bool = False
    waitlist_enabled: bool = True


class LicenseTier(BaseModel):
    """One rung of the city-license ladder.

    The ladder trades fee against revenue split: a licensee pays more per
    month to keep more of what they sell. ``platform_share_pct`` is *our*
    cut — the invoice line reads "Platform revenue share" — so the
    licensee keeps ``100 - platform_share_pct``.

    ``included_sends`` is the monthly subscriber-send allowance. Delivery
    is 60-97% of the marginal cost of serving a location, so a flat fee
    gets worse the more successful the licensee becomes; sends beyond the
    allowance bill at ``LicensingConfig.overage_per_1k_cents``.
    """
    slug: str = ""
    name: str = ""
    monthly_fee_cents: int = 0
    annual_fee_cents: int = 0
    platform_share_pct: float = 0.0
    included_sends: int = 0

    @property
    def licensee_share_pct(self) -> float:
        return round(100.0 - self.platform_share_pct, 2)


def _default_license_tiers() -> list[LicenseTier]:
    # Annual = 10x monthly (two months free). The previous $999 annual was
    # 45% off the monthly rate, far deeper than the usual discount.
    return [
        LicenseTier(slug="starter", name="Starter", monthly_fee_cents=5000,
                    annual_fee_cents=50000, platform_share_pct=75.0,
                    included_sends=2500),
        LicenseTier(slug="growth", name="Growth", monthly_fee_cents=15000,
                    annual_fee_cents=150000, platform_share_pct=50.0,
                    included_sends=6000),
        LicenseTier(slug="pro", name="Pro", monthly_fee_cents=30000,
                    annual_fee_cents=300000, platform_share_pct=25.0,
                    included_sends=12000),
    ]


class LicenseRevenueConfig(BaseModel):
    """Amounts for the city-license revenue levers. Each lever is switched
    by its own feature flag; see :mod:`weeklyamp.billing.license_extras`."""
    network_licensee_cut_pct: float = 20.0
    funnel_bounties_cents: dict[str, int] = Field(
        default_factory=lambda: {"amp": 2000, "edge": 1500, "rise": 0})
    launch_fee_cents: int = 75000
    market_multipliers: dict[str, float] = Field(
        default_factory=lambda: {"small": 1.0, "medium": 1.0, "large": 1.5, "major": 2.0})
    exclusivity_fee_cents: int = 10000
    venue_listing_price_cents: int = 3900
    venue_listing_platform_pct: float = 50.0
    managed_sales_platform_pct: float = 60.0
    ticket_fee_cents: int = 100
    master_regional_fee_cents: int = 50000
    master_override_pct: float = 10.0
    platform_minimum_cents: int = 10000
    platform_minimum_after_months: int = 6


class LicensingConfig(BaseModel):
    enabled: bool = False
    tiers: list[LicenseTier] = Field(default_factory=_default_license_tiers)
    default_tier: str = "growth"
    # Delivery beyond a tier's allowance. Costs $9.60 per 1,000 sends per
    # month at $0.80/1k across 12 sends, so $15 leaves a working margin
    # and keeps a growing list from going underwater.
    overage_per_1k_cents: int = 1500
    trial_days: int = 30

    def tier(self, slug: str = "") -> LicenseTier:
        """Return a tier by slug, falling back to the configured default.

        An unrecognised slug must land on ``default_tier`` rather than
        whichever rung happens to sit first in the list — a typo in a
        signup form should not silently pick a plan nobody chose.
        """
        by_slug = {t.slug: t for t in self.tiers}
        wanted = (slug or self.default_tier or "").strip().lower()
        if wanted in by_slug:
            return by_slug[wanted]
        default = (self.default_tier or "").strip().lower()
        if default in by_slug:
            return by_slug[default]
        return self.tiers[0] if self.tiers else LicenseTier()

    # --- backwards compatibility -------------------------------------
    # Older call sites read these three directly; keep them resolving to
    # the default tier rather than to a separate, drifting set of numbers.
    @property
    def default_monthly_fee_cents(self) -> int:
        return self.tier().monthly_fee_cents

    @property
    def default_annual_fee_cents(self) -> int:
        return self.tier().annual_fee_cents

    @property
    def default_revenue_share_pct(self) -> float:
        return self.tier().platform_share_pct

    def monthly_overage_cents(self, tier_slug: str, subscriber_sends: int) -> int:
        """Delivery charge for sends beyond the tier's allowance.

        Billed per started 1,000 so a partial block isn't given away.
        """
        t = self.tier(tier_slug)
        excess = max(0, int(subscriber_sends) - t.included_sends)
        if excess <= 0:
            return 0
        blocks = -(-excess // 1000)  # ceil
        return blocks * self.overage_per_1k_cents


class AmpSpecial(BaseModel):
    """A special edition the AMP runs on a fixed point in the year.

    ``rule`` says which send date it claims (see amp_magazine.special_for):
    christmas (Dec 19-25), new_year (Dec 26-Jan 1), thanksgiving (the six
    days up to US Thanksgiving), anniversary (Jul 24-30; Issue 01 went out
    on 2023-07-27). ``brief`` steers the planner and writers; {years} and
    {ordinal} are filled in for the anniversary.
    """
    key: str
    name: str
    rule: str
    title_suffix: str = ""
    enabled: bool = True
    brief: str = ""


def _default_specials() -> list["AmpSpecial"]:
    return [
        AmpSpecial(
            key="christmas", name="Christmas", rule="christmas", title_suffix="— Holiday Holyday Special",
            brief=(
                "This is the Christmas issue, which the AMP has called its Holiday Holyday issue. Choose a theme "
                "of the season that every reader can share whatever they celebrate: giving, home, belonging, "
                "care, gratitude, generosity. Warm, a little lighter, and somewhat shorter than usual. "
                "Recommends: a seasonal song, performance, film or documentary worth sharing, with the story "
                "behind it. Your BIZ: a practical holiday-week experiment that costs no money, such as a "
                "personal thank-you to the Fans who carried you this year or a small gift of music. Greatest: "
                "an artist whose music is bound up with the season or whose life speaks to giving (the "
                "never-repeat rule still holds). Feature: as usual, on the theme. P.S.: Paul's seasonal "
                "reflection, never assuming a reader's faith."
            ),
        ),
        AmpSpecial(
            key="new_year", name="New Year", rule="new_year", title_suffix="— New Year Special",
            brief=(
                "This is the New Year issue: the year in review and the year ahead. Your BIZ: what the year "
                "ahead holds for independent Music Artists, built only from predictions or reports published "
                "by named, fetched sources (no forecasts of your own presented as facts). Feature: 'Remember "
                "to Remember', the Music Artists the world lost this year and what they left us, every name "
                "and date taken from a fetched, reliable list. Greatest: an artist whose career shows "
                "renewal or a second act (the never-repeat rule still holds). P.S.: Paul on beginning again, "
                "ending with one commitment for the year for the reader to make."
            ),
        ),
        AmpSpecial(
            key="thanksgiving", name="Thanksgiving", rule="thanksgiving", title_suffix="— Thanksgiving Special",
            brief=(
                "This is the Thanksgiving issue (Issue 170 took 'Giving Thanks. And Giving Thought.'). The "
                "theme is gratitude in action. Your BIZ: a Thanksgiving experiment for the week, such as "
                "thanking five people who made your music possible, by name and in their own channel. "
                "Greatest: an artist known for generosity to other musicians or to their Fans (the "
                "never-repeat rule still holds). Recommends: something about gratitude, community or "
                "Connection worth a Music Artist's holiday hour. P.S.: Paul's own thanks to the readers, "
                "using only his confirmed stories."
            ),
        ),
        AmpSpecial(
            key="anniversary", name="AMP anniversary", rule="anniversary",
            title_suffix="— {ordinal} Anniversary Special",
            brief=(
                "This is the AMP's {ordinal} anniversary issue: Issue 01 went out on July 27, 2023, {years} "
                "years ago. Celebrate the readers and what the AMP is for: helping Music Artists earn a great "
                "living without selling their soul. Recommends: revisit one of the best past TrueFans "
                "Recommends (from the covered list) and say why it still matters. Your BIZ: the most useful "
                "lessons from {years} years of the AMP, stated as practical steps. Greatest: a choice worthy of "
                "the occasion (the never-repeat rule still holds). P.S.: Paul's thank-you and what comes next. "
                "State no readership numbers or statistics about the AMP itself."
            ),
        ),
    ]


class AmpSaturdayConfig(BaseModel):
    """The planned second weekly issue, to replace POSTED: shorter, practical
    and tactical, for the working Music Artist's weekend. Off until chosen;
    issues can still be drafted and reviewed at /admin/amp to try it out."""
    enabled: bool = False                 # gates the DISPATCH bulk send only
    title_template: str = "• the TrueFans AMP — SATURDAY Toolkit Issue {number}"
    first_number: int = 1
    send_weekday: str = "saturday"
    auto_draft: bool = False
    draft_weekday: str = "thursday"
    draft_hour: int = 6
    edition_slug: str = "amp"


class AmpMagazineConfig(BaseModel):
    """The TrueFans AMP, Magazine edition, written by DISPATCH.

    See :mod:`weeklyamp.content.amp_magazine`. Every issue waits at
    /admin/amp for a human to approve it; there is no autonomous send.
    Two delivery paths are built so they can be compared: a Beehiiv draft
    (``beehiiv_api_key``) and a DISPATCH send to ``edition_slug``.
    """
    enabled: bool = False                 # gates the DISPATCH bulk send only
    model: str = "claude-opus-5-5"
    effort: str = "high"
    verify_model: str = ""                # blank = same as model
    verify_effort: str = "medium"
    max_tokens: int = 16000
    refusal_fallbacks: bool = True        # server-side fallback on a refusal
    plan_web_searches: int = 8
    write_web_searches: int = 4
    write_web_fetches: int = 8
    check_links: bool = True
    artist_images: bool = True            # free Wikimedia Commons photo in Greatest
    spelling: str = "us"                  # "us" or "uk"
    send_weekday: str = "wednesday"
    auto_draft: bool = False              # scheduler drafts next issue on draft_weekday
    draft_weekday: str = "monday"
    draft_hour: int = 6
    title_template: str = "• for MUSIC ARTISTS the TrueFans AMP — Magazine Issue {number}"
    specials: list[AmpSpecial] = Field(default_factory=_default_specials)
    saturday: AmpSaturdayConfig = Field(default_factory=AmpSaturdayConfig)
    tagline: str = "Helping Music Artists earn a great living"
    tagline_2: str = "—without selling their soul."
    partner_rotation: list[str] = Field(default_factory=list)  # names from the style pack
    logo_url: str = ""                    # round New Music Lives logo (footer)
    masthead_url: str = ""                # the 630px "the TrueFans AMP" banner
    masthead_link: str = "https://newmusiclives.com"
    signature_url: str = ""
    facebook_group_url: str = "https://facebook.com/groups/newmusiclives"
    twitter_url: str = "https://twitter.com/newmusiclives"
    instagram_url: str = "https://instagram.com/newmusiclives"
    playlist_url: str = ""
    read_online_url: str = ""             # blank = header shows the date only
    footer_line: str = "It’s Time… for a Change. Big Time. Past Time."
    copyright_name: str = "the AMP - New Music Lives™"
    # The footer address as the AMP prints it; blank = newsletter.postal_address.
    address_lines: list[str] = Field(default_factory=list)
    edition_slug: str = "amp"
    test_recipients: list[str] = Field(default_factory=list)
    beehiiv_api_key: str = ""
    beehiiv_publication_id: str = "pub_87f599e1-b412-44c8-8852-1d17a712f868"
    # Cost estimate per issue shown on the review desk (USD).
    price_input_per_m: float = 4.0
    price_output_per_m: float = 20.0
    price_per_search: float = 0.01


class RateLimitConfig(BaseModel):
    login_max: int = 5
    login_window: int = 900
    subscribe_max: int = 5
    subscribe_window: int = 900
    submit_max: int = 10
    submit_window: int = 900


class AppConfig(BaseModel):
    newsletter: NewsletterConfig = Field(default_factory=NewsletterConfig)
    ai: AIConfig = Field(default_factory=AIConfig)
    factcheck: FactCheckConfig = Field(default_factory=FactCheckConfig)
    ghl: GHLConfig = Field(default_factory=GHLConfig)
    schedule: ScheduleConfig = Field(default_factory=ScheduleConfig)
    sponsor_slots: SponsorSlotsConfig = Field(default_factory=SponsorSlotsConfig)
    agents: AgentsConfig = Field(default_factory=AgentsConfig)
    submissions: SubmissionsConfig = Field(default_factory=SubmissionsConfig)
    email: EmailConfig = Field(default_factory=EmailConfig)
    analytics: AnalyticsConfig = Field(default_factory=AnalyticsConfig)
    promo: PromoConfig = Field(default_factory=PromoConfig)
    tracking: TrackingConfig = Field(default_factory=TrackingConfig)
    ab_testing: ABTestConfig = Field(default_factory=ABTestConfig)
    deliverability: DeliverabilityConfig = Field(default_factory=DeliverabilityConfig)
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    webhooks: WebhookConfig = Field(default_factory=WebhookConfig)
    referrals: ReferralConfig = Field(default_factory=ReferralConfig)
    welcome_sequence: WelcomeSequenceConfig = Field(default_factory=WelcomeSequenceConfig)
    reengagement: ReengagementConfig = Field(default_factory=ReengagementConfig)
    roles: RolesConfig = Field(default_factory=RolesConfig)
    spotify: SpotifyConfig = Field(default_factory=SpotifyConfig)
    artist_profiles: ArtistProfilesConfig = Field(default_factory=ArtistProfilesConfig)
    genre_preferences: GenrePreferencesConfig = Field(default_factory=GenrePreferencesConfig)
    section_engagement: SectionEngagementConfig = Field(default_factory=SectionEngagementConfig)
    trivia_polls: TriviaPollsConfig = Field(default_factory=TriviaPollsConfig)
    daily_action: DailyActionConfig = Field(default_factory=DailyActionConfig)
    lead_magnets: LeadMagnetsConfig = Field(default_factory=LeadMagnetsConfig)
    sponsor_portal: SponsorPortalConfig = Field(default_factory=SponsorPortalConfig)
    contests: ContestsConfig = Field(default_factory=ContestsConfig)
    reader_content: ReaderContentConfig = Field(default_factory=ReaderContentConfig)
    paid_tiers: PaidTiersConfig = Field(default_factory=PaidTiersConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    community: CommunityConfig = Field(default_factory=CommunityConfig)
    edition_markets: EditionMarketsConfig = Field(default_factory=EditionMarketsConfig)
    artist_newsletters: ArtistNewslettersConfig = Field(default_factory=ArtistNewslettersConfig)
    licensing: LicensingConfig = Field(default_factory=LicensingConfig)
    white_label: WhiteLabelConfig = Field(default_factory=WhiteLabelConfig)
    i18n: I18nConfig = Field(default_factory=I18nConfig)
    podcast: PodcastConfig = Field(default_factory=PodcastConfig)
    franchise: FranchiseConfig = Field(default_factory=FranchiseConfig)
    data_product: DataProductConfig = Field(default_factory=DataProductConfig)
    rate_limits: RateLimitConfig = Field(default_factory=RateLimitConfig)
    features: dict[str, bool] = Field(default_factory=dict)
    license_revenue: LicenseRevenueConfig = Field(default_factory=LicenseRevenueConfig)
    amp: AmpMagazineConfig = Field(default_factory=AmpMagazineConfig)
    db_path: str = "data/weeklyamp.db"
    db_backend: str = "sqlite"  # "sqlite" or "postgres"
    database_url: str = ""  # PostgreSQL connection string
    site_domain: str = "https://truefansdispatch.com"
    session_max_age: int = 43200  # 12 hours
    pagination_default: int = 50
    max_request_body: int = 1_048_576  # 1 MB
