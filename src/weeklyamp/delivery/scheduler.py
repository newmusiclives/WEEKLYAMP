"""Scheduled newsletter publishing — queue, check, and execute timed sends."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from weeklyamp.core.models import EmailConfig, SchedulerConfig
from weeklyamp.db.repository import Repository

logger = logging.getLogger(__name__)


class SendScheduler:
    """Manages the ``scheduled_sends`` queue for time-delayed publishing.

    Sends are inserted with a ``scheduled_at`` timestamp.  The
    ``process_pending`` method picks up all due sends and dispatches them
    via :class:`~weeklyamp.delivery.smtp_sender.SMTPSender`.

    All operations are gated behind ``scheduler_config.enabled``.  When
    disabled, scheduling methods log a warning and return early.

    ``scheduled_at`` comes from the admin form's datetime-local box, so it is
    a wall-clock time with no zone. It is read in
    ``scheduler_config.default_timezone`` and compared in Python: comparing
    the stored text with SQLite's CURRENT_TIMESTAMP never matched on the day
    itself ('T' sorts after ' '), and mixed local time with UTC.
    """

    def __init__(
        self,
        repo: Repository,
        scheduler_config: SchedulerConfig,
        email_config: EmailConfig,
        site_domain: str = "",
        app_config=None,
    ) -> None:
        self.repo = repo
        self.scheduler_config = scheduler_config
        self.email_config = email_config
        self.site_domain = site_domain or (getattr(app_config, "site_domain", "") if app_config is not None else "")
        self.app_config = app_config

    # ------------------------------------------------------------------
    # Queue management
    # ------------------------------------------------------------------

    def schedule_send(
        self,
        issue_id: int,
        edition_slug: str,
        subject: str,
        scheduled_at: str,
    ) -> Optional[int]:
        """Insert a new scheduled send into the queue.

        Args:
            issue_id: The issue to send.
            edition_slug: Target edition (e.g. ``"fan"``).
            subject: Email subject line.
            scheduled_at: ISO-8601 datetime string for when to send.

        Returns:
            The inserted row ID, or ``None`` if the scheduler is disabled.
        """
        if not self.scheduler_config.enabled:
            logger.warning("Scheduler is disabled — send not queued")
            return None

        conn = self.repo._conn()
        try:
            cur = conn.execute(
                """INSERT INTO scheduled_sends
                   (issue_id, edition_slug, subject, scheduled_at, status)
                   VALUES (?, ?, ?, ?, 'pending')""",
                (issue_id, edition_slug, subject, scheduled_at),
            )
            conn.commit()
            row_id = cur.lastrowid
            logger.info(
                "Scheduled send queued: id=%s issue=%s at=%s",
                row_id, issue_id, scheduled_at,
            )
            return row_id
        except Exception:
            logger.exception("Failed to queue scheduled send for issue %s", issue_id)
            conn.rollback()
            return None
        finally:
            conn.close()

    def cancel_send(self, scheduled_id: int) -> bool:
        """Mark a scheduled send as cancelled.

        Returns:
            ``True`` if the send was cancelled, ``False`` if it was not
            found or already processed.
        """
        conn = self.repo._conn()
        try:
            conn.execute(
                "UPDATE scheduled_sends SET status = 'cancelled' WHERE id = ? AND status = 'pending'",
                (scheduled_id,),
            )
            conn.commit()
            row = conn.execute(
                "SELECT status FROM scheduled_sends WHERE id = ?", (scheduled_id,),
            ).fetchone()
            cancelled = row is not None and row["status"] == "cancelled"
            if cancelled:
                logger.info("Scheduled send %s cancelled", scheduled_id)
            return cancelled
        except Exception:
            logger.exception("Failed to cancel scheduled send %s", scheduled_id)
            conn.rollback()
            return False
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------

    def due_at(self, value) -> Optional[datetime]:
        """When a row is due, in UTC. Accepts the form's text or a database datetime."""
        if value is None or value == "":
            return None
        if isinstance(value, datetime):
            when = value
        else:
            text = str(value).strip().replace("Z", "+00:00")
            try:
                when = datetime.fromisoformat(text)
            except ValueError:
                try:
                    when = datetime.fromisoformat(text[:19])
                except ValueError:
                    logger.warning("Scheduled send has an unreadable time: %r", value)
                    return None
        if when.tzinfo is None:
            try:
                from zoneinfo import ZoneInfo
                when = when.replace(tzinfo=ZoneInfo(self.scheduler_config.default_timezone or "UTC"))
            except Exception:
                when = when.replace(tzinfo=timezone.utc)
        return when.astimezone(timezone.utc)

    def get_pending_sends(self, now: Optional[datetime] = None) -> list[dict]:
        """Return all pending sends whose ``scheduled_at`` is in the past."""
        now = now or datetime.now(timezone.utc)
        conn = self.repo._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM scheduled_sends WHERE status = 'pending' ORDER BY scheduled_at",
            ).fetchall()
        finally:
            conn.close()
        due = []
        for r in rows:
            when = self.due_at(r["scheduled_at"])
            if when is not None and when <= now:
                due.append(dict(r))
        return due

    def get_upcoming_sends(self, limit: int = 10) -> list[dict]:
        """Return the next *limit* scheduled sends (pending, future or past)."""
        conn = self.repo._conn()
        try:
            rows = conn.execute(
                """SELECT * FROM scheduled_sends
                   WHERE status = 'pending'
                   ORDER BY scheduled_at
                   LIMIT ?""",
                (limit,),
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Processing
    # ------------------------------------------------------------------

    def _claim(self, send_id: int) -> bool:
        """Move a row from pending to processing. False if another run got it first."""
        conn = self.repo._conn()
        try:
            cur = conn.execute(
                "UPDATE scheduled_sends SET status = 'processing' WHERE id = ? AND status = 'pending'",
                (send_id,),
            )
            conn.commit()
            return (cur.rowcount or 0) > 0
        finally:
            conn.close()

    def _finish(self, send_id: int, status: str, error: str = "") -> None:
        conn = self.repo._conn()
        try:
            if status == "sent":
                conn.execute(
                    "UPDATE scheduled_sends SET status = 'sent', sent_at = CURRENT_TIMESTAMP, error_message = ? WHERE id = ?",
                    (error[:1000], send_id),
                )
            else:
                conn.execute(
                    "UPDATE scheduled_sends SET status = ?, error_message = ? WHERE id = ?",
                    (status, error[:1000], send_id),
                )
            conn.commit()
        finally:
            conn.close()

    def _blockers(self, issue_id: int, subject: str, assembled: dict, recipients: list[dict]) -> list[str]:
        """The same stops the Publish button has: the fact-check hard stop,
        the preflight blockers, and (when switched on) the safety checks."""
        from weeklyamp.content import factcheck as fc
        from weeklyamp.delivery.preflight import run_preflight
        reasons: list[str] = []
        fact = fc.issue_gate(self.repo, issue_id, self.app_config)
        if fact:
            reasons.append("the fact-check found problems: " + " | ".join(fact[:6]))
        pre = run_preflight(subject=subject, html_body=assembled.get("html_content", "") or "",
                            plain_text=assembled.get("plain_text", "") or "", recipients=recipients)
        reasons += pre["blockers"]
        if self.app_config is not None:
            from weeklyamp.delivery import safety
            reasons += safety.gate_old_issue(self.repo, self.app_config, issue_id)
        return reasons

    def process_pending(self, now: Optional[datetime] = None) -> list[int]:
        """Check for due sends and execute them.

        For each due send:
        1. Claim it (pending -> processing), so two runs never send it twice.
        2. Retrieve the assembled HTML for the issue.
        3. Get subscriber list for the edition.
        4. Stop if the fact-check, preflight or safety checks say no.
        5. Send via :class:`SMTPSender`, with working unsubscribe links.
        6. Mark ``'sent'`` if anyone got it, otherwise ``'failed'`` with the reason.

        Returns:
            List of processed scheduled-send IDs.
        """
        if not self.scheduler_config.enabled:
            return []

        pending = self.get_pending_sends(now)
        if not pending:
            return []

        # Lazy import to avoid circular dependencies
        from weeklyamp.delivery.smtp_sender import SMTPSender

        sender = SMTPSender(self.email_config)
        processed: list[int] = []

        for send in pending:
            send_id = send["id"]
            issue_id = send["issue_id"]
            edition_slug = send.get("edition_slug", "") or ""
            subject = send.get("subject", "") or ""

            if not self._claim(send_id):
                continue

            try:
                assembled = self.repo.get_assembled(issue_id)
                if not assembled:
                    raise ValueError(f"No assembled content for issue {issue_id}")

                if edition_slug:
                    recipients = self.repo.get_subscribers_for_edition(edition_slug)
                else:
                    recipients = self.repo.get_subscribers("active")

                blockers = self._blockers(issue_id, subject, assembled, recipients)
                if blockers:
                    raise ValueError("Not sent: " + "; ".join(blockers))

                result = sender.send_bulk(
                    recipients=recipients,
                    subject=subject,
                    html_body=assembled.get("html_content", "") or "",
                    plain_text=assembled.get("plain_text", "") or "",
                    site_domain=self.site_domain,
                )
                summary = f"sent {result['sent']}, failed {result['failed']}"
                if result["sent"] > 0:
                    self._finish(send_id, "sent", summary if result["failed"] else "")
                    self.repo.update_issue_status(issue_id, "published")
                else:
                    errors = "; ".join(result.get("errors", [])[:3])
                    self._finish(send_id, "failed", f"Nobody received it ({summary}). {errors}".strip())
                logger.info("Scheduled send %s complete: %s", send_id, summary)
                self._report(send_id, issue_id, edition_slug, result)

            except Exception as exc:
                logger.exception("Scheduled send %s failed", send_id)
                self._finish(send_id, "failed", str(exc))
                self._report(send_id, issue_id, edition_slug, {"sent": 0, "failed": 0, "errors": [str(exc)]})

            processed.append(send_id)

        logger.info("Processed %d scheduled sends", len(processed))
        return processed

    def _report(self, send_id: int, issue_id: int, edition_slug: str, result: dict) -> None:
        """Tell the safety module (alerts and the send log); never let it break a send."""
        if self.app_config is None:
            return
        try:
            from weeklyamp.delivery import safety
            safety.record_old_send(self.repo, self.app_config, path="scheduled", issue_id=issue_id,
                                   edition=edition_slug, result=result, provider="smtp")
        except Exception:
            logger.exception("Safety report failed for scheduled send %s", send_id)
