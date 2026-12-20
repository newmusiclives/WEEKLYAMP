"""Background task scheduler using APScheduler.

All jobs are disabled by default. The scheduler only starts when
WEEKLYAMP_WORKERS_ENABLED=true is set in environment.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)


def _load_config():
    """The app config, for jobs that need it. Five jobs called this name
    while it was never defined, so they raised NameError on every run."""
    from weeklyamp.core.config import load_config
    return load_config()

_scheduler = None


def _research_fetch():
    """Fetch content from all configured RSS/scrape sources."""
    try:
        from weeklyamp.web.deps import get_repo
        from weeklyamp.research.sources import fetch_all_sources
        repo = get_repo()
        results = fetch_all_sources(repo)
        logger.info("research_fetch completed: %s", results)
    except Exception:
        logger.exception("research_fetch failed")


def _welcome_queue():
    """Process pending welcome sequence sends."""
    try:
        from weeklyamp.web.deps import get_config, get_repo
        from weeklyamp.content.welcome_sequence import WelcomeManager
        cfg = get_config()
        if not cfg.welcome_sequence.enabled:
            return
        repo = get_repo()
        mgr = WelcomeManager(repo, cfg.welcome_sequence, cfg.email)
        pending = mgr.process_welcome_queue()
        if pending:
            logger.info("welcome_queue: %d sends pending", len(pending))
    except Exception:
        logger.exception("welcome_queue failed")


def _scheduled_sends():
    """Process pending scheduled newsletter sends."""
    try:
        from weeklyamp.web.deps import get_config, get_repo
        from weeklyamp.delivery.scheduler import SendScheduler
        cfg = get_config()
        if not cfg.scheduler.enabled:
            return
        repo = get_repo()
        sched = SendScheduler(repo, cfg.scheduler, cfg.email, app_config=cfg)
        sched.process_pending()
    except Exception:
        logger.exception("scheduled_sends failed")


def _reengagement_check():
    """Check for and suppress long-inactive subscribers."""
    try:
        from weeklyamp.web.deps import get_config, get_repo
        from weeklyamp.content.reengagement import ReengagementManager
        cfg = get_config()
        if not cfg.reengagement.enabled:
            return
        repo = get_repo()
        mgr = ReengagementManager(repo, cfg.reengagement)
        count = mgr.auto_suppress_inactive()
        if count:
            logger.info("reengagement_check: suppressed %d subscribers", count)
    except Exception:
        logger.exception("reengagement_check failed")


def _daily_action_draft():
    """Hourly tick: build the upcoming TrueFans Single Daily Action.

    Runs every hour but only does work in the configured ``draft_hour``,
    so the send time can be changed from config at runtime without
    restarting the scheduler to re-register a cron trigger.

    Drafts ``draft_days_ahead`` days forward so a human has time to
    approve before the send job looks for an approved row.
    """
    try:
        from datetime import date, timedelta
        from weeklyamp.web.deps import get_config, get_repo
        cfg = get_config()
        da = cfg.daily_action
        from weeklyamp.content.daily_action import is_on
        if not is_on(get_repo(), cfg):
            return

        from datetime import datetime
        if datetime.now().hour != da.draft_hour:
            return

        from weeklyamp.content.daily_action import build_daily_action, should_send_on
        repo = get_repo()
        built = 0
        for offset in range(0, max(1, da.draft_days_ahead) + 1):
            target = date.today() + timedelta(days=offset)
            if not should_send_on(target, da):
                continue
            if build_daily_action(repo, cfg, target):
                built += 1
        logger.info("daily_action_draft: %d action(s) ready", built)
    except Exception:
        logger.exception("daily_action_draft failed")


def _amp_auto_draft():
    """Hourly tick: on ``amp.draft_weekday`` at ``draft_hour``, start
    writing the next AMP issue so it's waiting at /admin/amp.

    Only drafts. Sending stays a human click (DISPATCH or Beehiiv).
    """
    try:
        from datetime import datetime
        from weeklyamp.web.deps import get_config, get_repo
        cfg = get_config()
        from weeklyamp.core.feature_flags import FeatureFlag, enabled
        if not enabled(FeatureFlag.AMP_MAGAZINE, repo=get_repo()):
            return
        a = cfg.amp
        now = datetime.now()
        days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        today = days[now.weekday()]
        from weeklyamp.content import amp_magazine as amp
        # (kind, on, draft day, draft hour). Special editions need nothing
        # here: a magazine issue whose send date falls in a special's week
        # is planned as that special automatically ("special": "auto").
        for kind, on, day, hour in (
            ("magazine", a.auto_draft, a.draft_weekday, a.draft_hour),
            ("saturday", a.saturday.auto_draft, a.saturday.draft_weekday, a.saturday.draft_hour),
        ):
            if not on or today != day.lower() or now.hour != hour:
                continue
            repo = get_repo()
            target = amp.next_send_date(cfg, now.date(), kind)
            if amp.get_issue_for_date(repo, target):
                continue
            issue = amp.create_issue(repo, target, kind=kind, config=cfg)
            amp.start_generation(repo, cfg, issue["id"])
            logger.info("amp_auto_draft: started %s issue #%s for %s", kind, issue["issue_number"], target)
    except Exception:
        logger.exception("amp_auto_draft failed")


def _daily_action_send():
    """Every ten minutes: send to readers whose own morning it is."""
    try:
        from weeklyamp.web.deps import get_config, get_repo
        from weeklyamp.content.daily_action import is_on, send_due
        cfg = get_config()
        repo = get_repo()
        if not is_on(repo, cfg):
            return
        result = send_due(repo, cfg)
        if result.get("skipped"):
            logger.warning("daily_action_send: skipped — %s", result["skipped"])
        if result.get("sent") or result.get("failed"):
            logger.info(
                "daily_action_send: sent=%s failed=%s",
                result.get("sent", 0), result.get("failed", 0),
            )
    except Exception:
        logger.exception("daily_action_send failed")


def _network(job: str):
    """The DISPATCH network: 'send' every ten minutes, 'daily' once a day."""
    try:
        from weeklyamp.network import sending
        from weeklyamp.web.deps import get_config, get_repo
        repo, cfg = get_repo(), get_config()
        if job == "daily":
            logger.info("network daily: %s", sending.daily(repo, cfg))
            from weeklyamp.network import report_mail
            reported = report_mail.run_scheduled(repo, cfg)        # nothing unless network_reports is on
            if reported:
                logger.info("network reports: %s", reported)
            return
        sending.welcome(repo, cfg)
        result = sending.run_due(repo, cfg)
        if result["sent"] or result["failed"]:
            logger.info("network sends: %s", result)
    except Exception:
        logger.exception("network %s job failed", job)


def _safety_monitor():
    """Every fifteen minutes: late sends, spikes, the complaint pause and the
    AI budget. Each part does nothing while its flag is off."""
    try:
        from weeklyamp.delivery import safety
        from weeklyamp.web.deps import get_config, get_repo
        repo = get_repo()
        if not safety.any_on(repo):
            return
        result = safety.monitor(repo, get_config())
        if any(result.values()):
            logger.info("safety monitor: %s", result)
    except Exception:
        logger.exception("safety monitor failed")


def _marketing_prospect_scan():
    """Weekly: AI identifies new sponsor prospects."""
    try:
        from weeklyamp.web.deps import get_config, get_repo
        cfg = get_config()
        if not cfg.agents.default_autonomy == "autonomous":
            return  # Only run if fully autonomous
        repo = get_repo()
        from weeklyamp.agents.marketing import MarketingAgent
        agent_row = repo.get_agent_by_type("marketing")
        if not agent_row:
            return
        agent = MarketingAgent(repo, cfg, agent_row["id"])
        task_id = repo.create_agent_task(agent_row["id"], "identify_prospects")
        agent.execute(task_id)
        logger.info("marketing_prospect_scan completed")
    except Exception:
        logger.exception("marketing_prospect_scan failed")


def _marketing_outreach():
    """Daily: Draft outreach for new prospects."""
    try:
        from weeklyamp.web.deps import get_config, get_repo
        cfg = get_config()
        if not cfg.agents.default_autonomy == "autonomous":
            return
        repo = get_repo()
        from weeklyamp.agents.marketing import MarketingAgent
        agent_row = repo.get_agent_by_type("marketing")
        if not agent_row:
            return
        agent = MarketingAgent(repo, cfg, agent_row["id"])
        task_id = repo.create_agent_task(agent_row["id"], "draft_outreach_batch")
        agent.execute(task_id)
        logger.info("marketing_outreach completed")
    except Exception:
        logger.exception("marketing_outreach failed")


def _marketing_social():
    """Daily: Draft social posts for latest issues."""
    try:
        from weeklyamp.web.deps import get_config, get_repo
        cfg = get_config()
        if not cfg.agents.default_autonomy == "autonomous":
            return
        repo = get_repo()
        from weeklyamp.agents.marketing import MarketingAgent
        agent_row = repo.get_agent_by_type("marketing")
        if not agent_row:
            return
        agent = MarketingAgent(repo, cfg, agent_row["id"])
        task_id = repo.create_agent_task(agent_row["id"], "draft_social_batch")
        agent.execute(task_id)
        logger.info("marketing_social completed")
    except Exception:
        logger.exception("marketing_social failed")


def _marketing_retention():
    """Daily: Check for at-risk subscribers and queue win-backs."""
    try:
        from weeklyamp.web.deps import get_config, get_repo
        cfg = get_config()
        if not cfg.agents.default_autonomy == "autonomous":
            return
        repo = get_repo()
        from weeklyamp.agents.marketing import MarketingAgent
        agent_row = repo.get_agent_by_type("marketing")
        if not agent_row:
            return
        agent = MarketingAgent(repo, cfg, agent_row["id"])
        task_id = repo.create_agent_task(agent_row["id"], "identify_at_risk")
        agent.execute(task_id)
        # If at-risk found, draft win-backs
        task_id2 = repo.create_agent_task(agent_row["id"], "draft_winback_batch")
        agent.execute(task_id2)
        logger.info("marketing_retention completed")
    except Exception:
        logger.exception("marketing_retention failed")


def _marketing_weekly_report():
    """Weekly: Generate marketing performance report."""
    try:
        from weeklyamp.web.deps import get_config, get_repo
        cfg = get_config()
        if not cfg.agents.default_autonomy == "autonomous":
            return
        repo = get_repo()
        from weeklyamp.agents.marketing import MarketingAgent
        agent_row = repo.get_agent_by_type("marketing")
        if not agent_row:
            return
        agent = MarketingAgent(repo, cfg, agent_row["id"])
        task_id = repo.create_agent_task(agent_row["id"], "weekly_marketing_report")
        agent.execute(task_id)
        logger.info("marketing_weekly_report completed")
    except Exception:
        logger.exception("marketing_weekly_report failed")


def start_scheduler():
    """Initialize and start the background scheduler.

    Returns the scheduler instance, or None if disabled.
    Only starts when WEEKLYAMP_WORKERS_ENABLED=true.
    """
    global _scheduler

    if os.environ.get("WEEKLYAMP_WORKERS_ENABLED", "false").lower() != "true":
        logger.info("Background workers disabled (set WEEKLYAMP_WORKERS_ENABLED=true to enable)")
        return None

    try:
        from apscheduler.schedulers.background import BackgroundScheduler
    except ImportError:
        logger.warning("apscheduler not installed — background workers unavailable")
        return None

    _scheduler = BackgroundScheduler()
    _scheduler.add_job(_research_fetch, "interval", hours=6, id="research_fetch", name="Fetch RSS/scrape sources")
    _scheduler.add_job(_welcome_queue, "interval", minutes=30, id="welcome_queue", name="Process welcome sequence")
    _scheduler.add_job(_scheduled_sends, "interval", seconds=60, id="scheduled_sends", name="Process scheduled sends")
    _scheduler.add_job(_reengagement_check, "cron", hour=3, id="reengagement_check", name="Re-engagement check")

    # TrueFans Single Daily Action — drafting ticks hourly and no-ops outside
    # draft_hour; sending ticks often because every time zone has its own morning.
    _scheduler.add_job(_daily_action_draft, "cron", minute=5, id="daily_action_draft", name="Draft daily action")
    _scheduler.add_job(_daily_action_send, "cron", minute="*/10", id="daily_action_send", name="Send daily action")
    _scheduler.add_job(_amp_auto_draft, "cron", minute=10, id="amp_auto_draft", name="Draft next AMP issue")

    # The DISPATCH network. Both do nothing until their feature flags are on.
    _scheduler.add_job(_network, "cron", minute="*/10", args=["send"], id="network_send", name="Send network issues and letters")
    _scheduler.add_job(_network, "cron", hour=9, args=["daily"], id="network_daily", name="Venue feeds, quiet readers, unsigned issues")

    # Running it safely: alerts, the complaint pause, the AI budget. Off until their flags are on.
    _scheduler.add_job(_safety_monitor, "cron", minute="*/15", id="safety_monitor", name="Safety alerts and complaint pause")

    # Marketing automation (only runs when agents.default_autonomy == "autonomous")
    _scheduler.add_job(_marketing_prospect_scan, "cron", day_of_week="mon", hour=9, id="marketing_prospect_scan", name="AI prospect identification")
    _scheduler.add_job(_marketing_outreach, "cron", hour=10, id="marketing_outreach", name="AI sponsor outreach drafts")
    _scheduler.add_job(_marketing_social, "cron", hour=11, id="marketing_social", name="AI social post drafts")
    _scheduler.add_job(_marketing_retention, "cron", hour=14, id="marketing_retention", name="AI retention check")
    _scheduler.add_job(_marketing_weekly_report, "cron", day_of_week="fri", hour=16, id="marketing_weekly_report", name="Weekly marketing report")

    # Billing automation
    _scheduler.add_job(_billing_dunning, "cron", hour=6, id="billing_dunning", name="Billing dunning check")
    _scheduler.add_job(_billing_invoice_generation, "cron", day=1, hour=2, id="billing_invoices", name="Monthly invoice generation")

    # Spotify release scanning
    _scheduler.add_job(_spotify_release_scan, "cron", hour=8, id="spotify_releases", name="Spotify release scan")

    # Audio/TTS generation (runs after scheduled sends to generate audio for published issues)
    _scheduler.add_job(_audio_generation, "cron", hour=12, id="audio_generation", name="Audio newsletter generation")

    # Ad marketplace daily auction
    _scheduler.add_job(_ad_auction, "cron", hour=5, id="ad_auction", name="Daily ad marketplace auction")

    _scheduler.start()
    logger.info("Background scheduler started with %d jobs", len(_scheduler.get_jobs()))
    return _scheduler


def _billing_dunning():
    """Check for past-due subscriptions and progress dunning state."""
    try:
        config = _load_config()
        if not config.paid_tiers.enabled or not config.paid_tiers.dunning_enabled:
            return
        from weeklyamp.db.repository import Repository
        repo = Repository(config.db_path)
        past_due = repo.get_past_due_subscriptions()
        from datetime import datetime, timedelta
        grace_days = config.paid_tiers.dunning_grace_days
        for billing in past_due:
            state = billing.get("dunning_state", "")
            started = billing.get("dunning_started_at")
            if not started:
                repo.update_dunning_state(billing["payment_subscription_id"], "grace")
                continue
            try:
                start_dt = datetime.fromisoformat(started)
            except (ValueError, TypeError):
                continue
            days_elapsed = (datetime.utcnow() - start_dt).days
            if state == "grace" and days_elapsed >= grace_days:
                repo.update_dunning_state(billing["payment_subscription_id"], "retry_1")
            elif state == "retry_1" and days_elapsed >= grace_days * 2:
                repo.update_dunning_state(billing["payment_subscription_id"], "retry_2")
            elif state == "retry_2" and days_elapsed >= grace_days * 3:
                repo.update_dunning_state(billing["payment_subscription_id"], "retry_3")
            elif state == "retry_3" and days_elapsed >= grace_days * 4:
                repo.update_billing_status(billing["payment_subscription_id"], "cancelled")
                repo.update_dunning_state(billing["payment_subscription_id"], "cancelled")
        logger.info("Dunning check complete: %d past-due subscriptions", len(past_due))
    except Exception:
        logger.exception("Billing dunning job failed")


def _billing_invoice_generation():
    """Monthly: Generate invoices for all licensees and artist newsletters,
    then email each freshly-generated invoice to the entity it belongs to.
    """
    try:
        config = _load_config()
        from weeklyamp.billing.invoices import InvoiceManager
        from weeklyamp.db.repository import Repository
        repo = Repository(
            db_path=config.db_path,
            database_url=config.database_url,
            backend=config.db_backend,
        )
        mgr = InvoiceManager(repo, config)
        lic_ids = mgr.generate_all_licensee_invoices()
        art_ids = mgr.generate_all_artist_newsletter_invoices()
        logger.info(
            "Invoice generation: %d licensee, %d artist newsletter",
            len(lic_ids), len(art_ids),
        )

        # Email each fresh invoice. Failures are logged per-invoice and
        # don't stop the loop — we'd rather send 9/10 than fail closed.
        sent = 0
        for inv_id in lic_ids + art_ids:
            try:
                if mgr.send_invoice_email(inv_id, config.email):
                    sent += 1
            except Exception:
                logger.exception("Failed to email invoice %s", inv_id)
        logger.info("Invoice delivery: %d/%d emailed", sent, len(lic_ids) + len(art_ids))
    except Exception:
        logger.exception("Invoice generation job failed")


def _spotify_release_scan():
    """Daily: Scan for new releases from artists in profiles."""
    try:
        config = _load_config()
        if not config.spotify.enabled:
            return
        from weeklyamp.content.spotify import SpotifyClient
        from weeklyamp.db.repository import Repository
        repo = Repository(config.db_path)
        client = SpotifyClient(config.spotify)
        conn = repo._conn()
        artists = conn.execute(
            "SELECT id, spotify_id FROM artist_profiles WHERE spotify_id != '' AND is_active = 1"
        ).fetchall()
        conn.close()
        synced = 0
        for artist in artists:
            try:
                client.sync_releases(repo, artist["spotify_id"])
                synced += 1
            except Exception:
                continue
        logger.info("Spotify release scan: checked %d artists, synced %d", len(artists), synced)
    except Exception:
        logger.exception("Spotify release scan job failed")


def _audio_generation():
    """Generate audio/TTS versions of published issues."""
    try:
        config = _load_config()
        if not config.audio.enabled:
            return
        from weeklyamp.content.audio import generate_audio_for_issue
        from weeklyamp.db.repository import Repository
        repo = Repository(config.db_path)
        conn = repo._conn()
        issues = conn.execute(
            "SELECT ai.issue_id, ai.html_content FROM assembled_issues ai "
            "JOIN issues i ON i.id = ai.issue_id "
            "WHERE i.status = 'published' AND ai.audio_url = '' "
            "ORDER BY ai.id DESC LIMIT 3"
        ).fetchall()
        conn.close()
        for issue in issues:
            try:
                generate_audio_for_issue(repo, config, issue["issue_id"])
            except Exception:
                logger.exception("Audio generation failed for issue %s", issue["issue_id"])
        logger.info("Audio generation: processed %d issues", len(issues))
    except Exception:
        logger.exception("Audio generation job failed")


def _ad_auction():
    """Daily: Run ad marketplace auction for tomorrow's sponsor slots."""
    try:
        config = _load_config()
        if not config.sponsor_portal.enabled:
            return
        from weeklyamp.billing.ad_marketplace import AdMarketplace
        from weeklyamp.db.repository import Repository
        repo = Repository(config.db_path)
        marketplace = AdMarketplace(repo, config)
        results = marketplace.run_daily_auction()
        logger.info("Ad auction: %d winners", len(results.get("winners", [])))
    except Exception:
        logger.exception("Ad auction job failed")


def stop_scheduler():
    """Gracefully stop the background scheduler."""
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        logger.info("Background scheduler stopped")
        _scheduler = None
