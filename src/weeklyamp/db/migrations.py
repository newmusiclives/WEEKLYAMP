"""Schema migration runner for WEEKLYAMP database."""

from __future__ import annotations

import logging
import re
import sqlite3
from typing import Optional

from weeklyamp.core.database import get_connection

logger = logging.getLogger(__name__)

# Migrations keyed by target version number.
# Each migration runs SQL to advance from (version - 1) to version.
#
# NOTE: These migrations use SQLite-specific syntax (INSERT OR IGNORE,
# INTEGER PRIMARY KEY AUTOINCREMENT).  PostgreSQL equivalents are in
# PG_MIGRATIONS below.
MIGRATIONS: dict[int, str] = {
    2: """
-- v2: Add word count columns to section_definitions
ALTER TABLE section_definitions ADD COLUMN section_type TEXT DEFAULT 'core';
ALTER TABLE section_definitions ADD COLUMN target_word_count INTEGER DEFAULT 300;
ALTER TABLE section_definitions ADD COLUMN word_count_label TEXT DEFAULT 'medium';
ALTER TABLE section_definitions ADD COLUMN suggested_at TIMESTAMP;
ALTER TABLE section_definitions ADD COLUMN suggested_reason TEXT DEFAULT '';
ALTER TABLE section_definitions ADD COLUMN last_used_issue_id INTEGER;

INSERT OR IGNORE INTO schema_version (version) VALUES (2);
""",
    3: """
-- v3: Add issue scheduling columns + section_rotation_log + send_schedule tables
ALTER TABLE issues ADD COLUMN week_id TEXT DEFAULT '';
ALTER TABLE issues ADD COLUMN send_day TEXT DEFAULT '';
ALTER TABLE issues ADD COLUMN issue_template TEXT DEFAULT '';

CREATE TABLE IF NOT EXISTS section_rotation_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    section_slug TEXT NOT NULL,
    was_included INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_rotation_log_issue ON section_rotation_log(issue_id);

CREATE TABLE IF NOT EXISTS send_schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day_of_week TEXT NOT NULL,
    label TEXT DEFAULT '',
    section_slugs TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_version (version) VALUES (3);
""",
    4: """
-- v4: Sponsor blocks table
CREATE TABLE IF NOT EXISTS sponsor_blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    position TEXT NOT NULL DEFAULT 'mid' CHECK (position IN ('top','mid','bottom')),
    sponsor_name TEXT DEFAULT '',
    headline TEXT DEFAULT '',
    body_html TEXT DEFAULT '',
    cta_url TEXT DEFAULT '',
    cta_text TEXT DEFAULT 'Learn More',
    image_url TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_sponsor_blocks_issue ON sponsor_blocks(issue_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (4);
""",
    5: """
-- v5: Sponsors CRM tables
CREATE TABLE IF NOT EXISTS sponsors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    contact_name TEXT DEFAULT '',
    contact_email TEXT DEFAULT '',
    website TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sponsor_bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sponsor_id INTEGER NOT NULL REFERENCES sponsors(id),
    issue_id INTEGER REFERENCES issues(id),
    position TEXT DEFAULT 'mid' CHECK (position IN ('top','mid','bottom')),
    status TEXT DEFAULT 'inquiry' CHECK (status IN ('inquiry','booked','confirmed','delivered','invoiced','paid')),
    rate_cents INTEGER DEFAULT 0,
    notes TEXT DEFAULT '',
    booked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_bookings_sponsor ON sponsor_bookings(sponsor_id);
CREATE INDEX IF NOT EXISTS idx_bookings_issue ON sponsor_bookings(issue_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (5);
""",
    6: """
-- v6: Section expansion — category, series, description
ALTER TABLE section_definitions ADD COLUMN category TEXT DEFAULT '';
ALTER TABLE section_definitions ADD COLUMN series_type TEXT DEFAULT 'ongoing';
ALTER TABLE section_definitions ADD COLUMN series_length INTEGER DEFAULT 0;
ALTER TABLE section_definitions ADD COLUMN series_current INTEGER DEFAULT 0;
ALTER TABLE section_definitions ADD COLUMN description TEXT DEFAULT '';

INSERT OR IGNORE INTO schema_version (version) VALUES (6);
""",
    7: """
-- v7: AI agent system
CREATE TABLE IF NOT EXISTS ai_agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_type TEXT NOT NULL CHECK (agent_type IN ('editor_in_chief','editor','writer','researcher','sales','promotion','growth')),
    name TEXT NOT NULL,
    persona TEXT DEFAULT '',
    system_prompt TEXT DEFAULT '',
    autonomy_level TEXT DEFAULT 'manual' CHECK (autonomy_level IN ('manual','supervised','semi_auto','autonomous')),
    config_json TEXT DEFAULT '{}',
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id INTEGER NOT NULL REFERENCES ai_agents(id),
    task_type TEXT NOT NULL,
    state TEXT DEFAULT 'idle' CHECK (state IN ('idle','assigned','working','review','complete','failed','cancelled')),
    priority INTEGER DEFAULT 5,
    input_json TEXT DEFAULT '{}',
    output_json TEXT DEFAULT '{}',
    issue_id INTEGER REFERENCES issues(id),
    section_slug TEXT DEFAULT '',
    human_override INTEGER DEFAULT 0,
    human_notes TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_agent_tasks_agent ON agent_tasks(agent_id);
CREATE INDEX IF NOT EXISTS idx_agent_tasks_state ON agent_tasks(state);

CREATE TABLE IF NOT EXISTS agent_output_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES agent_tasks(id),
    agent_id INTEGER NOT NULL REFERENCES ai_agents(id),
    output_type TEXT DEFAULT '',
    content TEXT DEFAULT '',
    metadata_json TEXT DEFAULT '{}',
    tokens_used INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_output_log_task ON agent_output_log(task_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (7);
""",
    8: """
-- v8: Guest article system
CREATE TABLE IF NOT EXISTS guest_contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT DEFAULT '',
    organization TEXT DEFAULT '',
    role TEXT DEFAULT '',
    website TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS guest_articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id INTEGER REFERENCES guest_contacts(id),
    title TEXT DEFAULT '',
    author_name TEXT DEFAULT '',
    author_bio TEXT DEFAULT '',
    original_url TEXT DEFAULT '',
    content_full TEXT DEFAULT '',
    content_summary TEXT DEFAULT '',
    display_mode TEXT DEFAULT 'full' CHECK (display_mode IN ('full','summary','excerpt')),
    permission_state TEXT DEFAULT 'requested' CHECK (permission_state IN ('requested','received','approved','published','declined')),
    target_issue_id INTEGER REFERENCES issues(id),
    target_section_slug TEXT DEFAULT '',
    draft_id INTEGER REFERENCES drafts(id),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_guest_articles_contact ON guest_articles(contact_id);
CREATE INDEX IF NOT EXISTS idx_guest_articles_issue ON guest_articles(target_issue_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (8);
""",
    9: """
-- v9: Artist submission system
CREATE TABLE IF NOT EXISTS artist_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_name TEXT NOT NULL,
    artist_email TEXT DEFAULT '',
    artist_website TEXT DEFAULT '',
    artist_social TEXT DEFAULT '',
    submission_type TEXT DEFAULT 'new_release' CHECK (submission_type IN ('new_release','tour_promo','artist_feature')),
    intake_method TEXT DEFAULT 'web_form' CHECK (intake_method IN ('web_form','email','api')),
    title TEXT DEFAULT '',
    description TEXT DEFAULT '',
    release_date TEXT DEFAULT '',
    genre TEXT DEFAULT '',
    links_json TEXT DEFAULT '[]',
    attachments_json TEXT DEFAULT '[]',
    review_state TEXT DEFAULT 'submitted' CHECK (review_state IN ('submitted','reviewed','approved','rejected','scheduled','published')),
    target_issue_id INTEGER REFERENCES issues(id),
    target_section_slug TEXT DEFAULT '',
    draft_id INTEGER REFERENCES drafts(id),
    api_source TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_submissions_state ON artist_submissions(review_state);

INSERT OR IGNORE INTO schema_version (version) VALUES (9);
""",
    10: """
-- v10: Editorial calendar + growth tracking + social posts
CREATE TABLE IF NOT EXISTS editorial_calendar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER REFERENCES issues(id),
    planned_date TEXT DEFAULT '',
    theme TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    section_assignments TEXT DEFAULT '{}',
    agent_assignments TEXT DEFAULT '{}',
    status TEXT DEFAULT 'draft' CHECK (status IN ('draft','planned','in_progress','complete')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_calendar_issue ON editorial_calendar(issue_id);

CREATE TABLE IF NOT EXISTS growth_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    metric_date TEXT NOT NULL,
    total_subscribers INTEGER DEFAULT 0,
    new_subscribers INTEGER DEFAULT 0,
    churned_subscribers INTEGER DEFAULT 0,
    open_rate_avg REAL DEFAULT 0.0,
    click_rate_avg REAL DEFAULT 0.0,
    referral_count INTEGER DEFAULT 0,
    social_impressions INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_growth_date ON growth_metrics(metric_date);

CREATE TABLE IF NOT EXISTS social_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT DEFAULT 'twitter' CHECK (platform IN ('twitter','instagram','linkedin','threads','bluesky','other')),
    content TEXT DEFAULT '',
    issue_id INTEGER REFERENCES issues(id),
    status TEXT DEFAULT 'draft' CHECK (status IN ('draft','scheduled','posted','failed')),
    scheduled_at TIMESTAMP,
    posted_at TIMESTAMP,
    agent_task_id INTEGER REFERENCES agent_tasks(id),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_social_posts_issue ON social_posts(issue_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (10);
""",
    11: """
-- v11: Security audit log
CREATE TABLE IF NOT EXISTS security_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    ip_address TEXT DEFAULT '',
    user_agent TEXT DEFAULT '',
    detail TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_security_log_event ON security_log(event_type);
CREATE INDEX IF NOT EXISTS idx_security_log_created ON security_log(created_at);

INSERT OR IGNORE INTO schema_version (version) VALUES (11);
""",
    12: """
-- v12: Newsletter editions + subscriber editions + subscriber fields
CREATE TABLE IF NOT EXISTS newsletter_editions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    tagline TEXT DEFAULT '',
    description TEXT DEFAULT '',
    audience TEXT DEFAULT '',
    color TEXT DEFAULT '#e8645a',
    icon TEXT DEFAULT '',
    section_slugs TEXT DEFAULT '',
    sort_order INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_editions_slug ON newsletter_editions(slug);

CREATE TABLE IF NOT EXISTS subscriber_editions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    edition_id INTEGER NOT NULL REFERENCES newsletter_editions(id),
    subscribed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id, edition_id)
);
CREATE INDEX IF NOT EXISTS idx_sub_editions_subscriber ON subscriber_editions(subscriber_id);
CREATE INDEX IF NOT EXISTS idx_sub_editions_edition ON subscriber_editions(edition_id);

ALTER TABLE subscribers ADD COLUMN first_name TEXT DEFAULT '';
ALTER TABLE subscribers ADD COLUMN source_channel TEXT DEFAULT '';

INSERT OR IGNORE INTO schema_version (version) VALUES (12);
""",
    13: """
-- v13: Add send_days to subscriber_editions for per-edition day-of-week frequency
ALTER TABLE subscriber_editions ADD COLUMN send_days TEXT DEFAULT 'monday,wednesday,saturday';

INSERT OR IGNORE INTO schema_version (version) VALUES (13);
""",
    14: """
-- v14: Add category column to guest_contacts
ALTER TABLE guest_contacts ADD COLUMN category TEXT DEFAULT '';

INSERT OR IGNORE INTO schema_version (version) VALUES (14);
""",
    15: """
-- v15: Add edition_slug and edition_number to sponsor_blocks for multi-newsletter ad management
ALTER TABLE sponsor_blocks ADD COLUMN edition_slug TEXT DEFAULT '';
ALTER TABLE sponsor_blocks ADD COLUMN edition_number INTEGER DEFAULT 1;
CREATE INDEX IF NOT EXISTS idx_sponsor_blocks_edition ON sponsor_blocks(edition_slug, edition_number);

INSERT OR IGNORE INTO schema_version (version) VALUES (15);
""",
    16: """
-- v16: Edition main sponsors (1 per newsletter x edition = 9 total)

CREATE TABLE IF NOT EXISTS edition_sponsors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    edition_slug TEXT NOT NULL,
    edition_number INTEGER NOT NULL DEFAULT 1,
    sponsor_id INTEGER REFERENCES sponsors(id),
    sponsor_name TEXT DEFAULT '',
    logo_url TEXT DEFAULT '',
    tagline TEXT DEFAULT '',
    website_url TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(edition_slug, edition_number)
);
CREATE INDEX IF NOT EXISTS idx_edition_sponsors_slug ON edition_sponsors(edition_slug);

INSERT OR IGNORE INTO schema_version (version) VALUES (16);
""",
    17: """
-- v17: Expand agent_type to include 'editor' role
-- SQLite doesn't support ALTER CHECK, so we recreate the table
PRAGMA foreign_keys=OFF;
CREATE TABLE IF NOT EXISTS ai_agents_new (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_type TEXT NOT NULL CHECK (agent_type IN ('editor_in_chief','editor','writer','researcher','sales','promotion','growth')),
    name TEXT NOT NULL,
    persona TEXT DEFAULT '',
    system_prompt TEXT DEFAULT '',
    autonomy_level TEXT DEFAULT 'manual' CHECK (autonomy_level IN ('manual','supervised','semi_auto','autonomous')),
    config_json TEXT DEFAULT '{}',
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO ai_agents_new SELECT * FROM ai_agents;
DROP TABLE ai_agents;
ALTER TABLE ai_agents_new RENAME TO ai_agents;
CREATE INDEX IF NOT EXISTS idx_agent_tasks_agent ON agent_tasks(agent_id);
PRAGMA foreign_keys=ON;

INSERT OR IGNORE INTO schema_version (version) VALUES (17);
""",
    18: """
-- v18: Edition-aware scheduling — add edition_slug to issues and send_schedule
ALTER TABLE issues ADD COLUMN edition_slug TEXT DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_issues_edition ON issues(edition_slug);

ALTER TABLE send_schedule ADD COLUMN edition_slug TEXT DEFAULT '';
CREATE UNIQUE INDEX IF NOT EXISTS idx_schedule_day_edition ON send_schedule(day_of_week, edition_slug);

INSERT OR IGNORE INTO schema_version (version) VALUES (18);
""",
    19: "SPECIAL:beehiiv_to_ghl",
    20: """
-- v20: Editor articles — direct editor-written content
CREATE TABLE IF NOT EXISTS editor_articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    content TEXT DEFAULT '',
    author_name TEXT DEFAULT 'John',
    edition_slug TEXT DEFAULT '',
    target_issue_id INTEGER REFERENCES issues(id),
    target_section_slug TEXT DEFAULT '',
    draft_id INTEGER REFERENCES drafts(id),
    status TEXT DEFAULT 'draft' CHECK (status IN ('draft','ready','assigned','published')),
    notes TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_editor_articles_edition ON editor_articles(edition_slug);
CREATE INDEX IF NOT EXISTS idx_editor_articles_status ON editor_articles(status);

INSERT OR IGNORE INTO schema_version (version) VALUES (20);
""",
    21: """
-- v21: Advanced newsletter features (tracking, A/B tests, bounce handling,
--      scheduled sends, webhooks, referrals, preferences, welcome sequence,
--      re-engagement, reusable blocks, user roles, export log, send time history)
--      All features are INACTIVE by default — enable via config.

CREATE TABLE IF NOT EXISTS email_tracking_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER REFERENCES subscribers(id),
    issue_id INTEGER REFERENCES issues(id),
    event_type TEXT NOT NULL CHECK (event_type IN ('open','click','unsubscribe')),
    link_url TEXT DEFAULT '',
    ip_address TEXT DEFAULT '',
    user_agent TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_tracking_subscriber ON email_tracking_events(subscriber_id);
CREATE INDEX IF NOT EXISTS idx_tracking_issue ON email_tracking_events(issue_id);
CREATE INDEX IF NOT EXISTS idx_tracking_type ON email_tracking_events(event_type);

CREATE TABLE IF NOT EXISTS ab_tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER REFERENCES issues(id),
    test_type TEXT NOT NULL DEFAULT 'subject' CHECK (test_type IN ('subject','content','send_time')),
    variant_a TEXT DEFAULT '',
    variant_b TEXT DEFAULT '',
    variant_a_percentage INTEGER DEFAULT 50,
    winner TEXT DEFAULT '' CHECK (winner IN ('','a','b')),
    status TEXT DEFAULT 'draft' CHECK (status IN ('draft','running','measuring','complete','cancelled')),
    sample_size_percent INTEGER DEFAULT 20,
    auto_send_winner INTEGER DEFAULT 1,
    measurement_hours INTEGER DEFAULT 4,
    started_at TIMESTAMP,
    completed_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_ab_tests_issue ON ab_tests(issue_id);
CREATE INDEX IF NOT EXISTS idx_ab_tests_status ON ab_tests(status);

CREATE TABLE IF NOT EXISTS ab_test_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_id INTEGER NOT NULL REFERENCES ab_tests(id),
    variant TEXT NOT NULL CHECK (variant IN ('a','b')),
    sends INTEGER DEFAULT 0,
    opens INTEGER DEFAULT 0,
    clicks INTEGER DEFAULT 0,
    unsubscribes INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(test_id, variant)
);

CREATE TABLE IF NOT EXISTS bounce_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER REFERENCES subscribers(id),
    email TEXT NOT NULL,
    bounce_type TEXT NOT NULL DEFAULT 'soft' CHECK (bounce_type IN ('hard','soft','complaint')),
    raw_response TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_bounce_email ON bounce_log(email);
CREATE INDEX IF NOT EXISTS idx_bounce_type ON bounce_log(bounce_type);

CREATE TABLE IF NOT EXISTS warmup_config (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL,
    daily_limit INTEGER DEFAULT 50,
    ramp_increment INTEGER DEFAULT 50,
    ramp_interval_days INTEGER DEFAULT 1,
    current_day INTEGER DEFAULT 0,
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    is_active INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS scheduled_sends (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    edition_slug TEXT DEFAULT '',
    subject TEXT DEFAULT '',
    scheduled_at TIMESTAMP NOT NULL,
    status TEXT DEFAULT 'pending' CHECK (status IN ('pending','processing','sent','cancelled','failed')),
    error_message TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    sent_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_scheduled_status ON scheduled_sends(status);
CREATE INDEX IF NOT EXISTS idx_scheduled_at ON scheduled_sends(scheduled_at);

CREATE TABLE IF NOT EXISTS webhooks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    direction TEXT DEFAULT 'outbound' CHECK (direction IN ('inbound','outbound')),
    event_types TEXT DEFAULT '',
    secret TEXT DEFAULT '',
    is_active INTEGER DEFAULT 0,
    last_triggered_at TIMESTAMP,
    failure_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS webhook_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    webhook_id INTEGER NOT NULL REFERENCES webhooks(id),
    event_type TEXT NOT NULL,
    payload_json TEXT DEFAULT '{}',
    response_status INTEGER DEFAULT 0,
    response_body TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_webhook_log_webhook ON webhook_log(webhook_id);

CREATE TABLE IF NOT EXISTS referral_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    code TEXT UNIQUE NOT NULL,
    referral_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_referral_code ON referral_codes(code);

CREATE TABLE IF NOT EXISTS referral_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    referrer_code TEXT NOT NULL,
    referred_subscriber_id INTEGER REFERENCES subscribers(id),
    referred_email TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_referral_referrer ON referral_log(referrer_code);

CREATE TABLE IF NOT EXISTS subscriber_preferences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    content_frequency TEXT DEFAULT 'all' CHECK (content_frequency IN ('all','weekly_digest','highlights_only')),
    preferred_send_hour INTEGER DEFAULT -1,
    timezone TEXT DEFAULT '',
    interests TEXT DEFAULT '',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id)
);

CREATE TABLE IF NOT EXISTS welcome_sequence_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    edition_slug TEXT DEFAULT '',
    step_number INTEGER NOT NULL DEFAULT 1,
    delay_hours INTEGER DEFAULT 0,
    subject TEXT DEFAULT '',
    html_content TEXT DEFAULT '',
    plain_text TEXT DEFAULT '',
    is_active INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_welcome_edition ON welcome_sequence_steps(edition_slug);

CREATE TABLE IF NOT EXISTS welcome_sequence_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    step_id INTEGER NOT NULL REFERENCES welcome_sequence_steps(id),
    sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_welcome_log_sub ON welcome_sequence_log(subscriber_id);

CREATE TABLE IF NOT EXISTS reengagement_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    campaign_type TEXT DEFAULT 'winback' CHECK (campaign_type IN ('winback','survey','last_chance')),
    sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    opened INTEGER DEFAULT 0,
    clicked INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_reengagement_sub ON reengagement_log(subscriber_id);

CREATE TABLE IF NOT EXISTS reusable_blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    block_type TEXT DEFAULT 'content' CHECK (block_type IN ('sponsor','content','cta','header','footer')),
    html_content TEXT DEFAULT '',
    plain_text TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_roles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT DEFAULT '',
    role TEXT DEFAULT 'viewer' CHECK (role IN ('admin','editor','reviewer','viewer')),
    display_name TEXT DEFAULT '',
    email TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    last_login_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS export_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    export_type TEXT NOT NULL CHECK (export_type IN ('subscribers','content','config','full_backup')),
    file_path TEXT DEFAULT '',
    file_size_bytes INTEGER DEFAULT 0,
    record_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS send_time_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    issue_id INTEGER REFERENCES issues(id),
    sent_at TIMESTAMP,
    opened_at TIMESTAMP,
    hour_of_day INTEGER DEFAULT -1,
    day_of_week TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sendtime_sub ON send_time_history(subscriber_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (21);
""",
    22: """
-- v22: Music-specific features — Spotify, artist profiles, genre preferences,
--      section engagement scoring, trivia/polls. All INACTIVE by default.

CREATE TABLE IF NOT EXISTS spotify_artist_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spotify_artist_id TEXT UNIQUE NOT NULL,
    artist_name TEXT DEFAULT '',
    genres TEXT DEFAULT '',
    followers INTEGER DEFAULT 0,
    popularity INTEGER DEFAULT 0,
    image_url TEXT DEFAULT '',
    monthly_listeners INTEGER DEFAULT 0,
    data_json TEXT DEFAULT '{}',
    fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_spotify_cache_name ON spotify_artist_cache(artist_name);

CREATE TABLE IF NOT EXISTS spotify_releases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spotify_artist_id TEXT NOT NULL,
    album_id TEXT NOT NULL,
    album_name TEXT DEFAULT '',
    release_date TEXT DEFAULT '',
    album_type TEXT DEFAULT 'single' CHECK (album_type IN ('album','single','compilation')),
    image_url TEXT DEFAULT '',
    external_url TEXT DEFAULT '',
    fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(spotify_artist_id, album_id)
);

CREATE TABLE IF NOT EXISTS audio_embeds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id INTEGER REFERENCES drafts(id),
    issue_id INTEGER REFERENCES issues(id),
    section_slug TEXT DEFAULT '',
    embed_type TEXT NOT NULL CHECK (embed_type IN ('spotify','youtube','apple_music')),
    external_id TEXT DEFAULT '',
    embed_url TEXT DEFAULT '',
    thumbnail_url TEXT DEFAULT '',
    title TEXT DEFAULT '',
    artist_name TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_audio_embeds_issue ON audio_embeds(issue_id);
CREATE INDEX IF NOT EXISTS idx_audio_embeds_draft ON audio_embeds(draft_id);

CREATE TABLE IF NOT EXISTS artist_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    artist_name TEXT NOT NULL,
    email TEXT DEFAULT '',
    bio TEXT DEFAULT '',
    website TEXT DEFAULT '',
    social_links_json TEXT DEFAULT '{}',
    image_url TEXT DEFAULT '',
    spotify_artist_id TEXT DEFAULT '',
    genres TEXT DEFAULT '',
    music_embeds_json TEXT DEFAULT '[]',
    is_published INTEGER DEFAULT 0,
    is_approved INTEGER DEFAULT 0,
    self_service_token TEXT DEFAULT '',
    submission_id INTEGER REFERENCES artist_submissions(id),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_artist_profiles_slug ON artist_profiles(slug);
CREATE INDEX IF NOT EXISTS idx_artist_profiles_published ON artist_profiles(is_published);

CREATE TABLE IF NOT EXISTS artist_followers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    artist_profile_id INTEGER NOT NULL REFERENCES artist_profiles(id),
    followed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id, artist_profile_id)
);
CREATE INDEX IF NOT EXISTS idx_artist_followers_artist ON artist_followers(artist_profile_id);

CREATE TABLE IF NOT EXISTS artist_newsletter_features (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_profile_id INTEGER NOT NULL REFERENCES artist_profiles(id),
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    section_slug TEXT DEFAULT '',
    draft_id INTEGER REFERENCES drafts(id),
    featured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_artist_features_artist ON artist_newsletter_features(artist_profile_id);

CREATE TABLE IF NOT EXISTS subscriber_genres (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    genre TEXT NOT NULL,
    priority INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id, genre)
);
CREATE INDEX IF NOT EXISTS idx_sub_genres_sub ON subscriber_genres(subscriber_id);

CREATE TABLE IF NOT EXISTS section_genres (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section_slug TEXT NOT NULL,
    genre TEXT NOT NULL,
    relevance_weight REAL DEFAULT 1.0,
    UNIQUE(section_slug, genre)
);
CREATE INDEX IF NOT EXISTS idx_section_genres_slug ON section_genres(section_slug);

CREATE TABLE IF NOT EXISTS section_engagement_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER REFERENCES subscribers(id),
    issue_id INTEGER REFERENCES issues(id),
    section_slug TEXT NOT NULL,
    event_type TEXT DEFAULT 'click' CHECK (event_type IN ('click','read')),
    link_url TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_sec_engage_sub ON section_engagement_events(subscriber_id);
CREATE INDEX IF NOT EXISTS idx_sec_engage_section ON section_engagement_events(section_slug);
CREATE INDEX IF NOT EXISTS idx_sec_engage_issue ON section_engagement_events(issue_id);

CREATE TABLE IF NOT EXISTS section_engagement_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section_slug TEXT NOT NULL,
    issue_id INTEGER REFERENCES issues(id),
    total_clicks INTEGER DEFAULT 0,
    unique_clickers INTEGER DEFAULT 0,
    click_rate REAL DEFAULT 0.0,
    computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(section_slug, issue_id)
);

CREATE TABLE IF NOT EXISTS subscriber_interest_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    section_slug TEXT NOT NULL,
    engagement_score REAL DEFAULT 0.0,
    click_count INTEGER DEFAULT 0,
    last_engaged_at TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id, section_slug)
);
CREATE INDEX IF NOT EXISTS idx_interest_sub ON subscriber_interest_profiles(subscriber_id);

CREATE TABLE IF NOT EXISTS trivia_polls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_type TEXT NOT NULL DEFAULT 'trivia' CHECK (question_type IN ('trivia','poll')),
    question_text TEXT NOT NULL,
    options_json TEXT DEFAULT '[]',
    correct_option_index INTEGER DEFAULT -1,
    explanation TEXT DEFAULT '',
    target_issue_id INTEGER REFERENCES issues(id),
    results_issue_id INTEGER REFERENCES issues(id),
    edition_slug TEXT DEFAULT '',
    status TEXT DEFAULT 'draft' CHECK (status IN ('draft','active','closed')),
    closes_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_trivia_issue ON trivia_polls(target_issue_id);
CREATE INDEX IF NOT EXISTS idx_trivia_status ON trivia_polls(status);

CREATE TABLE IF NOT EXISTS trivia_poll_votes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trivia_poll_id INTEGER NOT NULL REFERENCES trivia_polls(id),
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    selected_option_index INTEGER NOT NULL,
    is_correct INTEGER DEFAULT 0,
    voted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(trivia_poll_id, subscriber_id)
);
CREATE INDEX IF NOT EXISTS idx_trivia_votes_poll ON trivia_poll_votes(trivia_poll_id);

CREATE TABLE IF NOT EXISTS trivia_leaderboard (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    correct_count INTEGER DEFAULT 0,
    total_answered INTEGER DEFAULT 0,
    streak INTEGER DEFAULT 0,
    score INTEGER DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id)
);

INSERT OR IGNORE INTO schema_version (version) VALUES (22);
""",
    23: """
-- v23: Growth & monetization — lead magnets, sponsor portal, contests,
--      reader content, referral rewards, newsletter milestones. All INACTIVE.

CREATE TABLE IF NOT EXISTS lead_magnets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL, slug TEXT UNIQUE NOT NULL, description TEXT DEFAULT '',
    edition_slug TEXT DEFAULT '', file_url TEXT DEFAULT '', cover_image_url TEXT DEFAULT '',
    download_count INTEGER DEFAULT 0, is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS lead_magnet_downloads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_magnet_id INTEGER NOT NULL REFERENCES lead_magnets(id),
    email TEXT NOT NULL, subscriber_id INTEGER REFERENCES subscribers(id),
    downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_lm_downloads_magnet ON lead_magnet_downloads(lead_magnet_id);

CREATE TABLE IF NOT EXISTS sponsor_inquiries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_name TEXT NOT NULL, contact_name TEXT DEFAULT '', contact_email TEXT NOT NULL,
    website TEXT DEFAULT '', budget_range TEXT DEFAULT '', message TEXT DEFAULT '',
    editions_interested TEXT DEFAULT '',
    status TEXT DEFAULT 'new' CHECK (status IN ('new','contacted','qualified','proposal','closed_won','closed_lost')),
    notes TEXT DEFAULT '', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_sponsor_inq_status ON sponsor_inquiries(status);

CREATE TABLE IF NOT EXISTS contests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL, description TEXT DEFAULT '', prize_description TEXT DEFAULT '',
    contest_type TEXT DEFAULT 'referral' CHECK (contest_type IN ('referral','vote','submit','share')),
    entry_requirement TEXT DEFAULT '', edition_slug TEXT DEFAULT '',
    start_date TEXT DEFAULT '', end_date TEXT DEFAULT '',
    status TEXT DEFAULT 'draft' CHECK (status IN ('draft','active','closed','awarded')),
    winner_subscriber_id INTEGER REFERENCES subscribers(id), winner_name TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_contests_status ON contests(status);
CREATE TABLE IF NOT EXISTS contest_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contest_id INTEGER NOT NULL REFERENCES contests(id),
    subscriber_id INTEGER REFERENCES subscribers(id), email TEXT DEFAULT '',
    entry_data_json TEXT DEFAULT '{}', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(contest_id, subscriber_id)
);
CREATE INDEX IF NOT EXISTS idx_contest_entries_contest ON contest_entries(contest_id);

CREATE TABLE IF NOT EXISTS reader_contributions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER REFERENCES subscribers(id), email TEXT DEFAULT '', name TEXT DEFAULT '',
    content_type TEXT DEFAULT 'hot_take' CHECK (content_type IN ('hot_take','review','tip','question','story')),
    content TEXT DEFAULT '', edition_slug TEXT DEFAULT '',
    status TEXT DEFAULT 'submitted' CHECK (status IN ('submitted','approved','featured','rejected')),
    target_issue_id INTEGER REFERENCES issues(id), featured_in_issue_id INTEGER REFERENCES issues(id),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_reader_contrib_status ON reader_contributions(status);

CREATE TABLE IF NOT EXISTS referral_rewards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tier_name TEXT NOT NULL, referrals_required INTEGER NOT NULL,
    reward_description TEXT DEFAULT '',
    reward_type TEXT DEFAULT 'badge' CHECK (reward_type IN ('badge','content','feature','merch','custom')),
    is_active INTEGER DEFAULT 1, sort_order INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS newsletter_milestones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_subscribers INTEGER NOT NULL, title TEXT DEFAULT '', description TEXT DEFAULT '',
    unlock_description TEXT DEFAULT '', is_reached INTEGER DEFAULT 0,
    reached_at TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_version (version) VALUES (23);
""",
    24: """
-- v24: Rate limiting table (persists across restarts)
CREATE TABLE IF NOT EXISTS rate_limits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ip_address TEXT NOT NULL,
    limit_type TEXT NOT NULL DEFAULT 'login',
    attempted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_rate_limits_ip_type ON rate_limits(ip_address, limit_type);

INSERT OR IGNORE INTO schema_version (version) VALUES (24);
""",
    25: """
-- v25: Sponsor block performance tracking events
CREATE TABLE IF NOT EXISTS sponsor_block_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    block_id INTEGER NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('impression','click')),
    subscriber_id INTEGER,
    ip_address TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_sponsor_events_block ON sponsor_block_events(block_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (25);
""",
    26: """
-- v26: Paid subscriber tiers, audio newsletter, community forum,
--      advertiser self-serve portal

-- Paid subscriber tiers
CREATE TABLE IF NOT EXISTS subscriber_tiers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    price_cents INTEGER DEFAULT 0,
    billing_interval TEXT DEFAULT 'monthly' CHECK (billing_interval IN ('monthly','yearly')),
    features_json TEXT DEFAULT '[]',
    is_active INTEGER DEFAULT 1,
    sort_order INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subscriber_billing (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    tier_id INTEGER NOT NULL REFERENCES subscriber_tiers(id),
    stripe_customer_id TEXT DEFAULT '',
    stripe_subscription_id TEXT DEFAULT '',
    status TEXT DEFAULT 'active' CHECK (status IN ('active','cancelled','past_due')),
    current_period_end TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_billing_subscriber ON subscriber_billing(subscriber_id);
CREATE INDEX IF NOT EXISTS idx_billing_stripe ON subscriber_billing(stripe_subscription_id);

-- Audio newsletter
CREATE TABLE IF NOT EXISTS audio_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    edition_slug TEXT DEFAULT '',
    audio_url TEXT DEFAULT '',
    duration_seconds INTEGER DEFAULT 0,
    file_size_bytes INTEGER DEFAULT 0,
    tts_provider TEXT DEFAULT 'openai',
    status TEXT DEFAULT 'pending' CHECK (status IN ('pending','processing','complete','failed')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_audio_issue ON audio_issues(issue_id);

-- Community forum
CREATE TABLE IF NOT EXISTS forum_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT DEFAULT '',
    edition_slug TEXT DEFAULT '',
    sort_order INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS forum_threads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL REFERENCES forum_categories(id),
    subscriber_id INTEGER REFERENCES subscribers(id),
    title TEXT NOT NULL,
    content TEXT DEFAULT '',
    is_pinned INTEGER DEFAULT 0,
    is_locked INTEGER DEFAULT 0,
    reply_count INTEGER DEFAULT 0,
    last_reply_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_forum_threads_cat ON forum_threads(category_id);

CREATE TABLE IF NOT EXISTS forum_replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id INTEGER NOT NULL REFERENCES forum_threads(id),
    subscriber_id INTEGER REFERENCES subscribers(id),
    content TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_forum_replies_thread ON forum_replies(thread_id);

-- Advertiser self-serve portal
CREATE TABLE IF NOT EXISTS advertiser_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sponsor_id INTEGER REFERENCES sponsors(id),
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS advertiser_campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    advertiser_id INTEGER NOT NULL REFERENCES advertiser_accounts(id),
    name TEXT NOT NULL,
    edition_slug TEXT DEFAULT '',
    position TEXT DEFAULT 'mid',
    headline TEXT DEFAULT '',
    body_html TEXT DEFAULT '',
    cta_url TEXT DEFAULT '',
    cta_text TEXT DEFAULT 'Learn More',
    image_url TEXT DEFAULT '',
    budget_cents INTEGER DEFAULT 0,
    status TEXT DEFAULT 'draft' CHECK (status IN ('draft','submitted','approved','live','completed')),
    start_date TEXT DEFAULT '',
    end_date TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_adv_campaigns_adv ON advertiser_campaigns(advertiser_id);
CREATE INDEX IF NOT EXISTS idx_adv_campaigns_status ON advertiser_campaigns(status);

INSERT OR IGNORE INTO schema_version (version) VALUES (26);
""",
    27: """
-- v27: Affiliate program management
CREATE TABLE IF NOT EXISTS affiliate_programs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    website_url TEXT DEFAULT '',
    affiliate_url TEXT DEFAULT '',
    commission_type TEXT DEFAULT 'percentage' CHECK (commission_type IN ('percentage','flat','recurring')),
    commission_rate TEXT DEFAULT '',
    cookie_days INTEGER DEFAULT 30,
    category TEXT DEFAULT 'general' CHECK (category IN ('distribution','gear','education','software','services','streaming','marketing','general')),
    target_editions TEXT DEFAULT '',
    description TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    total_clicks INTEGER DEFAULT 0,
    total_conversions INTEGER DEFAULT 0,
    total_revenue_cents INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS affiliate_placements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    affiliate_id INTEGER NOT NULL REFERENCES affiliate_programs(id),
    issue_id INTEGER REFERENCES issues(id),
    edition_slug TEXT DEFAULT '',
    section_slug TEXT DEFAULT '',
    placement_type TEXT DEFAULT 'inline' CHECK (placement_type IN ('inline','block','cta')),
    anchor_text TEXT DEFAULT '',
    clicks INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_affiliate_placements_issue ON affiliate_placements(issue_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (27);
""",
    28: """
-- v28: Market editions, artist newsletters, mobile app waitlist

CREATE TABLE IF NOT EXISTS edition_markets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    edition_slug TEXT NOT NULL,
    market_slug TEXT NOT NULL,
    market_name TEXT NOT NULL,
    description TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    sort_order INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(edition_slug, market_slug)
);
CREATE INDEX IF NOT EXISTS idx_edition_markets_edition ON edition_markets(edition_slug);

CREATE TABLE IF NOT EXISTS artist_newsletters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_profile_id INTEGER REFERENCES artist_profiles(id),
    artist_name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    brand_color TEXT DEFAULT '#e8645a',
    logo_url TEXT DEFAULT '',
    tagline TEXT DEFAULT '',
    template_style TEXT DEFAULT 'default',
    schedule TEXT DEFAULT 'monthly',
    subscriber_count INTEGER DEFAULT 0,
    status TEXT DEFAULT 'waitlist' CHECK (status IN ('waitlist','setup','active','paused')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS artist_newsletter_waitlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_name TEXT NOT NULL,
    email TEXT NOT NULL,
    website TEXT DEFAULT '',
    social_links TEXT DEFAULT '',
    genre TEXT DEFAULT '',
    fan_count TEXT DEFAULT '',
    message TEXT DEFAULT '',
    status TEXT DEFAULT 'new' CHECK (status IN ('new','contacted','approved','rejected')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS mobile_app_waitlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    platform TEXT DEFAULT 'both' CHECK (platform IN ('ios','android','both')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_version (version) VALUES (28);
""",
    29: """
-- v29: Admin users for multi-user role management
CREATE TABLE IF NOT EXISTS admin_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    display_name TEXT DEFAULT '',
    role TEXT DEFAULT 'viewer' CHECK (role IN ('admin','editor','reviewer','viewer')),
    is_active INTEGER DEFAULT 1,
    last_login TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_admin_users_email ON admin_users(email);

INSERT OR IGNORE INTO schema_version (version) VALUES (29);
""",
    30: """
-- v30: Licensing infrastructure for city editions

CREATE TABLE IF NOT EXISTS licensees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_name TEXT NOT NULL,
    contact_name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    phone TEXT DEFAULT '',
    website TEXT DEFAULT '',
    city_market_slug TEXT DEFAULT '',
    edition_slugs TEXT DEFAULT '',
    license_type TEXT DEFAULT 'monthly' CHECK (license_type IN ('monthly','annual','trial')),
    license_fee_cents INTEGER DEFAULT 0,
    revenue_share_pct REAL DEFAULT 20.0,
    status TEXT DEFAULT 'pending' CHECK (status IN ('pending','approved','active','suspended','cancelled')),
    trial_ends_at TIMESTAMP,
    activated_at TIMESTAMP,
    notes TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_licensees_email ON licensees(email);
CREATE INDEX IF NOT EXISTS idx_licensees_status ON licensees(status);

CREATE TABLE IF NOT EXISTS license_revenue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    licensee_id INTEGER NOT NULL REFERENCES licensees(id),
    month TEXT NOT NULL,
    sponsor_revenue_cents INTEGER DEFAULT 0,
    affiliate_revenue_cents INTEGER DEFAULT 0,
    subscriber_revenue_cents INTEGER DEFAULT 0,
    platform_share_cents INTEGER DEFAULT 0,
    licensee_share_cents INTEGER DEFAULT 0,
    status TEXT DEFAULT 'calculated' CHECK (status IN ('calculated','invoiced','paid')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_license_revenue_licensee ON license_revenue(licensee_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (30);
""",
    31: """
-- v31: Artist newsletter product — subscriber lists, issues, templates

CREATE TABLE IF NOT EXISTS artist_newsletter_subscribers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    newsletter_id INTEGER NOT NULL REFERENCES artist_newsletters(id),
    email TEXT NOT NULL,
    first_name TEXT DEFAULT '',
    status TEXT DEFAULT 'active' CHECK (status IN ('active','unsubscribed')),
    subscribed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(newsletter_id, email)
);
CREATE INDEX IF NOT EXISTS idx_artist_nl_subs_newsletter ON artist_newsletter_subscribers(newsletter_id);

CREATE TABLE IF NOT EXISTS artist_newsletter_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    newsletter_id INTEGER NOT NULL REFERENCES artist_newsletters(id),
    issue_number INTEGER DEFAULT 1,
    subject TEXT NOT NULL,
    html_content TEXT DEFAULT '',
    plain_text TEXT DEFAULT '',
    status TEXT DEFAULT 'draft' CHECK (status IN ('draft','scheduled','sent')),
    scheduled_at TIMESTAMP,
    sent_at TIMESTAMP,
    opens INTEGER DEFAULT 0,
    clicks INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_artist_nl_issues ON artist_newsletter_issues(newsletter_id);

CREATE TABLE IF NOT EXISTS artist_newsletter_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    html_template TEXT DEFAULT '',
    preview_image_url TEXT DEFAULT '',
    is_default INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_version (version) VALUES (31);
""",
    32: """
-- v32: Marketing campaigns and outreach tracking

CREATE TABLE IF NOT EXISTS marketing_campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    campaign_type TEXT NOT NULL CHECK (campaign_type IN ('subscriber_growth','sponsor_outreach','retention','reactivation','upsell','event')),
    channel TEXT DEFAULT 'email' CHECK (channel IN ('email','sms','voice','ai_agent','social','multi')),
    target_audience TEXT DEFAULT '',
    status TEXT DEFAULT 'draft' CHECK (status IN ('draft','scheduled','active','paused','completed','cancelled')),
    goal_description TEXT DEFAULT '',
    goal_target INTEGER DEFAULT 0,
    goal_achieved INTEGER DEFAULT 0,
    template_content TEXT DEFAULT '',
    ghl_workflow_id TEXT DEFAULT '',
    ghl_campaign_id TEXT DEFAULT '',
    scheduled_at TIMESTAMP,
    started_at TIMESTAMP,
    completed_at TIMESTAMP,
    created_by TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_marketing_campaigns_type ON marketing_campaigns(campaign_type);
CREATE INDEX IF NOT EXISTS idx_marketing_campaigns_status ON marketing_campaigns(status);

CREATE TABLE IF NOT EXISTS marketing_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    template_type TEXT NOT NULL CHECK (template_type IN ('email','sms','voice_script','ai_prompt','social_post','landing_page')),
    category TEXT DEFAULT 'general' CHECK (category IN ('subscriber_growth','sponsor_outreach','retention','upsell','event','general')),
    subject TEXT DEFAULT '',
    content TEXT DEFAULT '',
    variables TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    usage_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS outreach_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER REFERENCES marketing_campaigns(id),
    channel TEXT DEFAULT 'email',
    recipient_email TEXT DEFAULT '',
    recipient_phone TEXT DEFAULT '',
    recipient_name TEXT DEFAULT '',
    recipient_type TEXT DEFAULT 'subscriber' CHECK (recipient_type IN ('subscriber','sponsor_prospect','licensee_prospect','artist','partner')),
    status TEXT DEFAULT 'sent' CHECK (status IN ('queued','sent','delivered','opened','clicked','replied','converted','failed','bounced')),
    ghl_contact_id TEXT DEFAULT '',
    response_notes TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_outreach_campaign ON outreach_log(campaign_id);
CREATE INDEX IF NOT EXISTS idx_outreach_status ON outreach_log(status);

CREATE TABLE IF NOT EXISTS sponsor_prospects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_name TEXT NOT NULL,
    contact_name TEXT DEFAULT '',
    contact_email TEXT DEFAULT '',
    contact_phone TEXT DEFAULT '',
    website TEXT DEFAULT '',
    category TEXT DEFAULT 'general',
    target_editions TEXT DEFAULT '',
    estimated_budget TEXT DEFAULT '',
    status TEXT DEFAULT 'identified' CHECK (status IN ('identified','researching','contacted','meeting','proposal','negotiating','closed_won','closed_lost')),
    source TEXT DEFAULT 'manual',
    last_contacted_at TIMESTAMP,
    next_followup_at TIMESTAMP,
    notes TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_sponsor_prospects_status ON sponsor_prospects(status);

INSERT OR IGNORE INTO schema_version (version) VALUES (32);
""",
    33: """
-- v33: Add marketing agent type
PRAGMA foreign_keys=OFF;
CREATE TABLE IF NOT EXISTS ai_agents_new (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_type TEXT NOT NULL CHECK (agent_type IN ('editor_in_chief','editor','writer','researcher','sales','promotion','growth','marketing')),
    name TEXT NOT NULL,
    persona TEXT DEFAULT '',
    system_prompt TEXT DEFAULT '',
    autonomy_level TEXT DEFAULT 'manual' CHECK (autonomy_level IN ('manual','supervised','semi_auto','autonomous')),
    config_json TEXT DEFAULT '{}',
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO ai_agents_new SELECT * FROM ai_agents;
DROP TABLE ai_agents;
ALTER TABLE ai_agents_new RENAME TO ai_agents;
PRAGMA foreign_keys=ON;
INSERT OR IGNORE INTO schema_version (version) VALUES (33);
""",
    34: """
-- v34: Notification center
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    message TEXT DEFAULT '',
    notification_type TEXT DEFAULT 'info' CHECK (notification_type IN ('info','success','warning','error','milestone')),
    category TEXT DEFAULT 'system' CHECK (category IN ('system','subscriber','sponsor','content','agent','revenue')),
    action_url TEXT DEFAULT '',
    is_read INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_notifications_read ON notifications(is_read);

INSERT OR IGNORE INTO schema_version (version) VALUES (34);
""",
    35: """
-- v35: Subscriber experience features

CREATE TABLE IF NOT EXISTS onboarding_responses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER REFERENCES subscribers(id),
    question_key TEXT NOT NULL,
    answer TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subscriber_milestones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    milestone_type TEXT NOT NULL CHECK (milestone_type IN ('1_week','1_month','3_months','6_months','1_year','referral_3','referral_10')),
    achieved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    email_sent INTEGER DEFAULT 0,
    UNIQUE(subscriber_id, milestone_type)
);

CREATE TABLE IF NOT EXISTS unsubscribe_surveys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER REFERENCES subscribers(id),
    email TEXT DEFAULT '',
    reason TEXT DEFAULT '',
    feedback TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_version (version) VALUES (35);
""",
    36: """
-- v36: Future vision features

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    event_type TEXT DEFAULT 'virtual' CHECK (event_type IN ('virtual','in_person','hybrid')),
    edition_slug TEXT DEFAULT '',
    location TEXT DEFAULT '',
    event_date TIMESTAMP,
    ticket_url TEXT DEFAULT '',
    ticket_price_cents INTEGER DEFAULT 0,
    max_attendees INTEGER DEFAULT 0,
    registered_count INTEGER DEFAULT 0,
    status TEXT DEFAULT 'draft' CHECK (status IN ('draft','published','sold_out','completed','cancelled')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS event_registrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id),
    email TEXT NOT NULL,
    name TEXT DEFAULT '',
    subscriber_id INTEGER REFERENCES subscribers(id),
    status TEXT DEFAULT 'registered' CHECK (status IN ('registered','confirmed','attended','cancelled')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(event_id, email)
);

CREATE TABLE IF NOT EXISTS creator_marketplace (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_type TEXT NOT NULL CHECK (listing_type IN ('service','collaboration','job','gear')),
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    poster_email TEXT DEFAULT '',
    poster_name TEXT DEFAULT '',
    category TEXT DEFAULT '',
    price_range TEXT DEFAULT '',
    location TEXT DEFAULT '',
    edition_slug TEXT DEFAULT '',
    status TEXT DEFAULT 'active' CHECK (status IN ('active','filled','expired','removed')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    key_hash TEXT UNIQUE NOT NULL,
    key_prefix TEXT DEFAULT '',
    permissions TEXT DEFAULT 'read',
    rate_limit INTEGER DEFAULT 1000,
    is_active INTEGER DEFAULT 1,
    last_used_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_version (version) VALUES (36);
""",
    37: """
-- v37: Artist newsletter links and revenue tracking

CREATE TABLE IF NOT EXISTS artist_newsletter_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    newsletter_id INTEGER NOT NULL REFERENCES artist_newsletters(id),
    link_type TEXT NOT NULL CHECK (link_type IN ('music','merch','website','social','tickets','donate','other')),
    label TEXT NOT NULL,
    url TEXT NOT NULL,
    sort_order INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    click_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_artist_nl_links ON artist_newsletter_links(newsletter_id);

CREATE TABLE IF NOT EXISTS artist_newsletter_revenue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    newsletter_id INTEGER NOT NULL REFERENCES artist_newsletters(id),
    month TEXT NOT NULL,
    sponsor_revenue_cents INTEGER DEFAULT 0,
    affiliate_revenue_cents INTEGER DEFAULT 0,
    merch_revenue_cents INTEGER DEFAULT 0,
    ticket_revenue_cents INTEGER DEFAULT 0,
    total_revenue_cents INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_artist_nl_revenue ON artist_newsletter_revenue(newsletter_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (37);
""",

    38: """
-- v38: Manifest Financial billing — rename stripe columns, add invoices/coupons/dunning

-- Rename stripe-specific columns to provider-agnostic names
ALTER TABLE subscriber_billing RENAME COLUMN stripe_customer_id TO payment_customer_id;
ALTER TABLE subscriber_billing RENAME COLUMN stripe_subscription_id TO payment_subscription_id;
ALTER TABLE subscriber_billing ADD COLUMN payment_provider TEXT DEFAULT 'manifest';
ALTER TABLE subscriber_billing ADD COLUMN dunning_state TEXT DEFAULT '';
ALTER TABLE subscriber_billing ADD COLUMN dunning_started_at TIMESTAMP;

-- Invoice tracking for licensees, artist newsletters, and subscribers
CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number TEXT UNIQUE NOT NULL,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('subscriber', 'licensee', 'artist_newsletter')),
    entity_id INTEGER NOT NULL,
    amount_cents INTEGER NOT NULL DEFAULT 0,
    currency TEXT DEFAULT 'usd',
    status TEXT DEFAULT 'draft' CHECK (status IN ('draft', 'sent', 'paid', 'overdue', 'void')),
    payment_provider TEXT DEFAULT 'manifest',
    payment_transaction_id TEXT DEFAULT '',
    due_date TEXT DEFAULT '',
    paid_at TIMESTAMP,
    line_items_json TEXT DEFAULT '[]',
    notes TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_invoices_entity ON invoices(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_invoices_status ON invoices(status);

-- Coupon / discount system
CREATE TABLE IF NOT EXISTS coupons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    description TEXT DEFAULT '',
    discount_type TEXT DEFAULT 'percentage' CHECK (discount_type IN ('percentage', 'fixed_cents')),
    discount_value INTEGER NOT NULL DEFAULT 0,
    applies_to TEXT DEFAULT 'subscription' CHECK (applies_to IN ('subscription', 'license', 'event', 'all')),
    max_uses INTEGER DEFAULT 0,
    current_uses INTEGER DEFAULT 0,
    valid_from TEXT DEFAULT '',
    valid_until TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS coupon_redemptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    coupon_id INTEGER NOT NULL REFERENCES coupons(id),
    subscriber_id INTEGER REFERENCES subscribers(id),
    licensee_id INTEGER REFERENCES licensees(id),
    discount_applied_cents INTEGER DEFAULT 0,
    redeemed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_coupon_redemptions ON coupon_redemptions(coupon_id);

-- New payment index (replaces old stripe index)
CREATE INDEX IF NOT EXISTS idx_billing_payment ON subscriber_billing(payment_subscription_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (38);
""",

    39: """
-- v39: White-label SaaS + programmatic ad marketplace

-- White-label columns on editions
ALTER TABLE newsletter_editions ADD COLUMN custom_domain TEXT DEFAULT '';
ALTER TABLE newsletter_editions ADD COLUMN custom_logo_url TEXT DEFAULT '';
ALTER TABLE newsletter_editions ADD COLUMN custom_css TEXT DEFAULT '';
ALTER TABLE newsletter_editions ADD COLUMN custom_footer_html TEXT DEFAULT '';

-- Ad bid marketplace
CREATE TABLE IF NOT EXISTS ad_bids (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER REFERENCES advertiser_campaigns(id),
    advertiser_id INTEGER,
    edition_slug TEXT DEFAULT '',
    position TEXT DEFAULT 'mid' CHECK (position IN ('top', 'mid', 'bottom')),
    bid_cents INTEGER NOT NULL DEFAULT 0,
    target_date TEXT DEFAULT '',
    status TEXT DEFAULT 'pending' CHECK (status IN ('pending', 'won', 'lost', 'cancelled')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_ad_bids_date ON ad_bids(target_date, status);
CREATE INDEX IF NOT EXISTS idx_ad_bids_campaign ON ad_bids(campaign_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (39);
""",

    40: """
-- v40: Mobile push tokens + event ticketing + podcast episodes

-- Push notification tokens for mobile app
CREATE TABLE IF NOT EXISTS push_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    platform TEXT NOT NULL CHECK (platform IN ('ios', 'android', 'web')),
    token TEXT NOT NULL,
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id, token)
);
CREATE INDEX IF NOT EXISTS idx_push_tokens_sub ON push_tokens(subscriber_id);

-- Event ticketing fields
ALTER TABLE event_registrations ADD COLUMN payment_status TEXT DEFAULT 'free';
ALTER TABLE event_registrations ADD COLUMN ticket_code TEXT DEFAULT '';
ALTER TABLE event_registrations ADD COLUMN payment_transaction_id TEXT DEFAULT '';
ALTER TABLE event_registrations ADD COLUMN checked_in_at TIMESTAMP;

-- Podcast episodes
CREATE TABLE IF NOT EXISTS podcast_episodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER REFERENCES issues(id),
    edition_slug TEXT DEFAULT '',
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    audio_url TEXT DEFAULT '',
    duration_seconds INTEGER DEFAULT 0,
    file_size_bytes INTEGER DEFAULT 0,
    status TEXT DEFAULT 'pending' CHECK (status IN ('pending', 'generating', 'ready', 'published', 'failed')),
    published_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_podcast_episodes_issue ON podcast_episodes(issue_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (40);
""",

    41: """
-- v41: Multi-language translations + AI subscriber segmentation

-- Translated drafts for multi-language support
CREATE TABLE IF NOT EXISTS translated_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id INTEGER NOT NULL REFERENCES drafts(id),
    language TEXT NOT NULL,
    content TEXT DEFAULT '',
    ai_model TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(draft_id, language)
);
CREATE INDEX IF NOT EXISTS idx_translated_drafts ON translated_drafts(draft_id, language);

-- AI subscriber segments
CREATE TABLE IF NOT EXISTS subscriber_segments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    segment_type TEXT DEFAULT 'auto' CHECK (segment_type IN ('auto', 'manual', 'ai')),
    criteria_json TEXT DEFAULT '{}',
    subscriber_count INTEGER DEFAULT 0,
    last_computed_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subscriber_segment_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    segment_id INTEGER NOT NULL REFERENCES subscriber_segments(id),
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    score FLOAT DEFAULT 0.0,
    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(segment_id, subscriber_id)
);
CREATE INDEX IF NOT EXISTS idx_segment_members ON subscriber_segment_members(segment_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (41);
""",

    42: """
-- v42: Franchise model + data analytics product

-- Franchise territory fields on licensees
ALTER TABLE licensees ADD COLUMN territory_exclusive INTEGER DEFAULT 1;
ALTER TABLE licensees ADD COLUMN market_tier TEXT DEFAULT 'medium';
ALTER TABLE licensees ADD COLUMN territory_radius_km INTEGER DEFAULT 0;
ALTER TABLE licensees ADD COLUMN parent_franchise_id INTEGER REFERENCES licensees(id);

-- Data product access / metered billing
CREATE TABLE IF NOT EXISTS data_product_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    organization_name TEXT NOT NULL,
    api_key_hash TEXT NOT NULL,
    api_key_prefix TEXT DEFAULT '',
    tier TEXT DEFAULT 'basic' CHECK (tier IN ('basic', 'professional', 'enterprise')),
    monthly_quota INTEGER DEFAULT 1000,
    current_month_usage INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS data_product_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key_id INTEGER NOT NULL REFERENCES data_product_keys(id),
    endpoint TEXT NOT NULL,
    request_count INTEGER DEFAULT 1,
    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_data_usage_key ON data_product_usage(key_id);

-- Industry trend reports
CREATE TABLE IF NOT EXISTS industry_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_type TEXT NOT NULL CHECK (report_type IN ('genre_trends', 'engagement_patterns', 'streaming_data', 'market_overview')),
    period TEXT NOT NULL,
    data_json TEXT DEFAULT '{}',
    summary TEXT DEFAULT '',
    is_public INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_version (version) VALUES (42);
""",
    43: """
-- v43: Cross-promotion partners table for PromotionAgent persistence.
-- Each row is a candidate cross-promo partner identified by an AI
-- Promotion lead. Edition-scoped so the per-edition Promotion staff
-- (Jess/Cody/Ryan) own their own pipelines.
CREATE TABLE IF NOT EXISTS cross_promo_partners (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    partner_name TEXT NOT NULL,
    partner_type TEXT DEFAULT 'newsletter' CHECK (partner_type IN ('newsletter','podcast','community','social','other')),
    audience_size TEXT DEFAULT '',
    audience_overlap TEXT DEFAULT '',
    pitch_idea TEXT DEFAULT '',
    contact_url TEXT DEFAULT '',
    edition_slug TEXT DEFAULT '',
    status TEXT DEFAULT 'identified' CHECK (status IN ('identified','contacted','negotiating','live','declined','expired')),
    source TEXT DEFAULT 'manual',
    last_contacted_at TIMESTAMP,
    notes TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_cross_promo_status ON cross_promo_partners(status);
CREATE INDEX IF NOT EXISTS idx_cross_promo_edition ON cross_promo_partners(edition_slug);

INSERT OR IGNORE INTO schema_version (version) VALUES (43);
""",
    44: """
-- v44: admin_settings key/value table for runtime-mutable admin config.
-- Today's primary use is the admin password override: when an operator
-- changes their password via the in-app UI, the new bcrypt hash is
-- written here under key='admin_password_hash'. The auth code checks
-- this row first and falls back to WEEKLYAMP_ADMIN_HASH / WEEKLYAMP_ADMIN_PASSWORD
-- env vars when the row is missing. This decouples password rotation
-- from Railway env-var editing, which proved error-prone (the dollar
-- sign in bcrypt hashes was being eaten as a variable reference).
CREATE TABLE IF NOT EXISTS admin_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_version (version) VALUES (44);
""",
    46: """
-- v46: no-op on SQLite (schema.sql already has issues.edition_slug).
-- The PG_MIGRATIONS override below does the real work: adds
-- issues.edition_slug idempotently on Postgres, where the column is
-- missing in schema_pg.sql and v18's ALTER TABLE evidently did not
-- land on the prod DB (discovered 2026-04-17 via cost-dashboard 500).
SELECT 1;
INSERT OR IGNORE INTO schema_version (version) VALUES (46);
""",
    45: """
-- v45: bump schema_version so the FeatureFlagsService knows the
-- feature_flags table (added in schema.sql) is present. The table
-- itself is created by schema.sql with columns
-- (name, is_active, rollout_percent, description, updated_at) —
-- pre-v45 deploys that only ran migrations (never schema.sql)
-- will pick up the table via the IF NOT EXISTS below.
CREATE TABLE IF NOT EXISTS feature_flags (
    name TEXT PRIMARY KEY,
    is_active INTEGER DEFAULT 1,
    rollout_percent INTEGER DEFAULT 100 CHECK (rollout_percent BETWEEN 0 AND 100),
    description TEXT DEFAULT '',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_version (version) VALUES (45);
""",
    48: """
-- v48: Add preheader_text to assembled_issues for email inbox preview snippets
ALTER TABLE assembled_issues ADD COLUMN preheader_text TEXT DEFAULT '';

INSERT OR IGNORE INTO schema_version (version) VALUES (48);
""",
    49: """
-- v49: Send-time optimization — computed preferred hours per subscriber
CREATE TABLE IF NOT EXISTS subscriber_send_times (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    preferred_hour INTEGER NOT NULL DEFAULT 9,
    preferred_day TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0.0,
    sample_count INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id)
);
CREATE INDEX IF NOT EXISTS idx_send_times_subscriber ON subscriber_send_times(subscriber_id);
CREATE INDEX IF NOT EXISTS idx_send_times_hour ON subscriber_send_times(preferred_hour);

INSERT OR IGNORE INTO schema_version (version) VALUES (49);
""",
    50: """
-- v50: Living Editions — web-hosted versions of published issues that
-- can be updated after sending. The emailed version is a snapshot;
-- the web version stays current.
ALTER TABLE assembled_issues ADD COLUMN web_html TEXT NOT NULL DEFAULT '';
ALTER TABLE assembled_issues ADD COLUMN last_web_update TEXT;
ALTER TABLE assembled_issues ADD COLUMN web_updates_count INTEGER NOT NULL DEFAULT 0;

INSERT OR IGNORE INTO schema_version (version) VALUES (50);
""",
    51: """
-- v51: Resend-to-non-openers campaign management
CREATE TABLE IF NOT EXISTS resend_campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    original_subject TEXT NOT NULL DEFAULT '',
    resend_subject TEXT NOT NULL DEFAULT '',
    delay_hours INTEGER NOT NULL DEFAULT 48,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','cancelled')),
    target_count INTEGER NOT NULL DEFAULT 0,
    sent_count INTEGER NOT NULL DEFAULT 0,
    scheduled_at TEXT,
    sent_at TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_resend_campaigns_issue ON resend_campaigns(issue_id);
CREATE INDEX IF NOT EXISTS idx_resend_campaigns_status ON resend_campaigns(status);

INSERT OR IGNORE INTO schema_version (version) VALUES (51);
""",

    52: """
-- v52: Scene Graph — music industry knowledge base
CREATE TABLE IF NOT EXISTS scene_entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    entity_type TEXT NOT NULL DEFAULT 'artist',
    slug TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    mention_count INTEGER NOT NULL DEFAULT 0,
    first_seen_issue_id INTEGER,
    last_seen_issue_id INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(slug, entity_type)
);
CREATE INDEX IF NOT EXISTS idx_scene_entities_type ON scene_entities(entity_type);
CREATE INDEX IF NOT EXISTS idx_scene_entities_slug ON scene_entities(slug);
CREATE INDEX IF NOT EXISTS idx_scene_entities_mentions ON scene_entities(mention_count DESC);

CREATE TABLE IF NOT EXISTS scene_connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_entity_id INTEGER NOT NULL,
    target_entity_id INTEGER NOT NULL,
    relationship TEXT NOT NULL DEFAULT 'mentioned_with',
    strength INTEGER NOT NULL DEFAULT 1,
    first_seen_issue_id INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(source_entity_id, target_entity_id, relationship)
);
CREATE INDEX IF NOT EXISTS idx_scene_conn_source ON scene_connections(source_entity_id);
CREATE INDEX IF NOT EXISTS idx_scene_conn_target ON scene_connections(target_entity_id);

CREATE TABLE IF NOT EXISTS scene_entity_mentions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER NOT NULL,
    issue_id INTEGER NOT NULL,
    section_slug TEXT NOT NULL DEFAULT '',
    context_snippet TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_scene_mentions_entity ON scene_entity_mentions(entity_id);
CREATE INDEX IF NOT EXISTS idx_scene_mentions_issue ON scene_entity_mentions(issue_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (52);
""",

    53: """
-- v53: Pre-launch "coming soon" email capture
CREATE TABLE IF NOT EXISTS launch_waitlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL DEFAULT 'coming-soon',
    referrer TEXT NOT NULL DEFAULT '',
    notified INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_launch_waitlist_created ON launch_waitlist(created_at DESC);

INSERT OR IGNORE INTO schema_version (version) VALUES (53);
""",

    54: """
-- v54: First-party click log for the ecosystem promo block (AMP/RISE/EDGE)
CREATE TABLE IF NOT EXISTS promo_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target TEXT NOT NULL DEFAULT '',
    edition_slug TEXT NOT NULL DEFAULT '',
    event_type TEXT NOT NULL DEFAULT 'click',
    subscriber_id INTEGER,
    ip_address TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_promo_events_target ON promo_events(target);
CREATE INDEX IF NOT EXISTS idx_promo_events_created ON promo_events(created_at DESC);

INSERT OR IGNORE INTO schema_version (version) VALUES (54);
""",
    55: """
-- v55: TrueFans Single Daily Action — the daily one-action artist edition.
--
-- Three tables, deliberately separate from `issues`/`assembled_issues`:
-- a daily action is one action, not a multi-section issue, and forcing it
-- through the section-assembly pipeline would mean carrying section
-- rotation, sponsor slots and draft review for a 120-word email.
--
-- daily_action_library  = the evergreen bank of actions (seeded, editable)
-- daily_action_issues   = one row per calendar day, the thing that ships
-- daily_action_completions = "I did it" clicks, which drive the streak
--
-- Dates are stored as ISO 'YYYY-MM-DD' TEXT and always computed in
-- Python. Postgres and SQLite disagree about date functions, so no query
-- here is allowed to do date maths itself.
CREATE TABLE IF NOT EXISTS daily_action_library (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pillar TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    action_text TEXT NOT NULL DEFAULT '',
    why_it_works TEXT NOT NULL DEFAULT '',
    time_minutes INTEGER DEFAULT 15,
    difficulty TEXT NOT NULL DEFAULT 'easy',
    tags TEXT NOT NULL DEFAULT '',
    is_active INTEGER DEFAULT 1,
    times_used INTEGER DEFAULT 0,
    last_used_date TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_da_library_pillar ON daily_action_library(pillar, is_active);
CREATE INDEX IF NOT EXISTS idx_da_library_used ON daily_action_library(last_used_date);

CREATE TABLE IF NOT EXISTS daily_action_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action_date TEXT NOT NULL UNIQUE,
    library_id INTEGER,
    pillar TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    preheader TEXT NOT NULL DEFAULT '',
    hook TEXT NOT NULL DEFAULT '',
    action_text TEXT NOT NULL DEFAULT '',
    why_it_works TEXT NOT NULL DEFAULT '',
    time_minutes INTEGER DEFAULT 15,
    html_content TEXT NOT NULL DEFAULT '',
    text_content TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    generated_by TEXT NOT NULL DEFAULT '',
    tokens_used INTEGER DEFAULT 0,
    recipients INTEGER DEFAULT 0,
    sent_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_da_issues_date ON daily_action_issues(action_date DESC);
CREATE INDEX IF NOT EXISTS idx_da_issues_status ON daily_action_issues(status);

CREATE TABLE IF NOT EXISTS daily_action_completions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL,
    subscriber_id INTEGER,
    action_date TEXT NOT NULL DEFAULT '',
    ip_address TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(issue_id, subscriber_id)
);
CREATE INDEX IF NOT EXISTS idx_da_done_sub ON daily_action_completions(subscriber_id, action_date DESC);

INSERT OR IGNORE INTO schema_version (version) VALUES (55);
""",
    56: """
-- v56: City-license revenue levers (billing/license_extras.py).
--
-- Each lever is gated by its own feature flag and adds lines to the
-- monthly licensee invoice. Months are 'YYYY-MM' TEXT computed in Python,
-- never with SQL date functions, so SQLite and Postgres agree.

-- Launch fee is one-time: stamp when it was billed so it never repeats.
ALTER TABLE licensees ADD COLUMN launch_fee_billed_month TEXT DEFAULT '';
-- Managed ad sales: DISPATCH sells this city's ads for a higher share.
ALTER TABLE licensees ADD COLUMN managed_sales INTEGER DEFAULT 0;
-- Regional master licensee (sub-cities point at it via parent_franchise_id).
ALTER TABLE licensees ADD COLUMN is_master INTEGER DEFAULT 0;
-- Which city an event belongs to, for the per-ticket fee.
ALTER TABLE events ADD COLUMN licensee_id INTEGER;

-- National sponsors sold by DISPATCH across the city network. The sold
-- amount is split evenly across the cities it ran in; each is credited
-- network_licensee_cut_pct of its share.
CREATE TABLE IF NOT EXISTS network_campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sponsor_name TEXT NOT NULL,
    headline TEXT DEFAULT '',
    cta_url TEXT DEFAULT '',
    month TEXT NOT NULL,
    amount_cents INTEGER NOT NULL DEFAULT 0,
    licensee_ids TEXT DEFAULT 'all',
    status TEXT DEFAULT 'booked' CHECK (status IN ('booked','running','completed','cancelled')),
    notes TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_network_campaigns_month ON network_campaigns(month);

-- Signups to DISPATCH's own paid products (AMP / EDGE / RISE) credited to
-- the city they came from. The bounty is snapshotted at record time.
CREATE TABLE IF NOT EXISTS funnel_conversions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    licensee_id INTEGER NOT NULL REFERENCES licensees(id),
    product TEXT NOT NULL,
    subscriber_email TEXT DEFAULT '',
    month TEXT NOT NULL,
    bounty_cents INTEGER NOT NULL DEFAULT 0,
    source TEXT DEFAULT 'manual',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_funnel_conversions_lic ON funnel_conversions(licensee_id, month);

-- Paid featured-venue listings sold in a city. The licensee collects;
-- DISPATCH invoices its venue_listing_platform_pct share.
CREATE TABLE IF NOT EXISTS venue_listings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    licensee_id INTEGER NOT NULL REFERENCES licensees(id),
    venue_name TEXT NOT NULL,
    contact_email TEXT DEFAULT '',
    monthly_price_cents INTEGER NOT NULL DEFAULT 0,
    start_month TEXT NOT NULL,
    end_month TEXT DEFAULT '',
    status TEXT DEFAULT 'active' CHECK (status IN ('active','paused','cancelled')),
    notes TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_venue_listings_lic ON venue_listings(licensee_id);

INSERT OR IGNORE INTO schema_version (version) VALUES (56);
""",
    57: """
-- v57: The TrueFans AMP, Magazine edition, written by DISPATCH
-- (content/amp_magazine.py). One row per weekly issue.
--
-- Like the daily action, it lives outside issues/assembled_issues: an AMP
-- issue is six themed pieces with its own research, fact-check flags and
-- two renders (DISPATCH email + Beehiiv draft body), not a rotation of
-- DISPATCH sections. JSON columns hold the plan, sections, flags and the
-- fetched source pages the fact-check ran against.
--
-- status: queued -> generating -> draft -> approved -> sent  (or failed)
-- issue_date is ISO 'YYYY-MM-DD' TEXT computed in Python.
CREATE TABLE IF NOT EXISTS amp_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_date TEXT NOT NULL UNIQUE,
    issue_number INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'queued',
    progress TEXT NOT NULL DEFAULT '',
    theme TEXT NOT NULL DEFAULT '',
    request_json TEXT NOT NULL DEFAULT '{}',
    plan_json TEXT NOT NULL DEFAULT '{}',
    partner_json TEXT NOT NULL DEFAULT 'null',
    sections_json TEXT NOT NULL DEFAULT '{}',
    flags_json TEXT NOT NULL DEFAULT '{}',
    flag_count INTEGER DEFAULT 0,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    html_content TEXT NOT NULL DEFAULT '',
    beehiiv_html TEXT NOT NULL DEFAULT '',
    text_content TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    web_searches INTEGER DEFAULT 0,
    cost_cents INTEGER DEFAULT 0,
    error TEXT NOT NULL DEFAULT '',
    beehiiv_post_id TEXT NOT NULL DEFAULT '',
    beehiiv_url TEXT NOT NULL DEFAULT '',
    beehiiv_pushed_at TEXT NOT NULL DEFAULT '',
    recipients INTEGER DEFAULT 0,
    approved_at TEXT NOT NULL DEFAULT '',
    sent_at TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_amp_issues_date ON amp_issues(issue_date DESC);
CREATE INDEX IF NOT EXISTS idx_amp_issues_status ON amp_issues(status);

INSERT OR IGNORE INTO schema_version (version) VALUES (57);
""",
    58: """
-- v58: AMP issue kinds. 'magazine' is the Wednesday issue; 'saturday' is
-- the practical weekend issue planned to replace POSTED. Special editions
-- (Christmas, New Year, Thanksgiving, the anniversary) are magazine issues
-- whose plan_json carries a "special" key, so they need no column.
ALTER TABLE amp_issues ADD COLUMN kind TEXT NOT NULL DEFAULT 'magazine';
CREATE INDEX IF NOT EXISTS idx_amp_issues_kind ON amp_issues(kind, issue_date DESC);

INSERT OR IGNORE INTO schema_version (version) VALUES (58);
""",
    59: """
-- v59: Team members: human writers and editors with their own logins.
-- role is 'editor' or 'writer'; areas is a comma list of what they work
-- on ('amp' today; Living Editions later). The owner keeps the single
-- admin password and is not a row here.
CREATE TABLE IF NOT EXISTS team_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'writer',
    areas TEXT NOT NULL DEFAULT 'amp',
    is_active INTEGER NOT NULL DEFAULT 1,
    last_login TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_version (version) VALUES (59);
""",
    60: """
-- v60: Accuracy guardrails (content/factcheck.py). Every section is checked
-- against the sources its writer was given; failed or unsupported claims
-- block approval, assembly and sending until removed or confirmed by a person.
CREATE TABLE IF NOT EXISTS draft_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'research',
    source_text TEXT NOT NULL DEFAULT '',
    fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_draft_sources_draft ON draft_sources(draft_id);

CREATE TABLE IF NOT EXISTS factcheck_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id INTEGER NOT NULL,
    content_hash TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'blocked',
    trigger TEXT NOT NULL DEFAULT '',
    source_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_factcheck_runs_draft ON factcheck_runs(draft_id, id);

CREATE TABLE IF NOT EXISTS claim_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    draft_id INTEGER NOT NULL,
    claim TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'other',
    verdict TEXT NOT NULL DEFAULT 'unsupported',
    method TEXT NOT NULL DEFAULT 'rule',
    detail TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    evidence TEXT NOT NULL DEFAULT '',
    resolved INTEGER NOT NULL DEFAULT 0,
    resolution TEXT NOT NULL DEFAULT '',
    resolved_by TEXT NOT NULL DEFAULT '',
    resolution_note TEXT NOT NULL DEFAULT '',
    resolved_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_claim_checks_run ON claim_checks(run_id);
CREATE INDEX IF NOT EXISTS idx_claim_checks_draft ON claim_checks(draft_id);

CREATE TABLE IF NOT EXISTS verification_gaps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL,
    draft_id INTEGER NOT NULL,
    section_slug TEXT NOT NULL DEFAULT '',
    claim TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_verification_gaps_issue ON verification_gaps(issue_id);

CREATE TABLE IF NOT EXISTS corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER,
    section_slug TEXT NOT NULL DEFAULT '',
    what_was_wrong TEXT NOT NULL DEFAULT '',
    correction TEXT NOT NULL DEFAULT '',
    reported_by TEXT NOT NULL DEFAULT '',
    caught_by TEXT NOT NULL DEFAULT 'reader',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_version (version) VALUES (60);
""",
    61: """
-- v61: Single Daily Action, one row per reader per day, so each reader is sent
-- to once, in their own morning. Additive; to reverse:
--   DROP TABLE daily_action_sends; DELETE FROM schema_version WHERE version = 61;
CREATE TABLE IF NOT EXISTS daily_action_sends (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL,
    subscriber_id INTEGER NOT NULL,
    claim TEXT NOT NULL DEFAULT '',
    claimed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    sent_at TIMESTAMP,
    UNIQUE(issue_id, subscriber_id)
);

INSERT OR IGNORE INTO schema_version (version) VALUES (61);
""",
    62: """
-- v62: the DISPATCH network (docs/BUILD.md phases 1 to 6). New tables only, so
-- nothing existing changes. To reverse: drop the tables created here, then
-- DELETE FROM schema_version WHERE version = 62;
CREATE TABLE IF NOT EXISTS pool_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    source_ref TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    summary_short TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL DEFAULT 'national',
    venue_id TEXT NOT NULL DEFAULT '',
    venue_name TEXT NOT NULL DEFAULT '',
    artist_ids TEXT NOT NULL DEFAULT '',
    artist_names TEXT NOT NULL DEFAULT '',
    genres TEXT NOT NULL DEFAULT '',
    audience TEXT NOT NULL DEFAULT '',
    event_start TEXT NOT NULL DEFAULT '',
    expiry TEXT NOT NULL DEFAULT '',
    cluster_id TEXT NOT NULL DEFAULT '',
    links_json TEXT NOT NULL DEFAULT '',
    price TEXT NOT NULL DEFAULT '',
    media_url TEXT NOT NULL DEFAULT '',
    media_credit TEXT NOT NULL DEFAULT '',
    template_link TEXT NOT NULL DEFAULT '',
    review_reason TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    source_name TEXT NOT NULL DEFAULT '',
    source_text TEXT NOT NULL DEFAULT '',
    dedupe_key TEXT NOT NULL DEFAULT '',
    rights_ok INTEGER NOT NULL DEFAULT 0,
    core_pick INTEGER NOT NULL DEFAULT 0,
    featured INTEGER NOT NULL DEFAULT 0,
    paid_only INTEGER NOT NULL DEFAULT 0,
    evergreen INTEGER NOT NULL DEFAULT 0,
    effort_minutes INTEGER NOT NULL DEFAULT 0,
    raw_content_id INTEGER NOT NULL DEFAULT 0,
    trust INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_pool_items_status ON pool_items(status, expiry);
CREATE INDEX IF NOT EXISTS idx_pool_items_dedupe ON pool_items(dedupe_key);
CREATE TABLE IF NOT EXISTS reader_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER UNIQUE NOT NULL,
    city TEXT NOT NULL DEFAULT '',
    home_edition TEXT NOT NULL DEFAULT '',
    quiet_days TEXT NOT NULL DEFAULT '',
    less_like TEXT NOT NULL DEFAULT '',
    signup_source TEXT NOT NULL DEFAULT '',
    source_ref TEXT NOT NULL DEFAULT '',
    last_open TEXT NOT NULL DEFAULT '',
    last_click TEXT NOT NULL DEFAULT '',
    winback_at TEXT NOT NULL DEFAULT '',
    upgrade_line_month TEXT NOT NULL DEFAULT '',
    weekly_cap INTEGER NOT NULL DEFAULT 3,
    paid_tier TEXT NOT NULL DEFAULT 'free',
    engagement_state TEXT NOT NULL DEFAULT 'active',
    breaking_alerts INTEGER NOT NULL DEFAULT 0,
    unopened_streak INTEGER NOT NULL DEFAULT 0,
    referred_by INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS reader_follows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    ref TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id, kind, ref)
);
CREATE TABLE IF NOT EXISTS reader_consents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL,
    list TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    revoked_at TIMESTAMP
);
CREATE TABLE IF NOT EXISTS reader_affinity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL,
    tag TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    UNIQUE(subscriber_id, tag)
);
CREATE TABLE IF NOT EXISTS city_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'America/New_York',
    state TEXT NOT NULL DEFAULT 'setup',
    masthead TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '',
    operator_name TEXT NOT NULL DEFAULT '',
    operator_email TEXT NOT NULL DEFAULT '',
    feeds_json TEXT NOT NULL DEFAULT '',
    price_list TEXT NOT NULL DEFAULT '',
    operator_member_id INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS network_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    edition TEXT NOT NULL,
    issue_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    subject TEXT NOT NULL DEFAULT '',
    intro TEXT NOT NULL DEFAULT '',
    signed_by TEXT NOT NULL DEFAULT '',
    approved_at TEXT NOT NULL DEFAULT '',
    correction TEXT NOT NULL DEFAULT '',
    number INTEGER NOT NULL DEFAULT 0,
    lead_item_id INTEGER NOT NULL DEFAULT 0,
    item_ids TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(edition, issue_date)
);
CREATE TABLE IF NOT EXISTS network_sends (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL,
    slot_key TEXT NOT NULL,
    token TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL DEFAULT 'sending',
    edition TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    item_ids TEXT NOT NULL DEFAULT '',
    also_slots TEXT NOT NULL DEFAULT '',
    provider_id TEXT NOT NULL DEFAULT '',
    send_at TEXT NOT NULL DEFAULT '',
    sent_at TEXT NOT NULL DEFAULT '',
    opened_at TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id, slot_key)
);
CREATE TABLE IF NOT EXISTS reader_seen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL,
    item_id INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'full',
    corrected INTEGER NOT NULL DEFAULT 0,
    seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id, item_id, kind)
);
CREATE TABLE IF NOT EXISTS network_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event TEXT NOT NULL,
    subscriber_id INTEGER NOT NULL DEFAULT 0,
    send_id INTEGER NOT NULL DEFAULT 0,
    item_id INTEGER NOT NULL DEFAULT 0,
    block_id INTEGER NOT NULL DEFAULT 0,
    placement_id INTEGER NOT NULL DEFAULT 0,
    edition TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    value TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_network_events ON network_events(event, created_at);
CREATE TABLE IF NOT EXISTS sponsor_placements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sponsor_id INTEGER NOT NULL DEFAULT 0,
    price_cents INTEGER NOT NULL DEFAULT 0,
    operator_ok INTEGER NOT NULL DEFAULT 0,
    staff_ok INTEGER NOT NULL DEFAULT 0,
    sponsor_ok INTEGER NOT NULL DEFAULT 0,
    tier TEXT NOT NULL DEFAULT 'local',
    position TEXT NOT NULL DEFAULT 'mid',
    status TEXT NOT NULL DEFAULT 'draft',
    sponsor_name TEXT NOT NULL DEFAULT '',
    cities TEXT NOT NULL DEFAULT '',
    edition TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    venue_id TEXT NOT NULL DEFAULT '',
    starts_on TEXT NOT NULL DEFAULT '',
    ends_on TEXT NOT NULL DEFAULT '',
    headline TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    button TEXT NOT NULL DEFAULT '',
    image_url TEXT NOT NULL DEFAULT '',
    token TEXT UNIQUE NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS owner_letters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    ref TEXT NOT NULL,
    name TEXT NOT NULL,
    token TEXT UNIQUE NOT NULL,
    send_day INTEGER NOT NULL DEFAULT 4,
    send_hour INTEGER NOT NULL DEFAULT 10,
    color TEXT NOT NULL DEFAULT '#17624A',
    city TEXT NOT NULL DEFAULT '',
    logo_url TEXT NOT NULL DEFAULT '',
    voice_note TEXT NOT NULL DEFAULT '',
    reply_to TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL DEFAULT '',
    paused_at TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 0,
    first_approved INTEGER NOT NULL DEFAULT 0,
    newsletter_id INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(kind, ref)
);
CREATE TABLE IF NOT EXISTS network_subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id INTEGER NOT NULL,
    tier TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    stripe_customer TEXT NOT NULL DEFAULT '',
    stripe_subscription TEXT NOT NULL DEFAULT '',
    payment_failed_at TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id, tier)
);
CREATE TABLE IF NOT EXISTS front_row_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    artist_ref TEXT NOT NULL,
    subscriber_id INTEGER NOT NULL,
    cents INTEGER NOT NULL DEFAULT 0,
    paid_out_at TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(month, artist_ref, subscriber_id)
);

INSERT OR IGNORE INTO schema_version (version) VALUES (62);
""",
    63: """
-- v63: the venue a Venue Edition reader runs, shown on their cover, and the two
-- columns every notification has been trying to write. To reverse:
--   ALTER TABLE reader_profiles DROP COLUMN venue_name; ALTER TABLE notifications DROP COLUMN entity_type;
--   ALTER TABLE notifications DROP COLUMN entity_id; DELETE FROM schema_version WHERE version = 63;
ALTER TABLE reader_profiles ADD COLUMN venue_name TEXT NOT NULL DEFAULT '';
ALTER TABLE notifications ADD COLUMN entity_type TEXT NOT NULL DEFAULT '';
ALTER TABLE notifications ADD COLUMN entity_id INTEGER NOT NULL DEFAULT 0;

INSERT OR IGNORE INTO schema_version (version) VALUES (63);
""",
    64: """
-- v64: safety checks before a send, alerts, spam-complaint pauses and the send
-- log the cost dashboard reads. Four new tables, nothing changed. To reverse:
--   DROP TABLE send_checks; DROP TABLE safety_alerts; DROP TABLE growth_pauses;
--   DROP TABLE send_log; DELETE FROM schema_version WHERE version = 64;
CREATE TABLE IF NOT EXISTS send_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT '',
    ref_id INTEGER NOT NULL DEFAULT 0,
    passed INTEGER NOT NULL DEFAULT 0,
    results_json TEXT NOT NULL DEFAULT '[]',
    content_hash TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL DEFAULT '',
    override_by TEXT NOT NULL DEFAULT '',
    override_reason TEXT NOT NULL DEFAULT '',
    override_at TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_send_checks_ref ON send_checks(kind, ref_id);
CREATE TABLE IF NOT EXISTS safety_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT '',
    dedupe_key TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    email_status TEXT NOT NULL DEFAULT '',
    text_status TEXT NOT NULL DEFAULT '',
    sent_at TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_safety_alerts_key ON safety_alerts(dedupe_key, sent_at);
CREATE TABLE IF NOT EXISTS growth_pauses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    edition TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    paused_by TEXT NOT NULL DEFAULT '',
    paused_at TEXT NOT NULL DEFAULT '',
    cleared_by TEXT NOT NULL DEFAULT '',
    cleared_note TEXT NOT NULL DEFAULT '',
    cleared_at TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_growth_pauses_edition ON growth_pauses(edition, cleared_at);
CREATE TABLE IF NOT EXISTS send_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    issue_id INTEGER NOT NULL DEFAULT 0,
    edition TEXT NOT NULL DEFAULT '',
    sent INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    logged_at TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_send_log_logged ON send_log(logged_at);

INSERT OR IGNORE INTO schema_version (version) VALUES (64);
""",
    65: """
-- v65: what the paid tiers promise (presale codes, draws, voice notes) and the
-- readers' replies a Magazine prints. New tables only, so nothing existing
-- changes. Voice notes are kept in the database (BYTEA on Postgres) because the
-- web container has no lasting disk. To reverse:
--   DROP TABLE presale_codes; DROP TABLE perk_draws; DROP TABLE voice_notes;
--   DROP TABLE reader_replies; DELETE FROM schema_version WHERE version = 65;
CREATE TABLE IF NOT EXISTS presale_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL DEFAULT '',
    show_title TEXT NOT NULL DEFAULT '',
    item_id INTEGER NOT NULL DEFAULT 0,
    artist_ref TEXT NOT NULL DEFAULT '',
    venue_ref TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    starts_at TEXT NOT NULL DEFAULT '',
    ends_at TEXT NOT NULL DEFAULT '',
    added_by TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_presale_codes_live ON presale_codes(active, ends_at);
CREATE TABLE IF NOT EXISTS perk_draws (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT '',
    month TEXT NOT NULL DEFAULT '',
    draw_round INTEGER NOT NULL DEFAULT 1,
    prize TEXT NOT NULL DEFAULT '',
    item_id INTEGER NOT NULL DEFAULT 0,
    seed TEXT NOT NULL DEFAULT '',
    entrants TEXT NOT NULL DEFAULT '',
    entrant_count INTEGER NOT NULL DEFAULT 0,
    winner_id INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'drawn',
    claim_token TEXT NOT NULL DEFAULT '',
    notified_at TEXT NOT NULL DEFAULT '',
    claimed_at TEXT NOT NULL DEFAULT '',
    print_on TEXT NOT NULL DEFAULT '',
    drawn_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    UNIQUE(kind, month, draw_round)
);
CREATE INDEX IF NOT EXISTS idx_perk_draws_claim ON perk_draws(claim_token);
CREATE TABLE IF NOT EXISTS voice_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_ref TEXT NOT NULL DEFAULT '',
    artist_name TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    mime TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    audio BLOB,
    status TEXT NOT NULL DEFAULT 'review',
    added_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_voice_notes_artist ON voice_notes(artist_ref, status);
CREATE TABLE IF NOT EXISTS reader_replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id INTEGER NOT NULL DEFAULT 0,
    subscriber_id INTEGER NOT NULL DEFAULT 0,
    first_name TEXT NOT NULL DEFAULT '',
    place TEXT NOT NULL DEFAULT '',
    reply TEXT NOT NULL DEFAULT '',
    permission INTEGER NOT NULL DEFAULT 0,
    permission_note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new',
    print_on TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_reader_replies_print ON reader_replies(status, print_on);

INSERT OR IGNORE INTO schema_version (version) VALUES (65);
""",
    66: """
-- v66: report emails, reuse outputs and artists' okays for reuse. New tables
-- only, so nothing existing changes. To reverse:
--   DROP TABLE report_mail_log; DROP TABLE reuse_outputs; DROP TABLE artist_reuse_okays;
--   DELETE FROM schema_version WHERE version = 66;
CREATE TABLE IF NOT EXISTS report_mail_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    ref TEXT NOT NULL DEFAULT '',
    period TEXT NOT NULL DEFAULT '',
    recipient TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    sent_by TEXT NOT NULL DEFAULT 'schedule',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_report_mail_log ON report_mail_log(kind, ref, period);
CREATE TABLE IF NOT EXISTS reuse_outputs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    issue_id INTEGER NOT NULL DEFAULT 0,
    item_id INTEGER NOT NULL DEFAULT 0,
    item_ids TEXT NOT NULL DEFAULT '',
    period TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    attribution TEXT NOT NULL DEFAULT '',
    ai_assisted INTEGER NOT NULL DEFAULT 0,
    check_status TEXT NOT NULL DEFAULT '',
    checks_json TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    approved_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_reuse_outputs ON reuse_outputs(kind, issue_id);
CREATE TABLE IF NOT EXISTS artist_reuse_okays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_ref TEXT NOT NULL,
    artist_name TEXT NOT NULL DEFAULT '',
    covers TEXT NOT NULL DEFAULT 'books',
    given_by TEXT NOT NULL DEFAULT '',
    how TEXT NOT NULL DEFAULT '',
    recorded_by TEXT NOT NULL DEFAULT '',
    revoked_at TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_artist_reuse_okays ON artist_reuse_okays(artist_ref);

INSERT OR IGNORE INTO schema_version (version) VALUES (66);
""",
    67: """
-- v67: a title for the opening note, and the editor's closing P.S., on each network
-- issue. Two new columns with defaults, so existing issues keep working. To reverse (SQLite 3.35+ / Postgres):
--   ALTER TABLE network_issues DROP COLUMN ps; ALTER TABLE network_issues DROP COLUMN intro_title; DELETE FROM schema_version WHERE version = 67;
ALTER TABLE network_issues ADD COLUMN ps TEXT NOT NULL DEFAULT '';
ALTER TABLE network_issues ADD COLUMN intro_title TEXT NOT NULL DEFAULT '';

INSERT OR IGNORE INTO schema_version (version) VALUES (67);
""",
    68: """
-- v68: the two players (network/players.py): TrueFans RADIO's stations, featured tracks, and
-- what each issue plays. New tables and columns with defaults only. To reverse:
--   DROP TABLE radio_stations; DROP TABLE featured_tracks;
--   ALTER TABLE network_issues DROP COLUMN station_ref; ALTER TABLE network_issues DROP COLUMN track_ids; DELETE FROM schema_version WHERE version = 68;
CREATE TABLE IF NOT EXISTS radio_stations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    slogan TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    made_for TEXT NOT NULL DEFAULT 'other',
    artist_names TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    genres TEXT NOT NULL DEFAULT '',
    playable INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0,
    edited INTEGER NOT NULL DEFAULT 0,
    synced_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS featured_tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_name TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    artist_url TEXT NOT NULL DEFAULT '',
    art_url TEXT NOT NULL DEFAULT '',
    audio_url TEXT NOT NULL DEFAULT '',
    genres TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'staff',
    source_ref TEXT NOT NULL DEFAULT '',
    permission_by TEXT NOT NULL DEFAULT '',
    permission_how TEXT NOT NULL DEFAULT '',
    permission_at TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'review',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_featured_tracks_source ON featured_tracks(source, source_ref);
ALTER TABLE network_issues ADD COLUMN station_ref TEXT NOT NULL DEFAULT '';
ALTER TABLE network_issues ADD COLUMN track_ids TEXT NOT NULL DEFAULT '';

INSERT OR IGNORE INTO schema_version (version) VALUES (68);
""",
    69: """
-- v69: the weekly cadence (network/cadence.py): which format a story is written in, and an
-- issue's closing line. Four new columns with defaults, so existing rows keep working. To reverse:
--   ALTER TABLE pool_items DROP COLUMN beat; ALTER TABLE network_issues DROP COLUMN next_text; ALTER TABLE network_issues DROP COLUMN next_url; ALTER TABLE network_issues DROP COLUMN next_label; DELETE FROM schema_version WHERE version = 69;
ALTER TABLE pool_items ADD COLUMN beat TEXT NOT NULL DEFAULT '';
ALTER TABLE network_issues ADD COLUMN next_text TEXT NOT NULL DEFAULT '';
ALTER TABLE network_issues ADD COLUMN next_url TEXT NOT NULL DEFAULT '';
ALTER TABLE network_issues ADD COLUMN next_label TEXT NOT NULL DEFAULT '';

INSERT OR IGNORE INTO schema_version (version) VALUES (69);
""",
}


