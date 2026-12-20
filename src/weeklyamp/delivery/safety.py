"""Running it safely (docs/BUILD.md): checks before a send, a test list,
alerts by email and text, the spam-complaint pause, and the AI budget.

Four flags, all off to start, and each part does nothing while its flag is off:

- ``send_checks``: links, images, the unsubscribe link, sponsor copy and claims
  are checked before a send; failures stop it unless an admin overrides with a
  reason. Also the test list.
- ``send_alerts``: failed sends, API errors, late sends and spikes reach the
  people on the Safety page by email and text. Without keys the alert still
  lands in admin notifications, saying why it wasn't sent.
- ``complaint_pause``: a rising complaint rate pauses that edition's growth
  channels until an admin clears it.
- ``ai_budget``: an AI budget per issue on the Cost Dashboard, a warning at 80%,
  and GHL sending costs alongside.

Reuses what exists: the preflight checks, the fact-check gate, the sponsor
approval rules, the notifications table, the SMTP sender and the GHL client.
Settings live in ``admin_settings``; no address or number is in the code.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable, Optional
from urllib.parse import urlparse

from weeklyamp.core.feature_flags import FeatureFlag as F, enabled

logger = logging.getLogger(__name__)

FLAGS = (F.SEND_CHECKS, F.SEND_ALERTS, F.COMPLAINT_PAUSE, F.AI_BUDGET)

# Settings, stored one per row in admin_settings. Numbers are kept as text.
DEFAULTS = {
    "test_list": "",
    "alert_emails": "",
    "alert_phones": "",
    "complaint_rate": "0.1",     # percent of deliveries, over seven days
    "complaint_min": "3",        # complaints before a pause can start
    "spike_factor": "3",         # a day this many times the usual day
    "spike_min": "5",            # and at least this many
    "late_minutes": "60",        # how late a send can be before it's an alert
    "ai_budget": "",             # dollars per issue; empty means no budget set
}
PREFIX = "safety_"
GHL_PER_1K = 0.675               # LC Email, docs/BUILD.md "Sending service"; WEEKLYAMP_COST_GHL_PER_1K overrides
CHECK_NAMES = ("Links", "Images", "Unsubscribe link", "Sponsor copy", "Claims")
BLOCKS_CHECKERS = (401, 403, 429, 999)   # answered, but refuses automated visitors: not a broken link
MAX_URLS = 80                    # per check; the rest are listed as not checked
RECHECK_OLD = timedelta(minutes=30)
RECHECK_NETWORK = timedelta(hours=12)

EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^\+?[0-9]{10,15}$")
_HREF_RE = re.compile(r"""<a\b[^>]*\bhref\s*=\s*["']([^"']*)["']""", re.IGNORECASE)
_IMG_RE = re.compile(r"""<img\b[^>]*\bsrc\s*=\s*["']([^"']*)["']""", re.IGNORECASE)
_IMG_NOSRC_RE = re.compile(r"<img\b(?![^>]*\bsrc\s*=)[^>]*>", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def stamp(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _parse(text) -> Optional[datetime]:
    if not text:
        return None
    if isinstance(text, datetime):
        return text if text.tzinfo else text.replace(tzinfo=timezone.utc)
    try:
        return datetime.fromisoformat(str(text)[:19]).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _rows(repo, sql: str, params: tuple = ()) -> list[dict]:
    from weeklyamp.network.editions import rows
    return rows(repo, sql, params)


def _one(repo, sql: str, params: tuple = ()) -> Optional[dict]:
    found = _rows(repo, sql, params)
    return found[0] if found else None


def _run(repo, sql: str, params: tuple = ()) -> Optional[int]:
    from weeklyamp.network.editions import run
    return run(repo, sql, params)


def any_on(repo=None) -> bool:
    return any(enabled(f, repo=repo) for f in FLAGS)


def _notify(repo, title: str, message: str, level: str = "error", url: str = "/admin/safety") -> None:
    try:
        from weeklyamp.notifications.manager import NotificationManager
        NotificationManager(repo).notify(title, message[:2000], level, "system", url)
    except Exception:
        logger.exception("Could not save a notification: %s", title)


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def get_settings(repo) -> dict:
    out = dict(DEFAULTS)
    for key in DEFAULTS:
        try:
            value = repo.get_admin_setting(PREFIX + key)
        except Exception:
            value = ""
        if value:
            out[key] = value
    return out


def _num(value, default: float) -> float:
    try:
        return float(str(value).strip().lstrip("$"))
    except (TypeError, ValueError):
        return default


def split_list(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"[\s,;]+", text or "") if x.strip()]


def emails(text: str) -> tuple[list[str], list[str]]:
    good, bad = [], []
    for x in split_list(text):
        (good if EMAIL_RE.match(x) else bad).append(x.lower() if EMAIL_RE.match(x) else x)
    return list(dict.fromkeys(good)), bad


def phones(text: str) -> tuple[list[str], list[str]]:
    """One number per line (or comma); spaces, dashes and brackets inside a number are fine."""
    good, bad = [], []
    for x in [p.strip() for p in re.split(r"[\n,;]+", text or "") if p.strip()]:
        clean = re.sub(r"[()\-.\s]", "", x)
        (good if PHONE_RE.match(clean) else bad).append(clean if PHONE_RE.match(clean) else x)
    return list(dict.fromkeys(good)), bad


def save_settings(repo, form: dict) -> list[str]:
    """Save what was sent. Returns problems; nothing is saved for a field with a problem."""
    problems = []
    for key in ("test_list", "alert_emails"):
        if key in form:
            good, bad = emails(form[key])
            if bad:
                problems.append(f"Not an email address: {', '.join(bad[:5])}")
            else:
                repo.set_admin_setting(PREFIX + key, "\n".join(good))
    if "alert_phones" in form:
        good, bad = phones(form["alert_phones"])
        if bad:
            problems.append(f"Not a phone number (use digits, with the country code): {', '.join(bad[:5])}")
        else:
            repo.set_admin_setting(PREFIX + "alert_phones", "\n".join(good))
    for key in ("complaint_rate", "complaint_min", "spike_factor", "spike_min", "late_minutes", "ai_budget"):
        if key not in form:
            continue
        raw = str(form[key]).strip().lstrip("$")
        if key == "ai_budget" and raw == "":
            repo.set_admin_setting(PREFIX + key, "")
            continue
        value = _num(raw, -1)
        if value <= 0:
            problems.append(f"{key.replace('_', ' ').capitalize()} needs a number above zero.")
        else:
            repo.set_admin_setting(PREFIX + key, raw)
    return problems


# ---------------------------------------------------------------------------
# 1. Checks before a send
# ---------------------------------------------------------------------------

def _fetch(url: str, image: bool, timeout: float = 5.0) -> tuple[bool, str]:
    """HEAD first, GET when a server refuses HEAD. Short timeouts throughout."""
    import httpx
    headers = {"User-Agent": "DISPATCH link check"}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            r = client.head(url)
            if r.status_code in (403, 405, 501) or r.status_code >= 500:
                r = client.get(url)
            if r.status_code in BLOCKS_CHECKERS:
                # The page is there; the site just refuses automated visitors.
                return True, f"{r.status_code}, the site turns away link checkers"
            if r.status_code >= 400:
                return False, f"{r.status_code}"
            if image:
                kind = r.headers.get("content-type", "")
                if kind and not kind.startswith("image/"):
                    return False, f"not an image ({kind.split(';')[0]})"
            return True, f"{r.status_code}"
    except httpx.TimeoutException:
        return False, "no answer in time"
    except Exception as exc:                                  # DNS, refused, bad certificate
        return False, type(exc).__name__


def check_urls(urls: Iterable[str], *, image: bool = False, fetch: Optional[Callable] = None,
               workers: int = 8, cache: Optional[dict] = None) -> dict[str, tuple[bool, str]]:
    """Check each address once, several at a time. Pass the same ``cache`` dict
    to share results within one send's checks; a send's results are then kept
    with its check, so the send run reads them instead of asking again."""
    fetch = fetch or _fetch
    cache = {} if cache is None else cache
    out, todo = {}, []
    for url in dict.fromkeys(urls):
        key = ("img:" if image else "") + url
        if key in cache:
            out[url] = cache[key]
        else:
            todo.append(url)
    if todo:
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(todo)))) as pool:
            for url, result in zip(todo, pool.map(lambda u: fetch(u, image), todo)):
                out[url] = result
                cache[("img:" if image else "") + url] = result
    return out


def clear_cache() -> None:
    """Kept for tests and callers; there is no cache between checks."""


def _own(url: str, site_domain: str) -> bool:
    host = urlparse(url).netloc.lower()
    mine = urlparse(site_domain or "").netloc.lower()
    return bool(mine) and host == mine


def links_in(html: str, site_domain: str = "") -> list[str]:
    """Outside addresses the reader can click. Our own pages and the
    per-reader placeholders are left out: we make those."""
    out = []
    for href in _HREF_RE.findall(html or ""):
        h = href.strip()
        if not h.lower().startswith(("http://", "https://")) or "{{" in h or "%7B%7B" in h.upper():
            continue
        if not _own(h, site_domain):
            out.append(h)
    return list(dict.fromkeys(out))


def images_in(html: str) -> tuple[list[str], list[str]]:
    """(addresses to fetch, problems found without fetching)."""
    fetchable, problems = [], []
    for src in _IMG_RE.findall(html or ""):
        s = src.strip()
        if not s:
            problems.append("An image has no address.")
        elif s.lower().startswith("data:"):
            continue
        elif s.lower().startswith(("http://", "https://")):
            fetchable.append(s)
        elif "{{" not in s:
            problems.append(f"Not a full address, so it won't show in email: {s[:120]}")
    problems += ["An image has no address."] * len(_IMG_NOSRC_RE.findall(html or ""))
    return list(dict.fromkeys(fetchable)), problems


def has_unsubscribe(html: str) -> bool:
    """A link a reader can press, not just the word somewhere."""
    for href in _HREF_RE.findall(html or ""):
        h = href.lower()
        if "unsubscribe" in h:
            return True
    return False


def build_results(html: str, *, site_domain: str, sponsor_problems: list[str], claim_problems: list[str],
                  extra_links: Iterable[str] = (), extra_images: Iterable[str] = (),
                  fetch: Optional[Callable] = None) -> list[dict]:
    links = list(dict.fromkeys([*links_in(html, site_domain),
                                *(u for u in extra_links if u and u.lower().startswith(("http://", "https://")) and not _own(u, site_domain))]))
    imgs, img_problems = images_in(html)
    imgs = list(dict.fromkeys([*imgs, *(u for u in extra_images if u and u.lower().startswith(("http://", "https://")))]))
    results = []

    cache: dict = {}
    checked = links[:MAX_URLS]
    found = check_urls(checked, fetch=fetch, cache=cache)
    bad = [f"{u} ({found[u][1]})" for u in checked if not found[u][0]]
    note = f"{len(checked)} checked" + (f", {len(links) - len(checked)} more not checked" if len(links) > len(checked) else "")
    results.append({"name": "Links", "ok": not bad, "detail": note if not bad else f"{len(bad)} of {len(checked)} don't open", "problems": bad})

    checked_i = imgs[:MAX_URLS]
    found_i = check_urls(checked_i, image=True, fetch=fetch, cache=cache)
    bad_i = img_problems + [f"{u} ({found_i[u][1]})" for u in checked_i if not found_i[u][0]]
    results.append({"name": "Images", "ok": not bad_i, "detail": f"{len(checked_i)} checked" if not bad_i else f"{len(bad_i)} missing",
                    "problems": bad_i})

    unsub = has_unsubscribe(html)
    results.append({"name": "Unsubscribe link", "ok": unsub, "detail": "There is one" if unsub else "No unsubscribe link",
                    "problems": [] if unsub else ["Every email needs a link that unsubscribes the reader."]})
    results.append({"name": "Sponsor copy", "ok": not sponsor_problems,
                    "detail": "Approved" if not sponsor_problems else f"{len(sponsor_problems)} not approved", "problems": sponsor_problems})
    results.append({"name": "Claims", "ok": not claim_problems,
                    "detail": "All cleared by the accuracy check" if not claim_problems else f"{len(claim_problems)} not cleared",
                    "problems": claim_problems})
    return results


def _save(repo, kind: str, ref_id: int, results: list[dict], content_hash: str, now: Optional[datetime] = None) -> dict:
    passed = all(r["ok"] for r in results)
    new_id = _run(repo, "INSERT INTO send_checks (kind, ref_id, passed, results_json, content_hash, checked_at) VALUES (?, ?, ?, ?, ?, ?)",
                  (kind, ref_id, int(passed), json.dumps(results), content_hash, stamp(now)))
    return latest(repo, kind, ref_id) or {"id": new_id, "passed": int(passed), "results": results}


def latest(repo, kind: str, ref_id: int) -> Optional[dict]:
    row = _one(repo, "SELECT * FROM send_checks WHERE kind = ? AND ref_id = ? ORDER BY id DESC LIMIT 1", (kind, ref_id))
    if row:
        row["results"] = json.loads(row["results_json"] or "[]")
        row["cleared"] = bool(row["passed"] or row["override_at"])
    return row


def _hash(html: str) -> str:
    return hashlib.sha256((html or "").encode()).hexdigest()[:32]


# ---- the old path: an assembled issue ----

def old_sponsor_problems(repo, issue_id: int) -> list[str]:
    out = []
    for b in repo.get_sponsor_blocks_for_issue(issue_id):
        missing = [n for n, k in (("a sponsor name", "sponsor_name"), ("a headline", "headline"), ("a link", "cta_url")) if not (b.get(k) or "").strip()]
        if missing:
            out.append(f"{b.get('sponsor_name') or 'A sponsor block'} ({b.get('position')}) has no {' or '.join(missing)}.")
    for bk in _rows(repo, "SELECT b.status, b.position, s.name FROM sponsor_bookings b LEFT JOIN sponsors s ON s.id = b.sponsor_id "
                          "WHERE b.issue_id = ? AND b.status IN ('inquiry', 'booked')", (issue_id,)):
        out.append(f"{bk['name'] or 'A sponsor'} ({bk['position']}) is {bk['status']}, not confirmed: confirm their copy first.")
    return out


def check_old_issue(repo, config, issue_id: int, fetch: Optional[Callable] = None, now: Optional[datetime] = None) -> Optional[dict]:
    from weeklyamp.content import factcheck as fc
    assembled = repo.get_assembled(issue_id)
    if not assembled:
        return None
    html = assembled.get("html_content", "") or ""
    results = build_results(html, site_domain=config.site_domain, sponsor_problems=old_sponsor_problems(repo, issue_id),
                            claim_problems=fc.issue_gate(repo, issue_id), fetch=fetch)
    return _save(repo, "issue", issue_id, results, _hash(html), now)


def gate_old_issue(repo, config, issue_id: int, fetch: Optional[Callable] = None, now: Optional[datetime] = None) -> list[str]:
    """What stops this issue going out. Empty when the flag is off, the checks
    pass, or an admin overrode them. Re-checks if the issue changed or the last
    check is more than half an hour old."""
    if not enabled(F.SEND_CHECKS, repo=repo):
        return []
    assembled = repo.get_assembled(issue_id)
    if not assembled:
        return []
    now = now or datetime.now(timezone.utc)
    row = latest(repo, "issue", issue_id)
    fresh = row and row["content_hash"] == _hash(assembled.get("html_content", "")) and \
        (_parse(row["checked_at"]) or now) > now - RECHECK_OLD
    if not fresh and not (row and row["override_at"] and row["content_hash"] == _hash(assembled.get("html_content", ""))):
        row = check_old_issue(repo, config, issue_id, fetch=fetch, now=now)
    if not row or row["cleared"]:
        return []
    return [f"{r['name']}: {'; '.join(r['problems'][:4]) or r['detail']}" for r in row["results"] if not r["ok"]]


# ---- the network: a signed issue ----

def network_sponsor_problems(repo, issue: dict) -> list[str]:
    from weeklyamp.network import sponsors
    out = []
    for p in _rows(repo, "SELECT * FROM sponsor_placements WHERE edition = ? AND status != 'cancelled' AND starts_on <= ? AND ends_on >= ?",
                   (issue["edition"], issue["issue_date"], issue["issue_date"])):
        if not sponsors.is_ready(p):
            waiting = [n for n, k in (("staff", "staff_ok"), ("the sponsor", "sponsor_ok")) if not p[k]]
            if p["tier"] != "local" and not p["operator_ok"]:
                waiting.append("the city's operator")
            out.append(f"{p['sponsor_name']} ({p['position']}): copy not approved by {' and '.join(waiting)}. A house ad runs in its place.")
    return out


def network_claim_problems(repo, issue: dict) -> list[str]:
    out = []
    ids = [int(i) for i in (issue.get("item_ids") or "").split(",") if i.strip().isdigit()]
    if ids:
        found = _rows(repo, f"SELECT id, title, status, review_reason FROM pool_items WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))
    else:
        from weeklyamp.network import sending
        found = sending.candidates(repo, issue)
    for i in found:
        if (i.get("review_reason") or "").startswith("Unverified:"):
            out.append(f"{i['title']}: {i['review_reason'][:200]}")
        elif i.get("status") == "review":
            out.append(f"{i['title']}: back in review, not approved.")
    return out


def network_extra_urls(repo, issue: dict) -> tuple[list[str], list[str]]:
    """The addresses a network issue sends readers to. Its email wraps them in
    our click-tracking links, so they are read from the items and sponsors."""
    from weeklyamp.network import pool, sending, sponsors
    ids = [int(i) for i in (issue.get("item_ids") or "").split(",") if i.strip().isdigit()]
    items = ([pool.hydrate(r) for r in _rows(repo, f"SELECT * FROM pool_items WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))]
             if ids else sending.candidates(repo, issue))
    links, images = [], []
    for i in items:
        links += [v for v in (i.get("links") or {}).values() if v]
        links.append(i.get("source_url") or "")
        images.append(i.get("media_url") or "")
    for p in sponsors.for_date(repo, issue["issue_date"]):
        if p["edition"] == issue["edition"]:
            links.append(p["link"])
            images.append(p["image_url"])
    return links, images


def check_network_issue(repo, config, issue: dict, fetch: Optional[Callable] = None, now: Optional[datetime] = None) -> dict:
    from weeklyamp.network import sending
    made = sending.web_issue(repo, config, issue, now=now)
    html = (made or {}).get("html", "")
    links, images = network_extra_urls(repo, issue)
    claims = network_claim_problems(repo, issue)
    if not made:
        claims = ["The issue has too few items to make an email.", *claims]
    results = build_results(html, site_domain=config.site_domain, sponsor_problems=network_sponsor_problems(repo, issue),
                            claim_problems=claims, extra_links=links, extra_images=images, fetch=fetch)
    return _save(repo, "network", issue["id"], results, _hash(html + issue.get("item_ids", "")), now)


def network_issue_ok(repo, config, issue: dict, now: Optional[datetime] = None, fetch: Optional[Callable] = None) -> bool:
    """For the send run: may this signed issue go out? Checks again if the
    last check is more than twelve hours old; tells the admins once if not."""
    if not enabled(F.SEND_CHECKS, repo=repo):
        return True
    now = now or datetime.now(timezone.utc)
    row = latest(repo, "network", issue["id"])
    if row and row["override_at"]:
        return True
    if not row or (_parse(row["checked_at"]) or now) <= now - RECHECK_NETWORK:
        row = check_network_issue(repo, config, issue, fetch=fetch, now=now)
    if row["cleared"]:
        return True
    from weeklyamp.network.editions import EDITIONS
    name = EDITIONS[issue["edition"]].name if issue["edition"] in EDITIONS else issue["edition"]
    failing = ", ".join(r["name"].lower() for r in row["results"] if not r["ok"])
    key = f"checks:network:{issue['id']}:{row['id']}"
    if not _one(repo, "SELECT id FROM safety_alerts WHERE dedupe_key = ?", (key,)):
        title = f"{name} is held: its checks failed"
        msg = f"{name} for {issue['issue_date']} won't send until its checks pass or an admin overrides them. Failing: {failing}."
        if not alert(repo, config, "checks", title, msg, key=key, url=f"/admin/network/issues/{issue['id']}", now=now):
            _run(repo, "INSERT INTO safety_alerts (kind, dedupe_key, title, message, sent_at) VALUES ('checks', ?, ?, ?, ?)",
                 (key, title, msg, stamp(now)))
            _notify(repo, title, msg, "error", f"/admin/network/issues/{issue['id']}")
    return False


def override(repo, kind: str, ref_id: int, by: str, reason: str, now: Optional[datetime] = None) -> str:
    """An admin lets a failed check through. Returns why not, or ''."""
    reason = (reason or "").strip()
    if len(reason) < 10:
        return "Say why in a sentence. The reason is kept."
    row = latest(repo, kind, ref_id)
    if not row:
        return "Run the checks first."
    if row["passed"]:
        return "The checks passed. Nothing to override."
    _run(repo, "UPDATE send_checks SET override_by = ?, override_reason = ?, override_at = ? WHERE id = ?",
         (by[:80] or "admin", reason[:1000], stamp(now), row["id"]))
    failing = ", ".join(r["name"] for r in row["results"] if not r["ok"])
    detail = f"{kind} {ref_id}: {failing}. Reason: {reason[:500]}"
    try:
        repo.log_security_event("send_check_override", detail=f"{by}: {detail}"[:1000])
    except Exception:
        logger.exception("Could not log the override")
    _notify(repo, "Checks overridden", f"{by or 'An admin'} overrode failed checks on {detail}", "warning")
    logger.warning("Send checks overridden by %s on %s", by, detail)
    return ""


def overrides(repo, limit: int = 30) -> list[dict]:
    return _rows(repo, "SELECT * FROM send_checks WHERE override_at != '' ORDER BY id DESC LIMIT ?", (limit,))


# ---------------------------------------------------------------------------
# 2. The test list
# ---------------------------------------------------------------------------

def _ghl_ready_for_email(config) -> list[str]:
    g = config.ghl
    return [n for n, v in (("GHL_API_KEY", g.api_key), ("GHL_LOCATION_ID", g.location_id), ("GHL_FROM_EMAIL", g.from_email)) if not v]


def _smtp_missing(config) -> list[str]:
    e = config.email
    return ([] if e.enabled else ["WEEKLYAMP_EMAIL_ENABLED"]) + [
        n for n, v in (("WEEKLYAMP_SMTP_HOST", e.smtp_host), ("WEEKLYAMP_EMAIL_FROM", e.from_address)) if not v]


def _ghl_contact(client, config, *, email: str = "", phone: str = "") -> str:
    payload = {"locationId": config.ghl.location_id, **({"email": email} if email else {}), **({"phone": phone} if phone else {})}
    r = client._client.post("/contacts/upsert", json=payload)
    r.raise_for_status()
    return (r.json().get("contact") or {}).get("id", "")


def _ghl_message(config, *, email: str = "", phone: str = "", subject: str = "", html: str = "", text: str = "") -> None:
    from weeklyamp.delivery.ghl import GHLClient
    client = GHLClient(config.ghl)
    try:
        contact = _ghl_contact(client, config, email=email, phone=phone)
        if not contact:
            raise RuntimeError("GoHighLevel gave no contact")
        body = ({"type": "Email", "contactId": contact, "subject": subject, "html": html,
                 "emailFrom": f"{config.ghl.from_name} <{config.ghl.from_email}>"} if email
                else {"type": "SMS", "contactId": contact, "message": text})
        r = client._client.post("/conversations/messages", headers={"Version": "2021-04-15"}, json=body)
        r.raise_for_status()
    finally:
        client.close()


def send_email(repo, config, to: str, subject: str, html: str, text: str = "") -> None:
    """One email through whichever service is set up: GHL when the GHL sending
    flag is on and its keys are set, otherwise SMTP. Raises with the reason."""
    if enabled(F.GHL_SENDING, repo=repo) and not _ghl_ready_for_email(config):
        _ghl_message(config, email=to, subject=subject, html=html)
        return
    missing = _smtp_missing(config)
    if missing:
        if not _ghl_ready_for_email(config):
            _ghl_message(config, email=to, subject=subject, html=html)
            return
        raise RuntimeError("no email service is set up. Still needed: " + ", ".join(missing)
                           + " (or GHL_API_KEY, GHL_LOCATION_ID and GHL_FROM_EMAIL)")
    from weeklyamp.delivery.smtp_sender import SMTPSender
    if not SMTPSender(config.email).send_single(to, subject, html, text):
        raise RuntimeError("the SMTP server refused it (see the server log)")


def send_tests(repo, config, kind: str, ref_id: int, send_one: Optional[Callable] = None) -> tuple[list[str], list[str], str]:
    """Send the issue to everyone on the test list. Returns (sent, failed, problem)."""
    to, _ = emails(get_settings(repo)["test_list"])
    if not to:
        return [], [], "The test list is empty. Add addresses on the Safety page."
    if kind == "issue":
        issue = repo.get_issue(ref_id) if hasattr(repo, "get_issue") else None
        assembled = repo.get_assembled(ref_id)
        if not assembled:
            return [], [], "Assemble the issue first."
        number = (issue or {}).get("issue_number", ref_id)
        message = {"subject": f"[TEST] {config.newsletter.name} #{number}", "html": assembled["html_content"],
                   "text": assembled.get("plain_text", "") or ""}
        send_one = send_one or (lambda addr, m: send_email(repo, config, addr, m["subject"], m["html"], m["text"]))
    else:
        from weeklyamp.network import sending
        from weeklyamp.network.editions import one
        issue = one(repo, "SELECT * FROM network_issues WHERE id = ?", (ref_id,))
        made = sending.web_issue(repo, config, issue) if issue else None
        if not made:
            return [], [], "The issue has too few items to send yet."
        message = {**made, "subject": f"[Test] {made['subject']}"}
        if send_one is None:
            missing = sending.adapter_missing(config, repo)
            if missing:
                return [], [], "Sending isn't set up yet. Still needed: " + ", ".join(missing)
            adapter = sending.get_adapter(repo, config)

            def send_one(addr, m):
                sub = one(repo, "SELECT id, email, ghl_contact_id FROM subscribers WHERE email = ?", (addr,)) or \
                    {"id": 0, "email": addr, "ghl_contact_id": ""}
                adapter.send(sub, m, "")
    sent, failed = [], []
    for addr in to:
        try:
            send_one(addr, message)
            sent.append(addr)
        except Exception as exc:
            logger.warning("Test send to %s failed: %s", addr, exc)
            failed.append(f"{addr} ({exc})")
    return sent, failed, ""


# ---------------------------------------------------------------------------
# 3. Alerts by email and text
# ---------------------------------------------------------------------------

def _alert_email(repo, config, subject: str, body: str) -> str:
    to, _ = emails(get_settings(repo)["alert_emails"])
    if not to:
        return "not sent: no alert email addresses on the Safety page"
    html = "<p>" + body.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br>") + "</p>"
    done, why = [], ""
    for addr in to:
        try:
            send_email(repo, config, addr, f"DISPATCH alert: {subject}", html, body)
            done.append(addr)
        except Exception as exc:
            why = str(exc)
    if done:
        return f"sent to {len(done)} of {len(to)}"
    return f"not sent: {why}"


def _alert_text(repo, config, body: str) -> str:
    to, _ = phones(get_settings(repo)["alert_phones"])
    if not to:
        return "not sent: no alert phone numbers on the Safety page"
    g = config.ghl
    missing = [n for n, v in (("GHL_API_KEY", g.api_key), ("GHL_LOCATION_ID", g.location_id)) if not v]
    if missing:
        return "not sent: texts go through GoHighLevel, and " + ", ".join(missing) + " isn't set"
    done, why = 0, ""
    for number in to:
        try:
            _ghl_message(config, phone=number, text=f"DISPATCH: {body}"[:300])
            done += 1
        except Exception as exc:
            why = str(exc)
    return f"sent to {done} of {len(to)}" if done else f"not sent: {why}"


def alert(repo, config, kind: str, title: str, message: str, *, key: str = "", level: str = "error",
          url: str = "/admin/safety", within_hours: int = 6, now: Optional[datetime] = None) -> Optional[dict]:
    """Tell the people on the Safety page. Always lands in admin notifications,
    with what happened to the email and the text. The same key is sent once
    every few hours at most. Does nothing while ``send_alerts`` is off."""
    if not enabled(F.SEND_ALERTS, repo=repo):
        return None
    now = now or datetime.now(timezone.utc)
    key = key or f"{kind}:{title}"
    if _one(repo, "SELECT id FROM safety_alerts WHERE dedupe_key = ? AND sent_at > ?",
            (key, stamp(now - timedelta(hours=within_hours)))):
        return None
    email_status = _alert_email(repo, config, title, message)
    text_status = _alert_text(repo, config, f"{title}. {message}")
    _run(repo, "INSERT INTO safety_alerts (kind, dedupe_key, title, message, email_status, text_status, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
         (kind, key, title[:200], message[:2000], email_status[:500], text_status[:500], stamp(now)))
    _notify(repo, title, f"{message}\n\nEmail: {email_status}. Text: {text_status}.", level, url)
    return {"email": email_status, "text": text_status}


def recent_alerts(repo, limit: int = 30) -> list[dict]:
    return _rows(repo, "SELECT * FROM safety_alerts ORDER BY id DESC LIMIT ?", (limit,))


def api_error(source: str, detail: str, repo=None, config=None) -> None:
    """Called where an outside service fails (GoHighLevel, the AI writer).
    Never raises, and does nothing while ``send_alerts`` is off."""
    try:
        if repo is None:
            from weeklyamp.web.deps import get_repo
            repo = get_repo()
        if not enabled(F.SEND_ALERTS, repo=repo):
            return
        if config is None:
            from weeklyamp.web.deps import get_config
            config = get_config()
        hour = datetime.now(timezone.utc).strftime("%Y-%m-%d %H")
        alert(repo, config, "api", f"{source} error", f"{source} returned an error: {str(detail)[:400]}",
              key=f"api:{source}:{hour}", within_hours=1)
    except Exception:
        logger.debug("api_error alert failed", exc_info=True)


def _log_send(repo, path: str, provider: str, issue_id: int, edition: str, sent: int, failed: int) -> None:
    if not (enabled(F.AI_BUDGET, repo=repo) or enabled(F.SEND_ALERTS, repo=repo)):
        return
    _run(repo, "INSERT INTO send_log (path, provider, issue_id, edition, sent, failed, logged_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
         (path, provider, issue_id or 0, edition or "", int(sent or 0), int(failed or 0), stamp()))


def record_old_send(repo, config, *, path: str, issue_id: int, edition: str, result: dict, provider: str) -> None:
    """After a send on the older path: log it for the cost dashboard, and
    alert if anything failed. Never raises: the send has already happened."""
    try:
        _record_old_send(repo, config, path=path, issue_id=issue_id, edition=edition, result=result, provider=provider)
    except Exception:
        logger.exception("Could not record a send for issue %s", issue_id)


def _record_old_send(repo, config, *, path: str, issue_id: int, edition: str, result: dict, provider: str) -> None:
    sent, failed = int(result.get("sent", 0) or 0), int(result.get("failed", 0) or 0)
    _log_send(repo, path, provider, issue_id, edition, sent, failed)
    errors = result.get("errors") or []
    if failed or (not sent and errors):
        where = "GoHighLevel" if provider == "ghl" else "SMTP"
        alert(repo, config, "failed send", f"A send failed through {where}",
              f"Issue {issue_id} ({edition or 'all editions'}): {sent} sent, {failed} failed. {'; '.join(map(str, errors[:3]))}",
              key=f"failed:{path}:{issue_id}")


def record_network_run(repo, config, result: dict, provider: str, now: Optional[datetime] = None) -> None:
    try:
        _record_network_run(repo, config, result, provider, now)
    except Exception:
        logger.exception("Could not record a network send run")


def _record_network_run(repo, config, result: dict, provider: str, now: Optional[datetime] = None) -> None:
    sent, failed = int(result.get("sent", 0) or 0), int(result.get("failed", 0) or 0)
    if sent or failed:
        _log_send(repo, "network", provider, 0, "", sent, failed)
    if failed:
        where = "GoHighLevel" if provider == "ghl" else provider
        day = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        alert(repo, config, "failed send", f"Sends are failing through {where}",
              f"{failed} of {sent + failed} emails failed in the last run. They are tried again for six hours.",
              key=f"failed:network:{provider}:{day}", now=now, url="/admin/network")


# ---- what the monitor looks for ----

def late_sends(repo, config, now: datetime) -> list[str]:
    """Scheduled sends still waiting past their time, and signed network issues
    that have reached nobody well after their hour."""
    s = get_settings(repo)
    late = timedelta(minutes=_num(s["late_minutes"], 60))
    found = []
    from weeklyamp.delivery.scheduler import SendScheduler
    sched = SendScheduler(repo, config.scheduler, config.email)
    for r in _rows(repo, "SELECT id, issue_id, edition_slug, scheduled_at FROM scheduled_sends WHERE status IN ('pending', 'processing')"):
        due = sched.due_at(r["scheduled_at"])
        if due and due < now - late:
            msg = f"Scheduled send {r['id']} (issue {r['issue_id']}, {r['edition_slug'] or 'all'}) was due {due:%Y-%m-%d %H:%M} UTC and hasn't gone."
            if not config.scheduler.enabled:
                msg += " Scheduled sends are switched off (scheduler.enabled)."
            found.append(msg)
            alert(repo, config, "late", "A send hasn't gone out on time", msg, key=f"late:scheduled:{r['id']}",
                  within_hours=24, now=now, url="/schedule/scheduled-sends")
    if enabled(F.MIXER, repo=repo) and enabled(F.NEW_SCHEDULE, repo=repo):
        from zoneinfo import ZoneInfo
        from weeklyamp.network.editions import EDITIONS, get_settings as net_settings
        ns = net_settings(repo)
        if not ns["paused_all"]:
            start = (now - timedelta(days=2)).date().isoformat()
            readers = None
            for issue in _rows(repo, "SELECT * FROM network_issues WHERE status = 'approved' AND issue_date >= ? AND issue_date <= ?",
                               (start, now.date().isoformat())):
                ed = EDITIONS.get(issue["edition"])
                if not ed or ed.slug in ns["paused_editions"]:
                    continue
                # Readers get it at the edition's hour in their own time; four hours
                # after it is that hour in New York, it has reached the whole country.
                expected = datetime.fromisoformat(issue["issue_date"]).replace(hour=ed.hour, tzinfo=ZoneInfo("America/New_York"))
                if now < expected + timedelta(hours=4) + late:
                    continue
                if _one(repo, "SELECT id FROM network_sends WHERE slot_key = ? AND status = 'sent' LIMIT 1", (f"{ed.slug}:{issue['issue_date']}",)):
                    continue
                if readers is None:
                    from weeklyamp.network import readers as rd
                    readers = rd.load_readers(repo, now)
                if not any(ed.slug in r["editions"] for r in readers):
                    continue
                msg = f"{ed.name} for {issue['issue_date']} is signed but hasn't reached anyone."
                found.append(msg)
                alert(repo, config, "late", f"{ed.name} hasn't gone out", msg, key=f"late:network:{issue['id']}",
                      within_hours=24, now=now, url=f"/admin/network/issues/{issue['id']}")
    return found


def _count(repo, sql: str, params: tuple) -> int:
    try:
        row = _one(repo, sql, params)
        return int((row or {}).get("n") or 0)
    except Exception:
        logger.debug("count failed: %s", sql, exc_info=True)
        return 0


def event_counts(repo, what: str, start: datetime, end: datetime) -> int:
    events = {"bounces": ("bounced", "soft bounced"), "complaints": ("complained",), "unsubscribes": ("unsubscribed",)}[what]
    n = _count(repo, f"SELECT COUNT(*) AS n FROM network_events WHERE event IN ({','.join('?' * len(events))}) "
                     "AND created_at > ? AND created_at <= ?", (*events, stamp(start), stamp(end)))
    kinds = {"bounces": ("hard", "soft"), "complaints": ("complaint",)}.get(what)
    if kinds:
        n += _count(repo, f"SELECT COUNT(*) AS n FROM bounce_log WHERE bounce_type IN ({','.join('?' * len(kinds))}) "
                          "AND created_at > ? AND created_at <= ?", (*kinds, stamp(start), stamp(end)))
    return n


def spikes(repo, config, now: datetime) -> list[str]:
    """A day with many more bounces, complaints or unsubscribes than usual."""
    s = get_settings(repo)
    factor, least = _num(s["spike_factor"], 3), _num(s["spike_min"], 5)
    found = []
    for what in ("bounces", "complaints", "unsubscribes"):
        today = event_counts(repo, what, now - timedelta(hours=24), now)
        usual = event_counts(repo, what, now - timedelta(days=8), now - timedelta(hours=24)) / 7.0
        if today >= least and today >= factor * usual:
            msg = f"{today} {what} in the last 24 hours; a usual day this past week had {usual:.1f}."
            found.append(msg)
            alert(repo, config, "spike", f"A spike in {what}", msg, key=f"spike:{what}:{now:%Y-%m-%d}", within_hours=24, now=now,
                  url="/admin/setup/")
    return found


# ---------------------------------------------------------------------------
# 4. The spam-complaint pause
# ---------------------------------------------------------------------------

def active_pauses(repo) -> list[dict]:
    try:
        return _rows(repo, "SELECT * FROM growth_pauses WHERE cleared_at = '' ORDER BY id")
    except Exception:
        return []


def growth_paused(repo, edition: str) -> bool:
    """True while this edition's sign-up promos, referral prompts and embed
    widgets are paused. Always False while ``complaint_pause`` is off."""
    if not edition or not enabled(F.COMPLAINT_PAUSE, repo=repo):
        return False
    return any(p["edition"] == edition for p in active_pauses(repo))


def pause_edition(repo, edition: str, reason: str, by: str = "automatic", now: Optional[datetime] = None) -> int:
    existing = _one(repo, "SELECT id FROM growth_pauses WHERE edition = ? AND cleared_at = ''", (edition,))
    if existing:
        return existing["id"]
    return _run(repo, "INSERT INTO growth_pauses (edition, reason, paused_by, paused_at) VALUES (?, ?, ?, ?)",
                (edition, reason[:500], by[:80], stamp(now))) or 0


def clear_pause(repo, pause_id: int, by: str, note: str, now: Optional[datetime] = None) -> str:
    note = (note or "").strip()
    if len(note) < 5:
        return "Say what was fixed. The note is kept."
    row = _one(repo, "SELECT * FROM growth_pauses WHERE id = ? AND cleared_at = ''", (pause_id,))
    if not row:
        return "That pause is already cleared."
    _run(repo, "UPDATE growth_pauses SET cleared_by = ?, cleared_note = ?, cleared_at = ? WHERE id = ?",
         (by[:80] or "admin", note[:500], stamp(now), pause_id))
    _notify(repo, "Growth channels back on", f"{row['edition']}: cleared by {by or 'an admin'}. {note[:300]}", "info")
    return ""


def complaint_rates(repo, now: datetime) -> dict:
    """Per network edition: complaints and deliveries this week and last week.
    A complaint with no edition counts against the reader's last delivery."""
    from weeklyamp.network.editions import EDITIONS
    week, two = now - timedelta(days=7), now - timedelta(days=14)
    out = {slug: {"now_c": 0, "now_d": 0, "prev_c": 0, "prev_d": 0, "last_c": ""} for slug in EDITIONS}
    for r in _rows(repo, "SELECT edition, created_at FROM network_events WHERE event = 'delivered' AND created_at > ?", (stamp(two),)):
        if r["edition"] in out:
            out[r["edition"]]["now_d" if str(r["created_at"])[:19] > stamp(week) else "prev_d"] += 1
    for c in _rows(repo, "SELECT subscriber_id, edition, created_at FROM network_events WHERE event = 'complained' AND created_at > ?", (stamp(two),)):
        edition = c["edition"]
        when = str(c["created_at"])[:19]
        if not edition and c["subscriber_id"]:
            last = _one(repo, "SELECT edition FROM network_events WHERE event = 'delivered' AND subscriber_id = ? AND created_at <= ? "
                              "ORDER BY created_at DESC LIMIT 1", (c["subscriber_id"], when))
            edition = (last or {}).get("edition", "")
        if edition in out:
            out[edition]["now_c" if when > stamp(week) else "prev_c"] += 1
            out[edition]["last_c"] = max(out[edition]["last_c"], when)
    for v in out.values():
        v["rate"] = 100.0 * v["now_c"] / v["now_d"] if v["now_d"] else 0.0
        v["prev_rate"] = 100.0 * v["prev_c"] / v["prev_d"] if v["prev_d"] else 0.0
    return out


