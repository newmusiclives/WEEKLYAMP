"""The content pool: one tagged card per item, from every source.

Every item goes through the same five steps: normalize, dedupe, tag, set
expiry, check rights. A card that fails one waits for review with the reason.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from weeklyamp.network.editions import GENRES, SCOPES, TYPES, get_settings, one, repo_conn, rows

logger = logging.getLogger(__name__)

# Higher wins when two sources disagree about the same show.
TRUST = {"connect": 3, "stage": 3, "staff": 3, "artist": 2, "venue_feed": 2, "research": 1}
AUDIENCE_BY_TYPE = {"show": "fan", "release": "fan,artist", "story": "fan,artist,industry",
                    "opportunity": "artist", "action": "artist", "venue news": "fan,venue",
                    "offer": "residents,owners"}
# fan, artist, industry, venue read TrueFans DISPATCH; residents and owners read the General DISPATCH.
AUDIENCES = ("fan", "artist", "industry", "venue", "residents", "owners")
_AUTO_SOURCES = {"connect", "stage", "venue_feed"}
_GENRE = {g.lower(): g for g in GENRES}

FIELDS = ("type", "status", "source", "source_ref", "title", "summary_short", "body", "city", "scope",
          "venue_id", "venue_name", "artist_ids", "artist_names", "genres", "audience", "event_start",
          "expiry", "cluster_id", "links_json", "price", "media_url", "media_credit", "template_link",
          "review_reason", "source_url", "source_name", "source_text", "dedupe_key", "rights_ok",
          "core_pick", "featured", "paid_only", "evergreen", "effort_minutes", "raw_content_id", "trust", "beat")
_INTS = {"rights_ok", "core_pick", "featured", "paid_only", "evergreen", "effort_minutes", "raw_content_id", "trust"}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:80]


def _csv(value) -> list[str]:
    if isinstance(value, str):
        value = value.split(",")
    return [str(v).strip() for v in (value or []) if str(v).strip()]


def when(value) -> str:
    """Any date we are given, as the venue's own wall-clock time, or ''."""
    if not value:
        return ""
    if isinstance(value, datetime):
        return value.replace(tzinfo=None, microsecond=0).isoformat()
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, 23, 59).isoformat()
    text = str(value).strip().replace("Z", "+00:00")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        text += "T23:59:00"
    try:
        return datetime.fromisoformat(text).replace(tzinfo=None, microsecond=0).isoformat()
    except ValueError:
        return ""


def safe_url(url: str) -> str:
    url = (url or "").strip()
    return url if re.match(r"https?://[^\s\"'<>]+$", url) else ""


def normalize(raw: dict, source: str) -> dict:
    """Steps 1, 3 and 4: the source's fields onto a tagged card with an expiry."""
    item = {f: (0 if f in _INTS else "") for f in FIELDS}
    for f in FIELDS:
        if raw.get(f) not in (None, "") and f not in ("artist_ids", "genres", "audience", "links_json"):
            item[f] = int(raw[f]) if f in _INTS else str(raw[f]).strip()
    item["source"] = source
    item["trust"] = TRUST.get(source, 1)
    item["type"] = item["type"] if item["type"] in TYPES else "story"
    names = _csv(raw.get("artists") or raw.get("artist_names"))
    item["artist_names"] = ", ".join(names)
    item["artist_ids"] = ",".join(_csv(raw.get("artist_ids")) or [slugify(n) for n in names])
    item["genres"] = ",".join(dict.fromkeys(
        _GENRE.get(g.lower(), "Closer" if g.lower() == "closer" else "")
        for g in _csv(raw.get("genres")) if g.lower() in _GENRE or g.lower() == "closer"))
    item["genres"] = ",".join(item["genres"].split(",")[:3])
    if item["venue_name"] and not item["venue_id"]:
        item["venue_id"] = slugify(item["venue_name"])
    item["city"] = slugify(item["city"])
    audience = [a for a in _csv(raw.get("audience")) if a in AUDIENCES]
    item["audience"] = ",".join(audience) or AUDIENCE_BY_TYPE[item["type"]]
    if raw.get("scope") in SCOPES:
        item["scope"] = raw["scope"]
    else:
        item["scope"] = "local" if item["city"] else "national"
    links = raw.get("links") or {}
    item["links_json"] = json.dumps({k: safe_url(v) for k, v in links.items()
                                     if k in ("tickets", "listen", "support", "act") and safe_url(v)})
    for f in ("media_url", "source_url", "template_link"):
        item[f] = safe_url(item[f])
    item["event_start"] = when(raw.get("event_start"))
    item["expiry"] = when(raw.get("expiry") or raw.get("event_end") or raw.get("deadline"))
    if not item["expiry"]:
        if item["type"] == "show" and item["event_start"]:
            item["expiry"] = (datetime.fromisoformat(item["event_start"]) + timedelta(hours=4)).isoformat()
        elif item["type"] != "action":
            item["expiry"] = (datetime.now() + timedelta(days=14)).replace(microsecond=0).isoformat()
    item["beat"] = item["beat"] if item["beat"] in ("replay", "deep", "story") and item["type"] in ("story", "release", "venue news") else ""
    if item["beat"] == "replay":
        item["expiry"] = ""                       # a Replay is there to come back, so it never goes stale by itself
    if item["type"] == "show":
        key = "|".join(("show", (item["artist_ids"] or slugify(item["title"])).split(",")[0],
                        item["venue_id"], item["event_start"][:10]))
    else:
        key = "|".join((item["type"], item["source_url"] or slugify(item["title"]), item["city"]))
        if {"residents", "owners"} & set(_csv(item["audience"])):
            key += "|" + item["audience"]       # the General DISPATCH writes a town piece and an owners' piece from one source
    item["dedupe_key"] = hashlib.sha256(key.encode()).hexdigest()[:32]
    if not item["cluster_id"] and item["type"] == "show":
        item["cluster_id"] = item["dedupe_key"][:16]
    return item