def get_current_version(conn) -> int:
    """Return the current schema version from the database.

    Works with both sqlite3.Connection and PgConnection.
    """
    try:
        row = conn.execute("SELECT MAX(version) as v FROM schema_version").fetchone()
        if row is None:
            return 0
        v = row["v"] if isinstance(row, dict) else row["v"]
        return v if v else 0
    except Exception:
        return 0


def _run_v19_beehiiv_to_ghl(conn) -> None:
    """v19: Rename beehiiv columns to ghl — only if old columns exist."""
    # Check if old columns exist before renaming
    cols = {row[1] for row in conn.execute("PRAGMA table_info(assembled_issues)").fetchall()}
    if "beehiiv_post_id" in cols:
        conn.execute("ALTER TABLE assembled_issues RENAME COLUMN beehiiv_post_id TO ghl_campaign_id")
    cols = {row[1] for row in conn.execute("PRAGMA table_info(subscribers)").fetchall()}
    if "beehiiv_id" in cols:
        conn.execute("ALTER TABLE subscribers RENAME COLUMN beehiiv_id TO ghl_contact_id")
    cols = {row[1] for row in conn.execute("PRAGMA table_info(engagement_metrics)").fetchall()}
    if "beehiiv_post_id" in cols:
        conn.execute("ALTER TABLE engagement_metrics RENAME COLUMN beehiiv_post_id TO ghl_campaign_id")
    conn.execute("INSERT OR IGNORE INTO schema_version (version) VALUES (19)")
    conn.commit()


