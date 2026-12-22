"""The General DISPATCH's public pages: the front page, sign-up, archive and issues.

The General DISPATCH runs on the same engine as TrueFans DISPATCH (pool, mixer, sponsors,
sending), with its own editions and its own look. Every page here 404s until the
`general_dispatch` flag is on.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from weeklyamp.core.feature_flags import FeatureFlag as F, enabled, require_feature
from weeklyamp.network import cities, players, pool, readers as rd, sending
from weeklyamp.network.editions import EDITIONS, GENERAL, one, rows
from weeklyamp.web.deps import get_config, get_repo, render
from weeklyamp.web.security import is_authenticated, rate_limit

router = APIRouter(prefix="/general", dependencies=[Depends(require_feature(F.GENERAL_DISPATCH))])
_JOIN_LIMIT = Depends(rate_limit("general_join", max_per_minute=10))


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _long(iso: str) -> str:
    from weeklyamp.network.render import long_date
    return long_date(datetime.fromisoformat(iso))


def page(name: str, request: Request, status: int = 200, /, **ctx) -> HTMLResponse:
    return HTMLResponse(render(name, editions=GENERAL, long_date=_long, authenticated=is_authenticated(request), **ctx),
                        status_code=status)


def towns(repo) -> list[dict]:
    """Towns with a Town Edition: the same city records the music editions use."""
    return [c for c in cities.all_cities(repo) if c["state"] in ("live", "warm-up")]


def published(repo, edition: str = "", limit: int = 30) -> list[dict]:
    slugs = [edition] if edition in GENERAL else list(GENERAL)
    found = rows(repo, "SELECT * FROM network_issues WHERE status = 'approved' AND issue_date <= ? "
                       f"AND edition IN ({', '.join('?' * len(slugs))}) ORDER BY issue_date DESC, id DESC LIMIT ?",
                 (_today(), *slugs, limit))
    for i in found:
        i["lead"] = one(repo, "SELECT * FROM pool_items WHERE id = ? AND paid_only = 0", (i["lead_item_id"],)) or {}
    return found


def _form(request: Request, **over) -> dict:
    q = request.query_params
    f = {"email": "", "town": q.get("town", ""), "town_ed": True, "business_ed": q.get("edition") == "gd-business",
         "source": q.get("from", "") or "website", "source_ref": q.get("ref", ""), "error": ""}
    return {**f, **over}


def home_page(request: Request, status: int = 200, **over) -> HTMLResponse:
    repo = get_repo()
    return page("gen_home.html", request, status, form=_form(request, **over), towns=towns(repo), issues=published(repo, limit=6))


@router.get("", response_class=HTMLResponse)
async def home(request: Request):
    return home_page(request)


@router.post("/join", response_class=HTMLResponse, dependencies=[_JOIN_LIMIT])
async def join(request: Request):
    repo, form = get_repo(), await request.form()
    get = lambda k, n=120: str(form.get(k) or "").strip()[:n]          # noqa: E731
    email = get("email", 254).lower()
    wanted = [e for e in ("gd-town", "gd-business") if form.get(e)]
    town = get("town", 60)
    back = dict(email=email, town=town, town_ed="gd-town" in wanted, business_ed="gd-business" in wanted,
                source=get("source", 20) or "website", source_ref=get("source_ref"))
    if not rd.EMAIL_RE.match(email):
        return home_page(request, 400, error="That email address doesn't look right. Check it and try again.", **back)
    if not wanted:
        return home_page(request, 400, error="Choose at least one edition.", **back)
    open_ = {c["slug"] for c in towns(repo)}
    if "gd-town" in wanted and town not in open_:
        return home_page(request, 400, error="The Town Edition is written town by town, and yours isn't open yet. "
                                              "Start with the Business Edition and we'll tell you when it opens.",
                         **{**back, "town_ed": False, "business_ed": True})
    city = town if town in open_ else pool.slugify(get("other_town", 60))
    source = back["source"] if back["source"].isalpha() else "website"
    sub_id, new = rd.sign_up(repo, email=email, city=city, home=wanted[0], source=source, source_ref=back["source_ref"],
                             zone=get("timezone", 60))
    if len(wanted) > 1:
        rd.set_editions(repo, sub_id, wanted, source=f"{source}:general", among=list(GENERAL))
    from weeklyamp.delivery.ghl_email import push_subscriber
    push_subscriber(repo, get_config().ghl, sub_id)
    if not new:
        return page("gen_note.html", request, title="You're on the list",
                    text=f"{email} already gets the General DISPATCH. To change what arrives, use the Preferences link in any issue.")
    return page("gen_note.html", request, title="You're in",
                text="Your first issue comes on its next send day. Add us to your contacts so it lands in your inbox.",
                editions_chosen=[GENERAL[e] for e in wanted])


@router.get("/read", response_class=HTMLResponse)
async def archive(request: Request, edition: str = ""):
    repo = get_repo()
    return page("gen_archive.html", request, issues=published(repo, edition, 60), edition=edition if edition in GENERAL else "")


@router.get("/issue/{edition}/{day}", response_class=HTMLResponse)
async def issue_page(request: Request, edition: str, day: str, city: str = ""):
    repo = get_repo()
    if edition not in GENERAL:
        raise HTTPException(404)
    issue = one(repo, "SELECT * FROM network_issues WHERE edition = ? AND issue_date = ? AND status = 'approved'", (edition, day))
    if not issue or (issue["issue_date"] > _today() and not is_authenticated(request)):
        raise HTTPException(404)
    made = sending.web_issue(repo, get_config(), issue, city)
    if not made:
        raise HTTPException(404)
    play = players.on_page(request, made)
    return page("gen_issue.html", request, issue=issue, play=play, ed=EDITIONS[edition], subject=made["subject"], picks=made["picks"],
                src=f"/general/issue/{edition}/{day}/email" + (f"?city={pool.slugify(city)}" if city else ""),
                form=_form(request, business_ed=edition == "gd-business", town_ed=edition == "gd-town"), towns=towns(repo))


@router.get("/issue/{edition}/{day}/email", response_class=HTMLResponse)
async def issue_email(request: Request, edition: str, day: str, city: str = ""):
    """The issue exactly as it looks in an inbox."""
    repo = get_repo()
    if edition not in GENERAL:
        raise HTTPException(404)
    issue = one(repo, "SELECT * FROM network_issues WHERE edition = ? AND issue_date = ? AND status = 'approved'", (edition, day))
    if not issue or (issue["issue_date"] > _today() and not is_authenticated(request)):
        raise HTTPException(404)
    made = sending.web_issue(repo, get_config(), issue, city)
    if not made:
        raise HTTPException(404)
    return HTMLResponse(sending.in_frame(made["html"]))


# ---- cross-promotion: a business offers something to readers and to other businesses ----

@router.post("/offer", response_class=HTMLResponse, dependencies=[_JOIN_LIMIT])
async def offer(request: Request):
    """A business posts an offer for the Cross-promotion board and Local deals. Staff review every one."""
    repo, form = get_repo(), await request.form()
    get = lambda k, n=200: " ".join(str(form.get(k) or "").split())[:n]          # noqa: E731
    f = {k: get(k, n) for k, n in (("business", 80), ("email", 254), ("town", 60), ("title", 90), ("details", 400),
                                   ("link", 300), ("ends", 10), ("for", 20))}
    problems = []
    if not (f["business"] and f["title"] and f["details"]):
        problems.append("Add your business name, the offer and a line about it.")
    if not rd.EMAIL_RE.match(f["email"].lower()):
        problems.append("Add an email address we can reach you on.")
    if f["link"] and not f["link"].startswith(("http://", "https://")):
        problems.append("The link should start with https://.")
    try:
        ends = datetime.fromisoformat(f["ends"]).date().isoformat() if f["ends"] else ""
    except ValueError:
        ends = ""
        problems.append("The end date doesn't look right.")
    if problems:
        return home_page(request, 400, offer_error=" ".join(problems), offer=f)
    audience = {"owners": "owners", "residents": "residents"}.get(f["for"], "residents,owners")
    town = pool.slugify(f["town"])
    item_id, _ = pool.add_item(repo, {
        "type": "offer", "title": f["title"], "summary_short": f"{f['business']}: {f['details']}"[:200],
        "body": f["details"], "audience": audience, "rights_ok": 1,
        "city": town, "scope": "local" if town else "national", "expiry": f"{ends}T23:59" if ends else "",
        "links": {"act": f["link"]} if f["link"] else {}, "source_name": f["business"], "source_url": f["link"],
    }, "business")
    repo.create_notification("A business sent an offer", f"{f['business']} ({f['email']}): {f['title']}. Review it in the pool.",
                             "info", "content", "/admin/network/pool?status=review")
    return page("gen_note.html", request, title="Thanks, we've got it",
                text="Someone on our team reads every offer before it runs. If it's a fit, it goes in the next issue for your town, "
                     "and we'll email you if we have a question.")
