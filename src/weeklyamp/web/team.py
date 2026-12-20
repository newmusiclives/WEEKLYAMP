"""Team members: human writers and editors with their own logins.

The owner signs in with the single admin password (no email) and can do
everything. A team member signs in with email + password and sees only the
areas they are given, with what their role allows there.

Adding an area later (a Living Edition, say) is one entry in ``AREAS``:
the paths it covers and the page a member lands on.
"""

from __future__ import annotations

import contextvars
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

# What a member can work on. ``paths`` are URL prefixes (segment-bounded). An
# area with a ``flag`` is hidden and closed while that flag is off; members keep
# it on their record, so it comes back with the flag.
AREAS: dict[str, dict] = {
    "amp": {"label": "AMP Magazine", "paths": ("/admin/amp",), "home": "/admin/amp", "icon": "&#9733;", "flag": "amp_magazine"},
    # A Local Operator. Which city is set on the city itself (Network, Cities).
    "city": {"label": "My city", "paths": ("/admin/city",), "home": "/admin/city", "icon": "&#9873;"},
}

ROLES: dict[str, dict] = {
    "editor": {
        "label": "Editor",
        "about": "Generates new issues (AMP and Saturday), writes and edits, rewrites sections "
                 "or whole issues with AI, approves issues, pushes Beehiiv drafts and sends test emails.",
        "perms": {"write", "edit", "rewrite", "approve", "beehiiv", "test", "generate"},
    },
    "writer": {
        "label": "Writer",
        "about": "Writes original articles and edits sections. Can't approve or deliver.",
        "perms": {"write", "edit"},
    },
}


def area_open(key: str) -> bool:
    """Is this a known area whose feature is switched on?"""
    from weeklyamp.core.feature_flags import enabled
    flag = AREAS.get(key, {}).get("flag")
    return key in AREAS and (not flag or enabled(flag))


def open_areas() -> dict[str, dict]:
    return {k: a for k, a in AREAS.items() if area_open(k)}


# Pages every signed-in member may use, whatever their areas.
_MEMBER_PATHS = ("/team/account", "/logout", "/static")

OWNER_PERMS = frozenset({"write", "edit", "rewrite", "approve", "beehiiv", "test",
                         "generate", "send", "team"})


@dataclass
class Actor:
    """Who is making this request."""
    kind: str                       # "owner" or "member"
    id: int = 0
    name: str = "Owner"
    email: str = ""
    role: str = ""
    areas: list[str] = field(default_factory=list)

    @property
    def is_owner(self) -> bool:
        return self.kind == "owner"

    @property
    def is_member(self) -> bool:
        return self.kind == "member"

    def can(self, perm: str) -> bool:
        if self.is_owner:
            return perm in OWNER_PERMS
        return perm in ROLES.get(self.role, {}).get("perms", set())

    def home(self) -> str:
        if self.is_owner:
            return "/dashboard"
        for a in self.areas:
            if area_open(a):
                return AREAS[a]["home"]
        return "/team/account"

    def allows_path(self, path: str) -> bool:
        if self.is_owner:
            return True
        prefixes = list(_MEMBER_PATHS)
        for a in self.areas:
            prefixes += list(AREAS[a]["paths"]) if area_open(a) else []
        return any(path == p or path.startswith(p + "/") for p in prefixes)

    def area_links(self) -> list[dict]:
        return [{"href": AREAS[a]["home"], "label": AREAS[a]["label"], "icon": AREAS[a]["icon"]}
                for a in self.areas if area_open(a)]


OWNER = Actor(kind="owner")

# Set by the auth middleware for the current request so templates (the
# sidebar) can show a member only their own links.
current_actor: contextvars.ContextVar[Optional[Actor]] = contextvars.ContextVar("current_actor", default=None)


def actor_from_row(row: dict) -> Actor:
    return Actor(kind="member", id=row["id"], name=row.get("display_name") or row["email"],
                 email=row["email"], role=row.get("role", "writer"), areas=parse_areas(row.get("areas", "")))


def parse_areas(text: str) -> list[str]:
    return [a for a in (p.strip() for p in (text or "").split(",")) if a in AREAS]


# ---------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def list_members(repo, include_inactive: bool = True) -> list[dict]:
    conn = repo._conn()
    try:
        q = "SELECT * FROM team_members" + ("" if include_inactive else " WHERE is_active = 1")
        rows = conn.execute(q + " ORDER BY is_active DESC, display_name, email").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_member(repo, member_id: int) -> Optional[dict]:
    conn = repo._conn()
    try:
        row = conn.execute("SELECT * FROM team_members WHERE id = ?", (member_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_member_by_email(repo, email: str) -> Optional[dict]:
    conn = repo._conn()
    try:
        row = conn.execute("SELECT * FROM team_members WHERE LOWER(email) = ?",
                           ((email or "").strip().lower(),)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_member(repo, email: str, display_name: str, role: str, areas: list[str],
                  password_hash: str) -> int:
    conn = repo._conn()
    try:
        cur = conn.execute(
            "INSERT INTO team_members (email, display_name, password_hash, role, areas) VALUES (?, ?, ?, ?, ?)",
            (email.strip().lower(), display_name.strip(), password_hash,
             role if role in ROLES else "writer", ",".join(a for a in areas if a in AREAS)),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def update_member(repo, member_id: int, **fields) -> None:
    allowed = {"display_name", "role", "areas", "is_active", "password_hash", "last_login"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return
    conn = repo._conn()
    try:
        conn.execute(f"UPDATE team_members SET {', '.join(k + ' = ?' for k in fields)} WHERE id = ?",
                     (*fields.values(), member_id))
        conn.commit()
    finally:
        conn.close()


def touch_login(repo, member_id: int) -> None:
    update_member(repo, member_id, last_login=_now())