def run_migrations(db_path: str) -> list[int]:
    """Run all pending SQLite migrations. Returns list of versions applied."""
    conn = get_connection(db_path)
    current = get_current_version(conn)
    applied: list[int] = []

    for version in sorted(MIGRATIONS.keys()):
        if version > current:
            sql = MIGRATIONS[version]
            if sql == "SPECIAL:beehiiv_to_ghl":
                _run_v19_beehiiv_to_ghl(conn)
            else:
                conn.executescript(sql)
            applied.append(version)

    conn.close()
    return applied


# ---------------------------------------------------------------------------
# PostgreSQL migration equivalents
# ---------------------------------------------------------------------------

def _sqlite_to_pg_migration(sql: str) -> str:
    """Convert a SQLite migration to PostgreSQL syntax."""
    import re
    result = sql
    # INTEGER PRIMARY KEY AUTOINCREMENT -> SERIAL PRIMARY KEY
    result = re.sub(
        r'(\w+)\s+INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT',
        r'\1 SERIAL PRIMARY KEY',
        result,
        flags=re.IGNORECASE,
    )
    # INSERT OR IGNORE INTO -> INSERT INTO ... ON CONFLICT DO NOTHING
    result = re.sub(
        r'INSERT\s+OR\s+IGNORE\s+INTO\s+(\w+)',
        r'INSERT INTO \1',
        result,
        flags=re.IGNORECASE,
    )
    # Add ON CONFLICT DO NOTHING to schema_version inserts
    result = re.sub(
        r"(INSERT INTO schema_version \(version\) VALUES \(\d+\))(\s*;)",
        r"\1 ON CONFLICT DO NOTHING\2",
        result,
    )
    return result


