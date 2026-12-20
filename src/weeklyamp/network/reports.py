"""The four reports and the media kit, all built from the event log."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from weeklyamp.network.editions import EDITIONS, one, rows
from weeklyamp.network.readers import stamp

TARGETS = {"magazine": 5000}


def _since(days: int, now: Optional[datetime] = None) -> str:
    return stamp((now or datetime.now(timezone.utc)) - timedelta(days=days))


def _pct(a: int, b: int) -> float:
    return round(100 * a / b, 1) if b else 0.0


def edition_health(repo, days: int = 7, now=None, city: str = "") -> list[dict]:
    since = _since(days, now)
    where, extra = (" AND city = ?", (city,)) if city else ("", ())
    delivered = {r["edition"]: r["n"] for r in rows(
        repo, f"SELECT edition, COUNT(*) AS n FROM network_events WHERE event = 'delivered' AND created_at > ?{where} GROUP BY edition",
        (since, *extra))}
    seen = {}
    for event in ("opened", "clicked"):
        for r in rows(repo, "SELECT e.edition, COUNT(DISTINCT e.send_id) AS n FROM network_events e "
                            + ("JOIN reader_profiles p ON p.subscriber_id = e.subscriber_id AND p.city = ? " if city else "")
                            + "WHERE e.event = ? AND e.created_at > ? GROUP BY e.edition", (*extra, event, since)):
            seen[(event, r["edition"])] = r["n"]
    readers = {r["slug"]: r["n"] for r in rows(
        repo, "SELECT ne.slug, COUNT(*) AS n FROM subscriber_editions se JOIN newsletter_editions ne ON ne.id = se.edition_id "
              "JOIN subscribers s ON s.id = se.subscriber_id AND s.status = 'active' "
              + ("JOIN reader_profiles p ON p.subscriber_id = s.id AND p.city = ? " if city else "") + "GROUP BY ne.slug", extra)}
    out = []
    from weeklyamp.network.editions import visible
    for slug, e in visible(repo).items():
        d = delivered.get(slug, 0)
        out.append({"edition": e, "readers": readers.get(slug, 0), "target": TARGETS.get(slug, 1000), "delivered": d,
                    "open_pct": _pct(seen.get(("opened", slug), 0), d), "click_pct": _pct(seen.get(("clicked", slug), 0), d)})
    return out


def growth(repo, days: int = 30, now=None) -> list[dict]:
    """New readers by where they signed up. 'artist:name' rows are credited to that artist."""
    return rows(repo, "SELECT value AS source, COUNT(*) AS n FROM network_events WHERE event = 'signed up' AND created_at > ? "
                      "GROUP BY value ORDER BY COUNT(*) DESC", (_since(days, now),))


def local_share(repo, city: str, days: int = 7, now=None) -> dict:
    """What share of the items this city's readers got were local."""
    found = rows(repo, "SELECT i.scope, i.city, COUNT(*) AS n FROM reader_seen s JOIN pool_items i ON i.id = s.item_id "
                       "JOIN reader_profiles p ON p.subscriber_id = s.subscriber_id AND p.city = ? "
                       "WHERE s.seen_at > ? AND i.type != 'action' GROUP BY i.scope, i.city", (city, _since(days, now)))
    total = sum(r["n"] for r in found)
    local = sum(r["n"] for r in found if r["scope"] == "local" and r["city"] == city)
    return {"total": total, "local": local, "pct": _pct(local, total)}


def _window(col: str, since: str, until: str) -> tuple[str, tuple]:
    """An optional time window on a created_at column, as SQL and parameters."""
    sql, params = "", ()
    if since:
        sql, params = sql + f" AND {col} >= ?", params + (since,)
    if until:
        sql, params = sql + f" AND {col} < ?", params + (until,)
    return sql, params


def sponsor_report(repo, placement: dict, since: str = "", until: str = "") -> dict:
    """Counts of sends, so one reader opening twice is one open. With since/until
    (UTC stamps), only sponsor sends delivered in that window."""
    w, wp = _window("e.created_at", since, until)
    d = one(repo, "SELECT COUNT(*) AS n FROM network_events e WHERE e.event = 'sponsor delivered' AND e.placement_id = ?" + w,
            (placement["id"], *wp))["n"]
    o = one(repo, "SELECT COUNT(*) AS n FROM network_events e JOIN network_sends s ON s.id = e.send_id "
                  "WHERE e.event = 'sponsor delivered' AND e.placement_id = ? AND s.opened_at != ''" + w, (placement["id"], *wp))["n"]
    c = one(repo, "SELECT COUNT(DISTINCT e.send_id) AS n FROM network_events e WHERE e.event = 'sponsor clicked' AND e.placement_id = ?" + w,
            (placement["id"], *wp))["n"]
    return {"delivered": d, "opened": o, "clicked": c, "open_pct": _pct(o, d), "click_pct": _pct(c, d)}


