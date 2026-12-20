"""Front Row, Industry Pro and the venue fee, on Stripe's hosted checkout.

Each is behind its own flag. With a flag off there is no checkout, no upgrade
line and no paid-only item for that tier. Keys come from the server's
environment only: STRIPE_SECRET_KEY and STRIPE_WEBHOOK_SECRET.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import os
import time
from datetime import datetime, timezone
from typing import Optional

from weeklyamp.core.feature_flags import FeatureFlag as F
from weeklyamp.network import readers as rd
from weeklyamp.network.editions import one, repo_conn, rows, run

logger = logging.getLogger(__name__)

TIERS = {
    "front_row": {"name": "Front Row", "cents": 500, "flag": F.PAID_FRONT_ROW, "reader_pays_fee": True,
                  "what": ["No ads", "Presale codes", "Monthly guest-list draw", "Voice notes from featured artists"]},
    "industry_pro": {"name": "Industry Pro", "cents": 1000, "flag": F.PAID_INDUSTRY_PRO, "reader_pays_fee": False,
                     "what": ["The full Industry Brief", "Draw data by artist and city", "Early access to the Who's Booking list"]},
    "venue": {"name": "Venue What's On", "cents": 5000, "flag": F.VENUE_BILLING, "reader_pays_fee": False,
              "what": ["Your own newsletter in your venue's name", "Built from your calendar", "Your list to keep"]},
}
ARTIST_SHARE_PCT = 92


def fee_cents(cents: int) -> int:
    """The card fee on top, at Stripe's standard 2.9% + 30c, so TrueFans nets the price."""
    return math.ceil((cents + 30) / (1 - 0.029)) - cents


def configured() -> bool:
    return bool(os.getenv("STRIPE_SECRET_KEY"))


def _stripe(path: str, data: dict) -> dict:
    import httpx
    r = httpx.post(f"https://api.stripe.com/v1/{path}", data=data, auth=(os.environ["STRIPE_SECRET_KEY"], ""), timeout=20)
    r.raise_for_status()
    return r.json()


def checkout_url(repo, reader: dict, tier: str, site: str) -> str:
    """Start a hosted monthly checkout and return its address."""
    t = TIERS[tier]
    lines = [(t["name"], t["cents"])] + ([("Card fee", fee_cents(t["cents"]))] if t["reader_pays_fee"] else [])
    data = {"mode": "subscription", "customer_email": reader["email"], "client_reference_id": str(reader["id"]),
            "success_url": f"{site}/d/me/{reader['unsubscribe_token']}?joined={tier}",
            "cancel_url": f"{site}/d/me/{reader['unsubscribe_token']}",
            "metadata[tier]": tier, "metadata[reader]": str(reader["id"]),
            "subscription_data[metadata][tier]": tier, "subscription_data[metadata][reader]": str(reader["id"])}
    for n, (name, cents) in enumerate(lines):
        data |= {f"line_items[{n}][quantity]": "1", f"line_items[{n}][price_data][currency]": "usd",
                 f"line_items[{n}][price_data][unit_amount]": str(cents),
                 f"line_items[{n}][price_data][recurring][interval]": "month",
                 f"line_items[{n}][price_data][product_data][name]": name}
    return _stripe("checkout/sessions", data)["url"]


def cancel(repo, subscriber_id: int, tier: str) -> bool:
    sub = one(repo, "SELECT * FROM network_subscriptions WHERE subscriber_id = ? AND tier = ?", (subscriber_id, tier))
    if not sub or not sub["stripe_subscription"]:
        return False
    _stripe(f"subscriptions/{sub['stripe_subscription']}", {"cancel_at_period_end": "true"})
    run(repo, "UPDATE network_subscriptions SET status = 'ending' WHERE id = ?", (sub["id"],))
    return True


def verify(payload: bytes, header: str, secret: str, now: Optional[float] = None) -> bool:
    """Stripe's webhook signature, with its five-minute replay window."""
    parts = [p.split("=", 1) for p in (header or "").split(",") if "=" in p]
    stamps = [v for k, v in parts if k == "t"]
    if not secret or not stamps or not stamps[0].isdigit() or abs((now or time.time()) - int(stamps[0])) > 300:
        return False
    want = hmac.new(secret.encode(), f"{stamps[0]}.".encode() + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(want, v) for k, v in parts if k == "v1")


