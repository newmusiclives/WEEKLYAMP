"""The sending adapter and the send run.

Everything DISPATCH's network sends goes through :func:`get_adapter`, so moving
from GoHighLevel to another service is a setting, not a rewrite. (Amazon SES
speaks SMTP, so it already works through the SMTP adapter.)
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Protocol

from weeklyamp.core.feature_flags import FeatureFlag as F, enabled
from weeklyamp.network import cadence, pool, readers as rd, sponsors
from weeklyamp.network.editions import EDITIONS, get_settings, item_limit, one, repo_conn, rows, run
from weeklyamp.network.mixer import ADDED, ARTIST_LETTER, EXTRA, HOME, VENUE_LETTER, Plan, Slot, plan
from weeklyamp.network.render import render_send

logger = logging.getLogger(__name__)


class Adapter(Protocol):
    name: str

    def send(self, reader: dict, message: dict, unsubscribe: str) -> str:
        """Hand one finished email to the service. Returns its id; raises if refused."""


class SmtpAdapter:
    name = "smtp"

    def __init__(self, config):
        self.config = config

    def send(self, reader: dict, message: dict, unsubscribe: str) -> str:
        import smtplib
        from email.utils import formataddr, make_msgid
        from weeklyamp.delivery.smtp_sender import SMTPSender
        email = self.config.email
        msg = SMTPSender(email)._build_message(reader["email"], message["subject"], message["html"], message["text"], unsubscribe)
        msg.replace_header("From", formataddr((message["from_name"], email.from_address)))
        if message["reply_to"]:
            msg["Reply-To"] = message["reply_to"]
        msg["Message-ID"] = make_msgid()
        with smtplib.SMTP(email.smtp_host, email.smtp_port, timeout=30) as server:
            server.starttls()
            server.login(email.smtp_user, email.smtp_password)
            server.send_message(msg)
        return msg["Message-ID"]


class GhlAdapter:
    """GoHighLevel's LC Email, one contact at a time."""
    name = "ghl"

    def __init__(self, repo, config):
        self.repo, self.config = repo, config

    def send(self, reader: dict, message: dict, unsubscribe: str) -> str:
        from weeklyamp.delivery.ghl import GHLClient
        from weeklyamp.delivery.ghl_email import push_subscriber
        ghl = self.config.ghl
        contact = reader.get("ghl_contact_id") or push_subscriber(self.repo, ghl, reader["id"])
        if not contact:
            raise RuntimeError("GoHighLevel has no contact for this reader")
        client = GHLClient(ghl)
        try:
            r = client._client.post("/conversations/messages", headers={"Version": "2021-04-15"}, json={
                "type": "Email", "contactId": contact, "subject": message["subject"], "html": message["html"],
                "emailFrom": f"{message['from_name']} <{ghl.from_email}>",
                **({"replyTo": message["reply_to"]} if message["reply_to"] else {})})
            r.raise_for_status()
            data = r.json()
            return str(data.get("emailMessageId") or data.get("messageId") or "")
        finally:
            client.close()


def adapter_missing(config, repo=None) -> list[str]:
    """What still has to be set before anything can send. Empty means ready."""
    if enabled(F.GHL_SENDING, repo=repo):
        g = config.ghl
        return [n for n, v in (("GHL_API_KEY", g.api_key), ("GHL_LOCATION_ID", g.location_id),
                               ("GHL_FROM_EMAIL", g.from_email)) if not v]
    e = config.email
    return ([] if e.enabled else ["WEEKLYAMP_EMAIL_ENABLED"]) + [
        n for n, v in (("WEEKLYAMP_SMTP_HOST", e.smtp_host), ("WEEKLYAMP_SMTP_USER", e.smtp_user),
                       ("WEEKLYAMP_SMTP_PASSWORD", e.smtp_password), ("WEEKLYAMP_EMAIL_FROM", e.from_address)) if not v]


def get_adapter(repo, config) -> Adapter:
    return GhlAdapter(repo, config) if enabled(F.GHL_SENDING, repo=repo) else SmtpAdapter(config)


def flags(repo) -> dict:
    return {n: enabled(n, repo=repo) for n in (
        F.INTERACTIVE_BLOCKS, F.REFERRALS, F.ARTIST_LETTERS, F.VENUE_WHATS_ON, F.PAID_FRONT_ROW, F.NETWORK_SPONSORS,
        F.PAID_INDUSTRY_PRO, F.NETWORK_PLAYERS)}


