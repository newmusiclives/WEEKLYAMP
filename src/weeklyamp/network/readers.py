"""Reader profiles: what each person follows, agreed to, opened and clicked."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from weeklyamp.network.editions import ensure_editions, EDITIONS, get_settings, one, repo_conn, rows

FOLLOWS = ("artist", "venue", "genre")


def log_event(repo, event: str, *, subscriber_id: int = 0, send_id: int = 0, item_id: int = 0, block_id: int = 0,
              placement_id: int = 0, edition: str = "", city: str = "", value: str = "",
              now: Optional[datetime] = None) -> None:
    with repo_conn(repo) as conn:
        conn.execute(
            "INSERT INTO network_events (event, subscriber_id, send_id, item_id, block_id, placement_id, edition, city, "
            "value, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (event, subscriber_id, send_id, item_id, block_id, placement_id, edition, city, value[:500], stamp(now)))


def stamp(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def follow(repo, subscriber_id: int, kind: str, ref: str, source: str = "reader") -> None:
    ref = ref.strip().lower()[:120]
    if kind in FOLLOWS and ref:
        with repo_conn(repo) as conn:
            conn.execute("INSERT INTO reader_follows (subscriber_id, kind, ref, source) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT(subscriber_id, kind, ref) DO NOTHING", (subscriber_id, kind, ref, source))


def unfollow(repo, subscriber_id: int, kind: str, ref: str) -> None:
    with repo_conn(repo) as conn:
        conn.execute("DELETE FROM reader_follows WHERE subscriber_id = ? AND kind = ? AND ref = ?",
                     (subscriber_id, kind, ref.strip().lower()))


def consent(repo, subscriber_id: int, lists: list[str], source: str) -> None:
    """The date, list and form for every opt-in, kept even after it ends."""
    with repo_conn(repo) as conn:
        have = {dict(r)["list"] for r in conn.execute(
            "SELECT list FROM reader_consents WHERE subscriber_id = ? AND revoked_at IS NULL", (subscriber_id,)).fetchall()}
        for name in lists:
            if name not in have:
                conn.execute("INSERT INTO reader_consents (subscriber_id, list, source) VALUES (?, ?, ?)",
                             (subscriber_id, name, source[:120]))


def revoke(repo, subscriber_id: int, lists: Optional[list[str]] = None) -> None:
    with repo_conn(repo) as conn:
        for name in lists if lists is not None else [""]:
            conn.execute("UPDATE reader_consents SET revoked_at = CURRENT_TIMESTAMP "
                         "WHERE subscriber_id = ? AND revoked_at IS NULL" + (" AND list = ?" if name else ""),
                         (subscriber_id, name) if name else (subscriber_id,))


def save_profile(repo, subscriber_id: int, **changes) -> None:
    allowed = {"city", "home_edition", "quiet_days", "less_like", "signup_source", "source_ref", "last_open",
               "last_click", "winback_at", "upgrade_line_month", "weekly_cap", "paid_tier", "engagement_state",
               "breaking_alerts", "unopened_streak", "referred_by", "venue_name"}
    changes = {k: v for k, v in changes.items() if k in allowed}
    with repo_conn(repo) as conn:
        conn.execute("INSERT INTO reader_profiles (subscriber_id) VALUES (?) ON CONFLICT(subscriber_id) DO NOTHING",
                     (subscriber_id,))
        if changes:
            conn.execute(f"UPDATE reader_profiles SET {', '.join(k + ' = ?' for k in changes)} WHERE subscriber_id = ?",
                         (*changes.values(), subscriber_id))


def sign_up(repo, *, email: str, first_name: str = "", city: str = "", home: str = "magazine",
            genres: Optional[list[str]] = None, source: str = "website", source_ref: str = "",
            zone: str = "", referred_by: int = 0, letter: str = "", with_dispatch: bool = True) -> tuple[int, bool]:
    """Add a reader, or add to what an existing one gets. Returns (id, is new).

    Every sign-up includes the Magazine; the home edition is the one that
    always keeps its slot. Someone joining through an artist or venue follows
    them. ``letter`` adds that owner's letter; with ``with_dispatch`` off, the
    letter is all they asked for and all they get.
    """
    import secrets
    from weeklyamp.content.daily_action import set_timezone
    known = one(repo, "SELECT s.id, s.status, p.subscriber_id AS has FROM subscribers s "
                      "LEFT JOIN reader_profiles p ON p.subscriber_id = s.id WHERE s.email = ?", (email,))
    ensure_editions(repo)
    home = home if home in EDITIONS else "magazine"
    # A music reader always gets the Magazine; a General DISPATCH reader gets just the edition they chose.
    start = ["magazine", home] if EDITIONS[home].brand == "music" else [home]
    editions = list(dict.fromkeys(start)) if with_dispatch else []
    sub_id = repo.subscribe_to_editions(email=email, edition_slugs=editions, first_name=first_name,
                                        source_channel=source)
    if known and known["has"]:
        save_profile(repo, sub_id, **({"home_edition": home} if with_dispatch else {}), **({"city": city} if city else {}))
    else:
        save_profile(repo, sub_id, city=city, home_edition=home if with_dispatch else "", signup_source=source[:60],
                     source_ref=source_ref[:120], referred_by=referred_by,
                     weekly_cap=int(get_settings(repo)["default_cap"]))
    record = one(repo, "SELECT timezone FROM city_records WHERE slug = ?", (city,))
    set_timezone(repo, sub_id, record["timezone"] if record else zone)
    with repo_conn(repo) as conn:       # keep an existing link token: old emails still use it
        conn.execute("UPDATE subscribers SET unsubscribe_token = ? WHERE id = ? AND COALESCE(unsubscribe_token, '') = ''",
                     (secrets.token_urlsafe(32), sub_id))
    consent(repo, sub_id, editions + ([letter] if letter else []), f"{source}:{source_ref}" if source_ref else source)
    for g in genres or []:
        follow(repo, sub_id, "genre", g)
    if source in ("artist", "venue") and source_ref:
        follow(repo, sub_id, source, source_ref, source="sign-up")
    new = not known or known["status"] != "active"
    if new:
        log_event(repo, "signed up", subscriber_id=sub_id, city=city, edition=home,
                  value=f"{source}:{source_ref}" if source_ref else source)
    return sub_id, new


def set_editions(repo, subscriber_id: int, wanted: list[str], source: str = "preferences", among=None) -> None:
    """Replace which network editions a reader gets, out of `among` (every edition when not given).
    Anything else they get stays."""
    ensure_editions(repo)
    among = list(among) if among is not None else list(EDITIONS)
    wanted = [w for w in wanted if w in among]
    with repo_conn(repo) as conn:
        ids = {r["slug"]: r["id"] for r in map(dict, conn.execute("SELECT id, slug FROM newsletter_editions").fetchall())}
        for slug in among:
            if slug in wanted and slug in ids:
                conn.execute("INSERT INTO subscriber_editions (subscriber_id, edition_id) VALUES (?, ?) "
                             "ON CONFLICT(subscriber_id, edition_id) DO NOTHING", (subscriber_id, ids[slug]))
            elif slug in ids:
                conn.execute("DELETE FROM subscriber_editions WHERE subscriber_id = ? AND edition_id = ?", (subscriber_id, ids[slug]))
    consent(repo, subscriber_id, wanted, source)
    revoke(repo, subscriber_id, [s for s in among if s not in wanted])


def blank_reader(**over) -> dict:
    """A reader with no history: the archive, previews and samples use one."""
    return {"id": 0, "email": "", "first_name": "", "unsubscribe_token": "", "ghl_contact_id": "", "tz": ZoneInfo("America/New_York"),
            "city": "", "city_live": False, "home_edition": "magazine", "paid": False, "weekly_cap": 7, "quiet_days": set(),
            "less_like": set(), "engagement_state": "active", "follows": {k: set() for k in FOLLOWS}, "affinity": set(),
            "seen": set(), "teased": set(), "editions": ["magazine"], "consents": set(), "sends_this_week": 0,
            "last_sent": None, "sent_slots": set(), "upgrade_line_month": "", "venue_name": "", **over}


def by_token(repo, token: str) -> Optional[dict]:
    """The reader a personal link belongs to."""
    if not token or len(token) < 16:
        return None
    return one(repo, "SELECT s.*, p.city, p.home_edition, p.quiet_days, p.weekly_cap, p.paid_tier, p.less_like, p.signup_source, p.venue_name "
                     "FROM subscribers s LEFT JOIN reader_profiles p ON p.subscriber_id = s.id WHERE s.unsubscribe_token = ?", (token,))


def left(repo, token: str, event: str = "unsubscribed") -> None:
    """Close the consent record when someone unsubscribes."""
    r = by_token(repo, token)
    if r:
        revoke(repo, r["id"])
        log_event(repo, event, subscriber_id=r["id"], city=r["city"] or "")


def week_start(local_now: datetime) -> datetime:
    """Monday midnight in the reader's own time: when the weekly cap resets."""
    return (local_now - timedelta(days=local_now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


def load_readers(repo, now: datetime, only: Optional[int] = None) -> list[dict]:
    """Every active reader, ready for the mixer."""
    where, params = ("AND s.id = ?", (only,)) if only else ("", ())
    base = rows(repo, f"""SELECT s.id, s.email, s.first_name, s.unsubscribe_token, s.ghl_contact_id, s.subscribed_at,
                                 pr.timezone, p.city, p.home_edition, p.quiet_days, p.less_like, p.weekly_cap, p.paid_tier,
                                 p.engagement_state, p.upgrade_line_month, p.signup_source, p.venue_name
                          FROM subscribers s
                          LEFT JOIN reader_profiles p ON p.subscriber_id = s.id
                          LEFT JOIN subscriber_preferences pr ON pr.subscriber_id = s.id
                          WHERE s.status = 'active' {where}""", params)
    if not base:
        return []
    live = {c["slug"] for c in rows(repo, "SELECT slug FROM city_records WHERE state = 'live'")}
    by_id: dict[int, dict] = {}
    for r in base:
        try:
            tz = ZoneInfo(r["timezone"] or "America/New_York")
        except Exception:
            tz = ZoneInfo("America/New_York")
        state = r["engagement_state"] or "active"
        by_id[r["id"]] = {
            **r, "tz": tz, "city": r["city"] or "", "city_live": (r["city"] or "") in live,
            "home_edition": r["home_edition"] or "", "paid": (r["paid_tier"] or "free") == "front_row",
            "weekly_cap": 1 if state in ("cooling", "quiet") else int(r["weekly_cap"] or 3),
            "quiet_days": {int(d) for d in (r["quiet_days"] or "").split(",") if d.isdigit()},
            "less_like": {t for t in (r["less_like"] or "").split(",") if t}, "engagement_state": state,
            "follows": {k: set() for k in FOLLOWS}, "affinity": set(), "seen": set(), "teased": set(),
            "editions": [], "consents": set(), "sends_this_week": 0, "last_sent": None, "sent_slots": set(),
        }
    one_only = ("WHERE subscriber_id = ?", (only,)) if only else ("", ())

    def each(sql: str, *params):
        for r in rows(repo, sql, params):
            if r["subscriber_id"] in by_id:
                yield by_id[r["subscriber_id"]], r

    for reader, r in each("SELECT se.subscriber_id, ne.slug FROM subscriber_editions se "
                          "JOIN newsletter_editions ne ON ne.id = se.edition_id" +
                          (" WHERE se.subscriber_id = ?" if only else ""), *one_only[1]):
        if r["slug"] in EDITIONS:
            reader["editions"].append(r["slug"])
    for reader, r in each(f"SELECT subscriber_id, kind, ref FROM reader_follows {one_only[0]}", *one_only[1]):
        reader["follows"][r["kind"]].add(r["ref"])
    for reader, r in each("SELECT subscriber_id, list FROM reader_consents WHERE revoked_at IS NULL"):
        reader["consents"].add(r["list"])
    for reader, r in each("SELECT subscriber_id, tag FROM reader_affinity WHERE expires_at > ?", stamp(now)):
        reader["affinity"].add(r["tag"])
    for reader, r in each("SELECT subscriber_id, item_id, kind FROM reader_seen WHERE seen_at > ?",
                          stamp(now - timedelta(days=90))):
        reader["teased" if r["kind"] == "teaser" else "seen"].add(r["item_id"])
    for reader, r in each("SELECT subscriber_id, slot_key, also_slots, sent_at FROM network_sends WHERE created_at > ?",
                          stamp(now - timedelta(days=9))):
        reader["sent_slots"] |= {r["slot_key"], *r["also_slots"].split(",")}
        if not r["sent_at"]:
            continue
        at = datetime.fromisoformat(r["sent_at"]).replace(tzinfo=timezone.utc).astimezone(reader["tz"])
        reader["last_sent"] = max(reader["last_sent"] or at, at)
        if at >= week_start(now.astimezone(reader["tz"])):
            reader["sends_this_week"] += 1
    for reader in by_id.values():
        if reader["home_edition"] not in reader["editions"] and reader["editions"]:
            reader["home_edition"] = reader["editions"][0]
    from weeklyamp.network.perks import mark_readers
    mark_readers(repo, list(by_id.values()))           # Industry Pro's early access; nothing while it's off
    return list(by_id.values())


# ---- what readers do ----

def opened(repo, send: dict, now: Optional[datetime] = None) -> None:
    at = stamp(now)
    with repo_conn(repo) as conn:
        conn.execute("UPDATE network_sends SET opened_at = ? WHERE id = ? AND opened_at = ''", (at, send["id"]))
    save_profile(repo, send["subscriber_id"], last_open=at, unopened_streak=0, engagement_state="active", winback_at="")
    log_event(repo, "opened", subscriber_id=send["subscriber_id"], send_id=send["id"], edition=send["edition"], now=now)


def clicked(repo, send: dict, item: dict, kind: str, now: Optional[datetime] = None) -> None:
    from weeklyamp.network.mixer import tags
    from weeklyamp.network.pool import hydrate
    if not send["opened_at"]:
        opened(repo, send, now)
    warm(repo, send["subscriber_id"], tags(hydrate(item)), now)
    save_profile(repo, send["subscriber_id"], last_click=stamp(now))
    log_event(repo, "clicked", subscriber_id=send["subscriber_id"], send_id=send["id"], item_id=item["id"],
              edition=send["edition"], value=kind, now=now)


def warm(repo, subscriber_id: int, tag_set: set[str], now: Optional[datetime] = None) -> None:
    """Interest in an artist, venue or genre, good for thirty days."""
    until = stamp((now or datetime.now(timezone.utc)) + timedelta(days=30))
    with repo_conn(repo) as conn:
        for tag in tag_set:
            conn.execute("INSERT INTO reader_affinity (subscriber_id, tag, expires_at) VALUES (?, ?, ?) "
                         "ON CONFLICT(subscriber_id, tag) DO UPDATE SET expires_at = excluded.expires_at",
                         (subscriber_id, tag, until))


def less_like(repo, subscriber_id: int, item: dict) -> None:
    from weeklyamp.network.mixer import tags
    from weeklyamp.network.pool import hydrate
    gone = tags(hydrate(item))
    row = one(repo, "SELECT less_like FROM reader_profiles WHERE subscriber_id = ?", (subscriber_id,)) or {"less_like": ""}
    keep = [t for t in row["less_like"].split(",") if t]
    save_profile(repo, subscriber_id, less_like=",".join(dict.fromkeys(keep + sorted(gone)))[-1500:])
    with repo_conn(repo) as conn:
        for tag in gone:
            conn.execute("DELETE FROM reader_affinity WHERE subscriber_id = ? AND tag = ?", (subscriber_id, tag))
    log_event(repo, "less like this", subscriber_id=subscriber_id, item_id=item["id"])


def reset_interests(repo, subscriber_id: int) -> None:
    with repo_conn(repo) as conn:
        conn.execute("DELETE FROM reader_affinity WHERE subscriber_id = ?", (subscriber_id,))
    save_profile(repo, subscriber_id, less_like="")


def refresh_engagement(repo, now: Optional[datetime] = None) -> dict:
    """Daily. Quiet for 60 days: one send a week. 90: a win-back email.
    120: suppressed. Three unopened sends in a row: the cap drops by one."""
    now = now or datetime.now(timezone.utc)
    counts = {"cooling": 0, "quiet": 0, "suppressed": 0, "cap lowered": 0}
    for r in rows(repo, """SELECT s.id, s.subscribed_at, p.last_open, p.weekly_cap, p.engagement_state, p.unopened_streak,
                                  (SELECT COUNT(*) FROM network_sends n WHERE n.subscriber_id = s.id AND n.sent_at != '') AS sent
                           FROM subscribers s JOIN reader_profiles p ON p.subscriber_id = s.id WHERE s.status = 'active'"""):
        if not r["sent"]:
            continue              # nothing has been sent, so silence means nothing
        since = datetime.fromisoformat(str(r["last_open"] or r["subscribed_at"] or stamp(now))[:19]).replace(tzinfo=timezone.utc)
        days = (now - since).days
        state = "suppressed" if days >= 120 else "quiet" if days >= 90 else "cooling" if days >= 60 else "active"
        if state != (r["engagement_state"] or "active"):
            save_profile(repo, r["id"], engagement_state=state)
            if state in counts:
                counts[state] += 1
        last3 = rows(repo, "SELECT id, opened_at FROM network_sends WHERE subscriber_id = ? AND sent_at != '' AND sent_at < ? "
                           "ORDER BY id DESC LIMIT 3", (r["id"], stamp(now - timedelta(days=2))))
        if len(last3) == 3 and not any(x["opened_at"] for x in last3) and r["unopened_streak"] < last3[2]["id"]:
            # Remember the newest one counted, so the same three never lower it twice.
            save_profile(repo, r["id"], weekly_cap=max(1, int(r["weekly_cap"]) - 1), unopened_streak=last3[0]["id"])
            counts["cap lowered"] += 1
    return counts


def export_reader(repo, subscriber_id: int) -> dict:
    """Everything DISPATCH holds on one reader, for a data request."""
    out = {"subscriber": one(repo, "SELECT id, email, first_name, status, source_channel, subscribed_at "
                                   "FROM subscribers WHERE id = ?", (subscriber_id,))}
    for table in ("reader_profiles", "reader_follows", "reader_consents", "reader_affinity", "reader_seen",
                  "network_sends", "network_events", "network_subscriptions", "subscriber_preferences"):
        out[table] = rows(repo, f"SELECT * FROM {table} WHERE subscriber_id = ?", (subscriber_id,))
    return out


def forget_reader(repo, subscriber_id: int) -> None:
    """Delete a reader's data on request. Their address is blanked so no
    later import or sign-up error can bring the old record back."""
    with repo_conn(repo) as conn:
        for table in ("reader_profiles", "reader_follows", "reader_consents", "reader_affinity", "reader_seen",
                      "network_sends", "network_events", "subscriber_preferences", "subscriber_editions"):
            conn.execute(f"DELETE FROM {table} WHERE subscriber_id = ?", (subscriber_id,))
        conn.execute("UPDATE subscribers SET email = ?, first_name = '', status = 'unsubscribed', unsubscribe_token = '' "
                     "WHERE id = ?", (f"deleted-{subscriber_id}@deleted.invalid", subscriber_id))


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