def problem(item: dict) -> str:
    """Step 5 and the basics: why this card can't go straight in."""
    if not item["title"]:
        return "It has no title."
    if item["type"] == "show":
        if not item["event_start"]:
            return "The show has no date."
        if not item["venue_name"]:
            return "The show has no venue."
        if item["scope"] == "local" and not item["city"]:
            return "The show has no city."
    if item["type"] == "action" and not 0 < item["effort_minutes"] <= 30:
        return "An action needs a time between 1 and 30 minutes."
    if not item["rights_ok"]:
        return "Rights to the words or media aren't confirmed."
    return ""


def review_reason(item: dict, item_id: int, spot_every: int = 10) -> str:
    """Review levels. '' means it can publish on its own."""
    bad = problem(item)
    if bad:
        return bad
    if item["type"] == "show" and item["source"] in _AUTO_SOURCES:
        return ""
    if item["type"] in ("release", "venue news") and item["source"] != "research":
        return "Spot check: one in ten." if item_id % max(1, spot_every) == 0 else ""
    return "Full review before it can send."


def add_item(repo, raw: dict, source: str) -> tuple[int, str]:
    """Put one item in the pool. Returns (id, 'added' | 'merged' | 'unchanged')."""
    item = normalize(raw, source)
    old = one(repo, "SELECT * FROM pool_items WHERE dedupe_key = ?", (item["dedupe_key"],))
    if old:
        return _merge(repo, old, item)
    with repo_conn(repo) as conn:
        item["status"] = "review"
        cur = conn.execute(
            f"INSERT INTO pool_items ({', '.join(FIELDS)}) VALUES ({', '.join('?' * len(FIELDS))})",
            tuple(item[f] for f in FIELDS))
        item_id = cur.lastrowid
        reason = review_reason(item, item_id, int(get_settings(repo)["spot_check_every"]))
        conn.execute("UPDATE pool_items SET status = ?, review_reason = ? WHERE id = ?",
                     ("review" if reason else "approved", reason, item_id))
    return item_id, "added"


def _merge(repo, old: dict, new: dict) -> tuple[int, str]:
    """Same artist, venue and date: one card. The better source's facts win,
    and either source can fill a gap the other left."""
    better = new["trust"] >= old["trust"]
    changes = {}
    for f in FIELDS:
        if f in ("status", "review_reason", "dedupe_key", "core_pick", "featured", "paid_only", "cluster_id"):
            continue
        if f == "links_json":
            a, b = json.loads(old[f] or "{}"), json.loads(new[f] or "{}")
            merged = json.dumps({**a, **b} if better else {**b, **a})
        else:
            merged = (new[f] or old[f]) if better else (old[f] or new[f])
        if merged != old[f]:
            changes[f] = merged
    if not changes:
        return old["id"], "unchanged"
    # Text a person already approved is not replaced behind their back.
    if old["status"] in ("approved", "live") and old["type"] != "show":
        for f in ("title", "summary_short", "body"):
            changes.pop(f, None)
    if changes:
        update_item(repo, old["id"], changes)
    return old["id"], "merged"


