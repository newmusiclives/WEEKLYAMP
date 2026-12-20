"""What the paid tiers promise, plus the quiz-streak draw and readers' printed replies.

Front Row (flag ``paid_front_row``): presale codes, a monthly guest-list draw
and voice notes from featured artists. Industry Pro (flag ``paid_industry_pro``):
draw data by artist and city, and early access to the Who's Booking list. The
quiz-streak draw and printed replies ride on ``interactive_blocks``. With a flag
off, nothing here shows to anyone.

Draws are fair and can be checked: the winner is entrant number
``sha256(seed + ":" + entrant ids) mod entrants``, and the seed and the entrant
list are kept with the result.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from weeklyamp.core.feature_flags import FeatureFlag as F, enabled
from weeklyamp.network.editions import EDITIONS, one, repo_conn, rows, run

LIVE = ("active", "ending", "past due")         # a member keeps their perks until billing drops them
SETTINGS_KEY = "perk_settings"
PERK_DEFAULTS = {"pro_early_days": 7}
KINDS = {"guest_list": "Front Row guest-list draw", "quiz_streak": "Quiz streak draw"}
MAX_AUDIO = 1_000_000          # under the site's 1 MB limit on any request: a minute or two of a voice
MAX_AUDIO_LABEL = "1 MB"
AUDIO_TYPES = {"audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/ogg": "ogg", "audio/wav": "wav"}


def _now(now: Optional[datetime] = None) -> datetime:
    return now or datetime.now(timezone.utc)


def _stamp(now: Optional[datetime] = None) -> str:
    return _now(now).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _wall(now: Optional[datetime] = None) -> str:
    """Now, written the way pool dates are: wall-clock ISO, no zone."""
    return _now(now).replace(tzinfo=None, microsecond=0).isoformat()


def month_name(month: str) -> str:
    y, m = map(int, month.split("-"))
    return f"{date(y, m, 1):%B} {y}"


def last_month(today: Optional[date] = None) -> str:
    return ((today or date.today()).replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def next_magazine(today: Optional[date] = None) -> str:
    """The next Magazine after today."""
    today = today or date.today()
    ahead = (EDITIONS["magazine"].weekday - today.weekday()) % 7 or 7
    return (today + timedelta(days=ahead)).isoformat()


def get_perk_settings(repo) -> dict:
    try:
        saved = json.loads(repo.get_admin_setting(SETTINGS_KEY) or "{}")
    except (ValueError, TypeError):
        saved = {}
    return {**PERK_DEFAULTS, **{k: v for k, v in saved.items() if k in PERK_DEFAULTS}}


def save_perk_settings(repo, changes: dict) -> dict:
    merged = {**get_perk_settings(repo), **{k: v for k, v in changes.items() if k in PERK_DEFAULTS}}
    repo.set_admin_setting(SETTINGS_KEY, json.dumps(merged))
    return merged


# ---- who has what ----

def tiers_of(repo, subscriber_id: int) -> set[str]:
    if not subscriber_id:
        return set()
    return {r["tier"] for r in rows(repo, "SELECT tier, status FROM network_subscriptions WHERE subscriber_id = ?", (subscriber_id,))
            if r["status"] in LIVE}


def front_row(repo, subscriber_id: int) -> bool:
    return enabled(F.PAID_FRONT_ROW, repo=repo) and "front_row" in tiers_of(repo, subscriber_id)


def industry_pro(repo, subscriber_id: int) -> bool:
    return enabled(F.PAID_INDUSTRY_PRO, repo=repo) and "industry_pro" in tiers_of(repo, subscriber_id)


def hold_days(repo) -> int:
    """How long free readers wait for a new Who's Booking item. 0 with Industry Pro off."""
    if not enabled(F.PAID_INDUSTRY_PRO, repo=repo):
        return 0
    try:
        return max(0, min(30, int(get_perk_settings(repo)["pro_early_days"])))
    except (TypeError, ValueError):
        return PERK_DEFAULTS["pro_early_days"]


def mark_readers(repo, readers: list[dict]) -> None:
    """Give the mixer each reader's Who's Booking wait. Nothing changes with Industry Pro off."""
    days = hold_days(repo)
    if not days or not readers:
        return
    pro = {r["subscriber_id"] for r in rows(repo, "SELECT subscriber_id, status FROM network_subscriptions WHERE tier = 'industry_pro'")
           if r["status"] in LIVE}
    for r in readers:
        r["industry_pro"] = r["id"] in pro
        r["pro_hold_days"] = 0 if r["industry_pro"] else days


