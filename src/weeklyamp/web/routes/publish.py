"""Publish routes — assemble, preview, push via GoHighLevel."""

from __future__ import annotations

from weeklyamp.content import factcheck as _fc

from weeklyamp.delivery.templates import for_web
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from weeklyamp.content.assembly import assemble_newsletter
from weeklyamp.delivery.ghl import GHLClient
from weeklyamp.delivery.smtp_sender import SMTPSender
from weeklyamp.web.deps import get_config, get_repo, render

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def publish_page(request: Request):
    cfg = get_config()
    repo = get_repo()
    issue = repo.get_current_issue()
    assembled = repo.get_assembled(issue["id"]) if issue else None
    has_ghl = bool(cfg.ghl.api_key and cfg.ghl.location_id)
    has_email = bool(cfg.email.enabled and cfg.email.smtp_host) or bool(
        cfg.ghl.send_email and has_ghl and cfg.ghl.from_email and cfg.ghl.user_id)

    drafts = repo.get_drafts_for_issue(issue["id"]) if issue else []
    approved = sum(1 for d in drafts if d["status"] in ("approved", "revised"))

    # Use edition-scoped section count if applicable
    edition_slug = issue.get("edition_slug", "") if issue else ""
    edition = None
    if edition_slug:
        edition = repo.get_edition_by_slug(edition_slug)
        edition_sections = repo.get_edition_sections(edition_slug)
        total = len(edition_sections)
    else:
        total = len(repo.get_active_sections())

    from weeklyamp.core.feature_flags import FeatureFlag as _F, enabled as _on
    checks_on = _on(_F.SEND_CHECKS, repo=repo)
    checks = None
    if checks_on and issue:
        from weeklyamp.delivery import safety
        checks = safety.latest(repo, "issue", issue["id"])
    return render("publish.html",
        msg=request.query_params.get("msg", ""),
        err=request.query_params.get("err", ""),
        csrf_token=request.cookies.get("_csrf", ""),
        checks_on=checks_on,
        checks=checks,
        issue=issue,
        assembled=assembled,
        has_ghl=has_ghl,
        has_email=has_email,
        approved=approved,
        total=total,
        config=cfg,
        edition=edition,
    )


@router.post("/assemble", response_class=HTMLResponse)
async def assemble(preheader_text: str = Form("")):
    cfg = get_config()
    repo = get_repo()
    issue = repo.get_current_issue()
    if not issue:
        return render("partials/alert.html", message="No current issue.", level="error")

    reasons = _fc.issue_gate(repo, issue["id"], cfg)
    if reasons:
        return render("partials/alert.html",
            message="Can't assemble: these sections haven't passed their fact-check. "
                    + " | ".join(reasons[:12]) + " — fix them on the Review page.",
            level="error")

    try:
        html, plain = assemble_newsletter(repo, issue["id"], cfg, preheader_text=preheader_text)
        repo.save_assembled(issue["id"], html, plain, preheader_text=preheader_text)
        repo.update_issue_status(issue["id"], "assembled")
        return render("partials/assemble_result.html",
            success=True, html_len=len(html), plain_len=len(plain))
    except Exception as exc:
        return render("partials/alert.html", message=f"Assembly failed: {exc}", level="error")


@router.get("/preview", response_class=HTMLResponse)
async def preview():
    repo = get_repo()
    issue = repo.get_current_issue()
    if not issue:
        return HTMLResponse("<p>No current issue.</p>")
    assembled = repo.get_assembled(issue["id"])
    if not assembled:
        return HTMLResponse("<p>Not yet assembled.</p>")
    return HTMLResponse(for_web(assembled["html_content"]))


