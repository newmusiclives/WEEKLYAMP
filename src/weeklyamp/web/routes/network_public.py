"""The new public site: sign-up, city pages, the archive, and every link in an email.

Pages are gated by ``new_schedule``. The ``/d/`` links are not: an email
already in someone's inbox must keep working whatever the flags say.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import logging
import os
import re
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.routing import APIRoute
from starlette.routing import Match
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from weeklyamp.core.feature_flags import FeatureFlag as F, enabled, require_feature
from weeklyamp.network import billing, cities, perks, players, pool, readers as rd, render as layout, reports, sending
from weeklyamp.network.editions import EDITIONS, GENRES, MUSIC, get_settings, one, rows, run, visible
from weeklyamp.web.deps import get_config, get_repo, render
from weeklyamp.web.security import is_authenticated, is_city_path, rate_limit

logger = logging.getLogger(__name__)
router = APIRouter()

class _CityRoute(APIRoute):
    """/<city> would match any single word, and swallow /drafts and friends
    before they're redirected to /drafts/. So it matches open cities only."""

    def matches(self, scope):
        if scope["type"] != "http" or not is_city_path(scope["path"]):
            return Match.NONE, {}
        return super().matches(scope)


city_router = APIRouter(route_class=_CityRoute)          # /<city>; included last so it can't shadow a page

PUBLIC = "status IN ('approved', 'live', 'expired') AND paid_only = 0"
_LIMIT = Depends(rate_limit("subscriber_token", max_per_minute=60))
_JOIN_LIMIT = Depends(rate_limit("network_join", max_per_minute=10))
_NEW = Depends(require_feature(F.NEW_SCHEDULE))
PIXEL = bytes.fromhex("47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b")


def page(name: str, request: Request, status: int = 200, /, **ctx) -> HTMLResponse:
    ctx.setdefault("editions", MUSIC)          # the music site shows music editions; the General DISPATCH has its own pages
    return HTMLResponse(render(name, network=True, authenticated=is_authenticated(request),
                               show_when=_when, long_date=_long, **ctx), status_code=status)


def note(request: Request, title: str, text: str, button: tuple = (), status: int = 200) -> HTMLResponse:
    return page("net_note.html", request, status, title=title, text=text, button=button)


def _when(item: dict) -> str:
    from weeklyamp.network.render import _when as fmt
    return fmt(item)


def _long(iso: str) -> str:
    from weeklyamp.network.render import long_date
    return long_date(datetime.fromisoformat(iso))


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def open_cities(repo) -> list[dict]:
    return [c for c in cities.all_cities(repo) if c["state"] in ("live", "warm-up")] if enabled(F.LOCAL_POOL, repo=repo) else []


def published(repo, edition: str = "", limit: int = 30, among=None) -> list[dict]:
    """Issues that have gone out, newest first: one edition's, or any of `among` (the music editions)."""
    slugs = [edition] if edition else list(among or MUSIC)
    found = rows(repo, "SELECT * FROM network_issues WHERE status = 'approved' AND issue_date <= ?"
                 f" AND edition IN ({', '.join('?' * len(slugs))}) ORDER BY issue_date DESC, id DESC LIMIT ?",
                 (_today(), *slugs, limit))
    for i in found:
        i["lead"] = one(repo, f"SELECT * FROM pool_items WHERE id = ? AND {PUBLIC}", (i["lead_item_id"],)) or {}
    return found


def stories(repo, where: str = "1 = 1", params: tuple = (), limit: int = 12) -> list[dict]:
    return [pool.hydrate(r) for r in rows(
        repo, f"SELECT * FROM pool_items WHERE {PUBLIC} AND type IN ('story', 'release', 'venue news') AND {where} "
              "ORDER BY created_at DESC, id DESC LIMIT ?", (*params, limit))]


def upcoming(repo, where: str = "1 = 1", params: tuple = (), limit: int = 12) -> list[dict]:
    return [pool.hydrate(r) for r in rows(
        repo, f"SELECT * FROM pool_items WHERE status IN ('approved', 'live') AND paid_only = 0 AND type = 'show' AND event_start > ? AND {where} "
              "ORDER BY event_start LIMIT ?", (datetime.now().isoformat(), *params, limit))]


# ---- the front page and sign-up (the old handlers call these when new_schedule is on) ----

def home(request: Request) -> HTMLResponse:
    repo = get_repo()
    # The front page shows each edition's weekly issue, not the short sends between them.
    latest = {slug: next((i for i in published(repo, slug, 6) if date.fromisoformat(i["issue_date"]).weekday() == e.weekday), None)
              for slug, e in MUSIC.items()}
    return page("net_home.html", request, latest=latest, stories=stories(repo, limit=6), cities=open_cities(repo),
                form=_form(request))


def _form(request: Request, **over) -> dict:
    q = request.query_params
    f = {"source": q.get("from", ""), "source_ref": q.get("ref", ""), "city": q.get("city", ""), "home": q.get("edition", "magazine"),
         "email": "", "error": "", "code": ""}
    if f["source"] not in ("artist", "venue", "show", "partner", "ad", "radio", "social"):
        f["source"], f["code"], f["source_ref"] = "website", f["source_ref"], ""     # a bare ?ref= is a referral code
    return {**f, **over}


def sign_up_page(request: Request, status: int = 200, **over) -> HTMLResponse:
    return page("net_subscribe.html", request, status, form=_form(request, **over), cities=open_cities(get_repo()))