def held(item: dict, cutoff: str) -> bool:
    """True if a Who's Booking item is newer than ``cutoff`` (UTC, 'YYYY-MM-DD HH:MM:SS')."""
    return item.get("type") == "opportunity" and str(item.get("created_at") or "")[:19].replace("T", " ") > cutoff


# ---- presale codes ----

def add_code(repo, *, code: str, show_title: str = "", ends_at: str = "", starts_at: str = "", item_id: int = 0,
             artist_ref: str = "", venue_ref: str = "", city: str = "", note: str = "", link: str = "",
             added_by: str = "staff") -> tuple[int, str]:
    """Add a presale code. Returns (id, what's wrong)."""
    from weeklyamp.network import pool
    code = " ".join(str(code or "").split())[:40]
    if not code:
        return 0, "It needs the code."
    if item_id:
        show = one(repo, "SELECT * FROM pool_items WHERE id = ? AND type = 'show'", (item_id,))
        if not show:
            return 0, "That show isn't in the pool."
        show_title = show_title or show["title"]
        artist_ref, venue_ref, city = artist_ref or show["artist_ids"].split(",")[0], venue_ref or show["venue_id"], city or show["city"]
        ends_at = ends_at or show["event_start"]
        link = link or json.loads(show["links_json"] or "{}").get("tickets", "")
    show_title = " ".join(str(show_title or "").split())[:160]
    ends, starts = pool.when(ends_at), pool.when(starts_at)
    if not show_title:
        return 0, "Say which show it's for."
    if not ends:
        return 0, "Give the date the presale ends."
    if starts and starts >= ends:
        return 0, "The presale has to start before it ends."
    new = run(repo, "INSERT INTO presale_codes (code, show_title, item_id, artist_ref, venue_ref, city, note, link, starts_at, ends_at, added_by) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
              (code, show_title, int(item_id or 0), pool.slugify(artist_ref), pool.slugify(venue_ref), pool.slugify(city),
               " ".join(str(note or "").split())[:200], pool.safe_url(link), starts, ends, added_by[:80]))
    return int(new or 0), ""


def current_codes(repo, *, city: str = "", follows: Optional[dict] = None, now: Optional[datetime] = None,
                  limit: int = 6, mine: str = "") -> list[dict]:
    """Codes open now, for the reader's city or anywhere, the artists and venues they follow first.
    ``mine`` ('artist:ref' or 'venue:ref') lists one owner's codes, open or not, and nothing else."""
    if mine:
        kind, _, ref = mine.partition(":")
        col = "artist_ref" if kind == "artist" else "venue_ref"
        return rows(repo, f"SELECT * FROM presale_codes WHERE {col} = ? ORDER BY ends_at DESC, id DESC LIMIT 40", (ref,))
    at = _wall(now)
    found = rows(repo, "SELECT * FROM presale_codes WHERE active = 1 AND ends_at > ? AND (starts_at = '' OR starts_at <= ?) "
                       "ORDER BY ends_at, id", (at, at))
    follows = follows or {}
    liked = lambda c: (c["artist_ref"] in follows.get("artist", set())) or (c["venue_ref"] in follows.get("venue", set()))   # noqa: E731
    # A show in another city is no use to a reader, unless they follow the artist or the room.
    found = [c for c in found if not c["city"] or c["city"] == city or liked(c)]
    return sorted(found, key=lambda c: (not liked(c), c["ends_at"]))[:limit]


def all_codes(repo) -> list[dict]:
    return rows(repo, "SELECT * FROM presale_codes ORDER BY active DESC, ends_at DESC, id DESC LIMIT 100")


def switch_code(repo, code_id: int, active: bool, owner: str = "") -> None:
    """Switch a code on or off. An owner can only touch their own."""
    if owner:
        kind, _, ref = owner.partition(":")
        col = "artist_ref" if kind == "artist" else "venue_ref"
        run(repo, f"UPDATE presale_codes SET active = ? WHERE id = ? AND {col} = ?", (int(active), code_id, ref))
    else:
        run(repo, "UPDATE presale_codes SET active = ? WHERE id = ?", (int(active), code_id))


# ---- draws ----

