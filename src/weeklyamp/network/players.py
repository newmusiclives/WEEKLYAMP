"""Two players for an issue: featured tracks, and the TrueFans RADIO station that fits it.

An email can't play audio, so it gets a card whose button opens the issue's web
page, where the real players are. Everything here is off until ``network_players`` is on.

Stations come from TrueFans RADIO's own list. One made for an artist, a town or a
genre goes into the issues it fits by itself, in that order; staff can choose
another, or none, on any issue. Tracks come from TrueFans LABEL or are typed in,
and none can run until someone records the artist's permission.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlsplit

from weeklyamp.network.editions import GENRES, one, repo_conn, rows, run
from weeklyamp.network.pool import _csv, safe_url, slugify

MADE_FOR = {"artist": "An artist", "place": "A town or city", "genre": "A genre", "other": "Something else (never chosen automatically)"}
MAX_TRACKS = 6
AUTO, NONE = "", "none"


class FeedError(Exception):
    """A feed that couldn't be read, in words for staff."""


def _now() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0).isoformat()


def genres_in(text: str) -> list[str]:
    """The genres named in a few words, such as a station's name: 'Dusty Folk Radio' -> ['Folk']."""
    low = (text or "").lower()
    return [g for g in GENRES if re.search(rf"(?<![a-z]){re.escape(g.lower())}(?![a-z])", low)]


def artist_key(name: str) -> str:
    """'Ryanhood Radio' and 'Ryanhood' are the same artist."""
    return re.sub(r"(-(radio|fm|station))+$", "", slugify(name))


def place_key(name: str) -> str:
    return slugify((name or "").split(",")[0])


def origin(url: str) -> str:
    """The site an address is on, for the page's security rule. '' if it isn't a plain web address."""
    try:
        u = urlsplit(safe_url(url))
        host = u.hostname or ""
        port = f":{u.port}" if u.port else ""
    except ValueError:
        return ""
    return f"{u.scheme}://{host}{port}" if re.fullmatch(r"[a-z0-9.-]+", host) else ""


# ---- reading the two feeds ----

def feed_ready(which: str) -> bool:
    return bool(os.getenv(f"DISPATCH_{which}_URL") and os.getenv(f"DISPATCH_{which}_TOKEN"))


def _fetch(which: str, key: str) -> list[dict]:
    import httpx
    name, url = f"TrueFans {which}", os.getenv(f"DISPATCH_{which}_URL", "")
    if not feed_ready(which):
        raise FeedError(f"{name} isn't connected yet.")
    try:
        # No redirects: the private token must only ever reach the address it was given for.
        r = httpx.get(url, timeout=20, headers={"Authorization": f"Bearer {os.getenv(f'DISPATCH_{which}_TOKEN')}"})
    except httpx.HTTPError as exc:
        raise FeedError(f"{name} didn't answer ({type(exc).__name__}). The last list is still in use.") from exc
    if r.status_code != 200:
        why = "It refused the token." if r.status_code in (401, 403) else f"It answered {r.status_code}."
        raise FeedError(f"{name} couldn't be read. {why} The last list is still in use.")
    try:
        found = r.json()[key]
    except (ValueError, KeyError, TypeError):
        found = None
    if len(r.content) > 5_000_000 or not isinstance(found, list):
        raise FeedError(f"{name} sent something that isn't a list of {key}. The last list is still in use.")
    return [x for x in found if isinstance(x, dict)]


def _s(d: dict, key: str, n: int = 200) -> str:
    v = d.get(key)
    return v.strip()[:n] if isinstance(v, str) else ""


def save_stations(repo, found: list[dict]) -> int:
    """RADIO's list replaces what we knew, except what staff corrected. A station no longer listed goes off."""
    now, seen = _now(), set()
    with repo_conn(repo) as conn:
        for st in found:
            ref, name = slugify(_s(st, "id")), _s(st, "name", 80)
            if not ref or not name or ref in seen:
                continue
            seen.add(ref)
            made = _s(st, "madeFor")
            made = made if made in MADE_FOR else "other"
            url = safe_url(_s(st, "url", 300)).rstrip("/")
            f = dict(name=name, slogan=_s(st, "slogan"), url=url if origin(url) else "", playable=int(st.get("playable") is True), synced_at=now)
            guess = dict(made_for=made, city=_s(st, "city", 80), artist_names=_s(st, "artist"),
                         genres=",".join(genres_in(f"{name} {_s(st, 'sound')}")) if made == "genre" else "")
            conn.execute("INSERT INTO radio_stations (ref, name) VALUES (?, ?) ON CONFLICT(ref) DO NOTHING", (ref, name))
            conn.execute(f"UPDATE radio_stations SET {', '.join(k + ' = ?' for k in f)} WHERE ref = ?", (*f.values(), ref))
            conn.execute(f"UPDATE radio_stations SET {', '.join(k + ' = ?' for k in guess)} WHERE ref = ? AND edited = 0", (*guess.values(), ref))
        for r in conn.execute("SELECT ref FROM radio_stations").fetchall():
            if dict(r)["ref"] not in seen:
                conn.execute("UPDATE radio_stations SET playable = 0 WHERE ref = ?", (dict(r)["ref"],))
    return len(seen)