# Build PG_MIGRATIONS by converting each SQLite migration
PG_MIGRATIONS: dict[int, str] = {
    version: _sqlite_to_pg_migration(sql)
    for version, sql in MIGRATIONS.items()
    if not sql.startswith("SPECIAL:")
}
# v19: Beehiiv -> GHL column renames (PG syntax)
PG_MIGRATIONS[19] = """
ALTER TABLE assembled_issues RENAME COLUMN beehiiv_post_id TO ghl_campaign_id;
ALTER TABLE subscribers RENAME COLUMN beehiiv_id TO ghl_contact_id;
ALTER TABLE engagement_metrics RENAME COLUMN beehiiv_post_id TO ghl_campaign_id;
INSERT INTO schema_version (version) VALUES (19) ON CONFLICT DO NOTHING;
"""

# v46 (PG-specific): backfill issues.edition_slug on prod Postgres where
# it's missing. Uses IF NOT EXISTS so it's idempotent — safe to re-run
# on any DB that already has the column.
PG_MIGRATIONS[46] = """
ALTER TABLE issues ADD COLUMN IF NOT EXISTS edition_slug TEXT DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_issues_edition ON issues(edition_slug);
INSERT INTO schema_version (version) VALUES (46) ON CONFLICT DO NOTHING;
"""