def pick(seed: str, entrants: list[int]) -> int:
    """The winning position. Anyone with the seed and the list gets the same answer."""
    digest = hashlib.sha256(f"{seed}:{','.join(map(str, entrants))}".encode()).hexdigest()
    return int(digest, 16) % len(entrants)


def front_row_entrants(repo) -> list[int]:
    return sorted({r["subscriber_id"] for r in rows(
        repo, "SELECT n.subscriber_id, n.status FROM network_subscriptions n JOIN subscribers s ON s.id = n.subscriber_id "
              "WHERE n.tier = 'front_row' AND s.status = 'active'") if r["status"] in LIVE})


def streak_entrants(repo, month: str) -> list[int]:
    from weeklyamp.network import reports
    active = {r["id"] for r in rows(repo, "SELECT id FROM subscribers WHERE status = 'active'")}
    return sorted(r["id"] for r in reports.streaks(repo, month) if r["id"] in active)


def run_draw(repo, kind: str, month: str, prize: str, *, item_id: int = 0, drawn_by: str = "",
             today: Optional[date] = None) -> tuple[Optional[dict], str]:
    """Draw one winner for a month. Returns (the draw, what's wrong)."""
    today = today or date.today()
    if kind not in KINDS or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month or ""):
        return None, "Pick a month."
    prize = " ".join(str(prize or "").split())[:200]
    if not prize:
        return None, "Say what the prize is: the show, the date and how many spots."
    if kind == "quiz_streak" and month >= today.strftime("%Y-%m"):
        return None, "Draw a month's quiz streaks once the month is over."
    if kind == "guest_list" and month > today.strftime("%Y-%m"):
        return None, "That month hasn't started."
    before = rows(repo, "SELECT * FROM perk_draws WHERE kind = ? AND month = ? ORDER BY draw_round", (kind, month))
    if any(d["status"] in ("drawn", "notified", "claimed") for d in before):
        return None, "This month's draw is done. Draw again only if the winner hasn't replied."
    entrants = front_row_entrants(repo) if kind == "guest_list" else streak_entrants(repo, month)
    won = {d["winner_id"] for d in before}
    entrants = [e for e in entrants if e not in won]
    if not entrants:
        return None, "Nobody is eligible for this draw yet." if not won else "Everyone eligible has already been drawn."
    seed = secrets.token_hex(16)
    winner = entrants[pick(seed, entrants)]
    new = run(repo, "INSERT INTO perk_draws (kind, month, draw_round, prize, item_id, seed, entrants, entrant_count, winner_id, status, "
                    "claim_token, print_on, drawn_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'drawn', ?, ?, ?, ?)",
              (kind, month, len(before) + 1, prize, int(item_id or 0), seed, ",".join(map(str, entrants)), len(entrants), winner,
               secrets.token_urlsafe(18), next_magazine(today) if kind == "quiz_streak" else "", drawn_by[:80], _stamp()))
    return get_draw(repo, int(new or 0)), ""


def redraw(repo, draw_id: int, drawn_by: str = "", today: Optional[date] = None) -> tuple[Optional[dict], str]:
    """The winner didn't reply: close their draw and pick again from everyone else."""
    d = get_draw(repo, draw_id)
    if not d:
        return None, "No such draw."
    if d["status"] == "claimed":
        return None, "The winner has claimed it."
    if d["status"] not in ("drawn", "notified"):
        return None, "That draw is already closed."
    run(repo, "UPDATE perk_draws SET status = 'no reply' WHERE id = ?", (draw_id,))
    new, bad = run_draw(repo, d["kind"], d["month"], d["prize"], item_id=d["item_id"], drawn_by=drawn_by, today=today)
    if bad:
        run(repo, "UPDATE perk_draws SET status = ? WHERE id = ?", (d["status"], draw_id))
        return None, bad
    if d["print_on"]:
        run(repo, "UPDATE perk_draws SET print_on = ? WHERE id = ?", (d["print_on"], new["id"]))
        new["print_on"] = d["print_on"]
    return new, ""


def check(d: dict) -> bool:
    """Work the draw out again from its seed and list."""
    entrants = [int(x) for x in d["entrants"].split(",") if x]
    return bool(entrants) and entrants[pick(d["seed"], entrants)] == d["winner_id"]


