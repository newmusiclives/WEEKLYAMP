"""The three reports, by email: built from the same figures as the live pages.

- Sponsors, weekly: sends delivered, opens and clicks on their placements, by edition.
- Artists and venues with a letter, monthly: their subscribers, opens, clicks on
  their items, and fans who came to them through a DISPATCH edition.
- Edition health, weekly: to the owner for the whole network, and to each
  city's operator for their city.

Everything goes through the network's sending adapter. When email isn't set
up, nothing is sent and the log says so, with what is still missing. Every
attempt, sent or not, is written to ``report_mail_log``.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from weeklyamp.core.feature_flags import FeatureFlag as F, enabled
from weeklyamp.network import reports
from weeklyamp.network.editions import EDITIONS, one, rows, run
from weeklyamp.network.readers import EMAIL_RE, stamp

logger = logging.getLogger(__name__)

KINDS = ("sponsor", "owner", "health")


# ---- periods ----

def last_week(now: Optional[datetime] = None) -> tuple[str, str, str]:
    """The seven days before this Monday: (period label, since, until) in UTC stamps."""
    now = now or datetime.now(timezone.utc)
    monday = datetime.combine(now.date() - timedelta(days=now.weekday()), datetime.min.time(), timezone.utc)
    start = monday - timedelta(days=7)
    year, week, _ = start.isocalendar()
    return f"{year}-W{week:02d}", stamp(start), stamp(monday)


def last_month(now: Optional[datetime] = None) -> tuple[str, str, str]:
    """The calendar month before this one."""
    now = now or datetime.now(timezone.utc)
    first = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    prev = (first - timedelta(days=1)).replace(day=1)
    return prev.strftime("%Y-%m"), stamp(prev), stamp(first)


def _label(since: str, until: str) -> str:
    a = datetime.fromisoformat(since)
    b = datetime.fromisoformat(until) - timedelta(seconds=1)
    return f"{a:%B} {a.day} to {b:%B} {b.day}, {b.year}"


# ---- who gets what ----

def sponsor_groups(repo, since: str, until: str) -> list[dict]:
    """One report per sponsor, covering every placement that ran in the window."""
    start, end = since[:10], until[:10]
    found = rows(repo, "SELECT * FROM sponsor_placements WHERE status != 'cancelled' AND starts_on < ? AND ends_on >= ? "
                       "ORDER BY sponsor_name, edition, id", (end, start))
    groups: dict = {}
    for p in found:
        key = f"id:{p['sponsor_id']}" if p["sponsor_id"] else f"name:{p['sponsor_name'].strip().lower()}"
        g = groups.setdefault(key, {"ref": key, "name": p["sponsor_name"], "sponsor_id": p["sponsor_id"], "placements": []})
        g["placements"].append(p)
    for g in groups.values():
        contact = one(repo, "SELECT contact_email, contact_name FROM sponsors WHERE id = ?", (g["sponsor_id"],)) if g["sponsor_id"] else None
        g["email"] = (contact or {}).get("contact_email") or ""
        g["contact"] = (contact or {}).get("contact_name") or ""
    return list(groups.values())


def owner_letters(repo) -> list[dict]:
    return [x for x in rows(repo, "SELECT * FROM owner_letters WHERE active = 1 ORDER BY kind, name")
            if enabled(F.ARTIST_LETTERS if x["kind"] == "artist" else F.VENUE_WHATS_ON, repo=repo)]


def admin_email(repo) -> str:
    env = os.environ.get("WEEKLYAMP_ADMIN_EMAIL", "").strip()
    if env:
        return env
    try:
        return repo.get_admin_setting("admin_email") or ""
    except Exception:
        return ""


def health_targets(repo) -> list[dict]:
    """The owner gets the whole network; each operator gets their own city."""
    out = [{"ref": "network", "name": "the whole network", "city": "", "email": admin_email(repo)}]
    for c in rows(repo, "SELECT slug, name, operator_email FROM city_records WHERE state != 'setup' ORDER BY name"):
        if c["operator_email"]:
            out.append({"ref": f"city:{c['slug']}", "name": c["name"], "city": c["slug"], "email": c["operator_email"]})
    return out


# ---- building each email ----

def _site(config) -> str:
    return config.site_domain.rstrip("/")


def _render(config, *, subject: str, greeting: str, intro: list[str], tables: list[dict], notes: list[str],
            button: tuple[str, str]) -> dict:
    from jinja2 import Environment, FileSystemLoader
    from weeklyamp.delivery.templates import _get_template_dir
    env = Environment(loader=FileSystemLoader(str(_get_template_dir())), autoescape=True)
    ctx = dict(subject=subject, greeting=greeting, intro=intro, tables=tables, notes=notes, button=button,
               postal=config.newsletter.postal_address)
    lines = [greeting, "", *intro, ""]
    for t in tables:
        lines += [t["title"], " | ".join(t["head"])]
        lines += [" | ".join(str(c) for c in r) for r in t["rows"]] or ["Nothing in this period."]
        lines.append("")
    lines += [*notes, "", f"{button[0]}: {button[1]}", "", f"TrueFans DISPATCH, {ctx['postal']}"]
    return {"subject": subject, "html": env.get_template("network_report.html.j2").render(**ctx), "text": "\n".join(lines),
            "from_name": "TrueFans DISPATCH", "reply_to": ""}


def sponsor_email(repo, config, group: dict, since: str, until: str) -> dict:
    by_edition: dict = {}
    rows_ = []
    for p in group["placements"]:
        week = reports.sponsor_report(repo, p, since, until)
        total = reports.sponsor_report(repo, p)
        ed = EDITIONS.get(p["edition"])
        name = ed.name if ed else p["edition"]
        e = by_edition.setdefault(name, {"delivered": 0, "opened": 0, "clicked": 0})
        for k in e:
            e[k] += week[k]
        rows_.append([name, p["position"].title(), f"{p['starts_on']} to {p['ends_on']}", week["delivered"],
                      f"{week['opened']} ({week['open_pct']}%)", f"{week['clicked']} ({week['click_pct']}%)",
                      f"{total['delivered']} / {total['opened']} / {total['clicked']}"])
    summary = [[k, v["delivered"], f"{v['opened']} ({reports._pct(v['opened'], v['delivered'])}%)",
                f"{v['clicked']} ({reports._pct(v['clicked'], v['delivered'])}%)"] for k, v in by_edition.items()]
    first = group["placements"][0]
    quiet = not any(v["delivered"] for v in by_edition.values())
    return _render(
        config, subject=f"Your DISPATCH sponsor report, {_label(since, until)}",
        greeting=f"Hello{(' ' + group['contact'].split()[0]) if group['contact'] else ''},",
        intro=[f"Here is how {group['name']} did in DISPATCH, {_label(since, until)}.",
               "An open or a click is counted once per email, however many times one reader opens it."],
        tables=[{"title": "By edition", "head": ["Edition", "Delivered", "Opened", "Clicked"], "rows": summary},
                {"title": "Each placement", "head": ["Edition", "Slot", "Dates", "Delivered", "Opened", "Clicked", "To date (delivered / opened / clicked)"],
                 "rows": rows_}],
        notes=(["None of your placements went out in this period, so there are no numbers yet."] if quiet else [])
        + ["The live figures are on your sponsor page whenever you want them."],
        button=("See your live report", f"{_site(config)}/d/sponsor/{first['token']}"))


def owner_email(repo, config, letter: dict, since: str, until: str) -> dict:
    month = reports.letter_report(repo, letter, since, until)
    what = "artist" if letter["kind"] == "artist" else "venue"
    thin = not (month["delivered"] or month["clicks"] or month["brought"] or month["via_editions"])
    return _render(
        config, subject=f"{letter['name']}: your DISPATCH month, {datetime.fromisoformat(since):%B %Y}",
        greeting=f"Hello {letter['name']},",
        intro=[f"Here is your month in DISPATCH, {_label(since, until)}.",
               "These are your readers. You can download the list from your page at any time."],
        tables=[{"title": "This month", "head": ["What", "Number"], "rows": [
            ["Letters delivered", month["delivered"]],
            ["Opened", f"{month['open_pct']}%"],
            [f"Clicks on your items, in your letter and every edition", month["clicks"]],
            ["New readers who signed up through you", month["brought"]],
            [f"Fans who followed you from a DISPATCH edition", month["via_editions"]],
        ]}, {"title": "To date", "head": ["What", "Number"], "rows": [
            ["Your subscribers", month["subscribers"]],
            [f"Readers following this {what}", month["followers"]],
        ]}],
        notes=(["It was a quiet month: no letter went out and nobody new came in. A letter only sends when you have news, so a show or release is the quickest way to change that."]
               if thin else []),
        button=("Open your page", f"{_site(config)}/d/owner/{letter['token']}"))


def health_email(repo, config, target: dict, since: str, until: str) -> dict:
    now = datetime.fromisoformat(until).replace(tzinfo=timezone.utc)
    health = reports.edition_health(repo, 7, now, city=target["city"])
    events = {r["event"]: r["n"] for r in rows(
        repo, "SELECT event, COUNT(*) AS n FROM network_events WHERE created_at >= ? AND created_at < ?"
              + (" AND city = ?" if target["city"] else "") + " GROUP BY event",
        (since, until, *((target["city"],) if target["city"] else ())))}
    growth = rows(repo, "SELECT value AS source, COUNT(*) AS n FROM network_events WHERE event = 'signed up' AND created_at >= ? AND created_at < ?"
                        + (" AND city = ?" if target["city"] else "") + " GROUP BY value ORDER BY COUNT(*) DESC",
                  (since, until, *((target["city"],) if target["city"] else ())))
    where = "the whole network" if not target["city"] else target["name"]
    return _render(
        config, subject=f"DISPATCH edition health, {where}, {_label(since, until)}",
        greeting="Hello,",
        intro=[f"The week in DISPATCH for {where}, {_label(since, until)}."],
        tables=[{"title": "Editions", "head": ["Edition", "Readers", "Goal", "Delivered", "Opened", "Clicked"],
                 "rows": [[h["edition"].name, h["readers"], f"{h['target']:,}", h["delivered"], f"{h['open_pct']}%", f"{h['click_pct']}%"] for h in health]},
                {"title": "Where new readers came from", "head": ["Source", "Sign-ups"], "rows": [[g["source"] or "unknown", g["n"]] for g in growth]},
                {"title": "Other events", "head": ["Event", "Count"],
                 "rows": [[k.title(), events.get(k, 0)] for k in ("unsubscribed", "complained", "bounced", "failed", "referred", "answered")]}],
        notes=["Merges and items dropped for the weekly cap aren't logged as events yet, so they're not in this report."],
        button=("Open Reports", f"{_site(config)}/admin/network/reports"))


# ---- sending ----

def _log(repo, kind: str, ref: str, period: str, recipient: str, subject: str, status: str, detail: str, sent_by: str) -> None:
    run(repo, "INSERT INTO report_mail_log (kind, ref, period, recipient, subject, status, detail, sent_by, created_at) "
              "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (kind, ref[:120], period, recipient[:254], subject[:200], status, detail[:600], sent_by[:80], stamp()))


def deliver(repo, config, kind: str, ref: str, period: str, recipient: str, message: dict, *,
            sent_by: str = "schedule", adapter=None) -> str:
    """Send one report, or record why it couldn't go. Returns the status."""
    from weeklyamp.network import sending
    if not EMAIL_RE.match(recipient or ""):
        _log(repo, kind, ref, period, recipient, message["subject"], "no_address", "No email address is on file for this report.", sent_by)
        return "no_address"
    if adapter is None:
        missing = sending.adapter_missing(config, repo)
        if missing:
            _log(repo, kind, ref, period, recipient, message["subject"], "not_sent",
                 "Email isn't set up, so this report couldn't send. Still needed: " + ", ".join(missing), sent_by)
            return "not_sent"
        adapter = sending.get_adapter(repo, config)
    reader = one(repo, "SELECT id, email, ghl_contact_id FROM subscribers WHERE email = ?", (recipient.lower(),)) or \
        {"id": 0, "email": recipient, "ghl_contact_id": ""}
    try:
        provider = adapter.send(reader, message, "")
    except Exception as exc:
        logger.exception("Report %s %s failed", kind, ref)
        _log(repo, kind, ref, period, recipient, message["subject"], "failed", f"The email service refused it: {exc}", sent_by)
        return "failed"
    _log(repo, kind, ref, period, recipient, message["subject"], "sent", str(provider or ""), sent_by)
    return "sent"


