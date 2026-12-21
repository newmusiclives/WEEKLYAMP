"""Three sponsor slots per send, booked by edition, city and dates."""

from __future__ import annotations

import secrets
from typing import Optional

from weeklyamp.network.editions import EDITIONS, rows, run

POSITIONS = ("top", "mid", "bottom")
TIERS = ("local", "regional", "national")
OPERATOR_SHARE = {"local": 70, "regional": 30, "national": 30}   # percent

# Shown when a slot is unsold. Only TrueFans' own pages. The middle slot goes to
# TrueFans CONNECT, worded for each edition's readers; the bottom one asks for a sponsor.
CONNECT = {
    "fan": ("Support the artists you love, directly", "TrueFans CONNECT lets fans back the working artists they love, at shows and online, so more of every dollar reaches the artist.", "Join as a fan"),
    "artist": ("Build your direct-to-fan channel", "TrueFans CONNECT gives independent artists the tools to take donations, sell music and merch, and keep in touch with fans, without a middleman's cut.", "Start your free trial"),
    "industry": ("The artist-fan platform built for scale", "TrueFans CONNECT runs direct-to-fan support for independent artists: subscriptions, merch, tickets and the numbers behind them, in one place.", "Request a demo"),
}
CONNECT["magazine"] = CONNECT["fan"]
CONNECT["venue"] = ("Turn tonight's crowd into the artist's fans", "TrueFans CONNECT gives every act on your stage a QR code that lets the room support them and follow them home.", "See how it works")
SEEKING = {"headline": "This space is looking for a sponsor", "button": "See sponsor options", "link": "/advertise",
           "body": "Put your business in front of readers who love music. One sponsor per category in each issue, with a live report of opens and clicks.",
           "label": "Your name here"}
FROM_TRUEFANS_GENERAL = {"headline": "Love live music? There's a free DISPATCH for that", "button": "Get TrueFans DISPATCH", "link": "/subscribe",
                         "body": "TrueFans DISPATCH brings you the shows in your town and the artists worth knowing, every week, free."}
FROM_TRUEFANS = {"headline": "Know someone who'd read this?", "button": "Send them the sign-up page", "link": "/subscribe",
                 "body": "DISPATCH is free. Forward this to one friend who loves live music. Every new reader helps more artists get heard."}


def house(position: str, edition: str) -> dict:
    """The TrueFans ad for an unsold slot."""
    if position == "mid":
        c = CONNECT.get(edition, CONNECT["fan"])
        ad = {"headline": c[0], "body": c[1], "button": c[2], "link": "https://truefansconnect.com", "label": "From TrueFans"}
    else:
        ad = dict(SEEKING)
        if EDITIONS.get(edition) and EDITIONS[edition].brand == "general":
            ad.update(body="Put your business in front of the people in your town, or in every town we reach. One sponsor per category in each issue, with a live report of opens and clicks.",
                      link="/general#advertise")
    return {**ad, "id": 0, "sponsor_name": "", "image_url": ""}


# Kept for older callers.
HOUSE = (house("mid", "fan"), SEEKING, FROM_TRUEFANS)


def book(repo, **f) -> tuple[int, str]:
    """Book a placement. Returns (id, '') or (0, why not)."""
    f["position"] = f.get("position") if f.get("position") in POSITIONS else "mid"
    f["tier"] = f.get("tier") if f.get("tier") in TIERS else "local"
    if f.get("edition") not in EDITIONS:
        return 0, "Choose an edition."
    if not (f.get("sponsor_name") and f.get("headline") and f.get("starts_on") and f.get("ends_on")):
        return 0, "A booking needs a sponsor, a headline and both dates."
    if f["ends_on"] < f["starts_on"]:
        return 0, "The end date is before the start date."
    if f["tier"] == "local" and not f.get("cities"):
        return 0, "A local sponsor needs a city."
    for other in overlapping(repo, f):
        if other["position"] == f["position"]:
            return 0, f"{other['sponsor_name']} already has that slot on those dates."
        if f.get("category") and other["category"] == f["category"]:
            return 0, f"{other['sponsor_name']} is already booked in the same category."
    cols = ("sponsor_id", "price_cents", "tier", "position", "sponsor_name", "cities", "edition", "category",
            "venue_id", "starts_on", "ends_on", "headline", "body", "link", "button", "image_url")
    ints = ("sponsor_id", "price_cents")
    new = run(repo, f"INSERT INTO sponsor_placements ({', '.join(cols)}, token, status) "
                    f"VALUES ({', '.join('?' * len(cols))}, ?, 'draft')",
              (*(f.get(c) or (0 if c in ints else "") for c in cols), secrets.token_urlsafe(24)))
    return new or 0, ""