def letter_report(repo, letter: dict, since: str = "", until: str = "") -> dict:
    """An artist's or venue's own numbers. With since/until (UTC stamps), the
    activity counts cover only that window; subscribers and followers are totals."""
    name = f"letter:{letter['kind']}:{letter['ref']}"
    w, wp = _window("e.created_at", since, until)
    n = lambda sql, *p: one(repo, sql, p)["n"]      # noqa: E731
    d = n("SELECT COUNT(*) AS n FROM network_events e WHERE e.event = 'delivered' AND e.value = ?" + w, name, *wp)
    o = n("SELECT COUNT(*) AS n FROM network_events e JOIN network_sends s ON s.id = e.send_id "
          "WHERE e.event = 'delivered' AND e.value = ? AND s.opened_at != ''" + w, name, *wp)
    col = "artist_ids" if letter["kind"] == "artist" else "venue_id"
    clicks = sum(r["n"] for r in rows(
        repo, f"SELECT i.{col} AS refs, COUNT(*) AS n FROM network_events e JOIN pool_items i ON i.id = e.item_id "
              f"WHERE e.event = 'clicked' AND i.{col} LIKE ?{w} GROUP BY i.{col}", (f"%{letter['ref']}%", *wp))
        if letter["ref"] in r["refs"].split(","))
    return {"subscribers": len(letter_readers(repo, letter)), "delivered": d, "open_pct": _pct(o, d), "clicks": clicks,
            "followers": n("SELECT COUNT(*) AS n FROM reader_follows WHERE kind = ? AND ref = ?", letter["kind"], letter["ref"]),
            "brought": n("SELECT COUNT(*) AS n FROM network_events e WHERE e.event = 'signed up' AND e.value = ?" + w,
                         f"{letter['kind']}:{letter['ref']}", *wp),
            # readers who tapped "follow" on this artist or venue inside a DISPATCH edition
            "via_editions": n("SELECT COUNT(*) AS n FROM network_events e WHERE e.event = 'followed' AND e.value = ?" + w,
                              f"{letter['kind']}:{letter['ref']}", *wp)}


def letter_readers(repo, letter: dict) -> list[dict]:
    """A letter's own subscribers: theirs to export at any time."""
    return rows(repo, "SELECT s.email, s.first_name, c.created_at AS opted_in FROM reader_consents c "
                      "JOIN subscribers s ON s.id = c.subscriber_id AND s.status = 'active' "
                      "WHERE c.list = ? AND c.revoked_at IS NULL ORDER BY c.id", (f"letter:{letter['kind']}:{letter['ref']}",))


def media_kit(repo, now=None) -> dict:
    """Network totals for sponsors. Totals only; never anything about one reader."""
    readers = one(repo, "SELECT COUNT(*) AS n FROM subscribers s JOIN reader_profiles p ON p.subscriber_id = s.id "
                        "WHERE s.status = 'active' AND p.engagement_state != 'suppressed'")["n"]
    few = 10                                           # don't publish a group small enough to identify
    cities = [r for r in rows(repo, "SELECT c.name, COUNT(*) AS n FROM reader_profiles p JOIN city_records c ON c.slug = p.city "
                                    "JOIN subscribers s ON s.id = p.subscriber_id AND s.status = 'active' GROUP BY c.name ORDER BY COUNT(*) DESC") if r["n"] >= few]
    genres = [r for r in rows(repo, "SELECT ref AS name, COUNT(*) AS n FROM reader_follows WHERE kind = 'genre' GROUP BY ref ORDER BY COUNT(*) DESC LIMIT 12") if r["n"] >= few]
    return {"readers": readers, "editions": edition_health(repo, 30, now), "cities": cities, "genres": genres}


def streaks(repo, month: str) -> list[dict]:
    """First names of readers who answered every quiz that closed this month: the draw."""
    quizzes = [r["id"] for r in rows(repo, "SELECT id, created_at FROM trivia_polls WHERE question_type = 'trivia' AND status = 'closed'")
               if str(one(repo, "SELECT created_at FROM trivia_polls WHERE id = ?", (r["id"],))["created_at"])[:7] == month]
    if not quizzes:
        return []
    marks = ",".join("?" * len(quizzes))
    return [r for r in rows(repo, f"SELECT s.id, s.first_name, COUNT(DISTINCT v.trivia_poll_id) AS n FROM trivia_poll_votes v "
                                  f"JOIN subscribers s ON s.id = v.subscriber_id WHERE v.trivia_poll_id IN ({marks}) "
                                  "GROUP BY s.id, s.first_name", tuple(quizzes)) if r["n"] == len(quizzes)]