# ---- which sends a reader has coming ----

def load_issues(repo, start: str, end: str, drafts: bool = False) -> dict:
    found = rows(repo, "SELECT * FROM network_issues WHERE issue_date >= ? AND issue_date <= ?", (start, end))
    return {(i["edition"], i["issue_date"]): i for i in found if drafts or i["status"] == "approved"}


def load_letters(repo, on: dict) -> list[dict]:
    return [x for x in rows(repo, "SELECT * FROM owner_letters WHERE active = 1 AND first_approved = 1 AND paused_at = ''")
            if on[F.ARTIST_LETTERS if x["kind"] == "artist" else F.VENUE_WHATS_ON]]


def letter_list(letter: dict) -> str:
    """The consent list a letter's subscribers opted in to."""
    return f"letter:{letter['kind']}:{letter['ref']}"


def slots_for(reader: dict, now: datetime, issues: dict, letters: list[dict], settings: dict) -> list[Slot]:
    """Sends still to come this week, plus any due in the last few hours."""
    if settings["paused_all"] or reader["engagement_state"] == "suppressed" or reader["city"] in settings["paused_cities"]:
        return []
    local = now.astimezone(reader["tz"])
    monday = rd.week_start(local)
    earliest = local - timedelta(hours=int(settings["late_send_hours"]))
    gap = timedelta(hours=int(settings["min_gap_hours"]))
    out = []

    def add(key, edition, day, hour, limit, priority, letter=None, lead=0, beat=""):
        at = (monday + timedelta(days=day)).replace(hour=hour)
        if len(reader["quiet_days"]) < 7:
            while at.weekday() in reader["quiet_days"]:
                at += timedelta(days=1)
        if reader["last_sent"]:
            at = max(at, reader["last_sent"] + gap)
        if key not in reader["sent_slots"] and earliest <= at < monday + timedelta(days=7):
            out.append(Slot(key, edition, at, limit, priority, letter, lead, beat))

    for day in range(-3, 7):
        date_ = (monday + timedelta(days=day)).date()
        for slug in reader["editions"]:
            ed = EDITIONS[slug]
            beat = cadence.beat_on(ed, date_.weekday(), settings)
            if beat is not None and (slug, date_.isoformat()) in issues and slug not in settings["paused_editions"]:
                short = cadence.is_short(beat)
                add(f"{slug}:{date_}", slug, day, ed.hour, cadence.BEATS[beat].limit if short else item_limit(ed, settings),
                    EXTRA if short else HOME if slug == reader["home_edition"] else ADDED,
                    lead=issues[(slug, date_.isoformat())]["lead_item_id"] or 0, beat=beat)
        for x in letters:
            if x["send_day"] == date_.weekday() and letter_list(x) in reader["consents"]:
                add(f"letter-{x['id']}:{date_}", "letter", day, x["send_hour"], 8,
                    ARTIST_LETTER if x["kind"] == "artist" else VENUE_LETTER, x)
    return out


def artist_exposure(repo, now: datetime) -> dict:
    """How often each artist has appeared this month, so ties spread attention."""
    counts: dict = {}
    for r in rows(repo, "SELECT p.artist_ids, COUNT(*) AS n FROM reader_seen s JOIN pool_items p ON p.id = s.item_id "
                        "WHERE s.seen_at > ? GROUP BY p.artist_ids", (rd.stamp(now - timedelta(days=30)),)):
        for a in r["artist_ids"].split(","):
            counts[a] = counts.get(a, 0) + r["n"]
    return counts


def plan_reader(repo, reader: dict, now: datetime, *, items=None, issues=None, letters=None,
                settings=None, exposure=None, drafts=False) -> Plan:
    settings = settings or get_settings(repo)
    on = flags(repo)
    settings = {**settings, "paid_on": on[F.PAID_FRONT_ROW]}
    if issues is None:
        issues = load_issues(repo, (now - timedelta(days=9)).date().isoformat(), (now + timedelta(days=9)).date().isoformat(), drafts)
    letters = load_letters(repo, on) if letters is None else letters
    slots = slots_for(reader, now, issues, letters, settings)
    return plan(reader, pool.live_items(repo, now) if items is None else items, slots, settings, exposure=exposure)