def update_item(repo, item_id: int, changes: dict) -> None:
    changes = {k: v for k, v in changes.items() if k in FIELDS}
    if not changes:
        return
    sets = ", ".join(f"{k} = ?" for k in changes)
    with repo_conn(repo) as conn:
        conn.execute(f"UPDATE pool_items SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (*changes.values(), item_id))


def approve(repo, item_id: int) -> str:
    """Approve an item. Returns the reason it can't be, or ''."""
    item = one(repo, "SELECT * FROM pool_items WHERE id = ?", (item_id,))
    if not item:
        return "No such item."
    bad = problem(item)
    if not bad and item["review_reason"].startswith("Unverified:"):
        bad = "It still has claims that don't trace to its source. Edit or clear them first."
    if not bad and "[[" in item["body"]:
        bad = "The body still has outline prompts in [[double brackets]]. Replace or delete them first."
    if bad:
        return bad
    update_item(repo, item_id, {"status": "approved", "review_reason": ""})
    return ""


def hydrate(item: dict) -> dict:
    """The row plus the parsed fields the mixer and templates read."""
    return {**item, "artists": _csv(item["artist_ids"]), "genre_list": _csv(item["genres"]),
            "audience_list": _csv(item["audience"]), "links": json.loads(item["links_json"] or "{}")}


def live_items(repo, now: Optional[datetime] = None) -> list[dict]:
    today = (now or datetime.now(timezone.utc)).replace(tzinfo=None) - timedelta(days=1)
    return [hydrate(r) for r in rows(
        repo, "SELECT * FROM pool_items WHERE status IN ('approved', 'live') AND (expiry = '' OR expiry > ?)",
        (today.isoformat(),))]


def expire_old(repo, now: Optional[datetime] = None) -> None:
    """Evergreen stories leave the mixer too, but stay in the archive."""
    cutoff = ((now or datetime.now(timezone.utc)).replace(tzinfo=None) - timedelta(days=1)).isoformat()
    with repo_conn(repo) as conn:
        conn.execute("UPDATE pool_items SET status = 'expired' "
                     "WHERE status IN ('approved', 'live', 'review') AND expiry != '' AND expiry < ?", (cutoff,))


def remove_artist(repo, artist_id: str) -> int:
    """An artist who leaves takes every item with them, straight away."""
    gone = [r["id"] for r in rows(repo, "SELECT id, artist_ids FROM pool_items WHERE artist_ids LIKE ?",
                                  (f"%{artist_id}%",)) if artist_id in _csv(r["artist_ids"])]
    for item_id in gone:
        update_item(repo, item_id, {"status": "cancelled", "review_reason": "The artist left DISPATCH."})
    return len(gone)


# ---- venue calendars (iCal, which Google Calendar also provides) ----

def parse_ical(text: str, zone: str) -> list[dict]:
    """The events in an .ics file, in the venue's own time."""
    text = re.sub(r"\r?\n[ \t]", "", text)
    events, cur = [], None
    for line in text.splitlines():
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            if cur:
                events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            head, value = line.split(":", 1)
            name, *params = head.split(";")
            value = value.replace("\\n", "\n").replace("\\,", ",").replace("\\;", ";").strip()
            if name in ("DTSTART", "DTEND"):
                value = _ical_time(value, dict(p.split("=", 1) for p in params if "=" in p), zone)
            cur[name] = value
    return events


def _ical_time(value: str, params: dict, zone: str) -> str:
    m = re.fullmatch(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)(Z?))?", value)
    if not m:
        return ""
    y, mo, d, h, mi, s, utc = m.groups()
    if h is None:
        return datetime(int(y), int(mo), int(d), 20, 0).isoformat()    # all-day: assume evening
    t = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s))
    try:
        origin = timezone.utc if utc else ZoneInfo(params.get("TZID", zone).strip('"'))
    except Exception:
        origin = ZoneInfo(zone)
    return t.replace(tzinfo=origin).astimezone(ZoneInfo(zone)).replace(tzinfo=None).isoformat()