# v33: Add 'marketing' to the ai_agents.agent_type CHECK constraint.
# The SQLite version uses a PRAGMA + table-swap dance because SQLite
# doesn't support ALTER CONSTRAINT. Postgres supports it directly,
# so we drop and re-add the check with the new value list.
PG_MIGRATIONS[33] = """
ALTER TABLE ai_agents DROP CONSTRAINT IF EXISTS ai_agents_agent_type_check;
ALTER TABLE ai_agents ADD CONSTRAINT ai_agents_agent_type_check
    CHECK (agent_type IN (
        'editor_in_chief','editor','writer','researcher',
        'sales','promotion','growth','marketing'
    ));
INSERT INTO schema_version (version) VALUES (33) ON CONFLICT DO NOTHING;
"""

# v15 (PG-specific): the generic SQLite→PG converter doesn't add
# IF NOT EXISTS to ADD COLUMN. If a prior deploy got stuck on v15
# (columns added but schema_version never updated), re-running the
# plain ALTER fails — blocking every later migration. This idempotent
# version lets the migration replay cleanly.
PG_MIGRATIONS[15] = """
ALTER TABLE sponsor_blocks ADD COLUMN IF NOT EXISTS edition_slug TEXT DEFAULT '';
ALTER TABLE sponsor_blocks ADD COLUMN IF NOT EXISTS edition_number INTEGER DEFAULT 1;
CREATE INDEX IF NOT EXISTS idx_sponsor_blocks_edition ON sponsor_blocks(edition_slug, edition_number);
INSERT INTO schema_version (version) VALUES (15) ON CONFLICT DO NOTHING;
"""