def save_label_tracks(repo, found: list[dict]) -> dict:
    """New music from TrueFans LABEL waits for a person. A human artist is taken only when
    LABEL says they signed and agreed to be featured. A track LABEL no longer lists is withdrawn."""
    out, seen = {"added": 0, "skipped": 0, "withdrawn": 0}, set()
    with repo_conn(repo) as conn:
        for t in found:
            ref, made_by = _s(t, "id", 100), _s(t, "origin")
            f = dict(title=_s(t, "title"), artist_name=_s(t, "artist"), audio_url=safe_url(_s(t, "audioUrl", 900)))
            if not ref or made_by not in ("ai", "human") or not all(f.values()) \
                    or (made_by == "human" and not (t.get("signed") is True and t.get("consent") is True)):
                out["skipped"] += 1
                continue
            seen.add(ref)
            old = conn.execute("SELECT id FROM featured_tracks WHERE source = 'label' AND source_ref = ?", (ref,)).fetchone()
            if old:         # the words are staff's once it's here; the address and who made it stay LABEL's
                conn.execute("UPDATE featured_tracks SET audio_url = ?, origin = ? WHERE id = ?", (f["audio_url"], made_by, dict(old)["id"]))
                conn.execute("UPDATE featured_tracks SET status = 'review' WHERE id = ? AND status = 'withdrawn'", (dict(old)["id"],))
                continue
            f |= dict(origin=made_by, source="label", source_ref=ref, bio=_s(t, "bio", 600), artist_url=safe_url(_s(t, "artistUrl", 900)),
                      art_url=safe_url(_s(t, "artUrl", 900)), genres=",".join(genres_in(_s(t, "genre"))))
            conn.execute(f"INSERT INTO featured_tracks ({', '.join(f)}) VALUES ({', '.join('?' * len(f))})", tuple(f.values()))
            out["added"] += 1
        for r in conn.execute("SELECT id, source_ref FROM featured_tracks WHERE source = 'label' AND status != 'withdrawn'").fetchall():
            if dict(r)["source_ref"] not in seen:
                # Permission goes too: if the track ever comes back, someone has to check again.
                conn.execute("UPDATE featured_tracks SET status = 'withdrawn', permission_by = '', permission_how = '', permission_at = '' WHERE id = ?", (dict(r)["id"],))
                out["withdrawn"] += 1
    return out


def sync(repo, which: str) -> str:
    """Read one feed. Returns what happened, for staff; raises FeedError if it can't be read."""
    if which == "RADIO":
        n = save_stations(repo, _fetch("RADIO", "stations"))
        return f"{n} {'station' if n == 1 else 'stations'} read from TrueFans RADIO."
    d = save_label_tracks(repo, _fetch("LABEL", "tracks"))
    return (f"TrueFans LABEL: {d['added']} new to review, {d['withdrawn']} withdrawn"
            + (f", {d['skipped']} left out because they aren't signed, agreed or complete." if d["skipped"] else "."))


def sync_all(repo) -> list[str]:
    """The daily run. Returns the problems, and skips a feed that was never connected."""
    problems = []
    for which in ("RADIO", "LABEL"):
        if feed_ready(which):
            try:
                sync(repo, which)
            except FeedError as exc:
                problems.append(str(exc))
    return problems


# ---- stations ----

def stations(repo) -> list[dict]:
    return rows(repo, "SELECT * FROM radio_stations ORDER BY name, id")


def edit_station(repo, ref: str, *, made_for: str, artist_names: str, city: str, genres: list[str], hidden: bool) -> None:
    run(repo, "UPDATE radio_stations SET made_for = ?, artist_names = ?, city = ?, genres = ?, hidden = ?, edited = 1 WHERE ref = ?",
        (made_for if made_for in MADE_FOR else "other", artist_names.strip()[:300], city.strip()[:80],
         ",".join(g for g in genres if g in GENRES), int(hidden), ref))


def can_play(st: dict) -> bool:
    return bool(st["playable"] and not st["hidden"] and st["url"])


def pick_station(found: list[dict], choice: str, *, artists: list[str], city: str, genres: list[str]) -> tuple[dict | None, str]:
    """(station, why). The most specific match wins: artist, then the reader's town, then genre.
    ``artists`` and ``genres`` run from most to least important. No match, no player."""
    if choice == NONE:
        return None, "none, by choice"
    ready = [s for s in found if can_play(s)]
    if choice:
        st = next((s for s in ready if s["ref"] == choice), None)
        return st, "chosen by hand" if st else "the one chosen can't be played now"
    for name in artists:
        for s in ready:
            if s["made_for"] == "artist" and artist_key(name) and artist_key(name) in {artist_key(a) for a in _csv(s["artist_names"])}:
                return s, f"made for {name}"
    for s in ready:
        if s["made_for"] == "place" and city and place_key(s["city"]) == city:
            return s, f"made for {s['city']}"
    for g in genres:
        for s in ready:
            if s["made_for"] == "genre" and g in _csv(s["genres"]):
                return s, f"made for {g}"
    return None, "no station fits yet"


