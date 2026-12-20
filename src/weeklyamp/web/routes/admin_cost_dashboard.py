"""Admin cost dashboard — per-edition LLM + infra + delivery cost.

Thin wrapper around :mod:`weeklyamp.core.cost_model` so the dashboard
and the Revenue Dashboard's P&L view share a single source of truth
for pricing and computation.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from weeklyamp.core.cost_model import (
    blended_per_1k,
    issues_per_month,
    per_edition_costs,
    pricing,
    sections_per_issue,
)
from weeklyamp.web.deps import get_config, get_repo, render
from weeklyamp.web.security import is_authenticated

router = APIRouter()


def _require_admin(request: Request) -> Response | None:
    if not is_authenticated(request):
        return RedirectResponse("/login", status_code=302)
    return None


@router.get("/cost-dashboard", response_class=HTMLResponse)
async def cost_dashboard(request: Request) -> Response:
    redirect = _require_admin(request)
    if redirect is not None:
        return redirect

    config = get_config()
    repo = get_repo()
    rows = per_edition_costs(repo, config)
    from weeklyamp.core.feature_flags import FeatureFlag, enabled
    budget_on = enabled(FeatureFlag.AI_BUDGET, repo=repo)
    budget = None
    if budget_on:
        from weeklyamp.delivery import safety
        budget = {"amount": safety.ai_budget(repo), "issues": safety.issue_costs(repo, config), "ghl": safety.ghl_costs(repo)}
    return HTMLResponse(render(
        "admin_cost_dashboard.html",
        budget_on=budget_on,
        budget=budget,
        csrf_token=request.cookies.get("_csrf", ""),
        msg=request.query_params.get("msg", ""),
        err=request.query_params.get("err", ""),
        rows=rows,
        pricing=pricing(),
        blended_rate=blended_per_1k(config),
        sections_per_issue=sections_per_issue(config),
        write_model=config.ai.model,
        review_model=(getattr(config.ai, "review_model", "") or config.ai.model),
        issues_per_month=issues_per_month(config),
        window_days=30,
    ))