async def sign_up(request: Request) -> Response:
    from weeklyamp.web.routes.subscribe import _get_client_ip, _is_subscribe_rate_limited, _record_subscribe
    repo, form = get_repo(), await request.form()
    get = lambda k, n=120: str(form.get(k) or "").strip()[:n]          # noqa: E731
    email = get("email", 254).lower()
    home_ed = get("home") if get("home") in MUSIC else "magazine"
    back = dict(email=email, home=home_ed, city=get("city"), source=get("source") or "website", source_ref=get("source_ref"), code=get("code"))
    ip = _get_client_ip(request)
    if _is_subscribe_rate_limited(ip):
        return sign_up_page(request, 429, error="Too many sign-ups from here just now. Try again later.", **back)
    if not rd.EMAIL_RE.match(email):
        return sign_up_page(request, 400, error="That email address doesn't look right. Check it and try again.", **back)
    open_ = {c["slug"] for c in open_cities(repo)}
    if home_ed == "fan" and back["city"] not in open_:
        return sign_up_page(request, 400, error="This Weekend is written city by city, and yours isn't open yet. "
                            "Start with the Magazine; tell us your city and we'll let you know.", **{**back, "home": "magazine"})
    cfg, referrer = get_config(), 0
    source = back["source"] if re.fullmatch(r"[a-z]{2,20}", back["source"]) else "website"
    if back["code"] and cfg.referrals.enabled and enabled(F.REFERRALS, repo=repo):
        found = one(repo, "SELECT subscriber_id FROM referral_codes WHERE code = ?", (back["code"],))
        if found:
            referrer, source, back["source_ref"] = found["subscriber_id"], "referral", back["code"]
    city = back["city"] if back["city"] in open_ else pool.slugify(get("other_city", 60))
    sub_id, new = rd.sign_up(repo, email=email, city=city, home=home_ed, source=source, source_ref=back["source_ref"],
                             zone=get("timezone", 60), referred_by=referrer)
    _record_subscribe(ip)
    if referrer and new:
        rd.log_event(repo, "referred", subscriber_id=referrer, value=str(sub_id))
    from weeklyamp.delivery.ghl_email import push_subscriber
    push_subscriber(repo, cfg.ghl, sub_id)
    if not new:
        # Never show an existing reader's private page to whoever typed their address.
        return note(request, "You're on the list", f"{email} gets DISPATCH. To change what arrives, use the Preferences link in any issue.",
                    ("Read the latest", "/read"))
    r = one(repo, "SELECT unsubscribe_token FROM subscribers WHERE id = ?", (sub_id,))
    return RedirectResponse(f"/d/me/{r['unsubscribe_token']}?new=1", status_code=303)


# ---- one artist's or venue's own list ----

def _letter(repo, kind: str, ref: str) -> dict:
    on = enabled(F.ARTIST_LETTERS if kind == "artist" else F.VENUE_WHATS_ON, repo=repo)
    x = one(repo, "SELECT * FROM owner_letters WHERE kind = ? AND ref = ? AND active = 1", (kind, ref)) if on else None
    if not x:
        raise HTTPException(404)
    return x


@router.get("/d/join/{kind}/{ref}", response_class=HTMLResponse)
async def join_page(request: Request, kind: str, ref: str):
    repo = get_repo()
    x = _letter(repo, kind, ref)
    col = "artist_ids" if kind == "artist" else "venue_id"
    return page("net_join.html", request, letter=x, shows=upcoming(repo, f"{col} LIKE ?", (f"%{ref}%",), 6), error="", email="")


@router.post("/d/join/{kind}/{ref}", response_class=HTMLResponse, dependencies=[_JOIN_LIMIT])
async def join(request: Request, kind: str, ref: str):
    repo, form = get_repo(), await request.form()
    x = _letter(repo, kind, ref)
    email = str(form.get("email") or "").strip().lower()[:254]
    if not rd.EMAIL_RE.match(email):
        return page("net_join.html", request, 400, letter=x, shows=[], error="That email address doesn't look right.", email=email)
    rd.sign_up(repo, email=email, city=x["city"], source=kind, source_ref=ref, zone=str(form.get("timezone") or "")[:60],
               letter=sending.letter_list(x), with_dispatch=bool(form.get("dispatch")))
    return note(request, "You're in", f"{x['name']}'s news will come to {email}.", ("Read DISPATCH", "/read") if enabled(F.NEW_SCHEDULE, repo=repo) else ())


# ---- the archive ----

@router.get("/read", response_class=HTMLResponse, dependencies=[_NEW])
async def archive(request: Request, edition: str = "", q: str = ""):
    repo = get_repo()
    edition = edition if edition in MUSIC else ""
    found = stories(repo, "(LOWER(title) LIKE ? OR LOWER(body) LIKE ? OR LOWER(artist_names) LIKE ?)", (f"%{q.lower()[:60]}%",) * 3, 40) if q else []
    topics = sorted({g for s in stories(repo, limit=200) for g in s["genre_list"] if g in GENRES})
    return page("net_archive.html", request, issues=published(repo, edition, 60), edition=edition, q=q[:60], found=found, topics=topics,
                stories=stories(repo, limit=9), form=_form(request), cities=open_cities(repo))


def _issue(repo, edition: str, day: str, request: Request) -> dict:
    issue = one(repo, "SELECT * FROM network_issues WHERE edition = ? AND issue_date = ? AND status = 'approved'", (edition, day))
    if not issue or (issue["issue_date"] > _today() and not is_authenticated(request)):
        raise HTTPException(404)
    return issue


@router.get("/read/issue/{edition}/{day}", response_class=HTMLResponse, dependencies=[_NEW])
async def issue_page(request: Request, edition: str, day: str, city: str = ""):
    repo = get_repo()
    if edition in EDITIONS and EDITIONS[edition].brand == "general":
        return RedirectResponse(f"/general/issue/{edition}/{day}" + (f"?city={pool.slugify(city)}" if city else ""), status_code=307)
    issue = _issue(repo, edition, day, request)
    made = sending.web_issue(repo, get_config(), issue, city)
    if not made:
        raise HTTPException(404)
    play = players.on_page(request, made)
    return page("net_issue.html", request, issue=issue, ed=EDITIONS[edition], city=city, play=play, form=_form(request, home=edition), cities=open_cities(repo),
                src=f"/read/issue/{edition}/{day}/email" + (f"?city={pool.slugify(city)}" if city else ""), subject=made["subject"], picks=made["picks"])