def build_message(repo, config, send, reader: dict, *, issues: dict, placements: list[dict], settings: dict,
                  on: dict, token: str = "", now: Optional[datetime] = None) -> tuple[dict, dict]:
    """Render one send. Returns (message, the sponsors placed in it)."""
    now = now or datetime.now(timezone.utc)
    letter = send.slot.letter
    lead = send.picks()[0].item if send.picks() else None
    ads = {} if letter or cadence.is_short(send.slot.beat) else sponsors.choose(
        [p for p in placements if p["tier"] == "local" or on[F.NETWORK_SPONSORS]],
        edition=send.slot.edition, city=reader["city"], paid=reader["paid"], lead=lead, asking=enabled(F.ADVERTISERS, repo=repo))
    corrections = [pool.hydrate(r) for r in rows(
        repo, "SELECT p.* FROM reader_seen s JOIN pool_items p ON p.id = s.item_id WHERE s.subscriber_id = ? "
              "AND s.corrected = 0 AND p.type = 'show' AND p.status = 'cancelled' AND p.event_start > ?",
        (reader["id"], now.replace(tzinfo=None).isoformat()))]
    referral = None
    from weeklyamp.delivery.safety import growth_paused
    if on[F.REFERRALS] and config.referrals.enabled and reader["id"] and not growth_paused(repo, send.slot.edition):
        from weeklyamp.content.referrals import ReferralManager
        code = ReferralManager(repo, config.referrals).get_or_create_code(reader["id"])
        if code:
            count = one(repo, "SELECT COUNT(*) AS n FROM reader_profiles WHERE referred_by = ?", (reader["id"],))["n"]
            referral = {"url": f"{config.site_domain.rstrip('/')}/subscribe?ref={code}", "count": count}
    month = now.strftime("%Y-%m")
    upgrade = (on[F.PAID_FRONT_ROW] and not reader["paid"] and send.slot.edition == "magazine"
               and (reader.get("upgrade_line_month") or "") != month)
    msg = render_send(repo, config, send, reader, issues=issues, ads=ads, settings=settings, token=token, flags=on,
                      corrections=corrections, referral=referral, upgrade=upgrade)
    msg["_after"] = {"corrections": [c["id"] for c in corrections], "upgrade_month": month if upgrade else ""}
    return msg, ads


# ---- the run ----

def run_due(repo, config, now: Optional[datetime] = None, adapter: Optional[Adapter] = None) -> dict:
    """Send whatever is due now. Safe to run every few minutes: the unique
    (reader, slot) row is written first, so nobody gets the same send twice."""
    now = now or datetime.now(timezone.utc)
    if not (enabled(F.MIXER, repo=repo) and enabled(F.NEW_SCHEDULE, repo=repo)):
        return {"sent": 0, "failed": 0, "skipped": "the mixer or the new schedule is switched off"}
    settings, on = get_settings(repo), flags(repo)
    if settings["paused_all"]:
        return {"sent": 0, "failed": 0, "skipped": "all sending is paused"}
    if adapter is None:
        missing = adapter_missing(config, repo)
        if missing:
            return {"sent": 0, "failed": 0, "skipped": "sending isn't set up: " + ", ".join(missing)}
        adapter = get_adapter(repo, config)
    pool.expire_old(repo, now)
    items = pool.live_items(repo, now)
    span = ((now - timedelta(days=9)).date().isoformat(), (now + timedelta(days=9)).date().isoformat())
    issues, letters = load_issues(repo, *span), load_letters(repo, on)
    if enabled(F.SEND_CHECKS, repo=repo):
        # Issues that could go out this run must pass their checks (or be overridden).
        from weeklyamp.delivery.safety import network_issue_ok
        near = ((now - timedelta(days=1)).date().isoformat(), (now + timedelta(days=1)).date().isoformat())
        issues = {k: v for k, v in issues.items() if not (near[0] <= k[1] <= near[1]) or network_issue_ok(repo, config, v, now)}
    if not issues and not letters:
        return {"sent": 0, "failed": 0, "skipped": "no approved issues"}
    exposure = artist_exposure(repo, now)
    limit = int(settings["daily_send_limit"])
    left = limit - one(repo, "SELECT COUNT(*) AS n FROM network_sends WHERE sent_at > ?",
                       (rd.stamp(now - timedelta(hours=24)),))["n"] if limit else None
    result = {"sent": 0, "failed": 0}
    everyone = rd.load_readers(repo, now)
    everyone.sort(key=lambda r: (r["engagement_state"] != "active", -len(r["affinity"]), r["id"]))   # most engaged first
    for reader in everyone:
        if left is not None and left <= 0:
            result["skipped"] = f"today's limit of {limit} is reached"
            break
        slots = slots_for(reader, now, issues, letters, settings)
        if not any(s.when <= now for s in slots):
            continue
        for send in plan(reader, items, slots, {**settings, "paid_on": on[F.PAID_FRONT_ROW]}, exposure=exposure).sends:
            if send.when > now:
                continue
            ok = _deliver(repo, config, adapter, send, reader, issues, settings, on, now)
            result["sent" if ok else "failed"] += 1
            left = left - 1 if left is not None and ok else left
    if result["failed"] and result["failed"] * 10 >= result["sent"] + result["failed"]:
        repo.create_notification("Sends are failing", f"{result['failed']} emails failed through {adapter.name}. "
                                 "They will be tried again; pause sending if it continues.", "error", "system", "/admin/network")
        logger.error("DISPATCH network: %d of %d sends failed", result["failed"], result["sent"] + result["failed"])
        rd.log_event(repo, "alert", value=f"{result['failed']} sends failed through {adapter.name}", now=now)
    if result["sent"] or result["failed"]:
        from weeklyamp.delivery.safety import record_network_run
        record_network_run(repo, config, result, adapter.name, now)
    return result