def already_sent(repo, kind: str, ref: str, period: str) -> bool:
    return bool(one(repo, "SELECT id FROM report_mail_log WHERE kind = ? AND ref = ? AND period = ? AND status = 'sent'", (kind, ref, period)))


def build(repo, config, kind: str, ref: str, now: Optional[datetime] = None) -> Optional[tuple[str, str, dict]]:
    """(period, recipient, message) for one report, or None if there's no such thing to report on."""
    if kind == "sponsor":
        period, since, until = last_week(now)
        g = next((g for g in sponsor_groups(repo, since, until) if g["ref"] == ref), None)
        return (period, g["email"], sponsor_email(repo, config, g, since, until)) if g else None
    if kind == "owner":
        period, since, until = last_month(now)
        x = one(repo, "SELECT * FROM owner_letters WHERE id = ?", (int(ref) if str(ref).isdigit() else 0,))
        return (period, x["reply_to"], owner_email(repo, config, x, since, until)) if x else None
    if kind == "health":
        period, since, until = last_week(now)
        t = next((t for t in health_targets(repo) if t["ref"] == ref), None)
        return (period, t["email"], health_email(repo, config, t, since, until)) if t else None
    return None


def send_one(repo, config, kind: str, ref: str, *, sent_by: str, now: Optional[datetime] = None, adapter=None) -> str:
    made = build(repo, config, kind, ref, now)
    if not made:
        return "missing"
    period, recipient, message = made
    return deliver(repo, config, kind, ref, period, recipient, message, sent_by=sent_by, adapter=adapter)