@router.get("/read/issue/{edition}/{day}/email", response_class=HTMLResponse, dependencies=[_NEW])
async def issue_email(request: Request, edition: str, day: str, city: str = ""):
    """The issue exactly as it looks in an inbox."""
    repo = get_repo()
    made = sending.web_issue(repo, get_config(), _issue(repo, edition, day, request), city)
    if not made:
        raise HTTPException(404)
    return HTMLResponse(sending.in_frame(made["html"]))


@router.get("/read/story/{item_id}", response_class=HTMLResponse, dependencies=[_NEW])
async def story(request: Request, item_id: int):
    repo = get_repo()
    row = one(repo, f"SELECT * FROM pool_items WHERE id = ? AND ({PUBLIC} OR (type = 'show' AND status = 'cancelled'))", (item_id,))
    if not row:
        raise HTTPException(404)
    item = pool.hydrate(row)
    related = []
    for a in item["artists"][:1]:
        related += [s for s in stories(repo, "artist_ids LIKE ?", (f"%{a}%",), 6) if a in s["artists"]]
    for g in item["genre_list"][:1]:
        related += stories(repo, "genres LIKE ?", (f"%{g}%",), 6)
    related = list({s["id"]: s for s in related if s["id"] != item_id}.values())[:3] or \
        [s for s in stories(repo, limit=4) if s["id"] != item_id][:3]
    ld = {"@context": "https://schema.org", "@type": "Article", "headline": item["title"], "description": item["summary_short"],
          "datePublished": str(item["created_at"])[:10], "dateModified": str(item["updated_at"])[:10],
          "publisher": {"@type": "Organization", "name": "TrueFans DISPATCH"}, "isAccessibleForFree": True,
          **({"image": item["media_url"]} if item["media_url"] else {}), **({"citation": item["source_url"]} if item["source_url"] else {})}
    if item["type"] == "show":
        ld = {"@context": "https://schema.org", "@type": "MusicEvent", "name": item["title"], "startDate": item["event_start"],
              "eventStatus": f"https://schema.org/Event{'Cancelled' if item['status'] == 'cancelled' else 'Scheduled'}",
              "location": {"@type": "MusicVenue", "name": item["venue_name"], "address": item["city"].replace("-", " ").title()}}
    return page("net_story.html", request, item=item, related=related, form=_form(request), cities=open_cities(repo),
                blocks=layout.blocks(item["body"]), ld=json.dumps(ld).replace("<", "\\u003c"))


@router.get("/read/{kind}/{ref}", response_class=HTMLResponse, dependencies=[_NEW])
async def topic(request: Request, kind: str, ref: str):
    """Everything on one artist, venue or genre."""
    repo = get_repo()
    col = {"artist": "artist_ids", "venue": "venue_id", "genre": "genres"}.get(kind)
    if not col:
        raise HTTPException(404)
    key = next((g for g in GENRES if pool.slugify(g) == ref), "") if kind == "genre" else ref
    mine = lambda s: key and key in (s["genre_list"] if kind == "genre" else s["artists"] if kind == "artist" else [s["venue_id"]])    # noqa: E731
    found = [s for s in stories(repo, f"{col} LIKE ?", (f"%{key}%",), 60) if mine(s)]
    shows = [s for s in upcoming(repo, f"{col} LIKE ?", (f"%{key}%",), 40) if mine(s)]
    if not (found or shows):
        raise HTTPException(404)
    one_ = (found + shows)[0]
    name = key if kind == "genre" else one_["venue_name"] if kind == "venue" else \
        dict(zip(one_["artists"], [n.strip() for n in one_["artist_names"].split(",")])).get(key, key)
    support = next((s["links"]["support"] for s in found + shows if kind == "artist" and s["links"].get("support")), "")
    form = _form(request, source=kind, source_ref=ref) if kind != "genre" else _form(request)
    return page("net_topic.html", request, kind=kind, name=name, stories=found, shows=shows, support=support, form=form, cities=open_cities(repo))


def sitemap_paths(repo) -> list[str]:
    if not enabled(F.NEW_SCHEDULE, repo=repo):
        return []
    return (["/read"] + [f"/{c['slug']}" for c in open_cities(repo)]
            + [f"/read/issue/{i['edition']}/{i['issue_date']}" for i in published(repo, limit=500)]
            + [f"/read/story/{s['id']}" for s in stories(repo, limit=2000)])


@city_router.get("/{city_slug}", response_class=HTMLResponse, name="city_page")
async def city_page(request: Request, city_slug: str):
    repo = get_repo()
    city = cities.get_city(repo, city_slug) if enabled(F.NEW_SCHEDULE, repo=repo) and enabled(F.LOCAL_POOL, repo=repo) else None
    if not city or city["state"] not in ("live", "warm-up"):
        raise HTTPException(404)
    here = ("city = ?", (city_slug,))
    return page("net_city.html", request, city=city, shows=upcoming(repo, *here, limit=20), stories=stories(repo, *here, limit=6),
                latest=(published(repo, "fan", 1) or [None])[0], form=_form(request, city=city_slug, home="fan"), cities=open_cities(repo))


# ---- links inside an email ----

def _send(repo, token: str) -> dict:
    s = one(repo, "SELECT * FROM network_sends WHERE token = ?", (token,))
    if not s:
        raise HTTPException(404)
    return s


@router.get("/d/o/{token}.gif")
async def pixel(token: str):
    repo = get_repo()
    s = one(repo, "SELECT * FROM network_sends WHERE token = ?", (token,))
    if s and not s["opened_at"]:
        rd.opened(repo, s)
    return Response(PIXEL, media_type="image/gif", headers={"Cache-Control": "no-store"})


