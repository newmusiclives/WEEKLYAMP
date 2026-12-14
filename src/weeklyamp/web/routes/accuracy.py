"""Accuracy page (/admin/accuracy): how the fact-check guardrails are doing,
and the corrections log. Owner only (team members never reach /admin/*
outside the AMP).

The number that matters is corrections: errors that got past every check
and reached readers. Each one is logged here, run in the next issue, and
tells us which check to tighten.
"""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from weeklyamp.content import factcheck as fc
from weeklyamp.web.deps import get_config, get_repo, render

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def accuracy_page(request: Request):
    repo = get_repo()
    return render("admin_accuracy.html",
                  csrf_token=request.cookies.get("_csrf", ""),
                  stats=fc.accuracy_stats(repo),
                  corrections=fc.list_corrections(repo),
                  config=get_config())


@router.post("/corrections")
async def add_correction(
    issue_id: str = Form(""),
    section_slug: str = Form(""),
    what_was_wrong: str = Form(...),
    correction: str = Form(...),
    reported_by: str = Form(""),
    caught_by: str = Form("reader"),
):
    repo = get_repo()
    fc.log_correction(
        repo,
        issue_id=int(issue_id) if issue_id.strip().isdigit() else None,
        section_slug=section_slug.strip()[:100],
        what_was_wrong=what_was_wrong.strip()[:2000],
        correction=correction.strip()[:2000],
        reported_by=reported_by.strip()[:200],
        caught_by=caught_by if caught_by in ("reader", "team", "source") else "reader",
    )
    return RedirectResponse("/admin/accuracy/", status_code=303)
