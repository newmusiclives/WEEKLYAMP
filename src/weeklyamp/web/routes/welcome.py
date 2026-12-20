"""Welcome sequence admin routes."""

from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from weeklyamp.web.deps import get_config, get_repo, render

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def welcome_page(request: Request):
    repo = get_repo()
    config = get_config()
    from weeklyamp.content.welcome_sequence import WelcomeManager

    mgr = WelcomeManager(repo, config.welcome_sequence)
    steps = mgr.get_steps()
    editions = repo.get_editions()
    return HTMLResponse(
        render(
            "welcome_sequence.html",
            steps=steps,
            editions=editions,
            config=config,
            **_words_ctx(request, steps),
        )
    )


def _words_ctx(request: Request, steps: list[dict]) -> dict:
    """The ready-written welcome words, shown while ``welcome_words`` is on."""
    from weeklyamp.core.feature_flags import FeatureFlag, enabled
    if not enabled(FeatureFlag.WELCOME_WORDS):
        return {"words": []}
    from weeklyamp.content.welcome_words import steps as word_steps
    from weeklyamp.network.editions import EDITIONS
    have = {(s.get("edition_slug"), s.get("subject")) for s in steps}
    words = [{**w, "edition_name": EDITIONS[w["edition_slug"]].name, "loaded": (w["edition_slug"], w["subject"]) in have} for w in word_steps()]
    return {"words": words, "csrf_token": request.cookies.get("_csrf", ""), "words_msg": request.query_params.get("msg", "")}


@router.post("/load-words")
async def load_words():
    """Add the ready-written steps that aren't there yet. Nothing is replaced or removed."""
    from weeklyamp.core.feature_flags import FeatureFlag, enabled
    if not enabled(FeatureFlag.WELCOME_WORDS):
        raise HTTPException(status_code=404)
    from weeklyamp.content.welcome_words import load
    added = load(get_repo())
    return RedirectResponse(f"/admin/welcome-sequence/?msg={added}+steps+added", status_code=303)


@router.post("/create", response_class=HTMLResponse)
async def create_step(
    request: Request,
    edition_slug: str = Form(""),
    step_number: int = Form(...),
    delay_hours: int = Form(...),
    subject: str = Form(...),
    html_content: str = Form(""),
):
    repo = get_repo()
    config = get_config()
    from weeklyamp.content.welcome_sequence import WelcomeManager

    mgr = WelcomeManager(repo, config.welcome_sequence)
    mgr.create_step(
        edition_slug=edition_slug,
        step_number=step_number,
        delay_hours=delay_hours,
        subject=subject,
        html_content=html_content,
    )
    return HTMLResponse(
        '<div class="alert alert-success">Welcome step created.</div>'
    )


@router.post("/{step_id}/delete", response_class=HTMLResponse)
async def delete_step(step_id: int, request: Request):
    repo = get_repo()
    conn = repo._conn()
    conn.execute(
        "UPDATE welcome_sequence_steps SET is_active = 0 WHERE id = ?", (step_id,)
    )
    conn.commit()
    conn.close()
    return HTMLResponse(
        '<div class="alert alert-success">Step removed.</div>'
    )


@router.post("/{step_id}/edit", response_class=HTMLResponse)
async def edit_step(
    step_id: int,
    request: Request,
    subject: str = Form(""),
    html_content: str = Form(""),
    delay_hours: int = Form(0),
    edition_slug: str = Form(""),
):
    """Edit an existing welcome sequence step."""
    repo = get_repo()
    conn = repo._conn()
    updates = []
    params = []
    if subject:
        updates.append("subject = ?")
        params.append(subject)
    if html_content:
        updates.append("html_content = ?")
        params.append(html_content)
    if delay_hours > 0:
        updates.append("delay_hours = ?")
        params.append(delay_hours)
    if edition_slug:
        updates.append("edition_slug = ?")
        params.append(edition_slug)
    if updates:
        params.append(step_id)
        conn.execute(
            f"UPDATE welcome_sequence_steps SET {', '.join(updates)} WHERE id = ?",
            params,
        )
        conn.commit()
    conn.close()
    return HTMLResponse('<div class="alert alert-success">Step updated.</div>')


@router.get("/edition/{edition_slug}", response_class=HTMLResponse)
async def edition_welcome(edition_slug: str, request: Request):
    """View/edit welcome sequence for a specific edition."""
    repo = get_repo()
    config = get_config()
    from weeklyamp.content.welcome_sequence import WelcomeManager
    mgr = WelcomeManager(repo, config.welcome_sequence)
    all_steps = mgr.get_steps()
    edition_steps = [s for s in all_steps if s.get("edition_slug") == edition_slug or not s.get("edition_slug")]
    editions = repo.get_editions()
    return HTMLResponse(render("welcome_sequence.html",
        steps=edition_steps, editions=editions, config=config,
        current_edition=edition_slug))