def check_complaints(repo, config, now: datetime) -> list[str]:
    """Pause an edition's growth channels when its complaint rate is over the
    line and rising. After an admin clears a pause, only a new complaint can
    start another."""
    from weeklyamp.network.editions import EDITIONS
    s = get_settings(repo)
    line, least = _num(s["complaint_rate"], 0.1), _num(s["complaint_min"], 3)
    paused = []
    for slug, v in complaint_rates(repo, now).items():
        if v["now_c"] < least or v["rate"] < line or v["rate"] <= v["prev_rate"]:
            continue
        if _one(repo, "SELECT id FROM growth_pauses WHERE edition = ? AND cleared_at = ''", (slug,)):
            continue
        cleared = _one(repo, "SELECT cleared_at FROM growth_pauses WHERE edition = ? AND cleared_at != '' ORDER BY id DESC LIMIT 1", (slug,))
        if cleared and v["last_c"] <= cleared["cleared_at"]:
            continue
        name = EDITIONS[slug].name
        reason = (f"{v['now_c']} complaints from {v['now_d']} deliveries this week ({v['rate']:.2f}%), "
                  f"up from {v['prev_rate']:.2f}% the week before. The line is {line:g}%.")
        pause_edition(repo, slug, reason, now=now)
        paused.append(slug)
        title = f"{name}: growth paused for spam complaints"
        msg = f"{reason} Sign-up promos, referral prompts and embed widgets for {name} are paused until an admin clears it."
        if not alert(repo, config, "complaints", title, msg, key=f"pause:{slug}:{now:%Y-%m-%d}", now=now):
            _notify(repo, title, msg, "error")
    return paused