def _deliver(repo, config, adapter, send, reader, issues, settings, on, now) -> bool:
    token = secrets.token_urlsafe(18)
    ids = [i for p in send.picks() for i in p.ids]
    others = [s.key for s, _ in send.parts if s.key != send.slot.key]
    with repo_conn(repo) as conn:
        conn.execute("INSERT INTO network_sends (subscriber_id, slot_key, token, edition, item_ids, also_slots, send_at, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(subscriber_id, slot_key) DO NOTHING",
                     (reader["id"], send.slot.key, token, send.slot.edition, ",".join(map(str, ids)), ",".join(others),
                      rd.stamp(send.when), rd.stamp(now)))
    row = one(repo, "SELECT id FROM network_sends WHERE token = ?", (token,))
    if not row:
        return True                                     # another run has this one
    try:
        msg, ads = build_message(repo, config, send, reader, issues=issues, settings=settings, on=on, token=token, now=now,
                                 placements=sponsors.for_date(repo, send.when.date().isoformat()))
        provider_id = adapter.send(reader, msg, f"{config.site_domain.rstrip('/')}/unsubscribe?token={reader['unsubscribe_token']}")
    except Exception as exc:
        logger.exception("Network send failed for reader %s", reader["id"])
        run(repo, "DELETE FROM network_sends WHERE id = ?", (row["id"],))       # the next run tries again
        rd.log_event(repo, "failed", subscriber_id=reader["id"], edition=send.slot.edition, value=str(exc), now=now)
        return False
    with repo_conn(repo) as conn:
        conn.execute("UPDATE network_sends SET status = 'sent', sent_at = ?, subject = ?, provider_id = ? WHERE id = ?",
                     (rd.stamp(now), msg["subject"], provider_id, row["id"]))
        for p in send.picks():
            for i in p.ids:
                conn.execute("INSERT INTO reader_seen (subscriber_id, item_id, kind, seen_at) VALUES (?, ?, ?, ?) "
                             "ON CONFLICT(subscriber_id, item_id, kind) DO UPDATE SET seen_at = excluded.seen_at",
                             (reader["id"], i, "teaser" if p.teaser else "full", rd.stamp(now)))
        for i in msg["_after"]["corrections"]:
            conn.execute("UPDATE reader_seen SET corrected = 1 WHERE subscriber_id = ? AND item_id = ?", (reader["id"], i))
    if msg["_after"]["upgrade_month"]:
        rd.save_profile(repo, reader["id"], upgrade_line_month=msg["_after"]["upgrade_month"])
    for slot, _ in send.parts:
        rd.log_event(repo, "delivered", subscriber_id=reader["id"], send_id=row["id"], edition=slot.edition, city=reader["city"],
                     value=letter_list(slot.letter) if slot.letter else "", now=now)
    for ad in ads.values():
        if ad["id"]:
            rd.log_event(repo, "sponsor delivered", subscriber_id=reader["id"], send_id=row["id"], placement_id=ad["id"],
                         edition=send.slot.edition, city=reader["city"], now=now)
    reader["last_sent"], reader["sends_this_week"] = now.astimezone(reader["tz"]), reader["sends_this_week"] + 1
    return True