# v47 (PG-specific): safety net — ensure the Ad Blocks / Sponsor
# Analytics dependencies exist on Postgres even if v15/v16 got skipped
# on earlier deploys. All statements are idempotent.
PG_MIGRATIONS[47] = """
ALTER TABLE sponsor_blocks ADD COLUMN IF NOT EXISTS edition_slug TEXT DEFAULT '';
ALTER TABLE sponsor_blocks ADD COLUMN IF NOT EXISTS edition_number INTEGER DEFAULT 1;
CREATE INDEX IF NOT EXISTS idx_sponsor_blocks_edition ON sponsor_blocks(edition_slug, edition_number);

CREATE TABLE IF NOT EXISTS edition_sponsors (
    id SERIAL PRIMARY KEY,
    edition_slug TEXT NOT NULL,
    edition_number INTEGER NOT NULL DEFAULT 1,
    sponsor_id INTEGER REFERENCES sponsors(id),
    sponsor_name TEXT DEFAULT '',
    logo_url TEXT DEFAULT '',
    tagline TEXT DEFAULT '',
    website_url TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(edition_slug, edition_number)
);
CREATE INDEX IF NOT EXISTS idx_edition_sponsors_slug ON edition_sponsors(edition_slug);

INSERT INTO schema_version (version) VALUES (47) ON CONFLICT DO NOTHING;
"""