# ---------------------------------------------------------------------------
# 5. AI budget per issue, and GHL sending costs
# ---------------------------------------------------------------------------

def ghl_rate() -> float:
    import os
    try:
        return float(os.environ.get("WEEKLYAMP_COST_GHL_PER_1K", "") or GHL_PER_1K)
    except ValueError:
        return GHL_PER_1K


def ai_budget(repo) -> float:
    return _num(get_settings(repo)["ai_budget"], 0.0)


def issue_costs(repo, config, limit: int = 10) -> list[dict]:
    """The latest issues' measured AI cost, from the token log, against the budget."""
    from weeklyamp.core.cost_model import blended_per_1k
    rate, budget, gr = blended_per_1k(config), ai_budget(repo), ghl_rate()
    found = _rows(repo, "SELECT i.id AS issue_id, i.issue_number AS issue_number, i.edition_slug AS edition, "
                        "COALESCE(SUM(aol.tokens_used), 0) AS tokens FROM agent_output_log aol "
                        "JOIN agent_tasks t ON t.id = aol.task_id JOIN issues i ON i.id = t.issue_id "
                        "GROUP BY i.id, i.issue_number, i.edition_slug ORDER BY i.id DESC LIMIT ?", (limit,))
    out = []
    for r in found:
        cost = int(r["tokens"] or 0) / 1000.0 * rate
        ghl = _count(repo, "SELECT COALESCE(SUM(sent), 0) AS n FROM send_log WHERE issue_id = ? AND provider = 'ghl'", (r["issue_id"],))
        out.append({**r, "tokens": int(r["tokens"] or 0), "ai_cost": cost, "ghl_sent": ghl, "ghl_cost": ghl / 1000.0 * gr,
                    "pct": (100.0 * cost / budget) if budget else None})
    return out


