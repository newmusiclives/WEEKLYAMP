"""Review routes — approve, reject, edit drafts.

Approval goes through the accuracy guardrails (content/factcheck.py): a
section whose fact-check failed, was never run, or is out of date because
the text changed can't be approved. Each card shows the claim report, and
lets the reviewer re-check, remove unverified claims, or confirm a flagged
claim by saying how they verified it.
"""

from __future__ import annotations

from fastapi import APIRouter, Form
from fastapi.responses import HTMLResponse

from weeklyamp.content import factcheck as fc
from weeklyamp.web.deps import get_config, get_repo, render

router = APIRouter()

# Only the owner reaches /review (team members are limited to the AMP), so a
# sign-off from here is recorded as the owner's.
SIGNED_OFF_BY = "Paul (admin)"


def _card(repo, issue, section_slug: str, message: str = "", level: str = "") -> str:
    draft = repo.get_latest_draft(issue["id"], section_slug)
    section = repo.get_section(section_slug)
    return render("partials/review_card.html", draft=draft, section=section,
                  fc=fc.report_for_draft(repo, draft), fc_message=message, fc_level=level)


@router.get("/", response_class=HTMLResponse)
async def review_page():
    repo = get_repo()
    issue = repo.get_current_issue()
    sections = repo.get_active_sections()
    drafts = repo.get_drafts_for_issue(issue["id"]) if issue else []
    draft_map = {d["section_slug"]: d for d in drafts}
    fc_map = {slug: fc.report_for_draft(repo, d) for slug, d in draft_map.items()}

    return render("review.html",
        issue=issue,
        sections=sections,
        draft_map=draft_map,
        fc_map=fc_map,
    )


@router.post("/approve/{section_slug}", response_class=HTMLResponse)
async def approve(section_slug: str):
    repo = get_repo()
    cfg = get_config()
    issue = repo.get_current_issue()
    draft = repo.get_latest_draft(issue["id"], section_slug)
    if draft:
        reasons = fc.draft_gate(repo, draft) if fc.enforcing(cfg) else []
        if reasons:
            return _card(repo, issue, section_slug,
                         "Can't approve yet: " + "; ".join(reasons[:5]), "error")
        repo.update_draft_status(draft["id"], "approved")
    return _card(repo, issue, section_slug)


@router.post("/reject/{section_slug}", response_class=HTMLResponse)
async def reject(section_slug: str, notes: str = Form("")):
    repo = get_repo()
    issue = repo.get_current_issue()
    draft = repo.get_latest_draft(issue["id"], section_slug)
    if draft:
        repo.update_draft_status(draft["id"], "rejected", notes)
    return _card(repo, issue, section_slug)


@router.post("/save/{section_slug}", response_class=HTMLResponse)
async def save_edit(section_slug: str, content: str = Form(...)):
    repo = get_repo()
    issue = repo.get_current_issue()
    draft = repo.get_latest_draft(issue["id"], section_slug)
    if draft:
        repo.update_draft_content(draft["id"], content)
        fc.run_factcheck(repo, get_config(), draft["id"], trigger="edit")
    return _card(repo, issue, section_slug)


@router.post("/recheck/{section_slug}", response_class=HTMLResponse)
async def recheck(section_slug: str):
    repo = get_repo()
    issue = repo.get_current_issue()
    draft = repo.get_latest_draft(issue["id"], section_slug)
    if not draft:
        return _card(repo, issue, section_slug)
    out = fc.run_factcheck(repo, get_config(), draft["id"], trigger="recheck")
    msg = ("Checked: every claim is supported." if out.status == "passed"
           else f"Checked: {len(out.blockers)} claim(s) need attention.")
    return _card(repo, issue, section_slug, msg, "success" if out.status == "passed" else "error")


@router.post("/remove-unverified/{section_slug}", response_class=HTMLResponse)
async def remove_unverified(section_slug: str):
    repo = get_repo()
    issue = repo.get_current_issue()
    draft = repo.get_latest_draft(issue["id"], section_slug)
    if not draft:
        return _card(repo, issue, section_slug)
    try:
        out = fc.remove_unverified(repo, get_config(), draft["id"])
    except Exception as exc:
        return _card(repo, issue, section_slug, f"Couldn't remove them: {exc}", "error")
    msg = ("Removed. The section now passes, and the removed claims will be listed in "
           "\"What we couldn't verify\"." if out.status == "passed"
           else f"Removed and re-checked; {len(out.blockers)} claim(s) still need attention.")
    return _card(repo, issue, section_slug, msg, "success" if out.status == "passed" else "error")


@router.post("/confirm-claim/{section_slug}/{claim_id}", response_class=HTMLResponse)
async def confirm_claim(section_slug: str, claim_id: int, note: str = Form("")):
    repo = get_repo()
    issue = repo.get_current_issue()
    try:
        fc.resolve_claim(repo, claim_id, by=SIGNED_OFF_BY, note=note)
    except ValueError as exc:
        return _card(repo, issue, section_slug, str(exc), "error")
    return _card(repo, issue, section_slug, "Confirmed and recorded.", "success")