@router.get("/d/c/{token}/{item_id}/{kind}", dependencies=[_LIMIT])
async def click(token: str, item_id: int, kind: str):
    """Only ever goes to an address stored on the item, so it can't be turned into an open redirect."""
    repo = get_repo()
    s, row = _send(repo, token), one(repo, "SELECT * FROM pool_items WHERE id = ?", (item_id,))
    if not row:
        raise HTTPException(404)
    item = pool.hydrate(row)
    to = f"/read/story/{item_id}" if kind == "read" and enabled(F.NEW_SCHEDULE, repo=repo) else \
        item["source_url"] if kind == "read" else item["template_link"] if kind == "template" else item["links"].get(kind, "")
    if not to:
        raise HTTPException(404)
    rd.clicked(repo, s, item, kind)
    return RedirectResponse(to, status_code=302)


@router.get("/d/s/{token}/{placement_id}", dependencies=[_LIMIT])
async def sponsor_click(token: str, placement_id: int):
    repo = get_repo()
    s, p = _send(repo, token), one(repo, "SELECT * FROM sponsor_placements WHERE id = ?", (placement_id,))
    if not p or not pool.safe_url(p["link"]):
        raise HTTPException(404)
    rd.log_event(repo, "sponsor clicked", subscriber_id=s["subscriber_id"], send_id=s["id"], placement_id=placement_id, edition=s["edition"])
    return RedirectResponse(p["link"], status_code=302)


@router.get("/d/f/{token}/{artist}", response_class=HTMLResponse, dependencies=[_LIMIT])
async def follow_artist(request: Request, token: str, artist: str):
    repo = get_repo()
    s = _send(repo, token)
    row = one(repo, "SELECT artist_ids, artist_names FROM pool_items WHERE artist_ids LIKE ? ORDER BY id DESC", (f"%{artist}%",))
    names = dict(zip(row["artist_ids"].split(","), [n.strip() for n in row["artist_names"].split(",")])) if row else {}
    if artist not in names:
        raise HTTPException(404)
    rd.follow(repo, s["subscriber_id"], "artist", artist)
    rd.log_event(repo, "followed", subscriber_id=s["subscriber_id"], value=f"artist:{artist}")
    return note(request, f"You follow {names[artist]}", "Their shows and releases will come to you first.", ("Read the latest", "/read"))


@router.get("/d/less/{token}/{item_id}", response_class=HTMLResponse, dependencies=[_LIMIT])
async def less(request: Request, token: str, item_id: int):
    repo = get_repo()
    s, item = _send(repo, token), one(repo, "SELECT * FROM pool_items WHERE id = ?", (item_id,))
    if not item:
        raise HTTPException(404)
    rd.less_like(repo, s["subscriber_id"], item)
    return note(request, "Got it", "You'll see less like that. You can undo it any time under Preferences, with Reset my interests.")


@router.get("/d/a/{token}/{block_id}/{choice}", response_class=HTMLResponse, dependencies=[_LIMIT])
async def answer(request: Request, token: str, block_id: int, choice: int):
    """One tap, no login. A second tap changes the answer."""
    repo = get_repo()
    s, q = _send(repo, token), one(repo, "SELECT * FROM trivia_polls WHERE id = ?", (block_id,))
    options = json.loads(q["options_json"] or "[]") if q else []
    if not 0 <= choice < len(options):
        raise HTTPException(404)
    if q["status"] != "active":
        return note(request, "That one has closed", "The results ran in a later issue.", ("Read the latest", "/read"))
    run(repo, "INSERT INTO trivia_poll_votes (trivia_poll_id, subscriber_id, selected_option_index, is_correct) VALUES (?, ?, ?, ?) "
              "ON CONFLICT(trivia_poll_id, subscriber_id) DO UPDATE SET selected_option_index = excluded.selected_option_index, "
              "is_correct = excluded.is_correct", (block_id, s["subscriber_id"], choice, int(choice == q["correct_option_index"])))
    if not s["opened_at"]:
        rd.opened(repo, s)
    rd.log_event(repo, "answered", subscriber_id=s["subscriber_id"], send_id=s["id"], block_id=block_id, edition=s["edition"], value=str(choice))
    text = f"{q['question_text']} {options[choice]}".lower()
    rd.warm(repo, s["subscriber_id"], {f"genre:{g.lower()}" for g in GENRES if re.search(rf"\b{re.escape(g.lower())}\b", text)})
    if q["question_type"] == "trivia":
        return note(request, "Answer saved", f"You said: {options[choice]}. The right answer runs in the next issue.", ("Read the latest", "/read"))
    votes = {r["o"]: r["n"] for r in rows(repo, "SELECT selected_option_index AS o, COUNT(*) AS n FROM trivia_poll_votes WHERE trivia_poll_id = ? "
                                               "GROUP BY selected_option_index", (block_id,))}
    total = sum(votes.values())
    return page("net_results.html", request, question=q["question_text"], total=total, mine=choice,
                bars=[{"text": o, "pct": round(100 * votes.get(n, 0) / total)} for n, o in enumerate(options)])


# ---- a reader's own page ----

def _me(repo, token: str) -> dict:
    r = rd.by_token(repo, token)
    if not r or r["status"] not in ("active", "unsubscribed"):
        raise HTTPException(404)
    return r


