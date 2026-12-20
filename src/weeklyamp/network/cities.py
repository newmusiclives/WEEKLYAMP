"""City records. Opening a city is filling in one of these, not a code change."""

from __future__ import annotations

import json
import re
from zoneinfo import ZoneInfo

from weeklyamp.network.editions import one, repo_conn, rows, run
from weeklyamp.network.pool import safe_url, slugify

STATES = ("setup", "warm-up", "live", "paused")
# First path segments the site already uses, so no city page can shadow one.
RESERVED = frozenset("admin api read d subscribe unsubscribe login logout samples sample advertise license newsletters artists "
                     "static health daily trivia pricing events community dashboard t n edition team privacy terms submit "
                     "resources contests embed refer preview preferences marketplace billing drafts review publish sections "
                     "schedule sponsors agents growth backup revenue for-fans for-artists for-venues for-industry".split())


def save_city(repo, *, name: str, timezone: str, state: str = "setup", slug: str = "", masthead: str = "", color: str = "",
              operator_name: str = "", operator_email: str = "", feeds: list[dict] | None = None, price_list: str = "") -> tuple[str, str]:
    """Create or update a city. Returns (slug, '') or ('', why not)."""
    slug = slugify(slug or name)
    if not slug or slug in RESERVED:
        return "", "Choose another city name; that address is already in use."
    try:
        ZoneInfo(timezone)
    except Exception:
        return "", "That time zone isn't recognised. Use one like America/Phoenix."
    state = state if state in STATES else "setup"
    color = color if re.fullmatch(r"#[0-9a-fA-F]{6}", color or "") else ""
    feeds = [{"venue": f["venue"].strip()[:120], "url": safe_url(f["url"].replace("webcal://", "https://"))}
             for f in feeds or [] if f.get("venue") and safe_url(f.get("url", "").replace("webcal://", "https://"))]
    f = dict(name=name.strip()[:80], timezone=timezone, state=state, masthead=masthead.strip()[:120], color=color,
             operator_name=operator_name.strip()[:120], operator_email=operator_email.strip().lower()[:200],
             feeds_json=json.dumps(feeds), price_list=price_list.strip()[:2000])
    with repo_conn(repo) as conn:
        conn.execute("INSERT INTO city_records (slug, name) VALUES (?, ?) ON CONFLICT(slug) DO NOTHING", (slug, f["name"]))
        conn.execute(f"UPDATE city_records SET {', '.join(k + ' = ?' for k in f)} WHERE slug = ?", (*f.values(), slug))
    publish_paths(repo)
    return slug, ""


def publish_paths(repo) -> None:
    """Let visitors open /<city> for cities that are open."""
    from weeklyamp.web import security
    security.set_public_cities({c["slug"] for c in rows(repo, "SELECT slug FROM city_records WHERE state IN ('warm-up', 'live')")})


def get_city(repo, slug: str) -> dict | None:
    c = one(repo, "SELECT * FROM city_records WHERE slug = ?", (slug,))
    return {**c, "feeds": json.loads(c["feeds_json"] or "[]")} if c else None


def all_cities(repo) -> list[dict]:
    return [{**c, "feeds": json.loads(c["feeds_json"] or "[]")} for c in rows(repo, "SELECT * FROM city_records ORDER BY name")]


def set_operator_member(repo, slug: str, member_id: int) -> None:
    run(repo, "UPDATE city_records SET operator_member_id = ? WHERE slug = ?", (member_id, slug))
