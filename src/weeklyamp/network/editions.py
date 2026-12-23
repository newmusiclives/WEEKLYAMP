"""The editions, when they go out, and the settings staff can change.

Two families share one engine: TrueFans DISPATCH (music) and the General DISPATCH
(towns and businesses). The General editions stay hidden until `general_dispatch` is on."""

from __future__ import annotations

import json
from dataclasses import dataclass

SETTINGS_KEY = "network_settings"


@dataclass(frozen=True)
class Edition:
    slug: str            # the newsletter_editions slug, so existing choices carry over
    name: str
    job: str
    readers: str
    weekday: int         # Monday = 0
    hour: int            # reader's local time
    limit: int
    audience: frozenset
    blocks: int
    color: str           # cover colour
    on_color: str        # text on it
    per_city: bool = False
    brand: str = "music"   # music = TrueFans DISPATCH; general = the General DISPATCH

    @property
    def day_name(self) -> str:
        return ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")[self.weekday]


ALL = frozenset({"fan", "artist", "industry", "venue"})

# Order is the order readers see. fan and artist keep their old slugs: This
# Weekend replaces the Fan Edition and The Setlist replaces the Artist Edition.
EDITIONS: dict[str, Edition] = {e.slug: e for e in (
    Edition("magazine", "DISPATCH Magazine",
            "The weekly read: what happened in music, why it matters to artists and fans, and one thing to do about it.",
            "Everyone who loves music", 2, 7, 12, ALL, 2, "#E3B23C", "#15140F"),
    Edition("fan", "This Weekend",
            "Who's playing this weekend, one artist and one song. Two minutes.",
            "Fans", 3, 15, 8, frozenset({"fan"}), 2, "#FF5A3C", "#15140F", per_city=True),
    Edition("artist", "The Setlist",
            "Five actions for the week, thirty minutes each at most, with links and templates.",
            "Artists", 6, 18, 5, frozenset({"artist"}), 2, "#BFE8D2", "#15140F"),
    Edition("industry", "Industry Brief",
            "Who's drawing, who's breaking and who's booking.",
            "Bookers, managers and labels", 1, 7, 10, frozenset({"industry"}), 2, "#D4F23F", "#15140F"),
    Edition("venue", "Venue Edition",
            "Booking, door deals, production, licensing and filling the room.",
            "People who run venues", 1, 9, 10, frozenset({"venue"}), 2, "#5AA9FF", "#15140F"),
    # The General DISPATCH: the same engine, written for a town and for the people who run its businesses.
    # Their limits count shows and offers, which are a line or two each, so they're higher than the music editions'.
    Edition("gd-town", "Town Edition",
            "Your town this week: local news, places to go, the businesses that make it, and live music nearby.",
            "People who live there", 4, 7, 20, frozenset({"residents"}), 2, "#D9572B", "#FFFFFF", per_city=True, brand="general"),
    Edition("gd-business", "Business Edition",
            "For people who run a business: the news that changes your week, one thing to do about it, and local partners worth knowing.",
            "Business owners", 1, 7, 16, frozenset({"owners"}), 2, "#1F5F8B", "#FFFFFF", brand="general"),
)}
MUSIC = {k: e for k, e in EDITIONS.items() if e.brand == "music"}
GENERAL = {k: e for k, e in EDITIONS.items() if e.brand == "general"}
BRANDS = {"music": "TrueFans DISPATCH", "general": "General DISPATCH"}


def visible(repo=None) -> dict:
    """Every edition staff and readers can see: the General ones only once switched on."""
    from weeklyamp.core.feature_flags import enabled
    try:
        on = enabled("general_dispatch", repo=repo)
    except Exception:          # no database yet
        on = False
    return EDITIONS if on else MUSIC

GENRES = ("Americana", "Blues", "Classical", "Country", "Electronic", "Folk", "Funk", "Gospel",
          "Hip-Hop", "Indie", "Jazz", "Latin", "Metal", "Pop", "Punk", "R&B", "Reggae", "Rock",
          "Singer-Songwriter", "Soul", "World")