@router.get("/d/me/{token}", response_class=HTMLResponse, dependencies=[_LIMIT])
async def me(request: Request, token: str, saved: str = ""):
    repo = get_repo()
    r = _me(repo, token)
    mine = {x["slug"] for x in rows(repo, "SELECT ne.slug FROM subscriber_editions se JOIN newsletter_editions ne ON ne.id = se.edition_id "
                                          "WHERE se.subscriber_id = ?", (r["id"],))}
    follows = rows(repo, "SELECT kind, ref FROM reader_follows WHERE subscriber_id = ? ORDER BY kind, ref", (r["id"],))
    subs = {s["tier"]: s["status"] for s in rows(repo, "SELECT tier, status FROM network_subscriptions WHERE subscriber_id = ?", (r["id"],))}
    tiers = {k: t for k, t in billing.TIERS.items() if k != "venue" and enabled(t["flag"], repo=repo)}
    letters = rows(repo, "SELECT l.id, l.name, c.list FROM reader_consents c JOIN owner_letters l ON c.list = 'letter:' || l.kind || ':' || l.ref "
                         "WHERE c.subscriber_id = ? AND c.revoked_at IS NULL", (r["id"],))
    fr = r["status"] == "active" and perks.front_row(repo, r["id"])
    by_kind = {k: {f["ref"] for f in follows if f["kind"] == k} for k in ("artist", "venue")}
    member = {"codes": perks.current_codes(repo, city=r["city"] or "", follows=by_kind, limit=20) if fr else [],
              "voice": perks.live_voice_notes(repo, prefer=by_kind["artist"], limit=10) if fr else [], "front_row": fr,
              "pro": r["status"] == "active" and perks.industry_pro(repo, r["id"]), "booking": enabled(F.PAID_INDUSTRY_PRO, repo=repo)}
    return page("net_me.html", request, reader=r, token=token, mine=mine, follows=follows, subs=subs, tiers=tiers, letters=letters, member=member,
                daily=enabled(F.DAILY_ACTION, repo=repo), editions=visible(repo),
                genres=GENRES, cities=open_cities(repo), new=bool(request.query_params.get("new")), saved=saved,
                fee=billing.fee_cents, joined=request.query_params.get("joined", ""),
                tags=[t["tag"] for t in rows(repo, "SELECT tag FROM reader_affinity WHERE subscriber_id = ? AND expires_at > ?", (r["id"], rd.stamp()))],
                less=[t for t in (r["less_like"] or "").split(",") if t])


@router.post("/d/me/{token}", dependencies=[_LIMIT])
async def save_me(request: Request, token: str):
    repo, form = get_repo(), await request.form()
    r, do = _me(repo, token), form.get("do", "save")
    here = f"/d/me/{token}?saved="
    if do == "genres":
        chosen = {g.lower() for g in form.getlist("genres") if g in GENRES}
        for g in GENRES:
            (rd.follow if g.lower() in chosen else rd.unfollow)(repo, r["id"], "genre", g)
        return RedirectResponse(here + "genres", status_code=303)
    if do == "unfollow":
        kind, _, ref = str(form.get("what") or "").partition(":")
        rd.unfollow(repo, r["id"], kind, ref)
        rd.log_event(repo, "unfollowed", subscriber_id=r["id"], value=f"{kind}:{ref}")
        return RedirectResponse(here + "follows", status_code=303)
    if do == "leave_letter":
        rd.revoke(repo, r["id"], [str(form.get("what") or "-")])
        return RedirectResponse(here + "letters", status_code=303)
    if do == "reset":
        rd.reset_interests(repo, r["id"])
        return RedirectResponse(here + "interests", status_code=303)
    if do == "export":
        return Response(json.dumps(rd.export_reader(repo, r["id"]), indent=2, default=str), media_type="application/json",
                        headers={"Content-Disposition": "attachment; filename=my-dispatch-data.json"})
    if do == "delete":
        if str(form.get("sure") or "").strip().lower() != "delete":
            return RedirectResponse(here + "not-deleted", status_code=303)
        rd.forget_reader(repo, r["id"])
        return note(request, "Your data is deleted", "We've removed everything we held about you. You won't hear from us again.")
    if do == "cancel":
        tier = str(form.get("tier") or "")
        try:
            ok = billing.cancel(repo, r["id"], tier)
        except Exception:
            logger.exception("Cancelling %s failed for reader %s", tier, r["id"])
            ok = False
        return RedirectResponse(here + ("cancelled" if ok else "cancel-failed"), status_code=303)
    if do in ("daily", "stop_daily") and enabled(F.DAILY_ACTION, repo=repo):
        from weeklyamp.content import daily_action
        if do == "daily":
            repo.subscribe_to_editions(email=r["email"], edition_slugs=[daily_action.EDITION_SLUG])
        else:
            daily_action.stop_for_subscriber(repo, r["id"])
        return RedirectResponse(here + "daily", status_code=303)
    shown = visible(repo)
    wanted = [e for e in form.getlist("editions") if e in shown]
    home_ed = str(form.get("home") or "")
    if wanted:
        rd.set_editions(repo, r["id"], wanted, among=shown)
    city = pool.slugify(str(form.get("city") or ""))
    cap = str(form.get("cap") or "3")
    if "venue_name" in form:
        rd.save_profile(repo, r["id"], venue_name=" ".join(str(form["venue_name"]).split())[:80])
    rd.save_profile(repo, r["id"], city=city, home_edition=home_ed if home_ed in wanted else (wanted or [r["home_edition"] or "magazine"])[0],
                    weekly_cap=min(7, max(1, int(cap) if cap.isdigit() else 3)),
                    quiet_days=",".join(d for d in form.getlist("quiet") if d in "0123456" and len(d) == 1))
    record = cities.get_city(repo, city) if city else None
    if record:
        from weeklyamp.content.daily_action import set_timezone
        set_timezone(repo, r["id"], record["timezone"])
    return RedirectResponse(here + ("preferences" if wanted else "none"), status_code=303)


@router.get("/d/stay/{token}", response_class=HTMLResponse, dependencies=[_LIMIT])
async def stay(request: Request, token: str):
    repo = get_repo()
    r = _me(repo, token)
    rd.save_profile(repo, r["id"], last_open=rd.stamp(), engagement_state="active", winback_at="", unopened_streak=0)
    return note(request, "Good to have you", "We'll keep it coming. You can change how often under Preferences.", ("Preferences", f"/d/me/{token}"))