def ghl_costs(repo, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    out = {"rate": ghl_rate(), "month": start.strftime("%B %Y"), "by_provider": []}
    for r in _rows(repo, "SELECT provider, COALESCE(SUM(sent), 0) AS sent, COALESCE(SUM(failed), 0) AS failed FROM send_log "
                         "WHERE logged_at >= ? GROUP BY provider ORDER BY provider", (stamp(start),)):
        out["by_provider"].append(dict(r))
    out["ghl_sent"] = sum(int(r["sent"]) for r in out["by_provider"] if r["provider"] == "ghl")
    out["ghl_cost"] = out["ghl_sent"] / 1000.0 * out["rate"]
    return out


def check_budget(repo, config, now: datetime) -> list[str]:
    budget = ai_budget(repo)
    if not budget:
        return []
    found = []
    for r in issue_costs(repo, config):
        if r["pct"] is None or r["pct"] < 80:
            continue
        level = 100 if r["pct"] >= 100 else 80
        msg = (f"Issue #{r['issue_number']} ({r['edition'] or 'no edition'}) has used ${r['ai_cost']:.2f} of its "
               f"${budget:.2f} AI budget ({r['pct']:.0f}%).")
        found.append(msg)
        key = f"budget:{r['issue_id']}:{level}"
        title = "AI budget passed" if level == 100 else "AI budget at 80%"
        if not alert(repo, config, "budget", title, msg, key=key, level="warning", within_hours=24 * 30, now=now, url="/admin/cost-dashboard"):
            if not _one(repo, "SELECT id FROM safety_alerts WHERE dedupe_key = ?", (key,)):
                _run(repo, "INSERT INTO safety_alerts (kind, dedupe_key, title, message, sent_at) VALUES ('budget', ?, ?, ?, ?)",
                     (key, title, msg, stamp(now)))
                _notify(repo, title, msg, "warning", "/admin/cost-dashboard")
    return found


# ---------------------------------------------------------------------------
# The monitor: every fifteen minutes from the background workers
# ---------------------------------------------------------------------------

def monitor(repo, config, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    out: dict = {}
    steps = []
    if enabled(F.SEND_ALERTS, repo=repo):
        steps += [("late", late_sends), ("spikes", spikes)]
    if enabled(F.COMPLAINT_PAUSE, repo=repo):
        steps.append(("paused", check_complaints))
    if enabled(F.AI_BUDGET, repo=repo):
        steps.append(("budget", check_budget))
    for name, step in steps:
        try:
            out[name] = step(repo, config, now)
        except Exception:
            logger.exception("Safety monitor step %s failed", name)
            out[name] = "failed"
    return out