def overlapping(repo, f: dict) -> list[dict]:
    """Bookings that could share a send with this one."""
    mine = _cities(f.get("cities", ""))
    out = []
    for p in rows(repo, "SELECT * FROM sponsor_placements WHERE edition = ? AND status != 'cancelled' "
                        "AND starts_on <= ? AND ends_on >= ?", (f["edition"], f["ends_on"], f["starts_on"])):
        theirs = _cities(p["cities"])
        if not mine or not theirs or mine & theirs:
            out.append(p)
    return out


def _cities(text: str) -> set[str]:
    return {c.strip() for c in (text or "").split(",") if c.strip()}


def is_ready(p: dict) -> bool:
    """Staff and the sponsor both approve copy. A regional or national sponsor
    in a city with an operator also needs that operator's yes."""
    return bool(p["staff_ok"] and p["sponsor_ok"] and (p["tier"] == "local" or p["operator_ok"]))


def for_date(repo, on: str) -> list[dict]:
    return [p for p in rows(repo, "SELECT * FROM sponsor_placements WHERE status != 'cancelled' "
                                  "AND starts_on <= ? AND ends_on >= ?", (on, on)) if is_ready(p)]


def choose(placements: list[dict], *, edition: str, city: str, paid: bool, lead: Optional[dict], asking: bool = True) -> dict:
    """The sponsor for each slot in one send: {'top': ..., 'mid': ..., 'bottom': ...}.
    Paying readers see none. Unsold slots get a TrueFans house ad. With `asking` off (the public
    /advertise page is switched off) a music edition's unsold bottom slot stays empty rather than link to it."""
    if paid:
        return {}
    out: dict = {}
    used: set[str] = set()
    rank = {"local": 0, "regional": 1, "national": 2}       # local relationships come first
    for p in sorted(placements, key=lambda p: (rank[p["tier"]], p["id"])):
        cities = _cities(p["cities"])
        if p["edition"] != edition or p["position"] in out or (cities and city not in cities):
            continue
        if p["category"] and p["category"] in used:
            continue
        if p["venue_id"] and lead and lead.get("venue_id") and lead["venue_id"] != p["venue_id"]:
            continue                                         # never beside a rival venue's lead story
        out[p["position"]] = p
        used.add(p["category"])
    general = bool(EDITIONS.get(edition)) and EDITIONS[edition].brand == "general"
    for position in ("mid", "bottom"):
        if position == "bottom" and not asking and not general:
            continue
        out.setdefault(position, house(position, edition))
    return out


def split(repo, start: str, end: str) -> list[dict]:
    """Who is owed what for placements that ended in this period.

    Local: 70% to the city's operator, 30% to TrueFans. Regional and national:
    each city's share follows its delivered sends, and its operator gets 30% of it.
    """
    out = []
    for p in rows(repo, "SELECT * FROM sponsor_placements WHERE status != 'cancelled' AND ends_on >= ? AND ends_on <= ? "
                        "AND price_cents > 0", (start, end)):
        pct = OPERATOR_SHARE[p["tier"]]
        delivered = rows(repo, "SELECT city, COUNT(*) AS n FROM network_events WHERE event = 'sponsor delivered' "
                               "AND placement_id = ? GROUP BY city", (p["id"],))
        if p["tier"] == "local" and not delivered:
            delivered = [{"city": sorted(_cities(p["cities"]))[0], "n": 1}]
        total = sum(d["n"] for d in delivered)
        left = p["price_cents"]
        for d in delivered:
            share = round(p["price_cents"] * d["n"] / total)
            operator = round(share * pct / 100) if d["city"] else 0     # readers with no city have no operator
            left -= operator
            out.append({"placement": p["id"], "sponsor": p["sponsor_name"], "tier": p["tier"],
                        "city": d["city"] or "no city", "delivered": d["n"], "share_cents": share, "operator_cents": operator})
        out.append({"placement": p["id"], "sponsor": p["sponsor_name"], "tier": p["tier"], "city": "TrueFans",
                    "delivered": total, "share_cents": left, "operator_cents": 0})
    return out