@router.get("/d/upgrade/{token}/{tier}", response_class=HTMLResponse, dependencies=[_LIMIT])
async def upgrade(request: Request, token: str, tier: str):
    repo = get_repo()
    r, t = _me(repo, token), billing.TIERS.get(tier)
    if not t or tier == "venue" or not enabled(t["flag"], repo=repo):
        raise HTTPException(404)
    if not billing.configured():
        return note(request, f"{t['name']} isn't open yet", "Payments aren't set up. Nothing has been charged.", ("Back", f"/d/me/{token}"), 503)
    try:
        return RedirectResponse(billing.checkout_url(repo, r, tier, get_config().site_domain.rstrip("/")), status_code=303)
    except Exception:
        logger.exception("Checkout failed for reader %s", r["id"])
        return note(request, "Checkout didn't open", "Nothing has been charged. Try again in a minute.", ("Back", f"/d/me/{token}"), 502)


# ---- what paying readers get ----

def audio_response(request: Request, mime: str, data: bytes) -> Response:
    """Audio with byte ranges, which Safari needs before it will play."""
    head = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"inline; filename=voice-note.{perks.AUDIO_TYPES.get(mime, 'audio')}"}
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", request.headers.get("range", "").strip())
    if m and data and (m[1] or m[2]):
        size = len(data)
        start, end = (int(m[1]), min(int(m[2]) if m[2] else size - 1, size - 1)) if m[1] else (max(0, size - int(m[2])), size - 1)
        if start > end or start >= size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        return Response(data[start:end + 1], status_code=206, media_type=mime, headers={**head, "Content-Range": f"bytes {start}-{end}/{size}"})
    return Response(data, media_type=mime, headers=head)


def _member_note(repo, token: str, note_id: int) -> tuple[dict, dict]:
    r = _me(repo, token)
    n = perks.voice_note(repo, note_id)
    if not n or n["status"] != "live" or not enabled(F.PAID_FRONT_ROW, repo=repo):
        raise HTTPException(404)
    return r, n


@router.get("/d/me/{token}/voice/{note_id}", response_class=HTMLResponse, dependencies=[_LIMIT])
async def voice_page(request: Request, token: str, note_id: int):
    repo = get_repo()
    r, n = _member_note(repo, token, note_id)
    if r["status"] != "active" or not perks.front_row(repo, r["id"]):
        return note(request, "This one is for Front Row members", "Voice notes from the artists we feature come with Front Row.",
                    ("Join Front Row", f"/d/upgrade/{token}/front_row"))
    rd.log_event(repo, "voice note played", subscriber_id=r["id"], value=str(note_id))
    return page("net_voice.html", request, n=n, src=f"/d/me/{token}/voice/{note_id}/audio", token=token)


@router.get("/d/me/{token}/voice/{note_id}/audio", dependencies=[_LIMIT])
async def voice_audio(request: Request, token: str, note_id: int):
    repo = get_repo()
    r, n = _member_note(repo, token, note_id)
    if r["status"] != "active" or not perks.front_row(repo, r["id"]):
        raise HTTPException(404)
    return audio_response(request, *perks.voice_audio(repo, note_id))


@router.get("/d/me/{token}/draw", response_class=HTMLResponse, dependencies=[_LIMIT])
async def draw_page(request: Request, token: str):
    repo = get_repo()
    if not enabled(F.PAID_INDUSTRY_PRO, repo=repo):
        raise HTTPException(404)
    r = _me(repo, token)
    if r["status"] != "active" or not perks.industry_pro(repo, r["id"]):
        return note(request, "Draw data comes with Industry Pro", "Shows, followers and ticket clicks by artist and city, for $10 a month.",
                    ("Join Industry Pro", f"/d/upgrade/{token}/industry_pro"))
    return page("net_draw.html", request, data=perks.draw_data(repo), token=token)


@router.get("/d/me/{token}/booking", response_class=HTMLResponse, dependencies=[_LIMIT])
async def booking_page(request: Request, token: str):
    repo = get_repo()
    if not enabled(F.PAID_INDUSTRY_PRO, repo=repo):
        raise HTTPException(404)
    r = _me(repo, token)
    pro = r["status"] == "active" and perks.industry_pro(repo, r["id"])
    found, waiting = perks.booking_list(repo, pro=pro)
    return page("net_booking.html", request, items=found, waiting=waiting, pro=pro, days=perks.hold_days(repo), token=token)


@router.get("/d/claim/{claim}", response_class=HTMLResponse, dependencies=[_LIMIT])
async def claim_page(request: Request, claim: str):
    repo = get_repo()
    d = perks.by_claim_token(repo, claim)
    if not d:
        raise HTTPException(404)
    return page("net_claim.html", request, d=d, month=perks.month_name(d["month"]))


@router.post("/d/claim/{claim}", response_class=HTMLResponse, dependencies=[_LIMIT])
async def claim(request: Request, claim: str):
    """A button, not the link itself, so a mail scanner opening the link claims nothing."""
    repo = get_repo()
    d = perks.by_claim_token(repo, claim)
    if not d:
        raise HTTPException(404)
    if d["status"] in ("drawn", "notified"):
        perks.mark(repo, d["id"], "claimed")
        rd.log_event(repo, "draw claimed", subscriber_id=d["winner_id"], value=f"{d['kind']}:{d['month']}")
        return note(request, "It's yours", "Thank you. We'll write soon with the details.")
    if d["status"] == "claimed":
        return note(request, "Already claimed", "We have it. We'll write with the details.")
    return note(request, "This draw has closed", "We didn't hear back in time, so it was drawn again. There's another draw next month.")


# ---- artists and venues run their own letter ----

def _owner(repo, token: str) -> dict:
    x = one(repo, "SELECT * FROM owner_letters WHERE token = ?", (token,))
    if not x or not enabled(F.ARTIST_LETTERS if x["kind"] == "artist" else F.VENUE_WHATS_ON, repo=repo):
        raise HTTPException(404)
    return x


