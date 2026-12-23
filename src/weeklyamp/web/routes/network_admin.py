"""Running the network: pool, review, issues, previews, sponsors, cities, letters, reports.

Everything under /admin/network is the owner's. /admin/city is the Local
Operator's desk: the same tools, held to the one city they run.
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from weeklyamp.core.feature_flags import FLAG_METADATA, FeatureFlag as F, enabled
from weeklyamp.network import billing, cadence, cities, perks, players, pool, readers as rd, reports, sending, sponsors
from weeklyamp.network.editions import DEFAULTS, EDITIONS, GENRES, SCOPES, TYPES, get_settings, one, rows, run, save_settings, visible
from weeklyamp.web.deps import get_config, get_repo, render
from weeklyamp.web.security import get_actor

router = APIRouter()
city_router = APIRouter()

FLAGS = (F.NEW_SCHEDULE, F.MIXER, F.INTERACTIVE_BLOCKS, F.GHL_SENDING, F.LOCAL_POOL, F.ARTIST_LETTERS, F.VENUE_WHATS_ON,
         F.NETWORK_SPONSORS, F.REFERRALS, F.PAID_FRONT_ROW, F.PAID_INDUSTRY_PRO, F.VENUE_BILLING, F.NETWORK_PLAYERS, F.NETWORK_CADENCE)
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def page(request: Request, tab: str, **ctx) -> HTMLResponse:
    from weeklyamp.network.render import _when, long_date
    repo = get_repo()
    return HTMLResponse(render(f"network/{tab}.html", tab=tab, csrf_token=request.cookies.get("_csrf", ""), editions=visible(repo),
                               perks_tab=enabled(F.PAID_FRONT_ROW, repo=repo) or enabled(F.PAID_INDUSTRY_PRO, repo=repo),
                               msg=request.query_params.get("msg", ""), err=request.query_params.get("err", ""), show_when=_when, days=DAYS,
                               long_date=lambda d: long_date(datetime.fromisoformat(d)), **ctx))


def go(path: str, msg: str = "", err: str = "") -> RedirectResponse:
    from urllib.parse import urlencode
    q = urlencode({k: v for k, v in (("msg", msg), ("err", err)) if v})
    return RedirectResponse(path + (("&" if "?" in path else "?") + q if q else ""), status_code=303)


def _cents(text: str) -> int:
    m = re.fullmatch(r"\$?(\d{1,6})(?:\.(\d{1,2}))?", (text or "0").replace(",", "").strip())
    return int(m[1]) * 100 + int((m[2] or "0").ljust(2, "0")) if m else 0


def _item_from(form) -> dict:
    get = lambda k, n=300: str(form.get(k) or "").strip()[:n]          # noqa: E731
    return {**{k: get(k) for k in ("type", "beat", "title", "summary_short", "city", "scope", "venue_name", "artist_names", "event_start", "expiry",
                                    "price", "media_credit", "source_name")},
            **{k: get(k, 900) for k in ("media_url", "source_url", "template_link")}, "body": get("body", 12000), "source_text": get("source_text", 12000),
            "genres": form.getlist("genres"), "audience": form.getlist("audience"),
            "effort_minutes": int(get("effort_minutes") or 0) if (get("effort_minutes") or "0").isdigit() else 0,
            **{k: int(bool(form.get(k))) for k in ("rights_ok", "core_pick", "featured", "paid_only", "evergreen")},
            "links": {k: get(k, 900) for k in ("tickets", "listen", "support", "act")}}


# ---- overview ----

@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def overview(request: Request):
    repo, config = get_repo(), get_config()
    today = date.today()
    n = lambda sql, *p: one(repo, sql, p)["n"]      # noqa: E731
    week, settings = [], get_settings(repo)
    for d in (today + timedelta(days=i) for i in range(7)):
        for e in visible(repo).values():
            beat = cadence.beat_on(e, d.weekday(), settings)
            if beat is not None:
                week.append({"ed": e, "date": d.isoformat(), "beat": cadence.BEATS.get(beat),
                             "issue": one(repo, "SELECT * FROM network_issues WHERE edition = ? AND issue_date = ?", (e.slug, d.isoformat()))})
    from weeklyamp.delivery.safety import active_pauses
    return page(request, "overview", settings=settings, week=week, cities=cities.all_cities(repo),
                growth_pauses=active_pauses(repo) if enabled(F.COMPLAINT_PAUSE, repo=repo) else [],
                waiting=n("SELECT COUNT(*) AS n FROM pool_items WHERE status = 'review'"),
                ready=n("SELECT COUNT(*) AS n FROM pool_items WHERE status IN ('approved', 'live')"),
                readers=n("SELECT COUNT(*) AS n FROM reader_profiles p JOIN subscribers s ON s.id = p.subscriber_id WHERE s.status = 'active'"),
                sent=n("SELECT COUNT(*) AS n FROM network_sends WHERE sent_at > ?", rd.stamp(datetime.now(timezone.utc) - timedelta(days=7))),
                missing=sending.adapter_missing(config, repo), workers=config.workers_enabled if hasattr(config, "workers_enabled") else None,
                flags=[(f, FLAG_METADATA[f][0], FLAG_METADATA[f][2], enabled(f, repo=repo)) for f in FLAGS])


@router.post("/pause")
async def pause(request: Request):
    """The kill switches. They take effect on the next reader, not the next run."""
    repo, form = get_repo(), await request.form()
    s, what, ref = get_settings(repo), form.get("what"), str(form.get("ref") or "")
    if what == "all":
        save_settings(repo, {"paused_all": not s["paused_all"]})
    elif (what, ref) and what in ("editions", "cities"):
        key = f"paused_{what}"
        save_settings(repo, {key: [x for x in s[key] if x != ref] if ref in s[key] else [*s[key], ref]})
    return go("/admin/network", "Done.")


# ---- the pool and the review queue ----

def _pool_list(repo, q: dict, city: str = "") -> list[dict]:
    where, params = ["1 = 1"], []
    for col in ("status", "type", "source", "city"):
        value = city if col == "city" and city else q.get(col)
        if value:
            where.append(f"{col} = ?")
            params.append(value)
    if q.get("q"):
        where.append("(LOWER(title) LIKE ? OR LOWER(artist_names) LIKE ? OR LOWER(venue_name) LIKE ?)")
        params += [f"%{q['q'].lower()}%"] * 3
    return rows(repo, f"SELECT * FROM pool_items WHERE {' AND '.join(where)} ORDER BY CASE WHEN status = 'review' THEN 0 ELSE 1 END, "
                      "id DESC LIMIT 200", tuple(params))


@router.get("/pool", response_class=HTMLResponse)
async def pool_page(request: Request):
    repo, q = get_repo(), dict(request.query_params)
    raw = rows(repo, "SELECT id, title, url, summary FROM raw_content WHERE LOWER(title) LIKE ? ORDER BY id DESC LIMIT 20",
               (f"%{q['find'].lower()}%",)) if q.get("find") else []
    return page(request, "pool", items=_pool_list(repo, q), q=q, types=TYPES, cities=cities.all_cities(repo), raw=raw)


def _edit_page(request: Request, item: dict, **ctx) -> HTMLResponse:
    return page(request, "item", beats=cadence.BEATS if enabled(F.NETWORK_CADENCE, repo=get_repo()) else {}, item=pool.hydrate(item), types=TYPES, scopes=SCOPES, genres=(*GENRES, "Closer"),
                cities=cities.all_cities(get_repo()), **ctx)


@router.get("/item/{item_id}", response_class=HTMLResponse)
async def item_page(request: Request, item_id: str):
    repo = get_repo()
    if item_id == "new":
        return _edit_page(request, {f: (0 if f in pool._INTS else "") for f in pool.FIELDS} | {"id": 0, "scope": "national", "type": "story"})
    item = one(repo, "SELECT * FROM pool_items WHERE id = ?", (int(item_id) if item_id.isdigit() else 0,))
    if not item:
        raise HTTPException(404)
    return _edit_page(request, item)


def _save_item(repo, item_id: int, form, *, city: str = "") -> tuple[int, str]:
    raw = _item_from(form)
    if city:
        raw |= {"city": city, "scope": "local", "core_pick": 0, "featured": 0, "paid_only": 0}
    if not item_id:
        new_id, what = pool.add_item(repo, raw, "staff")
        return new_id, {"added": "Added.", "merged": "That show was already in the pool, so the details were merged.",
                        "unchanged": "That one is already in the pool."}[what]
    old = one(repo, "SELECT * FROM pool_items WHERE id = ?", (item_id,))
    new = pool.normalize({**raw, "source_ref": old["source_ref"]}, old["source"])
    keep = ("status", "review_reason", "source", "trust", "raw_content_id", "dedupe_key", "cluster_id") + (("core_pick", "featured", "paid_only") if city else ()) \
        + (() if "beat" in form else ("beat",))
    changes = {k: v for k, v in new.items() if k not in keep}
    # A person rewriting flagged copy has to say they checked it; saving alone doesn't clear the flag.
    if old["review_reason"].startswith("Unverified:") and form.get("checked"):
        changes["review_reason"] = "Full review before it can send."
    pool.update_item(repo, item_id, changes)
    return item_id, "Saved."


@router.post("/item/{item_id}")
async def item_save(request: Request, item_id: int):
    repo, form = get_repo(), await request.form()
    do = form.get("do", "save")
    if do in ("save", "approve"):
        item_id, msg = _save_item(repo, item_id, form)
        if do == "approve":
            bad = pool.approve(repo, item_id)
            return go(f"/admin/network/item/{item_id}", "" if bad else "Approved.", bad)
        return go(f"/admin/network/item/{item_id}", msg)
    if do == "outline":
        item_id, _ = _save_item(repo, item_id, form)
        card = one(repo, "SELECT beat, body FROM pool_items WHERE id = ?", (item_id,))
        if not card["beat"]:
            return go(f"/admin/network/item/{item_id}", err="Pick a format first: The Replay, The Deep Cut or The Story.")
        if card["body"].strip():
            return go(f"/admin/network/item/{item_id}", err="The body already has words in it. Clear it to start from the outline.")
        pool.update_item(repo, item_id, {"body": cadence.BEATS[card["beat"]].outline})
        return go(f"/admin/network/item/{item_id}", "The outline is in the body. Replace everything in [[double brackets]].")
    if do == "write":
        from starlette.concurrency import run_in_threadpool
        try:
            made = await run_in_threadpool(pool.write_copy, repo, get_config(), item_id)
        except Exception as exc:
            made = {"ok": False, "error": f"The writer didn't answer: {exc}"}
        if not made["ok"]:
            return go(f"/admin/network/item/{item_id}", err=made["error"])
        return go(f"/admin/network/item/{item_id}", "Drafted from the source text. Read it before approving."
                  + (f" {made['blocked']} claims don't trace to the source." if made["blocked"] else ""))
    if do in ("cancel", "reject"):
        pool.update_item(repo, item_id, {"status": "cancelled", "review_reason": "" if do == "cancel" else "Rejected."})
        return go("/admin/network/pool", "Cancelled. Anyone who was sent it gets a correction in their next issue." if do == "cancel" else "Rejected.")
    raise HTTPException(400)


@router.post("/pool/approve")
async def approve_many(request: Request):
    repo, form = get_repo(), await request.form()
    results = [pool.approve(repo, int(i)) for i in form.getlist("ids") if str(i).isdigit()]
    ok = sum(1 for r in results if not r)
    return go("/admin/network/pool?status=review", f"{ok} approved." if ok else "", next((r for r in results if r), ""))


@router.post("/pool/from-research/{raw_id}")
async def promote(raw_id: int):
    """Turn a research item into a card for the writer. The source text stays on the card."""
    repo = get_repo()
    r = one(repo, "SELECT r.*, s.name AS source_name FROM raw_content r LEFT JOIN sources s ON s.id = r.source_id WHERE r.id = ?", (raw_id,))
    if not r:
        raise HTTPException(404)
    new_id, _ = pool.add_item(repo, {"type": "story", "title": r["title"], "source_url": r["url"], "source_name": r["source_name"] or "",
                                     "source_text": f"{r['summary'] or ''}\n\n{r['full_text'] or ''}"[:12000], "raw_content_id": raw_id}, "research")
    return go(f"/admin/network/item/{new_id}", "Added from research. Let the writer draft it, or write it yourself.")


# ---- issues ----

@router.get("/issues", response_class=HTMLResponse)
async def issues_page(request: Request):
    repo = get_repo()
    settings = get_settings(repo)
    return page(request, "issues", issues=rows(repo, "SELECT * FROM network_issues ORDER BY issue_date DESC, id DESC LIMIT 100"),
                next_dates={e.slug: next((date.today() + timedelta(days=i)).isoformat() for i in range(7)
                                         if (date.today() + timedelta(days=i)).weekday() == e.weekday) for e in visible(repo).values()},
                beat_of=lambda i: cadence.BEATS.get(cadence.beat_of(i, settings)))


@router.post("/issues")
async def issue_create(request: Request):
    repo, form = get_repo(), await request.form()
    ed, day = EDITIONS.get(str(form.get("edition"))), str(form.get("issue_date") or "")
    try:
        right = ed and cadence.beat_on(ed, date.fromisoformat(day).weekday(), get_settings(repo)) is not None
    except ValueError:
        right = False
    if not right:
        return go("/admin/network/issues", err=f"{ed.name} goes out on {cadence.days_text(ed, get_settings(repo))}. Pick one." if ed else "Pick an edition.")
    run(repo, "INSERT INTO network_issues (edition, issue_date) VALUES (?, ?) ON CONFLICT(edition, issue_date) DO NOTHING", (ed.slug, day))
    return go(f"/admin/network/issues/{one(repo, 'SELECT id FROM network_issues WHERE edition = ? AND issue_date = ?', (ed.slug, day))['id']}")


def _get_issue(repo, issue_id: int) -> dict:
    i = one(repo, "SELECT * FROM network_issues WHERE id = ?", (issue_id,))
    if not i:
        raise HTTPException(404)
    return i


@router.get("/issues/{issue_id}", response_class=HTMLResponse)
async def issue_page(request: Request, issue_id: int):
    repo, config = get_repo(), get_config()
    i = _get_issue(repo, issue_id)
    picks = sending.candidates(repo, i)
    lead = next((p for p in picks if p["id"] == i["lead_item_id"]), None)
    clip = f"{lead['title']}\n\n{lead['summary_short']}\n\nRead it: {config.site_domain.rstrip('/')}/read/story/{lead['id']}?from=social" if lead else ""
    checks_on = enabled(F.SEND_CHECKS, repo=repo)
    if checks_on:
        from weeklyamp.delivery import safety
    play = {"players_on": enabled(F.NETWORK_PLAYERS, repo=repo)}
    if play["players_on"]:
        live = [c for c in cities.all_cities(repo) if c["state"] == "live"]
        picks_for = [(name, players.for_issue(repo, i, picks, slug)) for name, slug in [("most readers", ""), *((c["name"], c["slug"]) for c in live)]]
        chosen = players.track_ids(i)
        play |= {"stations": [s for s in players.stations(repo) if players.can_play(s) or s["ref"] == i["station_ref"]], "chosen_tracks": chosen,
                 "tracks": [t for t in rows(repo, "SELECT * FROM featured_tracks ORDER BY artist_name, id") if t["status"] == "ready" or t["id"] in chosen],
                 "station_picks": [(name, p["station"], p["why"]) for name, p in picks_for]}
    s = get_settings(repo)
    beat = cadence.beat_of(i, s)
    return page(request, "issue", **play, cadence_on=cadence.on(s), beat=cadence.BEATS.get(beat), short=cadence.is_short(beat),
                advice=cadence.advice(i, picks, s) if i["status"] != "approved" else [],
                promo=cadence.campaign_for(i["edition"], i["issue_date"], s) if beat != cadence.REPLAY else None, issue=i, ed=EDITIONS[i["edition"]], picks=picks, problems=sending.issue_problems(repo, i) if i["status"] != "approved" else [],
                checks_on=checks_on, checks=safety.latest(repo, "network", issue_id) if checks_on else None,
                settings=get_settings(repo), has_preview=bool(sending.web_issue(repo, config, i)), cities=cities.all_cities(repo), clip=clip)


@router.get("/issues/{issue_id}/preview", response_class=HTMLResponse)
async def issue_preview(issue_id: int, city: str = ""):
    repo = get_repo()
    made = sending.web_issue(repo, get_config(), _get_issue(repo, issue_id), city)
    return HTMLResponse(made["html"] if made else "<p>Too few items to send yet.</p>")


@router.post("/issues/{issue_id}")
async def issue_save(request: Request, issue_id: int):
    repo, form = get_repo(), await request.form()
    i, do, here = _get_issue(repo, issue_id), form.get("do"), f"/admin/network/issues/{issue_id}"
    if do == "unapprove":
        run(repo, "UPDATE network_issues SET status = 'draft', approved_at = '', item_ids = '' WHERE id = ?", (issue_id,))
        return go(here, "Back to draft. It won't send until it's signed again.")
    if do == "correct":
        run(repo, "UPDATE network_issues SET correction = ? WHERE id = ?", (str(form.get("correction") or "").strip()[:600], issue_id))
        return go(here, "The correction is on the web page now.")
    if do == "test":
        missing = sending.adapter_missing(get_config(), repo)
        if missing:
            return go(here, err="Sending isn't set up yet. Still needed: " + ", ".join(missing))
        to, made = str(form.get("email") or "").strip(), sending.web_issue(repo, get_config(), i)
        if not rd.EMAIL_RE.match(to) or not made:
            return go(here, err="Give an email address, and make sure the issue has enough items.")
        sub = one(repo, "SELECT id, email, ghl_contact_id FROM subscribers WHERE email = ?", (to.lower(),)) or {"id": 0, "email": to, "ghl_contact_id": ""}
        try:
            sending.get_adapter(repo, get_config()).send(sub, {**made, "subject": f"[Test] {made['subject']}"}, "")
        except Exception as exc:
            return go(here, err=f"The test didn't send: {exc}")
        return go(here, f"Test sent to {to}.")
    if i["status"] == "approved":
        return go(here, err="This issue is signed. Take it back to draft to change it.")
    lead = str(form.get("lead_item_id") or "0")
    run(repo, "UPDATE network_issues SET subject = ?, intro_title = ?, intro = ?, ps = ?, lead_item_id = ? WHERE id = ?",
        (str(form.get("subject") or "").strip()[:150], str(form.get("intro_title") or "").strip()[:100], str(form.get("intro") or "").strip()[:3000],
         str(form.get("ps") or "").strip()[:3000], int(lead) if lead.isdigit() else 0, issue_id))
    if "next_text" in form:
        url = str(form.get("next_url") or "").strip()[:900]
        run(repo, "UPDATE network_issues SET next_text = ?, next_url = ?, next_label = ? WHERE id = ?",
            (str(form.get("next_text") or "").strip()[:300], pool.safe_url(url), str(form.get("next_label") or "").strip()[:40], issue_id))
        if url and not pool.safe_url(url):
            return go(here, err="The rest is saved, but the next step's link has to start with https://.")
    if enabled(F.NETWORK_PLAYERS, repo=repo):
        station = str(form.get("station_ref") or "")
        if station not in ("", players.NONE) and not one(repo, "SELECT id FROM radio_stations WHERE ref = ?", (station,)):
            station = ""
        ids = [x for x in form.getlist("track_ids") if str(x).isdigit()]
        if len(ids) > players.MAX_TRACKS:
            return go(here, err=f"The words are saved, but choose up to {players.MAX_TRACKS} tracks for one issue.")
        run(repo, "UPDATE network_issues SET station_ref = ?, track_ids = ? WHERE id = ?", (station, ",".join(ids), issue_id))
    if do == "approve":
        bad = sending.approve_issue(repo, issue_id, str(form.get("signed_by") or ""))
        if not bad and enabled(F.SEND_CHECKS, repo=repo):
            from weeklyamp.delivery import safety
            row = safety.check_network_issue(repo, get_config(), _get_issue(repo, issue_id))
            if not row["passed"]:
                return go(here, "Signed, but its checks failed. It won't send until they pass or you override them below.")
        return go(here, "" if bad else "Signed. It sends on its day, in each reader's morning or evening.", " ".join(bad))
    return go(here, "Saved.")


# ---- what one reader gets, and why ----

@router.get("/preview", response_class=HTMLResponse)
async def preview(request: Request):
    repo, q = get_repo(), request.query_params
    now = datetime.now(timezone.utc)
    reader, plan = None, None
    if q.get("email"):
        found = one(repo, "SELECT id FROM subscribers WHERE email = ?", (q["email"].strip().lower(),))
        got = rd.load_readers(repo, now, only=found["id"]) if found else []
        reader = got[0] if got else None
    elif q.get("editions") or q.get("city"):
        eds = [e for e in q.getlist("editions") if e in EDITIONS] or ["magazine"]
        city = cities.get_city(repo, q.get("city", ""))
        reader = rd.blank_reader(editions=eds, home_edition=eds[0], city=city["slug"] if city else "", city_live=bool(city and city["state"] == "live"),
                                 weekly_cap=3, follows={"artist": {pool.slugify(a) for a in q.get("artists", "").split(",") if a.strip()}, "venue": set(),
                                                        "genre": {g.lower() for g in q.getlist("genres")}})
    if reader:
        monday = rd.week_start(now.astimezone(reader["tz"]))
        start = monday if q.get("week") != "next" else monday + timedelta(days=7)
        at = now if q.get("week") != "next" else start.astimezone(timezone.utc)
        if at == now and not q.get("email"):
            at = start.astimezone(timezone.utc)
        plan = sending.plan_reader(repo, reader, at, drafts=True)
    return page(request, "preview", reader=reader, plan=plan, q=q, chosen=q.getlist("editions"), liked=q.getlist("genres"), genres=GENRES, cities=cities.all_cities(repo))


# ---- questions (Trivia & Polls, without needing an old-style issue) ----

@router.get("/questions", response_class=HTMLResponse)
async def questions(request: Request):
    repo = get_repo()
    found = rows(repo, "SELECT q.*, (SELECT COUNT(*) FROM trivia_poll_votes v WHERE v.trivia_poll_id = q.id) AS votes FROM trivia_polls q ORDER BY q.id DESC LIMIT 60")
    for q in found:
        q["options"] = json.loads(q["options_json"] or "[]")
    return page(request, "questions", questions=found, on=enabled(F.INTERACTIVE_BLOCKS, repo=repo), streaks=reports.streaks(repo, date.today().strftime("%Y-%m")),
                open_qs=perks.open_questions(repo), replies=perks.replies(repo), next_mag=perks.next_magazine(),
                streak_draws=perks.draws(repo, "quiz_streak"), last_month=perks.last_month(), month_name=perks.month_name,
                last_streaks=reports.streaks(repo, perks.last_month()))


@router.post("/questions")
async def question_save(request: Request):
    repo, form = get_repo(), await request.form()
    do = form.get("do", "")
    if do == "reply":
        qid = str(form.get("question_id") or "")
        _, bad = perks.add_reply(repo, int(qid) if qid.isdigit() else 0, str(form.get("reply") or ""),
                                 first_name=str(form.get("first_name") or ""), place=str(form.get("place") or ""),
                                 email=str(form.get("email") or ""))
        return go("/admin/network/questions#replies", "" if bad else "Saved. Pick it once the reader has said yes to printing it.", bad)
    if do in ("pick_reply", "drop_reply"):
        rid = int(str(form.get("reply_id") or 0)) if str(form.get("reply_id") or "").isdigit() else 0
        if do == "drop_reply":
            perks.drop_reply(repo, rid)
            return go("/admin/network/questions#replies", "It won't be printed.")
        bad = perks.pick_reply(repo, rid, str(form.get("permission_note") or ""), str(form.get("print_on") or ""))
        return go("/admin/network/questions#replies", "" if bad else "It runs in that Magazine, with interactive blocks on.", bad)
    if form.get("id"):
        to = form.get("status")
        if to in ("active", "closed"):
            run(repo, "UPDATE trivia_polls SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (to, int(str(form["id"]))))
        return go("/admin/network/questions", "Done.")
    kind, text = form.get("kind"), str(form.get("question") or "").strip()[:300]
    options = [o.strip()[:120] for o in str(form.get("options") or "").splitlines() if o.strip()][:4]
    right = int(str(form.get("correct") or "0")) - 1 if str(form.get("correct") or "0").isdigit() else -1
    source = pool.safe_url(str(form.get("source") or ""))
    if not text or kind not in ("quiz", "poll", "open") or (kind != "open" and len(options) < 2):
        return go("/admin/network/questions", err="It needs a question, and at least two answers unless it's an open one.")
    if kind == "quiz" and (not 0 <= right < len(options) or not source):
        return go("/admin/network/questions", err="A quiz needs its right answer marked and a link that proves it.")
    note = str(form.get("explanation") or "").strip()[:400]
    run(repo, "INSERT INTO trivia_polls (question_type, question_text, options_json, correct_option_index, explanation, edition_slug, status) VALUES (?, ?, ?, ?, ?, ?, 'draft')",
        ("trivia" if kind == "quiz" else "poll", text, json.dumps([] if kind == "open" else options), right if kind == "quiz" else -1,
         f"{note} Source: {source}".strip() if source else note, form.get("edition") if form.get("edition") in EDITIONS else ""))
    return go("/admin/network/questions", "Saved as a draft. Switch it on when you're ready.")


# ---- paid perks: Front Row and Industry Pro ----

@router.get("/perks", response_class=HTMLResponse)
async def perks_page(request: Request):
    repo = get_repo()
    days = perks.get_perk_settings(repo)["pro_early_days"]
    booking, _ = perks.booking_list(repo, pro=True)
    shows = rows(repo, "SELECT id, title, event_start, venue_name FROM pool_items WHERE type = 'show' AND status IN ('approved', 'live') "
                       "AND event_start > ? ORDER BY event_start LIMIT 80", (datetime.now().replace(microsecond=0).isoformat(),))
    return page(request, "perks", front_on=enabled(F.PAID_FRONT_ROW, repo=repo), pro_on=enabled(F.PAID_INDUSTRY_PRO, repo=repo),
                codes=perks.all_codes(repo), draws=perks.draws(repo, "guest_list"), notes=perks.voice_notes(repo), shows=shows,
                members=len(perks.front_row_entrants(repo)), month=date.today().strftime("%Y-%m"), month_name=perks.month_name,
                data=perks.draw_data(repo), booking=booking, early_days=days, free_from=perks.free_from, max_mb=perks.MAX_AUDIO_LABEL)


def _back(form) -> str:
    return "/admin/network/questions" if form.get("back") == "questions" else "/admin/network/perks"


@router.post("/perks")
async def perks_save(request: Request):
    repo, form = get_repo(), await request.form()
    do, here = str(form.get("do") or ""), _back(form)
    get = lambda k, n=200: str(form.get(k) or "").strip()[:n]          # noqa: E731
    num = lambda k: int(get(k)) if get(k).isdigit() else 0          # noqa: E731
    actor = get_actor(request)
    who = getattr(actor, "name", "") or "staff"
    if do == "code":
        new, bad = perks.add_code(repo, code=get("code", 60), show_title=get("show_title"), ends_at=get("ends_at"), starts_at=get("starts_at"),
                                  item_id=num("item_id"), city=get("city"), note=get("note"), link=get("link", 600), added_by=who)
        return go(here, "" if bad else "Added. Front Row members see it in their next issue and on their page.", bad)
    if do in ("code_off", "code_on"):
        perks.switch_code(repo, num("id"), do == "code_on")
        return go(here, "Done.")
    if do == "voice":
        upload = form.get("audio")
        data = await upload.read(perks.MAX_AUDIO + 1) if hasattr(upload, "read") else b""
        new, bad = perks.add_voice_note(repo, artist_name=get("artist_name", 120), title=get("title", 160), data=data, added_by=who, live=True)
        return go(here, "" if bad else "Added. Front Row members get a play link in their next issue.", bad)
    if do in ("voice_live", "voice_hidden"):
        perks.set_voice_status(repo, num("id"), do.split("_")[1])
        return go(here, "Done.")
    if do == "settings":
        days = get("pro_early_days")
        if not days.isdigit() or not 0 <= int(days) <= 30:
            return go(here, err="Give a number of days from 0 to 30.")
        perks.save_perk_settings(repo, {"pro_early_days": int(days)})
        return go(here, "Saved.")
    if do == "draw":
        d, bad = perks.run_draw(repo, get("kind"), get("month", 7), get("prize"), item_id=num("item_id"), drawn_by=who)
        return go(here, "" if bad else f"Drawn from {d['entrant_count']} entrants. Now let the winner know.", bad)
    if do == "redraw":
        d, bad = perks.redraw(repo, num("id"), drawn_by=who)
        return go(here, "" if bad else f"Drawn again from {d['entrant_count']} entrants.", bad)
    if do == "notify":
        bad = perks.notify(repo, get_config(), num("id"))
        return go(here, "" if bad else "The winner has an email with a link to claim it.", bad)
    if do in ("notified", "claimed"):
        perks.mark(repo, num("id"), do)
        return go(here, "Done.")
    if do == "print_on":
        ok = perks.set_print_on(repo, num("id"), get("print_on", 10))
        return go(here, "Saved." if ok else "", "" if ok else "Pick a date.")
    raise HTTPException(400)


@router.get("/perks/voice/{note_id}/audio")
async def perks_voice_audio(request: Request, note_id: int):
    from weeklyamp.web.routes.network_public import audio_response
    found = perks.voice_audio(get_repo(), note_id)
    if not found:
        raise HTTPException(404)
    return audio_response(request, *found)


# ---- sponsors ----

@router.get("/sponsors", response_class=HTMLResponse)
async def sponsors_page(request: Request):
    repo = get_repo()
    return page(request, "sponsors", **_sponsor_ctx(repo, request))


def _sponsor_ctx(repo, request: Request, city: str = "") -> dict:
    start = date.today() - timedelta(days=date.today().weekday())
    booked = rows(repo, "SELECT * FROM sponsor_placements WHERE status != 'cancelled' AND ends_on >= ? ORDER BY starts_on, id", (start.isoformat(),))
    if city:
        booked = [p for p in booked if city in p["cities"].split(",") or not p["cities"]]
    for p in booked:
        p["ready"], p["report"] = sponsors.is_ready(p), reports.sponsor_report(repo, p)
    grid = []
    for e in visible(repo).values():
        for w in range(4):
            d = (start + timedelta(days=e.weekday + 7 * w)).isoformat()
            grid.append({"ed": e, "date": d, "slots": {pos: [p for p in booked if p["edition"] == e.slug and p["position"] == pos and p["starts_on"] <= d <= p["ends_on"]]
                                                       for pos in sponsors.POSITIONS}})
    month = request.query_params.get("month") or date.today().strftime("%Y-%m")
    month = month if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month) else date.today().strftime("%Y-%m")
    splits = [s for s in sponsors.split(repo, f"{month}-01", f"{month}-31") if not city or s["city"] == city]
    return dict(booked=booked, grid=grid, positions=sponsors.POSITIONS, tiers=sponsors.TIERS, cities=cities.all_cities(repo), month=month, splits=splits,
                network_on=enabled(F.NETWORK_SPONSORS, repo=repo), site=get_config().site_domain.rstrip("/"), city=city)


def _booking(form) -> dict:
    get = lambda k, n=200: str(form.get(k) or "").strip()[:n]          # noqa: E731
    return {**{k: get(k) for k in ("tier", "position", "sponsor_name", "edition", "starts_on", "ends_on", "headline", "button")},
            "category": get("category").lower(), "venue_id": pool.slugify(get("venue")), "body": get("body", 400), "link": pool.safe_url(get("link", 600)),
            "image_url": pool.safe_url(get("image_url", 600)), "cities": ",".join(form.getlist("cities")), "price_cents": _cents(get("price"))}


@router.post("/sponsors")
async def sponsor_save(request: Request):
    repo, form = get_repo(), await request.form()
    do = form.get("do")
    if do == "book":
        f = _booking(form)
        if f["tier"] != "local" and not enabled(F.NETWORK_SPONSORS, repo=repo):
            return go("/admin/network/sponsors", err="Regional and national sponsors are switched off. Turn on their feature flag first.")
        if not f["link"]:
            return go("/admin/network/sponsors", err="The sponsor needs a web link.")
        chosen = [e for e in form.getlist("edition") if e in EDITIONS] or [f["edition"]]
        done, refused = [], []
        for ed in chosen:                                   # one booking per edition, so each has its own report
            new, bad = sponsors.book(repo, **{**f, "edition": ed})
            (refused.append(f"{EDITIONS[ed].name if ed in EDITIONS else ed}: {bad}") if bad else done.append(ed))
        msg = (f"Booked in {len(done)} edition{'s' if len(done) != 1 else ''}. Approve the copy, then send the sponsor their page."
               if done else "")
        return go("/admin/network/sponsors", msg, " ".join(refused))
    pid = int(str(form.get("id") or 0))
    if do in ("staff_ok", "operator_ok"):
        run(repo, f"UPDATE sponsor_placements SET {do} = 1 WHERE id = ?", (pid,))
    elif do == "cancel":
        run(repo, "UPDATE sponsor_placements SET status = 'cancelled' WHERE id = ?", (pid,))
    return go("/admin/network/sponsors", "Done.")


# ---- cities ----

@router.get("/cities", response_class=HTMLResponse)
async def cities_page(request: Request):
    from weeklyamp.web import team
    repo = get_repo()
    found = cities.all_cities(repo)
    for c in found:
        c["share"] = reports.local_share(repo, c["slug"])
        c["readers"] = one(repo, "SELECT COUNT(*) AS n FROM reader_profiles p JOIN subscribers s ON s.id = p.subscriber_id WHERE p.city = ? AND s.status = 'active'", (c["slug"],))["n"]
        c["items"] = one(repo, "SELECT COUNT(*) AS n FROM pool_items WHERE city = ? AND status IN ('approved', 'live')", (c["slug"],))["n"]
    return page(request, "cities", cities=found, states=cities.STATES, on=enabled(F.LOCAL_POOL, repo=repo),
                members=[m for m in team.list_members(repo, include_inactive=False) if "city" in (m["areas"] or "").split(",")])


def _feeds(text: str) -> list[dict]:
    """One per line: venue name | calendar address."""
    return [{"venue": a.strip(), "url": b.strip()} for a, _, b in (line.partition("|") for line in (text or "").splitlines()) if a.strip() and b.strip()]


@router.post("/cities")
async def city_save(request: Request):
    repo, form = get_repo(), await request.form()
    get = lambda k: str(form.get(k) or "")          # noqa: E731
    if form.get("do") == "sync":
        from starlette.concurrency import run_in_threadpool
        bad = await run_in_threadpool(pool.sync_feeds, repo)
        return go("/admin/network/cities", "" if bad else "Calendars loaded.", "; ".join(bad))
    slug, bad = cities.save_city(repo, name=get("name"), slug=get("slug"), timezone=get("timezone"), state=get("state"), masthead=get("masthead"),
                                 operator_name=get("operator_name"), operator_email=get("operator_email"), feeds=_feeds(get("feeds")), price_list=get("price_list"))
    if not bad:
        cities.set_operator_member(repo, slug, int(get("member") or 0))
    return go("/admin/network/cities", "" if bad else "Saved.", bad)


# ---- letters ----

@router.get("/letters", response_class=HTMLResponse)
async def letters_page(request: Request):
    repo = get_repo()
    found = rows(repo, "SELECT * FROM owner_letters ORDER BY name")
    for x in found:
        x["report"] = reports.letter_report(repo, x)
    return page(request, "letters", letters=found, cities=cities.all_cities(repo), site=get_config().site_domain.rstrip("/"),
                on={"artist": enabled(F.ARTIST_LETTERS, repo=repo), "venue": enabled(F.VENUE_WHATS_ON, repo=repo)})


@router.post("/letters")
async def letter_save(request: Request):
    repo, form = get_repo(), await request.form()
    if form.get("id"):
        run(repo, "UPDATE owner_letters SET active = 1 - active WHERE id = ?", (int(str(form["id"])),))
        return go("/admin/network/letters", "Done.")
    name, kind = str(form.get("name") or "").strip()[:120], form.get("kind")
    if not name or kind not in ("artist", "venue"):
        return go("/admin/network/letters", err="It needs a name.")
    run(repo, "INSERT INTO owner_letters (kind, ref, name, token, city, reply_to, active) VALUES (?, ?, ?, ?, ?, ?, 1) ON CONFLICT(kind, ref) DO NOTHING",
        (kind, pool.slugify(name), name, secrets.token_urlsafe(24), str(form.get("city") or ""), str(form.get("reply_to") or "").strip()[:200]))
    return go("/admin/network/letters", "Set up. Send the owner their private page; nothing goes out until they approve their first one.")


# ---- reports and settings ----

@router.get("/reports", response_class=HTMLResponse)
async def reports_page(request: Request):
    repo = get_repo()
    month = request.query_params.get("month") or (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    counts = {r["event"]: r["n"] for r in rows(repo, "SELECT event, COUNT(*) AS n FROM network_events WHERE created_at > ? GROUP BY event",
                                               (rd.stamp(datetime.now(timezone.utc) - timedelta(days=7)),))}
    return page(request, "reports", health=reports.edition_health(repo), growth=reports.growth(repo), kit=reports.media_kit(repo), counts=counts,
                month=month, payouts=billing.payouts(repo, month) if re.fullmatch(r"\d{4}-\d{2}", month) else [], paid_on=enabled(F.PAID_FRONT_ROW, repo=repo))


@router.get("/reports/payouts.csv")
async def payouts_csv(month: str):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise HTTPException(400)
    lines = ["month,artist,members,usd"] + [f"{month},{p['artist_ref']},{p['members']},{p['cents'] / 100:.2f}" for p in billing.payouts(get_repo(), month)]
    return Response("\n".join(lines) + "\n", media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=front-row-{month}.csv"})


@router.post("/reports/payouts")
async def payouts_run(request: Request):
    month = str((await request.form()).get("month") or "")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month) or month >= date.today().strftime("%Y-%m"):
        return go("/admin/network/reports", err="Work out a month's shares once it's over.")
    r = billing.allocate_front_row(get_repo(), month)
    return go(f"/admin/network/reports?month={month}", f"{r['members']} members, ${r['artist_cents'] / 100:.2f} to artists.")


# ---- the players ----

@router.get("/players", response_class=HTMLResponse)
async def players_page(request: Request):
    repo = get_repo()
    tracks = rows(repo, "SELECT * FROM featured_tracks ORDER BY CASE status WHEN 'review' THEN 0 WHEN 'ready' THEN 1 ELSE 2 END, id DESC LIMIT 200")
    players.allow(request, tracks)
    return page(request, "players", on=enabled(F.NETWORK_PLAYERS, repo=repo), stations=players.stations(repo), tracks=tracks, genres=GENRES,
                made_for=players.MADE_FOR, feeds=[(w, players.feed_ready(w)) for w in ("RADIO", "LABEL")])


@router.post("/players")
async def players_sync(request: Request):
    from starlette.concurrency import run_in_threadpool
    which = str((await request.form()).get("sync") or "")
    if which not in ("RADIO", "LABEL"):
        raise HTTPException(400)
    try:
        return go("/admin/network/players", await run_in_threadpool(players.sync, get_repo(), which))
    except players.FeedError as exc:
        return go("/admin/network/players", err=str(exc))


@router.post("/players/station/{ref}")
async def players_station(request: Request, ref: str):
    form = await request.form()
    players.edit_station(get_repo(), ref, made_for=str(form.get("made_for") or ""), artist_names=str(form.get("artist_names") or ""),
                         city=str(form.get("city") or ""), genres=form.getlist("genres"), hidden=bool(form.get("hidden")))
    return go("/admin/network/players", "Station saved.")


@router.post("/players/track/{track_id}")
async def players_track(request: Request, track_id: int):
    form, repo = await request.form(), get_repo()
    if track_id and not one(repo, "SELECT id FROM featured_tracks WHERE id = ?", (track_id,)):
        raise HTTPException(404)
    given = {**{k: form.get(k) for k in players.TRACK_FIELDS}, "genres": form.getlist("genres")}
    if not str(given["title"] or "").strip() and not str(given["artist_name"] or "").strip():
        return go("/admin/network/players", err="Give the artist's name or a title.")
    _, bad = players.save_track(repo, track_id, given, ready=bool(form.get("ready")))
    if bad:
        return go("/admin/network/players", err="Saved, but not cleared to run. " + " ".join(bad))
    return go("/admin/network/players", "Cleared to run. Choose it on an issue's page." if form.get("ready") else "Saved.")


# ---- the weekly cadence ----

@router.get("/cadence", response_class=HTMLResponse)
async def cadence_page(request: Request):
    repo = get_repo()
    s, eds, today = get_settings(repo), visible(repo), date.today()
    monday = today - timedelta(days=today.weekday())
    ready = {(r["beat"], a) for r in rows(repo, "SELECT beat, audience FROM pool_items WHERE beat != '' AND status IN ('approved', 'live') AND core_pick = 1")
             for a in r["audience"].split(",")}
    return page(request, "cadence", on=cadence.on(s), s=s, beats=cadence.BEATS, ideas=cadence.IDEAS, splittable=cadence.SPLITTABLE,
                three=lambda e: (s["cadence"] or {}).get(e.slug) == cadence.THREE, has=lambda e, b: any((b, a) in ready for a in e.audience),
                grid=[(e, [cadence.beat_on(e, d, s) for d in range(7)]) for e in eds.values()],
                campaigns=[{**c, "names": [EDITIONS[x].name for x in c["editions"] if x in EDITIONS],
                            "state": "over" if date.fromisoformat(c["start"]) + timedelta(days=7) <= today else "running" if date.fromisoformat(c["start"]) <= today else "booked"}
                           for c in s["campaigns"]], next_monday=(monday + timedelta(days=7)).isoformat())


@router.post("/cadence")
async def cadence_save(request: Request):
    repo, form = get_repo(), await request.form()
    here, do = "/admin/network/cadence", form.get("do")
    if do == "modes":
        cadence.set_modes(repo, {e: str(form.get(f"mode_{e}") or "") for e in cadence.SPLITTABLE})
        return go(here, "Saved. Sign-up and preference pages show the new days too.")
    if do == "promo":
        get = lambda k: str(form.get(k) or "")          # noqa: E731
        bad = cadence.add_campaign(repo, name=get("name"), start=get("start"), editions=form.getlist("editions"), text=get("text"), url=get("url"), label=get("label"))
        return go(here, "" if bad else "Booked. It replaces the closing line in those issues that week.", bad)
    if do == "drop" and str(form.get("id") or "").isdigit():
        cadence.remove_campaign(repo, int(form["id"]))
        return go(here, "Removed.")
    raise HTTPException(400)


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    return page(request, "settings", s=get_settings(get_repo()), defaults=DEFAULTS)


@router.post("/settings")
async def settings_save(request: Request):
    repo, form = get_repo(), await request.form()
    changes: dict = {}
    for k, default in DEFAULTS.items():
        v = str(form.get(k) or "").strip()
        if isinstance(default, bool) or not v:
            continue
        if isinstance(default, int) and re.fullmatch(r"-?\d{1,6}", v):
            changes[k] = int(v)
        elif isinstance(default, str):
            changes[k] = v[:80]
    changes["sample_venue"] = " ".join(str(form.get("sample_venue") or "").split())[:80]
    if "sample_town" in form:
        changes["sample_town"] = pool.slugify(str(form.get("sample_town") or ""))[:60]
    changes["limits"] = {e.slug: int(form[f"limit_{e.slug}"]) for e in EDITIONS.values()
                         if str(form.get(f"limit_{e.slug}") or "").isdigit() and 0 < int(form[f"limit_{e.slug}"]) <= 30}
    changes["default_cap"] = min(7, max(1, changes.get("default_cap", 3)))
    save_settings(repo, changes)
    return go("/admin/network/settings", "Saved. The next send uses these.")


# ---- the Local Operator's desk ----

def _my_city(request: Request) -> dict:
    repo, actor = get_repo(), get_actor(request)
    if actor and actor.is_member:
        c = one(repo, "SELECT slug FROM city_records WHERE operator_member_id = ?", (actor.id,))
    else:
        c = one(repo, "SELECT slug FROM city_records WHERE slug = ?", (request.query_params.get("city", ""),)) or one(repo, "SELECT slug FROM city_records ORDER BY id")
    if not c:
        raise HTTPException(404)
    return cities.get_city(repo, c["slug"])


@city_router.get("", response_class=HTMLResponse)
async def city_desk(request: Request):
    repo, c = get_repo(), _my_city(request)
    return page(request, "city", c=c, items=_pool_list(repo, {}, c["slug"])[:60], share=reports.local_share(repo, c["slug"]), genres=GENRES,
                health=reports.edition_health(repo, 30, city=c["slug"]), **{k: v for k, v in _sponsor_ctx(repo, request, c["slug"]).items() if k != "cities"})


@city_router.post("")
async def city_desk_save(request: Request):
    repo, c, form = get_repo(), _my_city(request), await request.form()
    here = f"/admin/city?city={c['slug']}"
    if form.get("do") == "item":
        return go(here, _save_item(repo, 0, form, city=c["slug"])[1])
    if form.get("do") == "book":
        f = {**_booking(form), "tier": "local", "cities": c["slug"]}
        new, bad = sponsors.book(repo, **f) if f["link"] else (0, "The sponsor needs a web link.")
        return go(here, "" if bad else "Booked. DISPATCH checks the copy, then the sponsor approves it.", bad)
    if form.get("do") == "operator_ok":
        p = one(repo, "SELECT * FROM sponsor_placements WHERE id = ?", (int(str(form.get("id") or 0)),))
        if p and (not p["cities"] or c["slug"] in p["cities"].split(",")):
            run(repo, "UPDATE sponsor_placements SET operator_ok = 1 WHERE id = ?", (p["id"],))
            return go(here, "Agreed.")
    return go(here, err="That didn't work.")


# ---- the General DISPATCH desk ----

@router.get("/general", response_class=HTMLResponse)
async def general_desk(request: Request):
    """The General DISPATCH at a glance: its editions, readers, offers waiting and recent issues."""
    from weeklyamp.network.editions import GENERAL
    if not enabled(F.GENERAL_DISPATCH):
        raise HTTPException(404)
    repo = get_repo()
    counts = {r["slug"]: r["n"] for r in rows(
        repo, "SELECT ne.slug, COUNT(*) AS n FROM subscriber_editions se JOIN newsletter_editions ne ON ne.id = se.edition_id "
              "JOIN subscribers s ON s.id = se.subscriber_id AND s.status = 'active' GROUP BY ne.slug")}
    slugs = list(GENERAL)
    marks = ", ".join("?" * len(slugs))
    offers = rows(repo, "SELECT * FROM pool_items WHERE type = 'offer' ORDER BY CASE WHEN status = 'review' THEN 0 ELSE 1 END, id DESC LIMIT 40")
    stories = rows(repo, "SELECT COUNT(*) AS n FROM pool_items WHERE status IN ('approved', 'live') AND "
                         "(audience LIKE '%residents%' OR audience LIKE '%owners%')")[0]["n"]
    issues = rows(repo, f"SELECT * FROM network_issues WHERE edition IN ({marks}) ORDER BY issue_date DESC, id DESC LIMIT 12", tuple(slugs))
    placements = rows(repo, f"SELECT * FROM sponsor_placements WHERE edition IN ({marks}) AND status != 'cancelled' "
                            "ORDER BY starts_on DESC LIMIT 20", tuple(slugs))
    return page(request, "general", general=GENERAL, counts=counts, offers=offers, stories=stories, issues=issues,
                placements=placements, settings=get_settings(repo))