def candidates(repo, issue: dict, now: Optional[datetime] = None) -> list[dict]:
    """Approved core picks this issue can draw on."""
    beat = cadence.beat_of(issue, get_settings(repo))
    return [i for i in _candidates(repo, issue, now) if not beat or cadence.fits(i, beat)]


def _candidates(repo, issue: dict, now: Optional[datetime] = None) -> list[dict]:
    ed = EDITIONS[issue["edition"]]
    if issue["item_ids"]:
        ids = [int(i) for i in issue["item_ids"].split(",")]
        found = rows(repo, f"SELECT * FROM pool_items WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))
        return [pool.hydrate({**r, "status": "live", "expiry": "", "core_pick": 1}) for r in found
                if r["status"] in ("approved", "live", "expired")]
    # A show that will be over by the time the issue goes out is no use to it.
    if ed.brand == "general":
        # The editor's picks for its readers (actions too), businesses' approved offers, and shows: the mixer keeps the nearby ones.
        return [i for i in pool.live_items(repo, now) if (not i["expiry"] or i["expiry"] > issue["issue_date"]) and (
            i["type"] == "show" or (ed.audience & set(i["audience_list"]) and (i["core_pick"] or i["type"] == "offer")))]
    return [i for i in pool.live_items(repo, now) if i["core_pick"] and (not i["expiry"] or i["expiry"] > issue["issue_date"]) and (
        i["type"] == "action" if ed.slug == "artist" else ed.audience & set(i["audience_list"]) and i["type"] != "action")]


def in_frame(html: str) -> str:
    """The web copy of an issue sits in a frame on its page: every link should open the whole page, not load inside the frame."""
    import re
    return re.sub(r"(<head[^>]*>)", r'\1<base target="_top">', html, count=1, flags=re.I)


def web_issue(repo, config, issue: dict, city: str = "", now: Optional[datetime] = None) -> Optional[dict]:
    """The issue as a reader with no history gets it: the archive and previews."""
    ed, settings, on = EDITIONS[issue["edition"]], get_settings(repo), flags(repo)
    if not city and ed.brand == "general":
        city = settings["sample_town"]           # a General DISPATCH web copy is written for one town
    live = bool(city) and bool(one(repo, "SELECT id FROM city_records WHERE slug = ? AND state = 'live'", (city,)))
    from weeklyamp.network.perks import hold_days
    reader = rd.blank_reader(city=city, city_live=live, home_edition=ed.slug, editions=[ed.slug], venue_name=settings["sample_venue"],
                             pro_hold_days=hold_days(repo))      # web copies wait as free readers do
    at = datetime.fromisoformat(issue["issue_date"]).replace(hour=ed.hour, tzinfo=reader["tz"])
    beat = cadence.beat_of(issue, settings)
    short = cadence.is_short(beat)
    slot = Slot(f"{ed.slug}:{issue['issue_date']}", ed.slug, at, cadence.BEATS[beat].limit if short else item_limit(ed, settings), HOME,
                lead=issue["lead_item_id"] or 0, beat=beat)
    sends = plan(reader, candidates(repo, issue, now), [slot], {**settings, "paid_on": False}).sends
    if not sends:
        return None
    ads = {} if short else sponsors.choose(sponsors.for_date(repo, issue["issue_date"]), edition=ed.slug, city=city, paid=False,
                          lead=sends[0].picks()[0].item, asking=enabled(F.ADVERTISERS, repo=repo))
    msg = render_send(repo, config, sends[0], reader, issues={(ed.slug, issue["issue_date"]): issue}, ads=ads,
                      settings=settings, flags={**on, F.REFERRALS: False})
    return {**msg, "picks": sends[0].picks()}


def approve_issue(repo, issue_id: int, signed_by: str, now: Optional[datetime] = None) -> list[str]:
    """A named person signs the issue. Returns what's in the way, or []."""
    issue = one(repo, "SELECT * FROM network_issues WHERE id = ?", (issue_id,))
    problems = issue_problems(repo, issue, now) if issue else ["No such issue."]
    if not signed_by.strip():
        problems.append("A person has to sign it.")
    if problems:
        return problems
    ids = ",".join(str(i["id"]) for i in candidates(repo, {**issue, "item_ids": ""}, now) if not i["paid_only"])
    # Only the weekly issue is numbered: a Replay or a Story sits between two of them.
    number = 0 if cadence.is_short(cadence.beat_of(issue, get_settings(repo))) else issue["number"] or (one(repo, "SELECT COUNT(*) AS n FROM network_issues WHERE edition = ? AND number > 0",
                                     (issue["edition"],))["n"] + 1)
    run(repo, "UPDATE network_issues SET status = 'approved', signed_by = ?, approved_at = ?, item_ids = ?, number = ? WHERE id = ?",
        (signed_by.strip()[:80], rd.stamp(now), ids, number, issue_id))
    return []


def daily(repo, config, now: Optional[datetime] = None) -> dict:
    """Once a day: feeds, expiry, quiet readers, and a warning about unsigned issues."""
    now = now or datetime.now(timezone.utc)
    out: dict = {}
    if enabled(F.LOCAL_POOL, repo=repo):
        out["feed_problems"] = pool.sync_feeds(repo)
        if out["feed_problems"]:
            repo.create_notification("A venue calendar didn't load", "; ".join(out["feed_problems"])[:900], "warning",
                                     "content", "/admin/network/cities")
    if not enabled(F.NEW_SCHEDULE, repo=repo):
        return out
    if enabled(F.NETWORK_PLAYERS, repo=repo):
        from weeklyamp.network import players
        out["player_problems"] = players.sync_all(repo)
        if out["player_problems"]:
            repo.create_notification("A music feed didn't load", " ".join(out["player_problems"])[:900], "warning",
                                     "content", "/admin/network/players")
    pool.expire_old(repo, now)
    out["readers"] = rd.refresh_engagement(repo, now)
    tomorrow = (now + timedelta(days=1)).date()
    from weeklyamp.network.editions import visible
    settings = get_settings(repo)
    for ed in visible(repo).values():
        if cadence.beat_on(ed, tomorrow.weekday(), settings) is not None and not one(
                repo, "SELECT id FROM network_issues WHERE edition = ? AND issue_date = ? AND status = 'approved'", (ed.slug, tomorrow.isoformat())):
            repo.create_notification(f"{ed.name} isn't signed", f"It goes out {tomorrow:%A} and won't send until someone approves it.",
                                     "warning", "system", "/admin/network/issues")
    if not get_settings(repo)["paused_all"] and not adapter_missing(config, repo):
        out["win_back"] = win_back(repo, config, get_adapter(repo, config), now)
    return out


def _plain(config, reader: dict, subject: str, body: str, button: tuple[str, str]) -> dict:
    """A short service email in the house style: welcome and win-back."""
    from jinja2 import Environment, FileSystemLoader
    from weeklyamp.delivery.templates import _get_template_dir
    site = config.site_domain.rstrip("/")
    ctx = dict(subject=subject, paragraphs=[p for p in body.split("\n\n") if p.strip()], button=button, site=site,
               postal=config.newsletter.postal_address, preferences=f"{site}/d/me/{reader['unsubscribe_token']}",
               unsubscribe=f"{site}/unsubscribe?token={reader['unsubscribe_token']}")
    env = Environment(loader=FileSystemLoader(str(_get_template_dir())), autoescape=True)
    text = f"{body}\n\n{button[0]}: {button[1]}\n\nPreferences: {ctx['preferences']}\nUnsubscribe: {ctx['unsubscribe']}\n{ctx['postal']}"
    return {"subject": subject, "html": env.get_template("network_note.html.j2").render(**ctx), "text": text,
            "from_name": "TrueFans DISPATCH", "reply_to": ""}


def win_back(repo, config, adapter: Adapter, now: datetime) -> int:
    """One email to a reader who hasn't opened anything for ninety days."""
    sent = 0
    for r in rows(repo, "SELECT s.id, s.email, s.unsubscribe_token, s.ghl_contact_id FROM subscribers s JOIN reader_profiles p "
                        "ON p.subscriber_id = s.id WHERE s.status = 'active' AND p.engagement_state = 'quiet' AND p.winback_at = ''"):
        msg = _plain(config, r, "Still want DISPATCH?",
                     "You haven't opened DISPATCH for a while, so we've slowed it down.\n\nIf you'd like to keep getting it, "
                     "one tap tells us. If not, do nothing and it stops in a month.",
                     ("Keep sending it", f"{config.site_domain.rstrip('/')}/d/stay/{r['unsubscribe_token']}"))
        try:
            adapter.send(r, msg, f"{config.site_domain.rstrip('/')}/unsubscribe?token={r['unsubscribe_token']}")
        except Exception:
            logger.exception("Win-back failed for reader %s", r["id"])
            continue
        rd.save_profile(repo, r["id"], winback_at=rd.stamp(now))
        sent += 1
    return sent


def welcome(repo, config, now: Optional[datetime] = None, adapter: Optional[Adapter] = None) -> int:
    """The welcome series: the active steps for a reader's home edition, each
    one its delay after they signed up. Steps are written on the Welcome page."""
    now = now or datetime.now(timezone.utc)
    if not (enabled(F.WELCOME_SEQUENCE, repo=repo) and enabled(F.NEW_SCHEDULE, repo=repo)) or get_settings(repo)["paused_all"]:
        return 0
    if adapter is None:
        if adapter_missing(config, repo):
            return 0
        adapter = get_adapter(repo, config)
    sent = 0
    steps = rows(repo, "SELECT * FROM welcome_sequence_steps WHERE is_active = 1 ORDER BY step_number")
    for r in rows(repo, "SELECT s.id, s.email, s.unsubscribe_token, s.ghl_contact_id, p.home_edition, p.created_at AS joined FROM subscribers s "
                        "JOIN reader_profiles p ON p.subscriber_id = s.id WHERE s.status = 'active' AND p.home_edition != '' AND p.created_at > ?",
                  (rd.stamp(now - timedelta(days=21)),)):
        done = {x["step_id"] for x in rows(repo, "SELECT step_id FROM welcome_sequence_log WHERE subscriber_id = ?", (r["id"],))}
        joined = datetime.fromisoformat(str(r["joined"])[:19]).replace(tzinfo=timezone.utc)
        for step in steps:
            if step["id"] in done or step["edition_slug"] not in (r["home_edition"], ""):
                continue
            if now < joined + timedelta(hours=step["delay_hours"]):
                break
            msg = _plain(config, r, step["subject"], step["plain_text"],
                         ("Choose what you get", f"{config.site_domain.rstrip('/')}/d/me/{r['unsubscribe_token']}"))
            try:
                adapter.send(r, msg, f"{config.site_domain.rstrip('/')}/unsubscribe?token={r['unsubscribe_token']}")
            except Exception:
                logger.exception("Welcome step %s failed for reader %s", step["id"], r["id"])
                break
            run(repo, "INSERT INTO welcome_sequence_log (subscriber_id, step_id) VALUES (?, ?)", (r["id"], step["id"]))
            sent += 1
            break                                        # one at a time
    return sent


def issue_problems(repo, issue: dict, now: Optional[datetime] = None) -> list[str]:
    """What stops an issue being approved."""
    ed = EDITIONS[issue["edition"]]
    items = candidates(repo, {**issue, "item_ids": ""}, now)
    out = []
    beat = cadence.beat_of(issue, get_settings(repo))
    if cadence.is_short(beat):
        name = cadence.BEATS[beat].name
        return ([] if items else [f"It needs an approved core pick marked as {name}."]) + (
            [] if issue["subject"] else ["It needs a subject line."])
    need = 5 if ed.slug == "artist" else int(get_settings(repo)["min_items"])
    if len(items) < need:
        out.append(f"It has {len(items)} core picks and needs {need}. Mark approved pool items as core picks.")
    if ed.slug == "magazine":
        if not any(i["type"] == "story" for i in items):
            out.append("It needs a lead story among its core picks.")
        if not any(i["featured"] and i["artists"] for i in items):
            out.append("It needs a featured artist.")
        elif not any(i["featured"] and i["links"].get("support") for i in items):
            out.append("The featured artist needs a support link.")
    if not issue["subject"]:
        out.append("It needs a subject line.")
    if ed.brand == "music":
        if not (issue.get("intro") or "").strip():
            out.append("It needs a short opening note from the editor.")
        if not (issue.get("ps") or "").strip():
            out.append("It needs a P.S. to close the issue.")
    if enabled(F.NETWORK_PLAYERS, repo=repo):
        from weeklyamp.network import players
        out += players.issue_problems(repo, issue)
    return out