# ---- tracks ----

TRACK_FIELDS = ("artist_name", "title", "bio", "artist_url", "art_url", "audio_url", "genres", "origin", "permission_by", "permission_how")


def track_problems(t: dict) -> list[str]:
    out = [f"It needs {what}." for key, what in (
        ("artist_name", "the artist's name"), ("title", "a title"), ("bio", "a short bio"), ("artist_url", "a link to the artist"),
        ("audio_url", "the web address of the audio file"), ("permission_by", "the name of who gave permission"),
        ("permission_how", "how permission was given")) if not t[key]]
    if t["origin"] not in ("human", "ai"):
        out.append("Say whether a person or AI made it.")
    return out


def save_track(repo, track_id: int, given: dict, ready: bool) -> tuple[int, list[str]]:
    """Save a track, and clear it to run if asked and nothing is missing. Returns (id, what's missing)."""
    f = {k: str(given.get(k) or "").strip()[:600] for k in TRACK_FIELDS}
    f |= {k: safe_url(str(given.get(k) or "")[:900]) for k in ("artist_url", "art_url", "audio_url")}
    f["audio_url"] = f["audio_url"] if origin(f["audio_url"]) else ""
    f["genres"] = ",".join(g for g in _csv(given.get("genres")) if g in GENRES)
    old = one(repo, "SELECT * FROM featured_tracks WHERE id = ?", (track_id,)) if track_id else None
    if old and old["source"] == "label":        # LABEL knows who made it
        f["origin"] = old["origin"]
    bad = track_problems(f) if ready else []
    if ready and old and old["status"] == "withdrawn":
        bad.append("TrueFans LABEL has withdrawn it.")
    f["status"] = "withdrawn" if old and old["status"] == "withdrawn" else ("ready" if ready and not bad else "review")
    f["permission_at"] = _now() if f["status"] == "ready" else ""
    if old:
        run(repo, f"UPDATE featured_tracks SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", (*f.values(), track_id))
        return track_id, bad
    return run(repo, f"INSERT INTO featured_tracks ({', '.join(f)}) VALUES ({', '.join('?' * len(f))})", tuple(f.values())), bad


def track_ids(issue: dict) -> list[int]:
    return [int(x) for x in _csv(issue.get("track_ids") or "") if x.isdigit()][:MAX_TRACKS]


def tracks_for(repo, issue: dict) -> list[dict]:
    """The issue's tracks that are cleared to run, in the order chosen."""
    ids = track_ids(issue)
    if not ids:
        return []
    found = {t["id"]: t for t in rows(repo, f"SELECT * FROM featured_tracks WHERE status = 'ready' AND id IN ({', '.join('?' * len(ids))})", tuple(ids))}
    return [found[i] for i in ids if i in found]


def issue_problems(repo, issue: dict) -> list[str]:
    out, choice = [], issue.get("station_ref") or ""
    if len(tracks_for(repo, issue)) < len(track_ids(issue)):
        out.append("A featured track isn't cleared to run any more. Take it off, or finish it on the Players page.")
    if choice not in (AUTO, NONE) and not any(s["ref"] == choice and can_play(s) for s in stations(repo)):
        out.append("The radio station chosen can't be played now. Choose another, Automatic or None.")
    return out


# ---- what one issue plays ----

def for_issue(repo, issue: dict, items: list[dict], city: str = "") -> dict:
    """{'tracks', 'station', 'why'} for an issue and its stories, in one reader's city."""
    tracks = tracks_for(repo, issue)
    lead = issue.get("lead_item_id") or 0
    ranked = sorted(items, key=lambda i: (i["id"] != lead, not i["featured"]))       # stable: the rest keep their order
    artists = [t["artist_name"] for t in tracks] + [n for i in ranked for n in _csv(i["artist_names"])]
    count: Counter = Counter()
    for t in tracks:
        count.update({g: 2 for g in _csv(t["genres"])})
    for i in ranked:
        count.update({g: 2 if i["id"] == lead or i["featured"] else 1 for g in _csv(i["genres"])})
    station, why = pick_station(stations(repo), issue.get("station_ref") or "", artists=list(dict.fromkeys(artists)), city=city,
                                genres=[g for g, _ in count.most_common()])
    return {"tracks": tracks, "station": station, "why": why}


def allow(request, tracks: list[dict], station: dict | None = None) -> None:
    """Let this one page play from exactly these sites; every other page keeps the strict rule."""
    media = {origin(t["audio_url"]) for t in tracks} - {""}
    frames = {origin(station["url"])} - {""} if station else set()
    request.state.csp_extra = "; ".join(f"{k} 'self' {' '.join(sorted(v))}" for k, v in (("media-src", media), ("frame-src", frames)) if v)


def on_page(request, made: dict) -> dict:
    """The players for an issue's web page, with leave to play them."""
    play = made.get("players") or {}
    if play:
        allow(request, play["tracks"], play["station"])
    return play