# v48 (PG-specific): Add preheader_text to assembled_issues for email
# inbox preview snippets. Uses IF NOT EXISTS for idempotency.
PG_MIGRATIONS[48] = """
ALTER TABLE assembled_issues ADD COLUMN IF NOT EXISTS preheader_text TEXT DEFAULT '';
INSERT INTO schema_version (version) VALUES (48) ON CONFLICT DO NOTHING;
"""

PG_MIGRATIONS[49] = """
-- v49: Send-time optimization — computed preferred hours per subscriber
CREATE TABLE IF NOT EXISTS subscriber_send_times (
    id SERIAL PRIMARY KEY,
    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
    preferred_hour INTEGER NOT NULL DEFAULT 9,
    preferred_day TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0.0,
    sample_count INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subscriber_id)
);
CREATE INDEX IF NOT EXISTS idx_send_times_subscriber ON subscriber_send_times(subscriber_id);
CREATE INDEX IF NOT EXISTS idx_send_times_hour ON subscriber_send_times(preferred_hour);

INSERT INTO schema_version (version) VALUES (49) ON CONFLICT DO NOTHING;
"""

# v65: voice notes hold their audio as BYTEA on Postgres.
PG_MIGRATIONS[65] = PG_MIGRATIONS[65].replace("audio BLOB,", "audio BYTEA,")