def set_status(repo, subscriber_id: int, tier: str, status: str, customer: str = "", subscription: str = "") -> None:
    with repo_conn(repo) as conn:
        conn.execute(
            "INSERT INTO network_subscriptions (subscriber_id, tier, status, stripe_customer, stripe_subscription) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(subscriber_id, tier) DO UPDATE SET status = excluded.status, "
            "stripe_customer = CASE WHEN excluded.stripe_customer != '' THEN excluded.stripe_customer ELSE network_subscriptions.stripe_customer END, "
            "stripe_subscription = CASE WHEN excluded.stripe_subscription != '' THEN excluded.stripe_subscription ELSE network_subscriptions.stripe_subscription END",
            (subscriber_id, tier, status, customer, subscription))
    if tier == "front_row":
        rd.save_profile(repo, subscriber_id, paid_tier="front_row" if status in ("active", "past due", "ending") else "free")


def handle_event(repo, event: dict) -> str:
    """Apply one verified Stripe event. Losing a paid tier never touches follows."""
    kind, obj = event.get("type", ""), event.get("data", {}).get("object", {})
    meta = obj.get("metadata") or {}
    if kind == "checkout.session.completed" and meta.get("tier") in TIERS:
        reader = int(meta["reader"])
        set_status(repo, reader, meta["tier"], "active", obj.get("customer") or "", obj.get("subscription") or "")
        rd.log_event(repo, "upgraded", subscriber_id=reader, value=meta["tier"])
        return "upgraded"
    sub_id = obj.get("id") if kind.startswith("customer.subscription") else obj.get("subscription") or (
        ((obj.get("parent") or {}).get("subscription_details") or {}).get("subscription"))
    sub = one(repo, "SELECT * FROM network_subscriptions WHERE stripe_subscription = ?", (sub_id or "-",))
    if not sub:
        return "ignored"
    if kind == "invoice.paid":
        set_status(repo, sub["subscriber_id"], sub["tier"], "active")
        return "paid"
    if kind == "invoice.payment_failed":
        # The first charge plus three retries. Set the retry schedule in Stripe to three over ten days.
        over = int(obj.get("attempt_count") or 1) >= 4 or not obj.get("next_payment_attempt")
        set_status(repo, sub["subscriber_id"], sub["tier"], "cancelled" if over else "past due")
        return "dropped to free" if over else "past due"
    if kind == "customer.subscription.deleted":
        set_status(repo, sub["subscriber_id"], sub["tier"], "cancelled")
        rd.log_event(repo, "cancelled", subscriber_id=sub["subscriber_id"], value=sub["tier"])
        return "cancelled"
    return "ignored"


def allocate_front_row(repo, month: str) -> dict:
    """Share each Front Row member's month with the featured artists they were
    sent: 92% to artists, 8% to TrueFans. Run once the month is over."""
    pool_cents = TIERS["front_row"]["cents"] * ARTIST_SHARE_PCT // 100
    members = rows(repo, "SELECT subscriber_id FROM network_subscriptions WHERE tier = 'front_row' "
                         "AND status IN ('active', 'ending', 'past due')")
    total, unshared = 0, 0
    for m in members:
        seen = rows(repo, "SELECT DISTINCT p.artist_ids FROM reader_seen s JOIN pool_items p ON p.id = s.item_id "
                          "WHERE s.subscriber_id = ? AND p.featured = 1 AND p.artist_ids != '' AND s.seen_at >= ? AND s.seen_at < ?",
                    (m["subscriber_id"], f"{month}-01", _next_month(month)))
        artists = sorted({a for r in seen for a in r["artist_ids"].split(",") if a})
        if not artists:
            unshared += pool_cents
            continue
        each, spare = divmod(pool_cents, len(artists))
        with repo_conn(repo) as conn:
            for n, a in enumerate(artists):
                conn.execute("INSERT INTO front_row_ledger (month, artist_ref, subscriber_id, cents) VALUES (?, ?, ?, ?) "
                             "ON CONFLICT(month, artist_ref, subscriber_id) DO NOTHING",
                             (month, a, m["subscriber_id"], each + (n < spare)))
        total += pool_cents
    return {"members": len(members), "artist_cents": total, "unshared_cents": unshared}


def _next_month(month: str) -> str:
    y, m = map(int, month.split("-"))
    return f"{y + m // 12}-{m % 12 + 1:02d}-01"


def payouts(repo, month: str) -> list[dict]:
    """What each artist is owed, for CONNECT's existing artist payouts."""
    return rows(repo, "SELECT artist_ref, COUNT(*) AS members, SUM(cents) AS cents FROM front_row_ledger "
                      "WHERE month = ? GROUP BY artist_ref ORDER BY SUM(cents) DESC", (month,))


def webhook(repo, payload: bytes, header: str) -> tuple[int, str]:
    if not verify(payload, header, os.getenv("STRIPE_WEBHOOK_SECRET", "")):
        return 400, "bad signature"
    try:
        return 200, handle_event(repo, json.loads(payload))
    except (ValueError, KeyError):
        logger.exception("Unreadable Stripe event at %s", datetime.now(timezone.utc))
        return 400, "unreadable"