TYPES = ("show", "release", "story", "opportunity", "action", "venue news", "offer")   # offer: a business's deal, General DISPATCH only
SCOPES = ("local", "regional", "national", "online")

DEFAULTS: dict = {
    "points_follow_artist": 40, "points_core_pick": 30, "points_follow_venue": 25,
    "points_show_soon": 20, "points_follow_genre": 15, "points_affinity": 10,
    "points_featured": 10, "points_teased": -15,
    "max_per_artist": 2, "min_items": 3, "min_gap_hours": 12, "default_cap": 3,
    "local_share_pct": 50, "story_days": 14, "late_send_hours": 6,
    "daily_send_limit": 0,          # 0 = no limit; set it while the domain warms up
    "spot_check_every": 10,
    "editor_name": "Paul Saunders",
    "sample_venue": "",             # the venue named on web copies of the Venue Edition
    "sample_town": "",              # the town (city slug) web copies of the General DISPATCH are written for
    "paused_all": False, "paused_editions": [], "paused_cities": [],
    "limits": {},                   # edition slug -> item limit override
    "cadence": {},                  # edition slug -> "three" (network/cadence.py); anything else is one issue a week
    "campaigns": [],                # promotion weeks
}


def get_settings(repo) -> dict:
    try:
        saved = json.loads(repo.get_admin_setting(SETTINGS_KEY) or "{}")
    except (ValueError, TypeError):
        saved = {}
    try:
        from weeklyamp.core.feature_flags import enabled
        cadence_on = enabled("network_cadence", repo=repo)
    except Exception:          # no database yet
        cadence_on = False
    # cadence_on is the flag, not a setting: it is never saved (it isn't in DEFAULTS).
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}, "cadence_on": cadence_on}


def save_settings(repo, changes: dict) -> dict:
    merged = {**get_settings(repo), **{k: v for k, v in changes.items() if k in DEFAULTS}}
    repo.set_admin_setting(SETTINGS_KEY, json.dumps({k: v for k, v in merged.items() if k in DEFAULTS}))
    return merged


def item_limit(edition: Edition, settings: dict) -> int:
    return int(settings.get("limits", {}).get(edition.slug) or edition.limit)


def ensure_editions(repo) -> None:
    """Give the Magazine and the General DISPATCH editions newsletter_editions rows. Inactive,
    and made by the first new-style sign-up, so today's edition lists don't change."""
    with repo_conn(repo) as conn:
        for n, (slug, tagline, audience) in enumerate((("magazine", "The weekly read", "everyone"),
                                                       ("gd-town", "Your town this week", "residents"),
                                                       ("gd-business", "For people who run a business", "owners"))):
            ed = EDITIONS[slug]
            if not conn.execute("SELECT id FROM newsletter_editions WHERE slug = ?", (slug,)).fetchone():
                conn.execute(
                    "INSERT INTO newsletter_editions (slug, name, tagline, description, audience, color, sort_order, is_active) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                    (slug, ed.name, tagline, ed.job, audience, ed.color, 0 if slug == "magazine" else 90 + n),
                )


class repo_conn:
    """``with repo_conn(repo) as conn``: commit on success, always close."""

    def __init__(self, repo):
        self.repo = repo

    def __enter__(self):
        self.conn = self.repo._conn()
        return self.conn

    def __exit__(self, exc_type, *_):
        try:
            if exc_type is None:
                self.conn.commit()
            else:
                self.conn.rollback()
        finally:
            self.conn.close()


def rows(repo, sql: str, params: tuple = ()) -> list[dict]:
    with repo_conn(repo) as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def one(repo, sql: str, params: tuple = ()) -> dict | None:
    found = rows(repo, sql, params)
    return found[0] if found else None


def run(repo, sql: str, params: tuple = ()) -> int | None:
    with repo_conn(repo) as conn:
        return conn.execute(sql, params).lastrowid