def _push_via_ghl(cfg, repo, issue, assembled):
    """Send through GHL's email service to the edition's tag in the sub-account."""
    from weeklyamp.delivery.ghl_email import ghl_send_ready, send_issue_via_ghl

    missing = ghl_send_ready(cfg.ghl)
    if missing:
        return render("partials/alert.html",
            message="GHL sending is on but not configured. Set " + ", ".join(missing)
                    + " in the server environment.", level="error")
    edition_slug = issue.get("edition_slug", "") or ""
    ed = repo.get_edition_by_slug(edition_slug) if edition_slug else None
    ed_name = (ed or {}).get("name", "")
    subject = (f"{cfg.newsletter.name} — {ed_name} #{issue['issue_number']}" if ed_name
               else f"{cfg.newsletter.name} #{issue['issue_number']}")
    try:
        result = send_issue_via_ghl(
            cfg,
            name=f"DISPATCH {ed_name or 'Issue'} #{issue['issue_number']}",
            subject=subject,
            html=assembled["html_content"],
            edition_slug=edition_slug,
            preview_text=assembled.get("preheader_text", "") or "",
        )
    except Exception as exc:
        from weeklyamp.delivery import safety
        safety.record_old_send(repo, cfg, path="publish", issue_id=issue["id"], edition=edition_slug,
                               result={"sent": 0, "failed": 0, "errors": [str(exc)]}, provider="ghl")
        return render("partials/alert.html", message=f"GHL send failed: {exc}", level="error")
    from weeklyamp.delivery import safety
    if safety.any_on(repo):
        # GHL sends a campaign to a tag, so the count is the edition's active readers.
        safety.record_old_send(repo, cfg, path="publish", issue_id=issue["id"], edition=edition_slug, provider="ghl",
                               result={"sent": repo.get_subscriber_count([edition_slug] if edition_slug else None), "failed": 0})
    repo.update_assembled_ghl(assembled["id"], f"ghl-{result['campaign_id']}")
    repo.update_issue_status(issue["id"], "published")
    return render("partials/alert.html",
        message=f"Sent through GoHighLevel to contacts tagged {', '.join(result['tags'])} "
                f"(campaign {result['campaign_id']}). Delivery stats are in GHL under Marketing → Emails.",
        level="success")


@router.post("/push", response_class=HTMLResponse)
async def push():
    """Send assembled newsletter via SMTP to edition subscribers."""
    cfg = get_config()
    repo = get_repo()
    issue = repo.get_current_issue()
    assembled = repo.get_assembled(issue["id"]) if issue else None

    if not assembled:
        return render("partials/alert.html", message="Not assembled yet.", level="error")

    # Hard stop + pre-send re-check: today's date, freshly fetched sources.
    if _fc.enforcing(cfg):
        reasons = _fc.issue_gate(repo, issue["id"], cfg) + _fc.presend_recheck(
            repo, cfg, issue["id"], refetch=cfg.factcheck.presend_refetch)
        if reasons:
            return render("partials/alert.html",
                message="Not sent: the pre-send fact-check found problems. "
                        + " | ".join(reasons[:12]) + " — fix them on the Review page, then re-assemble.",
                level="error")

    # Safety checks (send_checks flag): links, images, unsubscribe link,
    # sponsor copy and claims. A failure stops the send unless overridden.
    from weeklyamp.delivery import safety
    held = safety.gate_old_issue(repo, cfg, issue["id"])
    if held:
        return render("partials/alert.html",
            message="Not sent: the safety checks failed. " + " | ".join(held[:8])
                    + " — fix them and re-assemble, or override on this page with a reason.",
            level="error")

    if cfg.ghl.send_email:
        return _push_via_ghl(cfg, repo, issue, assembled)

    if not cfg.email.enabled or not cfg.email.smtp_host:
        return render("partials/alert.html",
            message="Email not configured. Set WEEKLYAMP_EMAIL_ENABLED=true and SMTP settings in .env",
            level="error")

    # Build subject line
    edition_slug = issue.get("edition_slug", "") if issue else ""
    if edition_slug:
        ed = repo.get_edition_by_slug(edition_slug)
        ed_name = ed.get("name", "") if ed else ""
        subject = f"{cfg.newsletter.name} — {ed_name} #{issue['issue_number']}"
    else:
        subject = f"{cfg.newsletter.name} #{issue['issue_number']}"

    # Recipients: the issue's own edition. Sending every active subscriber
    # every edition's issue was a bug; issues with no edition still go to all.
    recipients = (repo.get_subscribers_for_edition(edition_slug) if edition_slug
                  else repo.get_subscribers("active"))

    # Pre-send checklist — block on hard violations, surface warnings.
    from weeklyamp.delivery.preflight import run_preflight
    preflight = run_preflight(
        subject=subject,
        html_body=assembled["html_content"],
        plain_text=assembled.get("plain_text", "") or "",
        recipients=recipients,
    )
    if preflight["blockers"]:
        msg = "Preflight check failed: " + "; ".join(preflight["blockers"])
        return render("partials/alert.html", message=msg, level="error")
    if preflight["warnings"]:
        # Log warnings but don't block — send proceeds.
        import logging as _log
        _log.getLogger(__name__).info(
            "preflight warnings on issue %s: %s",
            issue.get("id"),
            "; ".join(preflight["warnings"]),
        )

    # Per-subscriber section ranking is opt-in via the genre engine
    # config flag. When on, build a personalizer that re-assembles each
    # recipient's HTML with their preferred section order. When off,
    # send_bulk uses the static assembled HTML and skips the per-call
    # work entirely.
    personalizer = None
    preheader = assembled.get("preheader_text", "") or ""
    if getattr(cfg, "genre_preferences", None) and cfg.genre_preferences.weight_sections_by_genre:
        def _personalize(recipient: dict) -> tuple[str, str]:
            sub_id = recipient.get("id")
            if not sub_id:
                return "", ""
            try:
                return assemble_newsletter(repo, issue["id"], cfg, subscriber_id=sub_id, preheader_text=preheader)
            except Exception:
                # Personalizer never raises out of send_bulk — return
                # empty so the bulk fallback HTML is used.
                return "", ""
        personalizer = _personalize

    sender = SMTPSender(cfg.email)
    try:
        result = sender.send_bulk(
            recipients=recipients,
            subject=subject,
            html_body=assembled["html_content"],
            plain_text=assembled.get("plain_text", ""),
            site_domain=cfg.site_domain,
            personalize=personalizer,
        )
        safety.record_old_send(repo, cfg, path="publish", issue_id=issue["id"], edition=edition_slug,
                               result=result, provider="smtp")
        repo.update_assembled_ghl(assembled["id"], f"smtp-{issue['id']}")
        if result["sent"] > 0:
            repo.update_issue_status(issue["id"], "published")
        msg = f"Sent to {result['sent']} subscribers"
        if result["failed"]:
            msg += f" ({result['failed']} failed)"
        return render("partials/alert.html", message=msg, level="success")
    except Exception as exc:
        safety.record_old_send(repo, cfg, path="publish", issue_id=issue["id"], edition=edition_slug,
                               result={"sent": 0, "failed": 0, "errors": [str(exc)]}, provider="smtp")
        return render("partials/alert.html", message=f"Send failed: {exc}", level="error")