def get_draw(repo, draw_id: int) -> Optional[dict]:
    return one(repo, "SELECT d.*, s.email AS winner_email, s.first_name AS winner_name FROM perk_draws d "
                     "LEFT JOIN subscribers s ON s.id = d.winner_id WHERE d.id = ?", (draw_id,))


def draws(repo, kind: str, limit: int = 24) -> list[dict]:
    found = rows(repo, "SELECT d.*, s.email AS winner_email, s.first_name AS winner_name FROM perk_draws d "
                       "LEFT JOIN subscribers s ON s.id = d.winner_id WHERE d.kind = ? ORDER BY d.month DESC, d.draw_round DESC LIMIT ?",
                 (kind, limit))
    for d in found:
        d["fair"] = check(d)
    return found


def notify(repo, config, draw_id: int, adapter=None) -> str:
    """Email the winner a claim link. Returns what went wrong, or ''."""
    from weeklyamp.network import sending
    d = get_draw(repo, draw_id)
    if not d or d["status"] not in ("drawn", "notified"):
        return "That draw is closed."
    reader = one(repo, "SELECT id, email, first_name, unsubscribe_token, ghl_contact_id FROM subscribers WHERE id = ?", (d["winner_id"],))
    if not reader:
        return "The winner's record is gone. Draw again."
    if adapter is None:
        missing = sending.adapter_missing(config, repo)
        if missing:
            return f"Email isn't set up ({', '.join(missing)}). Write to {reader['email']} yourself, then mark it notified."
        adapter = sending.get_adapter(repo, config)
    site = config.site_domain.rstrip("/")
    why = (f"Your name came up in the Front Row guest-list draw for {month_name(d['month'])}." if d["kind"] == "guest_list" else
           f"You answered every quiz in {month_name(d['month'])}, and your name came up in the draw.")
    msg = sending._plain(config, reader, "You won the DISPATCH draw",
                         f"{why}\n\nThe prize: {d['prize']}\n\nTap the button within seven days to claim it, and we'll write with the details. "
                         "If we don't hear from you, we'll draw again.",
                         ("Claim it", f"{site}/d/claim/{d['claim_token']}"))
    try:
        adapter.send(reader, msg, f"{site}/unsubscribe?token={reader['unsubscribe_token']}")
    except Exception as exc:
        return f"The email didn't send: {exc}"
    run(repo, "UPDATE perk_draws SET status = 'notified', notified_at = ? WHERE id = ?", (_stamp(), draw_id))
    return ""


def mark(repo, draw_id: int, status: str) -> None:
    if status == "notified":
        run(repo, "UPDATE perk_draws SET status = 'notified', notified_at = ? WHERE id = ? AND status = 'drawn'", (_stamp(), draw_id))
    elif status == "claimed":
        run(repo, "UPDATE perk_draws SET status = 'claimed', claimed_at = ? WHERE id = ? AND status IN ('drawn', 'notified')", (_stamp(), draw_id))


def set_print_on(repo, draw_id: int, day: str) -> bool:
    try:
        date.fromisoformat(day)
    except ValueError:
        return False
    run(repo, "UPDATE perk_draws SET print_on = ? WHERE id = ?", (day, draw_id))
    return True


def by_claim_token(repo, token: str) -> Optional[dict]:
    if not token or len(token) < 16:
        return None
    return one(repo, "SELECT * FROM perk_draws WHERE claim_token = ?", (token,))