def letter_preview(repo, config, x: dict) -> dict | None:
    """The owner's next letter, from items none of their readers has had yet."""
    from weeklyamp.network.mixer import ARTIST_LETTER, Slot, plan
    reader = rd.blank_reader(city=x["city"])
    at = datetime.now(reader["tz"])
    slot = Slot(f"letter-{x['id']}:preview", "letter", at, 8, ARTIST_LETTER, x)
    settings = get_settings(repo)
    sends = plan(reader, pool.live_items(repo), [slot], settings).sends
    if not sends:
        return None
    return sending.render_send(repo, config, sends[0], reader, issues={}, ads={}, settings=settings, flags={})


@router.get("/d/owner/{token}", response_class=HTMLResponse, dependencies=[_LIMIT])
async def owner_page(request: Request, token: str, saved: str = ""):
    repo = get_repo()
    x = _owner(repo, token)
    col = "artist_ids" if x["kind"] == "artist" else "venue_id"
    items = [i for i in rows(repo, f"SELECT * FROM pool_items WHERE {col} LIKE ? AND status != 'cancelled' ORDER BY id DESC LIMIT 60", (f"%{x['ref']}%",))
             if x["ref"] in i[col].split(",")]
    front = enabled(F.PAID_FRONT_ROW, repo=repo)
    return page("net_owner.html", request, letter=x, token=token, report=reports.letter_report(repo, x), items=items, saved=saved, front=front,
                codes=perks.current_codes(repo, mine=f"{x['kind']}:{x['ref']}") if front else [],
                notes=perks.voice_notes(repo, x["ref"]) if front and x["kind"] == "artist" else [], max_mb=perks.MAX_AUDIO_LABEL,
                has_preview=bool(letter_preview(repo, get_config(), x)),
                join_url=f"{get_config().site_domain.rstrip('/')}/d/join/{x['kind']}/{x['ref']}")


@router.get("/d/owner/{token}/preview", response_class=HTMLResponse, dependencies=[_LIMIT])
async def owner_preview(request: Request, token: str):
    repo = get_repo()
    made = letter_preview(repo, get_config(), _owner(repo, token))
    return HTMLResponse(made["html"]) if made else note(request, "Nothing to send yet", "Add a show, a release or some news and your letter builds itself. With nothing new, nothing goes out.")


@router.get("/d/owner/{token}/voice/{note_id}/audio", dependencies=[_LIMIT])
async def owner_voice(request: Request, token: str, note_id: int):
    repo = get_repo()
    x, n = _owner(repo, token), perks.voice_note(repo, note_id)
    if not n or n["artist_ref"] != x["ref"] or x["kind"] != "artist":
        raise HTTPException(404)
    return audio_response(request, *perks.voice_audio(repo, note_id))


