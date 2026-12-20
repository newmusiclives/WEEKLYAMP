"""The Safety page (/admin/safety): test list, alert recipients, alerts sent,
growth pauses and overrides; plus the buttons the Publish page and a network
issue's page use to run checks, override them and send to the test list.

Owner only, like the rest of /admin. Each action 404s while its flag is off,
and the page itself 404s while every safety flag is off.
"""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from weeklyamp.core.feature_flags import FLAG_METADATA, FeatureFlag as F, enabled
from weeklyamp.delivery import safety
from weeklyamp.web.deps import get_config, get_repo, render
from weeklyamp.web.security import get_actor

router = APIRouter()


def _need(flag: str) -> None:
    if not enabled(flag):
        raise HTTPException(status_code=404)


def _back(path: str, msg: str = "", err: str = "") -> RedirectResponse:
    # Only our own admin pages, so the form can't send anyone elsewhere.
    if not path.startswith(("/admin/", "/publish")) or "//" in path or "\\" in path:
        path = "/admin/safety"
    q = urlencode({k: v for k, v in (("msg", msg), ("err", err)) if v})
    return RedirectResponse(path + (("&" if "?" in path else "?") + q if q else ""), status_code=303)


def _who(request: Request) -> str:
    actor = get_actor(request)
    return getattr(actor, "email", "") or getattr(actor, "name", "") or "admin"


def _target(form) -> tuple[str, int]:
    kind = str(form.get("kind") or "")
    ref = str(form.get("ref") or "")
    if kind not in ("issue", "network") or not ref.isdigit():
        raise HTTPException(status_code=400)
    return kind, int(ref)


@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def safety_page(request: Request):
    repo = get_repo()
    if not safety.any_on(repo):
        raise HTTPException(status_code=404)
    from weeklyamp.network.editions import EDITIONS
    from datetime import datetime, timezone
    on = {f: enabled(f, repo=repo) for f in safety.FLAGS}
    rates = safety.complaint_rates(repo, datetime.now(timezone.utc)) if on[F.COMPLAINT_PAUSE] else {}
    return HTMLResponse(render(
        "admin_safety.html",
        csrf_token=request.cookies.get("_csrf", ""),
        msg=request.query_params.get("msg", ""), err=request.query_params.get("err", ""),
        on=on, flag_names={f: FLAG_METADATA[f][0] for f in safety.FLAGS},
        s=safety.get_settings(repo), alerts=safety.recent_alerts(repo), overrides=safety.overrides(repo),
        pauses=safety.active_pauses(repo), past_pauses=safety._rows(repo, "SELECT * FROM growth_pauses WHERE cleared_at != '' ORDER BY id DESC LIMIT 10"),
        editions=EDITIONS, rates=rates, config=get_config(),
    ))


@router.post("/settings")
async def save(request: Request):
    repo = get_repo()
    if not safety.any_on(repo):
        raise HTTPException(status_code=404)
    form = await request.form()
    allowed = ("test_list", "alert_emails", "alert_phones", "complaint_rate", "complaint_min", "spike_factor", "spike_min", "late_minutes", "ai_budget")
    problems = safety.save_settings(repo, {k: str(form.get(k)) for k in allowed if k in form})
    back = str(form.get("back") or "/admin/safety")
    return _back(back, "" if problems else "Saved.", " ".join(problems))


@router.post("/check")
async def run_check(request: Request):
    _need(F.SEND_CHECKS)
    repo, config, form = get_repo(), get_config(), await request.form()
    kind, ref = _target(form)
    back = str(form.get("back") or "/admin/safety")
    if kind == "issue":
        row = safety.check_old_issue(repo, config, ref)
        if not row:
            return _back(back, err="Assemble the issue first.")
    else:
        from weeklyamp.network.editions import one
        issue = one(repo, "SELECT * FROM network_issues WHERE id = ?", (ref,))
        if not issue:
            raise HTTPException(status_code=404)
        row = safety.check_network_issue(repo, config, issue)
    if row["passed"]:
        return _back(back, "Every check passed.")
    return _back(back, err="Some checks failed. See the list below.")


@router.post("/override")
async def override(request: Request):
    _need(F.SEND_CHECKS)
    repo, form = get_repo(), await request.form()
    kind, ref = _target(form)
    back = str(form.get("back") or "/admin/safety")
    why_not = safety.override(repo, kind, ref, _who(request), str(form.get("reason") or ""))
    return _back(back, "" if why_not else "Overridden. The reason is kept on the Safety page.", why_not)


@router.post("/test")
async def send_test(request: Request):
    _need(F.SEND_CHECKS)
    repo, config, form = get_repo(), get_config(), await request.form()
    kind, ref = _target(form)
    back = str(form.get("back") or "/admin/safety")
    sent, failed, problem = safety.send_tests(repo, config, kind, ref)
    if problem:
        return _back(back, err=problem)
    msg = f"Test sent to {len(sent)} address{'es' if len(sent) != 1 else ''}." if sent else ""
    return _back(back, msg, ("Didn't send to: " + "; ".join(failed)) if failed else "")


@router.post("/pause")
async def pause(request: Request):
    _need(F.COMPLAINT_PAUSE)
    repo, form = get_repo(), await request.form()
    from weeklyamp.network.editions import EDITIONS
    if form.get("do") == "clear":
        pid = str(form.get("pause_id") or "")
        why_not = safety.clear_pause(repo, int(pid) if pid.isdigit() else 0, _who(request), str(form.get("note") or ""))
        return _back("/admin/safety", "" if why_not else "Cleared. Its growth channels are back on.", why_not)
    edition = str(form.get("edition") or "")
    if edition not in EDITIONS:
        return _back("/admin/safety", err="Choose an edition.")
    reason = str(form.get("reason") or "").strip() or "Paused by hand."
    safety.pause_edition(repo, edition, reason, by=_who(request))
    return _back("/admin/safety", f"{EDITIONS[edition].name}: growth channels paused.")