@router.post("/test-send", response_class=HTMLResponse)
async def test_send(test_to: str = Form("")):
    """Send the assembled issue to one address only. Nothing is marked published.

    With GHL sending on (GHL_SEND_EMAIL=true), it goes through GoHighLevel to the
    address typed on the page; otherwise through SMTP, to that address or, when
    blank, to the SMTP from address."""
    cfg = get_config()
    repo = get_repo()
    issue = repo.get_current_issue()
    assembled = repo.get_assembled(issue["id"]) if issue else None

    if not assembled:
        return render("partials/alert.html", message="Not assembled yet.", level="error")

    edition_slug = issue.get("edition_slug", "") if issue else ""
    if edition_slug:
        ed = repo.get_edition_by_slug(edition_slug)
        ed_name = ed.get("name", "") if ed else ""
        subject = f"[TEST] {cfg.newsletter.name} — {ed_name} #{issue['issue_number']}"
    else:
        subject = f"[TEST] {cfg.newsletter.name} #{issue['issue_number']}"

    to = (test_to or "").strip()
    if to and ("@" not in to or " " in to or len(to) > 254):
        return render("partials/alert.html", message="That doesn't look like an email address.", level="error")

    if cfg.ghl.send_email:
        from weeklyamp.delivery import safety
        missing = safety._ghl_ready_for_email(cfg)
        if missing:
            return render("partials/alert.html",
                message="GHL sending is on but not configured. Set " + ", ".join(missing)
                        + " in the server environment.", level="error")
        if not to:
            return render("partials/alert.html",
                message="Type the address to send the test to.", level="error")
        try:
            safety._ghl_message(cfg, email=to, subject=subject, html=assembled["html_content"])
        except Exception as exc:
            return render("partials/alert.html", message=f"GHL test send failed: {exc}", level="error")
        return render("partials/alert.html",
            message=f"Test email sent to {to} through GoHighLevel. Nothing was marked published.",
            level="success")

    if not cfg.email.enabled or not cfg.email.from_address:
        return render("partials/alert.html", message="Email not configured.", level="error")
    to = to or cfg.email.from_address
    sender = SMTPSender(cfg.email)
    success = sender.send_single(
        to_email=to,
        subject=subject,
        html_body=assembled["html_content"],
        plain_text=assembled.get("plain_text", ""),
    )
    if success:
        return render("partials/alert.html",
            message=f"Test email sent to {to}", level="success")
    return render("partials/alert.html", message="Test send failed — check SMTP settings", level="error")


