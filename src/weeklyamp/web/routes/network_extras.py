"""Report emails, reuse outputs and free guides (docs/BUILD.md growth, reuse and analytics).

- /admin/network/report-mail: preview and "send now" for every report (``network_reports``)
- /admin/network/reuse: video scripts, quote cards, RADIO, BACKSTORY, collections, the book (``reuse_outputs``)
- /admin/free-guides and /resources/guide/<key>: one free guide per edition (``free_guides``)

Each 404s while its flag is off.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from weeklyamp.content import free_guides as fg
from weeklyamp.core.feature_flags import FeatureFlag as F, enabled, require_feature
from weeklyamp.network import report_mail as rm, reuse
from weeklyamp.network.editions import EDITIONS, one, rows
from weeklyamp.web.deps import get_config, get_repo, render
from weeklyamp.web.routes.network_admin import go, page
from weeklyamp.web.security import get_actor

reports_router = APIRouter(dependencies=[Depends(require_feature(F.NETWORK_REPORTS))])
reuse_router = APIRouter(dependencies=[Depends(require_feature(F.REUSE_OUTPUTS))])
guides_admin = APIRouter(dependencies=[Depends(require_feature(F.FREE_GUIDES))])
guides_public = APIRouter(dependencies=[Depends(require_feature(F.FREE_GUIDES))])


def _who(request: Request) -> str:
    actor = get_actor(request)
    return (actor.name if actor and actor.is_member else "") or "Owner"


# ---- report emails ----

@reports_router.get("/report-mail", response_class=HTMLResponse)
async def report_mail_page(request: Request):
    repo, config = get_repo(), get_config()
    from weeklyamp.network import sending
    week, wsince, wuntil = rm.last_week()
    month, msince, muntil = rm.last_month()
    return page(request, "report_mail", week=week, week_label=rm._label(wsince, wuntil), month=month, month_label=rm._label(msince, muntil),
                sponsors=rm.sponsor_groups(repo, wsince, wuntil), letters=rm.owner_letters(repo), health=rm.health_targets(repo),
                log=rm.recent_log(repo), missing=sending.adapter_missing(config, repo))


@reports_router.get("/report-mail/preview/{kind}", response_class=HTMLResponse)
async def report_mail_preview(kind: str, ref: str):
    made = rm.build(get_repo(), get_config(), kind, ref)
    if not made:
        raise HTTPException(404)
    return HTMLResponse(made[2]["html"])


@reports_router.post("/report-mail/send")
async def report_mail_send(request: Request):
    form = await request.form()
    kind, ref = str(form.get("kind") or ""), str(form.get("ref") or "")
    if kind not in rm.KINDS:
        return go("/admin/network/report-mail", err="Unknown report.")
    status = rm.send_one(get_repo(), get_config(), kind, ref, sent_by=_who(request))
    words = {"sent": ("Sent.", ""), "not_sent": ("", "Email isn't set up, so it didn't send. The log below says what's missing."),
             "no_address": ("", "There's no email address on file for this one."), "failed": ("", "The email service refused it. The log says why."),
             "missing": ("", "Nothing to report on there.")}[status]
    return go("/admin/network/report-mail", *words)


# ---- reuse ----

def _reuse_ctx(repo) -> dict:
    today = date.today()
    q = f"{today.year}-Q{(today.month - 1) // 3 + 1}"
    return {"issues": rows(repo, "SELECT * FROM network_issues ORDER BY issue_date DESC, id DESC LIMIT 30"),
            "outputs": reuse.recent(repo), "okays": reuse.okays(repo), "kinds": reuse.KINDS, "quarter": q, "year": today.year,
            "covers": reuse.COVERS, "ai": reuse.ai_ready(), "podcast_on": enabled(F.BACKSTORY_PODCAST, repo=repo)}


@reuse_router.get("/reuse", response_class=HTMLResponse)
async def reuse_page(request: Request):
    repo, q = get_repo(), request.query_params
    ctx = _reuse_ctx(repo)
    picker = {}
    if q.get("quarter") and (bounds := reuse.quarter_bounds(q["quarter"])):
        picker = {"kind": "collection", "period": q["quarter"], "stories": reuse.evergreen_in(repo, *bounds)}
    elif q.get("year", "").isdigit():
        y = int(q["year"])
        stories = reuse.stories_in_year(repo, y)
        for s in stories:
            s["missing"] = reuse.missing_okays(repo, s, "books")
        picker = {"kind": "book", "period": str(y), "stories": stories}
    return page(request, "reuse", picker=picker, **ctx)


@reuse_router.post("/reuse/issue/{issue_id}")
async def reuse_issue(issue_id: int):
    repo = get_repo()
    issue = one(repo, "SELECT * FROM network_issues WHERE id = ?", (issue_id,))
    if not issue:
        raise HTTPException(404)
    made = reuse.make_issue_pack(repo, get_config(), issue, podcast=enabled(F.BACKSTORY_PODCAST, repo=repo))
    if not made:
        return go("/admin/network/reuse", err="That issue has no lead story or featured artist to work from yet.")
    return go("/admin/network/reuse", f"{len(made)} drafts made. Read each one before using it.")


@reuse_router.post("/reuse/collection")
async def reuse_collection(request: Request):
    repo, form = get_repo(), await request.form()
    kind = "book" if form.get("kind") == "book" else "collection"
    ids = [int(x) for x in form.getlist("item_ids") if str(x).isdigit()]
    new, why = reuse.build_collection(repo, get_config(), kind=kind, period=str(form.get("period") or "")[:20],
                                      title=str(form.get("title") or "")[:160], item_ids=ids, refetch=not form.get("no_fetch"))
    if not new:
        return go("/admin/network/reuse", err=why)
    return go(f"/admin/network/reuse/{new}", "Made, and every story checked again. Read what the check found.")


@reuse_router.post("/reuse/okay")
async def reuse_okay(request: Request):
    form = await request.form()
    if form.get("revoke"):
        reuse.revoke_okay(get_repo(), int(form["revoke"]) if str(form["revoke"]).isdigit() else 0)
        return go("/admin/network/reuse", "Withdrawn. Their features come out of any book not yet approved.")
    new, why = reuse.record_okay(get_repo(), artist_name=str(form.get("artist_name") or ""), covers=str(form.get("covers") or ""),
                                 given_by=str(form.get("given_by") or ""), how=str(form.get("how") or ""), recorded_by=_who(request))
    return go("/admin/network/reuse", "Recorded." if new else "", why)


@reuse_router.get("/reuse/{output_id}", response_class=HTMLResponse)
async def reuse_output(request: Request, output_id: int):
    repo = get_repo()
    o = reuse.get(repo, output_id)
    if not o:
        raise HTTPException(404)
    item = reuse.get_item(repo, o["item_id"]) if o["item_id"] else None
    stories = reuse.collection_stories(repo, o) if o["kind"] in ("collection", "book") else []
    choices = [q["quote"] for q in reuse.quotes(item)] if item and o["kind"] == "quote_card" else []
    return page(request, "reuse_output", o=o, item=item, stories=stories, choices=choices, kinds=reuse.KINDS,
                story_text=reuse.story_text, guides_on=enabled(F.FREE_GUIDES, repo=repo))


@reuse_router.get("/reuse/{output_id}/card.svg")
async def reuse_card(output_id: int):
    o = reuse.get(get_repo(), output_id)
    if not o or o["kind"] != "quote_card":
        raise HTTPException(404)
    return Response(reuse.card_svg(o), media_type="image/svg+xml",
                    headers={"Content-Disposition": f"inline; filename=dispatch-quote-{output_id}.svg"})


@reuse_router.get("/reuse/{output_id}/print", response_class=HTMLResponse)
async def reuse_print(output_id: int):
    repo = get_repo()
    o = reuse.get(repo, output_id)
    if not o or o["kind"] not in ("collection", "book"):
        raise HTTPException(404)
    return HTMLResponse(render("network/reuse_print.html", o=o, stories=reuse.collection_stories(repo, o), story_text=reuse.story_text,
                               source_lines=reuse.source_lines, site=get_config().site_domain.rstrip("/")))


@reuse_router.post("/reuse/{output_id}")
async def reuse_output_save(request: Request, output_id: int):
    repo, config, form = get_repo(), get_config(), await request.form()
    do, here = form.get("do"), f"/admin/network/reuse/{output_id}"
    if not reuse.get(repo, output_id):
        raise HTTPException(404)
    if do == "save":
        why = reuse.edit(repo, config, output_id, body=str(form.get("body") or "")[:12000], attribution=str(form.get("attribution") or ""))
        return go(here, "" if why else "Saved and checked again.", why)
    if do == "recheck":
        why = reuse.recheck_output(repo, config, output_id, refetch=not form.get("no_fetch"))
        return go(here, "" if why else "Checked again.", why)
    if do == "confirm":
        why = reuse.confirm_story(repo, output_id, int(form.get("item_id") or 0) if str(form.get("item_id") or "").isdigit() else 0,
                                  by=str(form.get("by") or ""), how=str(form.get("how") or ""))
        return go(here, "" if why else "Confirmed.", why)
    if do == "approve":
        why = reuse.approve(repo, output_id, str(form.get("by") or _who(request)))
        return go(here, "" if why else "Approved.", why)
    if do == "unapprove":
        reuse.unapprove(repo, output_id)
        return go(here, "Back to draft.")
    return go(here)


# ---- free guides ----

def guide_url(key: str) -> str:
    return f"/resources/guide/{key}"


@guides_admin.get("/admin/free-guides", response_class=HTMLResponse)
async def guides_admin_page(request: Request):
    repo = get_repo()
    have = {m["file_url"]: m for m in repo.get_lead_magnets(active_only=False) if (m.get("file_url") or "").startswith("/resources/guide/")}
    collections = [o for o in reuse.recent(repo, 200) if o["kind"] == "collection" and o["status"] == "approved"] \
        if enabled(F.REUSE_OUTPUTS, repo=repo) else []
    return HTMLResponse(render("free_guides_admin.html", guides=fg.ALL, have=have, url=guide_url, editions=EDITIONS, collections=collections,
                               csrf_token=request.cookies.get("_csrf", ""), msg=request.query_params.get("msg", ""),
                               err=request.query_params.get("err", ""), ai_note=fg.AI_NOTE))


@guides_admin.post("/admin/free-guides")
async def guides_admin_add(request: Request):
    from weeklyamp.content.lead_magnets import LeadMagnetManager
    repo, form = get_repo(), await request.form()
    key = str(form.get("key") or "")
    if key.startswith("collection-") and key[11:].isdigit():
        o = reuse.get(repo, int(key[11:]))
        if not o or o["kind"] != "collection" or o["status"] != "approved":
            return _back(err="Only an approved collection can be offered.")
        title, blurb, edition, url = o["title"], f"A collection of DISPATCH stories, {o['period']}.", "magazine", guide_url(f"collection/{o['id']}")
    elif key in fg.ALL:
        g = fg.ALL[key]
        title, blurb, edition, url = g.title, g.blurb, g.edition, guide_url(key)
    else:
        return _back(err="Unknown guide.")
    if any(m.get("file_url") == url for m in repo.get_lead_magnets(active_only=False)):
        return _back(err="That guide is already in Lead Magnets.")
    mgr = LeadMagnetManager(repo, get_config().lead_magnets)
    try:
        mgr.create_magnet(title=title, slug="", description=blurb, edition_slug=edition, file_url=url)
    except Exception as exc:
        return _back(err=f"It couldn't be added: {exc}")
    return _back(f"{title} is in Lead Magnets now, with the sign-up box in front of it.")


def _back(msg: str = "", err: str = ""):
    return go("/admin/free-guides", msg, err)


def _guide_page(request: Request, **ctx) -> HTMLResponse:
    return HTMLResponse(render("free_guide.html", ai_note=fg.AI_NOTE, editions=EDITIONS, **ctx))


@guides_public.get("/resources/guide/collection/{output_id}", response_class=HTMLResponse)
async def collection_guide(request: Request, output_id: int):
    repo = get_repo()
    if not enabled(F.REUSE_OUTPUTS, repo=repo):
        raise HTTPException(404)
    o = reuse.get(repo, output_id)
    if not o or o["kind"] != "collection" or o["status"] != "approved":
        raise HTTPException(404)
    return _guide_page(request, kind="collection", title=o["title"], o=o, stories=reuse.collection_stories(repo, o),
                       story_text=reuse.story_text, source_lines=reuse.source_lines)


@guides_public.get("/resources/guide/{key}", response_class=HTMLResponse)
async def guide_page(request: Request, key: str, city: str = ""):
    repo = get_repo()
    if key in fg.EVERGREEN:
        return _guide_page(request, kind="evergreen", guide=fg.EVERGREEN[key], title=fg.EVERGREEN[key].title)
    if key == "show-calendar":
        cal = fg.show_calendar(repo, re.sub(r"[^a-z0-9-]", "", city.lower())[:60])
        title = f"Shows in {cal['city']['name']}, the next {cal['days']} days" if cal["city"] else fg.GENERATED[key].title
        return _guide_page(request, kind="calendar", guide=fg.GENERATED[key], title=title, cal=cal,
                           made=datetime.now(timezone.utc).strftime("%B %-d, %Y"))
    if key == "whos-booking":
        wb = fg.whos_booking(repo)
        return _guide_page(request, kind="booking", guide=fg.GENERATED[key], title=f"Who's Booking, {wb['month']}", wb=wb)
    raise HTTPException(404)