def streak_names(repo, issue_date: str) -> Optional[dict]:
    """The quiz-streak names a Magazine prints, if a draw is set to run in it."""
    d = one(repo, "SELECT * FROM perk_draws WHERE kind = 'quiz_streak' AND print_on = ? AND status != 'void' "
                  "ORDER BY id DESC LIMIT 1", (issue_date,))
    if not d:
        return None
    ids = [int(x) for x in d["entrants"].split(",") if x]
    for w in rows(repo, "SELECT winner_id FROM perk_draws WHERE kind = 'quiz_streak' AND month = ?", (d["month"],)):
        if w["winner_id"] not in ids:
            ids.append(w["winner_id"])             # earlier winners were taken off the later list; they still qualified
    names, found = [], {}
    if ids:
        found = {r["id"]: (r["first_name"] or "").strip() for r in rows(
            repo, f"SELECT id, first_name FROM subscribers WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))}
        names = sorted({found.get(i, "").split(" ")[0] for i in ids} - {""})
    return {"month": month_name(d["month"]), "names": names, "count": len(ids), "others": len(ids) - sum(1 for i in ids if found.get(i))}


# ---- voice notes ----

def sniff(data: bytes) -> str:
    """The audio type, read from the file itself. Anything else is refused."""
    head = data[:16]
    if head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if head[4:8] == b"ftyp":
        return "audio/mp4"
    if head[:4] == b"OggS":
        return "audio/ogg"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    return ""


def add_voice_note(repo, *, artist_name: str, title: str, data: bytes, added_by: str, artist_ref: str = "",
                   live: bool = False) -> tuple[int, str]:
    from weeklyamp.network import pool
    artist_name, title = " ".join(str(artist_name or "").split())[:120], " ".join(str(title or "").split())[:160]
    if not artist_name or not title:
        return 0, "It needs the artist's name and a title."
    if not data:
        return 0, "Choose an audio file."
    if len(data) > MAX_AUDIO:
        return 0, f"That file is over {MAX_AUDIO_LABEL}. Keep voice notes to a minute or two."
    mime = sniff(data)
    if not mime:
        return 0, "That isn't an audio file we can play. Use MP3, M4A, OGG or WAV."
    new = run(repo, "INSERT INTO voice_notes (artist_ref, artist_name, title, mime, size_bytes, audio, status, added_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
              (pool.slugify(artist_ref or artist_name), artist_name, title, mime, len(data), data, "live" if live else "review", added_by[:80]))
    return int(new or 0), ""


_NOTE_COLS = "id, artist_ref, artist_name, title, mime, size_bytes, status, added_by, created_at"


def voice_notes(repo, artist_ref: str = "", limit: int = 60) -> list[dict]:
    if artist_ref:
        return rows(repo, f"SELECT {_NOTE_COLS} FROM voice_notes WHERE artist_ref = ? ORDER BY id DESC LIMIT ?", (artist_ref, limit))
    return rows(repo, f"SELECT {_NOTE_COLS} FROM voice_notes ORDER BY CASE WHEN status = 'review' THEN 0 ELSE 1 END, id DESC LIMIT ?", (limit,))


def live_voice_notes(repo, *, prefer: set[str] = frozenset(), days: int = 21, limit: int = 2, now: Optional[datetime] = None) -> list[dict]:
    """Recent notes from featured artists; the artists in this send or followed first."""
    found = rows(repo, f"SELECT {_NOTE_COLS} FROM voice_notes WHERE status = 'live' AND created_at > ? ORDER BY id DESC LIMIT 30",
                 (_stamp(_now(now) - timedelta(days=days)),))
    return sorted(found, key=lambda n: n["artist_ref"] not in prefer)[:limit]


def voice_note(repo, note_id: int) -> Optional[dict]:
    return one(repo, f"SELECT {_NOTE_COLS} FROM voice_notes WHERE id = ?", (note_id,))


def voice_audio(repo, note_id: int) -> Optional[tuple[str, bytes]]:
    r = one(repo, "SELECT mime, audio FROM voice_notes WHERE id = ?", (note_id,))
    return (r["mime"], bytes(r["audio"] or b"")) if r else None


def set_voice_status(repo, note_id: int, status: str, owner_ref: str = "") -> None:
    if status not in ("live", "hidden", "review"):
        return
    if owner_ref:
        run(repo, "UPDATE voice_notes SET status = 'hidden' WHERE id = ? AND artist_ref = ?", (note_id, owner_ref))
    else:
        run(repo, "UPDATE voice_notes SET status = ? WHERE id = ?", (status, note_id))


# ---- Industry Pro ----

DRAW_NOTE = ("DISPATCH has no ticket sales or attendance figures yet. Until venues or ticketing partners share them, "
             "these are the things DISPATCH counts itself: shows listed, readers who follow the artist, and readers who clicked for tickets.")


def draw_data(repo, *, days: int = 90, now: Optional[datetime] = None) -> dict:
    """What DISPATCH can count about each artist's draw, by artist and city. Real counts only."""
    now = _now(now)
    since_wall = (now - timedelta(days=days)).replace(tzinfo=None, microsecond=0).isoformat()
    names: dict[str, str] = {}
    table: dict[tuple[str, str], dict] = {}

    def cell(artist: str, city: str) -> dict:
        return table.setdefault((artist, city), {"artist": artist, "city": city, "shows": 0, "upcoming": 0, "clicks": 0, "followers": 0})

    def each_artist(r):
        ids = [a.strip() for a in (r["artist_ids"] or "").split(",") if a.strip()]
        labels = [n.strip() for n in (r["artist_names"] or "").split(",")]
        for n, a in enumerate(ids):
            if n < len(labels) and labels[n]:
                names.setdefault(a, labels[n])
            yield a

    at = _wall(now)
    for r in rows(repo, "SELECT artist_ids, artist_names, city, event_start FROM pool_items WHERE type = 'show' "
                        "AND status IN ('approved', 'live', 'expired') AND event_start >= ?", (since_wall,)):
        for a in each_artist(r):
            c = cell(a, r["city"] or "")
            c["shows"] += 1
            c["upcoming"] += r["event_start"] > at
    for r in rows(repo, "SELECT i.artist_ids, i.artist_names, i.city FROM network_events e JOIN pool_items i ON i.id = e.item_id "
                        "WHERE e.event = 'clicked' AND e.value = 'tickets' AND e.created_at > ?", (_stamp(now - timedelta(days=days)),)):
        for a in each_artist(r):
            cell(a, r["city"] or "")["clicks"] += 1
    for r in rows(repo, "SELECT f.ref, p.city FROM reader_follows f JOIN subscribers s ON s.id = f.subscriber_id AND s.status = 'active' "
                        "LEFT JOIN reader_profiles p ON p.subscriber_id = f.subscriber_id WHERE f.kind = 'artist'"):
        if r["ref"] in names or any(k[0] == r["ref"] for k in table):
            cell(r["ref"], r["city"] or "")["followers"] += 1
    city_names = {c["slug"]: c["name"] for c in rows(repo, "SELECT slug, name FROM city_records")}
    out = []
    for (a, city), c in table.items():
        if c["shows"] or c["clicks"] or c["followers"]:
            out.append({**c, "name": names.get(a, a.replace("-", " ").title()),
                        "city_name": city_names.get(city, city.replace("-", " ").title()) if city else "No city"})
    out.sort(key=lambda c: (-c["clicks"], -c["followers"], -c["shows"], c["name"]))
    by_city: dict[str, dict] = {}
    for c in out:
        t = by_city.setdefault(c["city_name"], {"city_name": c["city_name"], "shows": 0, "upcoming": 0, "clicks": 0, "artists": 0})
        t["shows"] += c["shows"]
        t["upcoming"] += c["upcoming"]
        t["clicks"] += c["clicks"]
        t["artists"] += 1
    return {"rows": out[:200], "cities": sorted(by_city.values(), key=lambda t: (-t["clicks"], -t["shows"], t["city_name"])),
            "days": days, "note": DRAW_NOTE}


def booking_list(repo, *, pro: bool, now: Optional[datetime] = None) -> tuple[list[dict], int]:
    """The Who's Booking list. Free readers see an item once Industry Pro has had it for a while.
    Returns (items, how many are still held back for this reader)."""
    from weeklyamp.network import pool
    now = _now(now)
    found = [pool.hydrate(r) for r in rows(
        repo, "SELECT * FROM pool_items WHERE type = 'opportunity' AND status IN ('approved', 'live') AND (expiry = '' OR expiry > ?) "
              "ORDER BY created_at DESC, id DESC LIMIT 100", (_wall(now - timedelta(days=1)),))]
    days = hold_days(repo)
    if pro or not days:
        return found, 0
    cutoff = _stamp(now - timedelta(days=days))
    ready = [i for i in found if not held(i, cutoff)]
    return ready, len(found) - len(ready)


def free_from(item: dict, days: int) -> str:
    made = str(item.get("created_at") or "")[:19].replace("T", " ")
    try:
        return (datetime.fromisoformat(made) + timedelta(days=days)).date().isoformat()
    except ValueError:
        return ""


# ---- readers' replies to the open question ----

def open_questions(repo) -> list[dict]:
    return rows(repo, "SELECT id, question_text, status, edition_slug FROM trivia_polls WHERE question_type = 'poll' "
                      "AND (options_json = '[]' OR options_json = '') ORDER BY id DESC LIMIT 20")


def add_reply(repo, question_id: int, reply: str, *, first_name: str = "", place: str = "", email: str = "") -> tuple[int, str]:
    reply = str(reply or "").strip()[:2000]
    if not reply:
        return 0, "Paste in the reply."
    if not one(repo, "SELECT id FROM trivia_polls WHERE id = ?", (question_id,)):
        return 0, "Pick the question it answers."
    sub = one(repo, "SELECT id, first_name FROM subscribers WHERE email = ?", (str(email or "").strip().lower(),)) if email else None
    first = " ".join(str(first_name or (sub["first_name"] if sub else "") or "").split())[:40]
    new = run(repo, "INSERT INTO reader_replies (question_id, subscriber_id, first_name, place, reply, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
              (question_id, sub["id"] if sub else 0, first, " ".join(str(place or "").split())[:60], reply, _stamp(), _stamp()))
    return int(new or 0), ""


def pick_reply(repo, reply_id: int, permission_note: str, print_on: str = "", today: Optional[date] = None) -> str:
    """Feature a reply in a Magazine. Only with the reader's say-so, written down."""
    note = " ".join(str(permission_note or "").split())[:200]
    if not note:
        return "Write down how the reader said yes, for example: replied yes by email on 20 December."
    day = print_on or next_magazine(today)
    try:
        if date.fromisoformat(day).weekday() != EDITIONS["magazine"].weekday:
            return f"The Magazine goes out on {EDITIONS['magazine'].day_name}s. Pick one."
    except ValueError:
        return "Pick a date."
    run(repo, "UPDATE reader_replies SET permission = 1, permission_note = ?, status = 'picked', print_on = ?, updated_at = ? WHERE id = ?",
        (note, day, _stamp(), reply_id))
    return ""


def drop_reply(repo, reply_id: int) -> None:
    run(repo, "UPDATE reader_replies SET status = 'not used', print_on = '', updated_at = ? WHERE id = ?", (_stamp(), reply_id))


def replies(repo, limit: int = 80) -> list[dict]:
    return rows(repo, "SELECT r.*, q.question_text FROM reader_replies r LEFT JOIN trivia_polls q ON q.id = r.question_id "
                      "ORDER BY CASE WHEN r.status = 'new' THEN 0 WHEN r.status = 'picked' THEN 1 ELSE 2 END, r.id DESC LIMIT ?", (limit,))


def replies_for(repo, issue_date: str) -> list[dict]:
    """Replies to print in the Magazine of that date. Never one without permission."""
    return rows(repo, "SELECT r.*, q.question_text FROM reader_replies r LEFT JOIN trivia_polls q ON q.id = r.question_id "
                      "WHERE r.status = 'picked' AND r.permission = 1 AND r.print_on = ? ORDER BY r.id LIMIT 5", (issue_date,))


# ---- what one send carries ----

def for_send(repo, send, reader: dict, flags: dict, *, site: str, now: Optional[datetime] = None) -> dict:
    """The perks a send carries. Empty unless the reader has the tier and its flag is on."""
    out: dict = {"codes": [], "voice": [], "front_row": False, "pro": False, "replies": [], "streak": None}
    personal = reader.get("unsubscribe_token") or ""
    now = now or send.when                      # what's open when the email goes out
    if flags.get(F.INTERACTIVE_BLOCKS):
        for slot, _ in send.parts:
            if slot.edition == "magazine" and ":" in slot.key:
                day = slot.key.split(":", 1)[1]
                out["replies"], out["streak"] = replies_for(repo, day), streak_names(repo, day)
                break
    if not reader.get("id") or not personal:
        return out
    if flags.get(F.PAID_FRONT_ROW) and reader.get("paid"):
        in_send = {a for p in send.picks() for a in p.item.get("artists", [])}
        out["front_row"] = True
        out["codes"] = current_codes(repo, city=reader.get("city", ""), follows=reader.get("follows"), now=now, limit=4)
        out["voice"] = [{**n, "url": f"{site}/d/me/{personal}/voice/{n['id']}"} for n in
                        live_voice_notes(repo, prefer=in_send | set(reader.get("follows", {}).get("artist", set())), now=now)]
    if flags.get(F.PAID_INDUSTRY_PRO) and any(slot.edition == "industry" for slot, _ in send.parts):
        if reader.get("industry_pro") or "industry_pro" in tiers_of(repo, reader["id"]):
            out["pro"] = {"draw": f"{site}/d/me/{personal}/draw", "booking": f"{site}/d/me/{personal}/booking"}
    return out