PG_MIGRATIONS[67] = """
-- v67: the opening note's title and the closing P.S. (see the SQLite migration)
ALTER TABLE network_issues ADD COLUMN IF NOT EXISTS ps TEXT NOT NULL DEFAULT '';
ALTER TABLE network_issues ADD COLUMN IF NOT EXISTS intro_title TEXT NOT NULL DEFAULT '';

INSERT INTO schema_version (version) VALUES (67) ON CONFLICT DO NOTHING;
"""

PG_MIGRATIONS[68] = """
-- v68: the two players (see the SQLite migration)
CREATE TABLE IF NOT EXISTS radio_stations (
    id SERIAL PRIMARY KEY,
    ref TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    slogan TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    made_for TEXT NOT NULL DEFAULT 'other',
    artist_names TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    genres TEXT NOT NULL DEFAULT '',
    playable INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0,
    edited INTEGER NOT NULL DEFAULT 0,
    synced_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS featured_tracks (
    id SERIAL PRIMARY KEY,
    artist_name TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    artist_url TEXT NOT NULL DEFAULT '',
    art_url TEXT NOT NULL DEFAULT '',
    audio_url TEXT NOT NULL DEFAULT '',
    genres TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'staff',
    source_ref TEXT NOT NULL DEFAULT '',
    permission_by TEXT NOT NULL DEFAULT '',
    permission_how TEXT NOT NULL DEFAULT '',
    permission_at TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'review',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_featured_tracks_source ON featured_tracks(source, source_ref);
ALTER TABLE network_issues ADD COLUMN IF NOT EXISTS station_ref TEXT NOT NULL DEFAULT '';
ALTER TABLE network_issues ADD COLUMN IF NOT EXISTS track_ids TEXT NOT NULL DEFAULT '';

INSERT INTO schema_version (version) VALUES (68) ON CONFLICT DO NOTHING;
"""

PG_MIGRATIONS[69] = """
-- v69: the weekly cadence (see the SQLite migration)
ALTER TABLE pool_items ADD COLUMN IF NOT EXISTS beat TEXT NOT NULL DEFAULT '';
ALTER TABLE network_issues ADD COLUMN IF NOT EXISTS next_text TEXT NOT NULL DEFAULT '';
ALTER TABLE network_issues ADD COLUMN IF NOT EXISTS next_url TEXT NOT NULL DEFAULT '';
ALTER TABLE network_issues ADD COLUMN IF NOT EXISTS next_label TEXT NOT NULL DEFAULT '';

INSERT INTO schema_version (version) VALUES (69) ON CONFLICT DO NOTHING;
"""

PG_MIGRATIONS[58] = """
-- v58: AMP issue kinds (see the SQLite migration)
ALTER TABLE amp_issues ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'magazine';
CREATE INDEX IF NOT EXISTS idx_amp_issues_kind ON amp_issues(kind, issue_date DESC);

INSERT INTO schema_version (version) VALUES (58) ON CONFLICT DO NOTHING;
"""

PG_MIGRATIONS[50] = """
-- v50: Living Editions — web-hosted versions of published issues
ALTER TABLE assembled_issues ADD COLUMN IF NOT EXISTS web_html TEXT NOT NULL DEFAULT '';
ALTER TABLE assembled_issues ADD COLUMN IF NOT EXISTS last_web_update TEXT;
ALTER TABLE assembled_issues ADD COLUMN IF NOT EXISTS web_updates_count INTEGER NOT NULL DEFAULT 0;

INSERT INTO schema_version (version) VALUES (50) ON CONFLICT DO NOTHING;
"""


def run_pg_migrations(database_url: str) -> list[int]:
    """Run all pending PostgreSQL migrations. Returns list of versions applied."""
    from weeklyamp.db.postgres import get_pg_connection
    conn = get_pg_connection(database_url)
    current = get_current_version(conn)
    applied: list[int] = []

    for version in sorted(PG_MIGRATIONS.keys()):
        if version > current:
            conn.executescript(PG_MIGRATIONS[version])
            applied.append(version)

    conn.close()
    return applied


# ---------------------------------------------------------------------------
# Column drift repair
# ---------------------------------------------------------------------------
#
# schema_pg.sql both creates tables and stamps schema_version rows. On a
# database whose tables already exist, `CREATE TABLE IF NOT EXISTS` is a no-op
# — so a column added to the schema file is never added to the live table —
# yet the version stamp still lands. run_pg_migrations() then sees the version
# as already applied and skips the ALTER that would have added the column, so
# the drift is permanent and survives every restart.
#
# Re-deriving every ADD COLUMN from the migrations and applying the missing
# ones on boot closes that gap for good, including for future migrations.

_ADD_COLUMN_RE = re.compile(
    r"ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s+([^;]+);",
    re.IGNORECASE,
)


def _extract_add_column_repairs() -> dict[tuple[str, str], str]:
    """Map (table, column) -> idempotent PostgreSQL ADD COLUMN statement.

    Derived from the migration SQL itself so that any future ADD COLUMN
    migration is covered automatically, with no second list to maintain.
    PG_MIGRATIONS is read last so a PostgreSQL-specific definition wins over
    the SQLite one for the same column.
    """
    repairs: dict[tuple[str, str], str] = {}
    for source in (MIGRATIONS, PG_MIGRATIONS):
        for sql in source.values():
            if not isinstance(sql, str):
                continue
            for table, column, definition in _ADD_COLUMN_RE.findall(sql):
                definition = " ".join(definition.split())
                repairs[(table.lower(), column.lower())] = (
                    f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition}"
                )
    return repairs


PG_COLUMN_REPAIRS: dict[tuple[str, str], str] = _extract_add_column_repairs()


def find_missing_pg_columns(conn) -> list[tuple[str, str]]:
    """Return (table, column) pairs that migrations define but the DB lacks.

    Tables absent from the database are skipped rather than reported — a
    missing table is a different failure, and ALTERing it would just error.
    """
    rows = conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = 'public'"
    ).fetchall()
    existing_cols = {(r["table_name"].lower(), r["column_name"].lower()) for r in rows}
    existing_tables = {table for table, _ in existing_cols}

    return [
        key for key in PG_COLUMN_REPAIRS
        if key[0] in existing_tables and key not in existing_cols
    ]


_CREATE_TABLE_RE = re.compile(r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+(\w+)\s*\(.*?\n\s*\);", re.IGNORECASE | re.DOTALL)
_INDEX_RE = re.compile(r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+IF\s+NOT\s+EXISTS\s+\w+\s+ON\s+(\w+)[^;]*;", re.IGNORECASE)


def run_pg_table_repairs(database_url: str) -> list[str]:
    """Create any table the migrations define but the database lacks.

    schema_pg.sql stamps its versions on a brand-new database too, so the
    migrations that would have made these tables never run there. Databases
    that grew through the migrations already have them, and this does nothing.
    """
    from weeklyamp.db.postgres import get_pg_connection

    conn = get_pg_connection(database_url, use_pool=False)
    made: list[str] = []
    try:
        have = {r["tablename"].lower() for r in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()}
        sources = [sql for _, sql in sorted(PG_MIGRATIONS.items()) if isinstance(sql, str)]
        for sql in sources:
            for m in _CREATE_TABLE_RE.finditer(sql):
                if m[1].lower() not in have and not m[1].lower().endswith("_new"):      # _new tables are steps inside one migration
                    conn.executescript(m[0])
                    have.add(m[1].lower())
                    made.append(m[1].lower())
        for sql in sources:
            for m in _INDEX_RE.finditer(sql):
                if m[1].lower() in made:
                    conn.executescript(m[0])
    finally:
        conn.close()
    if made:
        logger.warning("Created %d table(s) the schema file leaves out: %s", len(made), ", ".join(made))
    return made


def run_pg_column_repairs(database_url: str) -> list[tuple[str, str]]:
    """Add any columns that migrations define but the live schema is missing.

    Returns the (table, column) pairs actually added. Each statement runs on
    its own so one failure cannot abort the rest — in PostgreSQL a failed
    statement poisons the surrounding transaction.
    """
    from weeklyamp.db.postgres import get_pg_connection

    conn = get_pg_connection(database_url, use_pool=False)
    repaired: list[tuple[str, str]] = []
    try:
        missing = find_missing_pg_columns(conn)
        if not missing:
            return []

        raw = conn.raw
        old_autocommit = raw.autocommit
        if not old_autocommit:
            raw.commit()
        raw.autocommit = True
        try:
            for key in missing:
                statement = PG_COLUMN_REPAIRS[key]
                try:
                    cur = raw.cursor()
                    cur.execute(statement)
                    cur.close()
                    repaired.append(key)
                except Exception:
                    logger.exception("Column repair failed: %s", statement)
        finally:
            raw.autocommit = old_autocommit
    finally:
        conn.close()

    if repaired:
        # A warning, not info: reaching here means the schema had drifted.
        logger.warning(
            "Schema drift repaired — added %d missing column(s): %s",
            len(repaired),
            ", ".join(f"{t}.{c}" for t, c in repaired),
        )
    return repaired


def run_sqlite_column_repairs(db_path: str) -> list[tuple[str, str]]:
    """SQLite twin of :func:`run_pg_column_repairs`.

    schema.sql has the same drift as schema_pg.sql: it stamps versions whose
    ADD COLUMN statements it never carries (e.g. the v42 franchise fields on
    licensees, the v41 payment fields on event_registrations), so a fresh
    SQLite database skipped those migrations and lacked the columns. Add
    whatever the migrations define but the database lacks.
    """
    conn = get_connection(db_path)
    added: list[tuple[str, str]] = []
    try:
        tables = {r["name"].lower() for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
        for (table, column), stmt in PG_COLUMN_REPAIRS.items():
            if table not in tables:
                continue
            cols = {r["name"].lower() for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if column in cols:
                continue
            conn.execute(re.sub(r"ADD COLUMN IF NOT EXISTS", "ADD COLUMN", stmt, flags=re.IGNORECASE))
            added.append((table, column))
        conn.commit()
    finally:
        conn.close()
    if added:
        logger.warning("SQLite schema drift repaired — added %d missing column(s): %s",
                       len(added), ", ".join(f"{t}.{c}" for t, c in added))
    return added