@router.post("/autopilot", response_class=HTMLResponse)
async def autopilot(request: Request, edition_slug: str = Form("fan")):
    """One-click autopilot: fetch research → generate drafts → assemble."""
    repo = get_repo()
    config = get_config()
    results = []

    # Step 1: Fetch research
    try:
        from weeklyamp.research.sources import fetch_all_sources
        fetched = fetch_all_sources(repo)
        results.append(f"Research: fetched content from sources")
    except Exception as e:
        results.append(f"Research: {e}")

    # Step 2: Auto-generate drafts for sections with research content
    try:
        from weeklyamp.content.auto_draft import auto_draft_from_research
        # Get or create current issue
        issue = repo.get_latest_issue()
        if issue:
            issue_id = issue["id"]
            from weeklyamp.content.sections import get_draftable_section_slugs
            slugs = get_draftable_section_slugs(
                repo, config, edition_slug=issue.get("edition_slug", "") or ""
            )
            drafted = 0
            for slug in slugs:
                try:
                    draft_id = auto_draft_from_research(repo, config, issue_id, slug)
                    if draft_id:
                        drafted += 1
                except Exception:
                    pass
            results.append(f"Drafts: generated {drafted} drafts")
        else:
            results.append("Drafts: no issue found — create one first")
    except Exception as e:
        results.append(f"Drafts: {e}")

    html = '<div class="card" style="margin-top:12px"><h4>Autopilot Results</h4><ul>'
    for r in results:
        html += f'<li>{r}</li>'
    html += '</ul><p style="margin-top:12px"><a href="/drafts/" class="btn btn-primary">Review Drafts</a></p></div>'
    return HTMLResponse(html)


@router.get("/spam-check/{issue_id}", response_class=HTMLResponse)
async def spam_check(issue_id: int, request: Request):
    repo = get_repo()
    assembled = repo.get_assembled(issue_id)
    if not assembled:
        return HTMLResponse('<div class="alert alert-warning">Issue not assembled yet.</div>')
    from weeklyamp.content.spam_check import check_spam_score
    result = check_spam_score(assembled.get("html_content", ""), assembled.get("subject", ""))

    color = "#10b981" if result["score"] <= 25 else "#f59e0b" if result["score"] <= 50 else "#ef4444"
    html = f'<div class="card" style="margin-top:1rem">'
    html += f'<h4>Spam Score: <span style="color:{color};font-size:24px;">{result["score"]}/100</span> — {result["rating"]}</h4>'
    html += f'<p>Words: {result["word_count"]} | Links: {result["link_count"]} | Images: {result["image_count"]}</p>'
    if result["issues"]:
        html += '<h5>Issues</h5><ul>'
        for issue in result["issues"]:
            html += f'<li style="color:#ef4444;">{issue}</li>'
        html += '</ul>'
    html += '<h5>Recommendations</h5><ul>'
    for rec in result["recommendations"]:
        html += f'<li>{rec}</li>'
    html += '</ul></div>'
    return HTMLResponse(html)


@router.post("/generate-audio", response_class=HTMLResponse)
async def generate_audio(request: Request, issue_id: int = Form(...)):
    repo = get_repo()
    config = get_config()
    from weeklyamp.content.audio import generate_audio_newsletter
    audio_id = generate_audio_newsletter(repo, config, issue_id)
    if audio_id:
        return HTMLResponse(f'<div class="alert alert-success">Audio generated successfully! <a href="/audio/{issue_id}">Listen</a></div>')
    return HTMLResponse('<div class="alert alert-warning">Audio generation failed. Check that audio is enabled and the issue is assembled.</div>')