def import_ical(repo, text: str, *, venue: str, city: dict, now: Optional[datetime] = None) -> dict:
    """Load a venue's calendar. The same file twice changes nothing."""
    counts = {"added": 0, "merged": 0, "unchanged": 0, "cancelled": 0}
    now_local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(city["timezone"])).replace(tzinfo=None)
    for ev in parse_ical(text, city["timezone"]):
        if not ev.get("SUMMARY") or not ev.get("DTSTART") or ev["DTSTART"] < now_local.isoformat():
            continue
        raw = {"type": "show", "title": ev["SUMMARY"], "artists": [re.split(r"\s+(?:@|at)\s+", ev["SUMMARY"])[0]],
               "venue_name": venue, "city": city["slug"], "scope": "local", "event_start": ev["DTSTART"],
               "event_end": ev.get("DTEND", ""), "source_ref": ev.get("UID", ""), "rights_ok": 1,
               "source_url": ev.get("URL", ""), "links": {"tickets": ev.get("URL", "")}}
        item_id, what = add_item(repo, raw, "venue_feed")
        if ev.get("STATUS") == "CANCELLED":
            update_item(repo, item_id, {"status": "cancelled"})
            what = "cancelled"
        counts[what] += 1
    return counts


def sync_feeds(repo) -> list[str]:
    """Fetch every venue calendar in every open city. Returns any problems."""
    import httpx
    problems = []
    for city in rows(repo, "SELECT * FROM city_records WHERE state IN ('warm-up', 'live')"):
        for feed in json.loads(city["feeds_json"] or "[]"):
            try:
                r = httpx.get(feed["url"], timeout=20, follow_redirects=True)
                r.raise_for_status()
                if len(r.content) > 5_000_000 or "BEGIN:VCALENDAR" not in r.text[:2000]:
                    raise ValueError("that address doesn't return a calendar")
                import_ical(repo, r.text, venue=feed["venue"], city=city)
            except Exception as exc:
                problems.append(f"{city['name']}, {feed['venue']}: {exc}")
                logger.warning("Calendar feed failed: %s, %s: %s", city["slug"], feed["venue"], exc)
    return problems


# ---- the AI writer: drafts from the card alone ----

WRITER_SYSTEM = (
    "You write for TrueFans DISPATCH, a music newsletter centered on artists. Plain, warm, curious. "
    "Use ONLY facts in the card. Never add a date, price, name, number or quote that isn't there; leave "
    "a missing detail out. Write original sentences; don't follow the source's wording or structure. "
    "Quote at most one sentence, only word for word, and name the publication. Say what it means for "
    "artists. Fans 'support' or 'donate to' artists, never 'tip'. No hype words.")


def write_copy(repo, config, item_id: int) -> dict:
    """Draft title, 25-word summary and body from the card, then check every
    claim against the same card. Anything that doesn't trace blocks approval."""
    from weeklyamp.content import factcheck as fc
    from weeklyamp.content.generator import generate_draft

    item = one(repo, "SELECT * FROM pool_items WHERE id = ?", (item_id,))
    if not item:
        return {"ok": False, "error": "No such item."}
    card = "\n".join(f"{k}: {item[k]}" for k in (
        "type", "title", "artist_names", "venue_name", "city", "event_start", "price",
        "source_name", "source_url", "source_text") if item[k])
    from weeklyamp.network.cadence import BEATS
    beat = BEATS.get(item["beat"])
    shape = f"FORMAT: {beat.name}\n{beat.writer}\n\n" if beat else ""
    length = "as long as the format above asks, in short paragraphs" if beat else "150 to 400 words in short paragraphs"
    text, _model = generate_draft(
        f"CARD\n{card}\n\n{shape}Return JSON only: {{\"title\": \"...\", \"summary\": \"25 words at most\", "
        f"\"body\": \"{length}, only as long as the facts allow\"}}",
        config, max_tokens_override=2500, system_prompt=WRITER_SYSTEM)
    data = fc._parse_json(text)
    if not data or not data.get("title") or not data.get("summary"):
        return {"ok": False, "error": "The writer gave no usable copy. Try again."}
    words = str(data["summary"]).split()
    copy = {"title": str(data["title"])[:160], "summary_short": " ".join(words[:25]),
            "body": str(data.get("body", ""))[:8000]}
    sources = [fc.SourceDoc(item["title"], item["source_url"], card)]
    full = "\n\n".join(copy.values())
    claims = fc.rule_checks(full, sources) + fc.crosscheck(full, sources, config)
    bad = [c.claim for c in claims if c.blocking]
    # Whatever the checker says, a figure that isn't on the card is invented.
    known = set(re.findall(r"\d+", card.replace(",", "")))
    bad += [n for n in dict.fromkeys(re.findall(r"\d[\d,]*", full)) if not set(re.findall(r"\d+", n.replace(",", ""))) <= known]
    reason = ("Unverified: " + "; ".join(bad[:4])[:600]) if bad else "Full review before it can send."
    update_item(repo, item_id, {**copy, "status": "review", "review_reason": reason})
    return {"ok": True, "blocked": len(bad)}