def due(repo, now: Optional[datetime] = None) -> list[tuple[str, str]]:
    """(kind, ref) pairs the schedule owes today: weekly ones on Mondays, monthly ones on the 1st."""
    now = now or datetime.now(timezone.utc)
    out: list[tuple[str, str]] = []
    if now.weekday() == 0:
        _, since, until = last_week(now)
        out += [("sponsor", g["ref"]) for g in sponsor_groups(repo, since, until)]
        out += [("health", t["ref"]) for t in health_targets(repo)]
    if now.day == 1:
        out += [("owner", str(x["id"])) for x in owner_letters(repo)]
    return out


def run_scheduled(repo, config, now: Optional[datetime] = None, adapter=None) -> dict:
    """Once a day. Does nothing unless ``network_reports`` is on."""
    now = now or datetime.now(timezone.utc)
    if not enabled(F.NETWORK_REPORTS, repo=repo):
        return {}
    out: dict = {}
    for kind, ref in due(repo, now):
        period = (last_month(now) if kind == "owner" else last_week(now))[0]
        if already_sent(repo, kind, ref, period):
            continue
        status = send_one(repo, config, kind, ref, sent_by="schedule", now=now, adapter=adapter)
        out[status] = out.get(status, 0) + 1
    if out.get("not_sent") or out.get("failed") or out.get("no_address"):
        repo.create_notification("Some reports didn't send", f"{out.get('not_sent', 0)} couldn't send, {out.get('failed', 0)} were refused, "
                                 f"{out.get('no_address', 0)} had no address. "
                                 "The Report emails page says why.", "warning", "system", "/admin/network/report-mail")
    return out


def recent_log(repo, limit: int = 60) -> list[dict]:
    return rows(repo, f"SELECT * FROM report_mail_log ORDER BY id DESC LIMIT {int(limit)}")