@router.get("/d/owner/{token}/subscribers.csv", dependencies=[_LIMIT])
async def owner_export(token: str):
    repo = get_repo()
    x, out = _owner(repo, token), io.StringIO()
    w = csv.writer(out)
    w.writerow(["email", "first_name", "opted_in"])
    for r in reports.letter_readers(repo, x):
        w.writerow([("'" + str(v)) if str(v)[:1] in "=+-@" else v for v in (r["email"], r["first_name"] or "", r["opted_in"])])
    return Response(out.getvalue(), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename={x['ref']}-subscribers.csv"})


@router.post("/d/owner/{token}", dependencies=[_LIMIT])
async def owner_save(request: Request, token: str):
    repo, form = get_repo(), await request.form()
    x, do = _owner(repo, token), form.get("do", "")
    get = lambda k, n=200: str(form.get(k) or "").strip()[:n]          # noqa: E731
    if do == "brand":
        color = get("color", 7)
        if get("reply_to") and not rd.EMAIL_RE.match(get("reply_to")):
            return RedirectResponse(f"/d/owner/{token}?saved=bad-email", status_code=303)
        run(repo, "UPDATE owner_letters SET color = ?, logo_url = ?, voice_note = ?, reply_to = ?, question = ?, send_day = ?, send_hour = ? WHERE id = ?",
            (color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else x["color"], pool.safe_url(get("logo_url", 500)), get("voice_note", 600), get("reply_to"),
             get("question", 200), min(6, int(get("send_day") or 4)), min(20, max(7, int(get("send_hour") or 10))), x["id"]))
    elif do == "approve":
        if letter_preview(repo, get_config(), x):
            run(repo, "UPDATE owner_letters SET first_approved = 1 WHERE id = ?", (x["id"],))
    elif do in ("pause", "resume"):
        run(repo, "UPDATE owner_letters SET paused_at = ? WHERE id = ?", (rd.stamp() if do == "pause" else "", x["id"]))
    elif do in ("presale", "presale_off", "voice", "voice_off"):
        if not enabled(F.PAID_FRONT_ROW, repo=repo):
            raise HTTPException(404)
        owner = f"{x['kind']}:{x['ref']}"
        if do == "presale":
            mine = get("item_id")
            show = one(repo, "SELECT * FROM pool_items WHERE id = ? AND type = 'show'", (int(mine) if mine.isdigit() else 0,))
            ok_show = show and (x["ref"] in show["artist_ids"].split(",") if x["kind"] == "artist" else show["venue_id"] == x["ref"])
            _, bad = perks.add_code(repo, code=get("code", 60), show_title=get("show_title", 160), ends_at=get("ends_at"), note=get("note"),
                                    item_id=show["id"] if ok_show else 0, city=x["city"], added_by=owner,
                                    **({"artist_ref": x["ref"]} if x["kind"] == "artist" else {"venue_ref": x["ref"]}))
            return RedirectResponse(f"/d/owner/{token}?saved={'presale' if not bad else 'presale-bad'}", status_code=303)
        if do == "presale_off":
            perks.switch_code(repo, int(get("id") or 0) if get("id").isdigit() else 0, False, owner=owner)
        elif do == "voice" and x["kind"] == "artist":
            upload = form.get("audio")
            data = await upload.read(perks.MAX_AUDIO + 1) if hasattr(upload, "read") else b""
            _, bad = perks.add_voice_note(repo, artist_name=x["name"], artist_ref=x["ref"], title=get("title", 160), data=data, added_by=owner) \
                if form.get("rights") else (0, "rights")
            return RedirectResponse(f"/d/owner/{token}?saved={'voice' if not bad else 'voice-bad'}", status_code=303)
        elif do == "voice_off":
            perks.set_voice_status(repo, int(get("id") or 0) if get("id").isdigit() else 0, "hidden", owner_ref=x["ref"])
    elif do == "item":
        raw = {"type": get("type"), "title": get("title", 160), "summary_short": " ".join(get("summary", 400).split()[:25]), "body": get("body", 6000),
               "city": x["city"], "scope": "local" if x["city"] else "national", "event_start": get("event_start"), "rights_ok": int(bool(form.get("rights"))),
               "media_url": get("media_url", 500), "media_credit": get("media_credit"), "price": get("price", 60),
               "links": {"tickets": get("tickets", 500), "listen": get("listen", 500), "support": get("support", 500)}}
        raw |= ({"artist_names": x["name"], "artist_ids": x["ref"], "venue_name": get("other")} if x["kind"] == "artist"
                else {"venue_name": x["name"], "venue_id": x["ref"], "artist_names": get("other")})
        if raw["type"] not in ("show", "release", "story", "venue news") or not raw["title"]:
            return RedirectResponse(f"/d/owner/{token}?saved=missing", status_code=303)
        pool.add_item(repo, raw, "artist")
    return RedirectResponse(f"/d/owner/{token}?saved={do}", status_code=303)


# ---- sponsors approve their copy and read their report ----

@router.get("/d/sponsor/{token}", response_class=HTMLResponse, dependencies=[_LIMIT])
async def sponsor_page(request: Request, token: str):
    repo = get_repo()
    p = one(repo, "SELECT * FROM sponsor_placements WHERE token = ?", (token,))
    if not p:
        raise HTTPException(404)
    return page("net_sponsor.html", request, p=p, report=reports.sponsor_report(repo, p), ed=EDITIONS[p["edition"]])


@router.post("/d/sponsor/{token}", dependencies=[_LIMIT])
async def sponsor_approve(token: str):
    repo = get_repo()
    if not one(repo, "SELECT id FROM sponsor_placements WHERE token = ?", (token,)):
        raise HTTPException(404)
    run(repo, "UPDATE sponsor_placements SET sponsor_ok = 1 WHERE token = ?", (token,))
    return RedirectResponse(f"/d/sponsor/{token}", status_code=303)


# ---- other systems: signed, and off until their secret is set ----

async def _signed(request: Request) -> dict:
    """HMAC-SHA256 of the raw body, hex, in X-Dispatch-Signature."""
    secret, body = os.getenv("DISPATCH_HOOK_SECRET", ""), await request.body()
    given = request.headers.get("X-Dispatch-Signature", "")
    if not secret or not hmac.compare_digest(hmac.new(secret.encode(), body, hashlib.sha256).hexdigest(), given):
        raise HTTPException(401)
    try:
        data = json.loads(body)
    except ValueError:
        raise HTTPException(400)
    if not isinstance(data, dict):
        raise HTTPException(400)
    return data


@router.post("/d/hooks/pool/{source}", dependencies=[Depends(require_feature(F.LOCAL_POOL))])
async def pool_hook(request: Request, source: str):
    """CONNECT and STAGE post one show at a time: {"event": "show.scheduled", "item": {...}}."""
    if source not in ("connect", "stage"):
        raise HTTPException(404)
    data, repo = await _signed(request), get_repo()
    item, event = data.get("item") or {}, data.get("event")
    if event == "artist.left":
        return JSONResponse({"removed": pool.remove_artist(repo, str(data.get("artist_id") or "-"))})
    if event not in ("show.scheduled", "show.updated", "show.cancelled"):
        raise HTTPException(400)
    item_id, what = pool.add_item(repo, {**item, "type": "show"}, source)
    if event == "show.cancelled":
        pool.update_item(repo, item_id, {"status": "cancelled"})
        what = "cancelled"
    return JSONResponse({"id": item_id, "result": what})


@router.post("/d/hooks/email")
async def email_hook(request: Request):
    """What the sending service saw: {"event": "bounced" | "soft bounced" | "complained", "email": "..."}."""
    data, repo = await _signed(request), get_repo()
    event, sub = data.get("event"), one(repo, "SELECT id, unsubscribe_token FROM subscribers WHERE email = ?", (str(data.get("email") or "").lower(),))
    if event not in ("bounced", "soft bounced", "complained") or not sub:
        return JSONResponse({"result": "ignored"})
    rd.log_event(repo, event, subscriber_id=sub["id"])
    soft = one(repo, "SELECT COUNT(*) AS n FROM network_events WHERE event = 'soft bounced' AND subscriber_id = ? "
                     "AND created_at > COALESCE((SELECT MAX(created_at) FROM network_events WHERE event = 'opened' AND subscriber_id = ?), '')",
               (sub["id"], sub["id"]))["n"]          # three in a row: an open in between starts the count again
    if event != "soft bounced" or soft >= 3:
        run(repo, "UPDATE subscribers SET status = ? WHERE id = ?", ("unsubscribed" if event == "complained" else "bounced", sub["id"]))
        rd.revoke(repo, sub["id"])
    return JSONResponse({"result": "recorded"})


@router.post("/d/hooks/stripe")
async def stripe_hook(request: Request):
    code, text = billing.webhook(get_repo(), await request.body(), request.headers.get("Stripe-Signature", ""))
    return Response(text, status_code=code)
