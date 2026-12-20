"""Advanced analytics routes — NPS, reports, forecasting, media kit."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse

from weeklyamp.web.deps import get_config, get_repo, render

router = APIRouter()


@router.get("/cohorts")
async def cohorts_dashboard(request: Request):
    """Subscriber retention cohort dashboard.

    Buckets active subscribers by signup month and reports how many
    are still active and how many have unsubscribed for each cohort.
    Optional ?source=<channel> filter narrows by source_channel.

    Returns JSON. The HTML dashboard can be added later — for now
    this is consumable by an internal tool or a curl call.
    """
    repo = get_repo()
    source = request.query_params.get("source", "").strip()
    conn = repo._conn()

    sql = (
        "SELECT subscribed_at, status, source_channel FROM subscribers "
        "WHERE subscribed_at IS NOT NULL"
    )
    params: tuple = ()
    if source:
        sql += " AND source_channel = ?"
        params = (source,)
    try:
        rows = conn.execute(sql, params).fetchall()
        rows = [dict(r) for r in rows]
    except Exception:
        rows = []

    # Bucket by year-month of signup
    cohorts: dict[str, dict[str, int]] = {}
    for r in rows:
        ts = r.get("subscribed_at")
        if not ts:
            continue
        # Cope with both datetime objects (postgres) and ISO strings (sqlite)
        try:
            if isinstance(ts, str):
                month = ts[:7]  # YYYY-MM
            else:
                month = ts.strftime("%Y-%m")
        except Exception:
            continue
        bucket = cohorts.setdefault(
            month, {"signups": 0, "active": 0, "unsubscribed": 0}
        )
        bucket["signups"] += 1
        if r.get("status") == "active":
            bucket["active"] += 1
        elif r.get("status") == "unsubscribed":
            bucket["unsubscribed"] += 1

    # Sources distribution
    sources: dict[str, int] = {}
    for r in rows:
        src = r.get("source_channel") or "(unknown)"
        sources[src] = sources.get(src, 0) + 1

    conn.close()

    # Build sorted cohort list with retention rate
    cohort_list = []
    for month in sorted(cohorts.keys(), reverse=True):
        c = cohorts[month]
        signups = c["signups"]
        retention = round(c["active"] / signups * 100, 1) if signups else 0.0
        cohort_list.append({
            "month": month,
            "signups": signups,
            "active": c["active"],
            "unsubscribed": c["unsubscribed"],
            "retention_pct": retention,
        })

    return JSONResponse({
        "filter_source": source or None,
        "cohorts": cohort_list,
        "sources": sorted(
            [{"source": k, "count": v} for k, v in sources.items()],
            key=lambda x: -x["count"],
        ),
        "total_subscribers": sum(c["signups"] for c in cohort_list),
    })


@router.get("/sections-heatmap")
async def section_engagement_heatmap(request: Request):
    """Per-section engagement heatmap.

    Returns aggregate sends, opens, clicks per section across the last
    30 days, sorted by click rate. Highlights which sections drive
    engagement and which drag it down.
    """
    repo = get_repo()
    cutoff = (datetime.utcnow() - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
    conn = repo._conn()
    rows: list[dict] = []
    try:
        # section_engagement_scores is the materialised aggregate; fall back
        # to live event counting if the score table is empty.
        score_rows = conn.execute(
            "SELECT section_slug, sends, opens, clicks "
            "FROM section_engagement_scores ORDER BY clicks DESC LIMIT 100"
        ).fetchall()
        rows = [dict(r) for r in score_rows]
    except Exception:
        try:
            ev_rows = conn.execute(
                "SELECT section_slug, event_type, COUNT(*) as n "
                "FROM section_engagement_events WHERE occurred_at >= ? "
                "GROUP BY section_slug, event_type",
                (cutoff,),
            ).fetchall()
            buckets: dict[str, dict[str, int]] = {}
            for r in ev_rows:
                rd = dict(r)
                slug = rd["section_slug"]
                b = buckets.setdefault(slug, {"sends": 0, "opens": 0, "clicks": 0})
                et = rd["event_type"]
                if et in b:
                    b[et] += int(rd["n"] or 0)
            rows = [{"section_slug": k, **v} for k, v in buckets.items()]
        except Exception:
            rows = []
    conn.close()

    # Compute click + open rates per section
    sections = []
    for r in rows:
        sends = max(int(r.get("sends") or 0), 1)
        opens = int(r.get("opens") or 0)
        clicks = int(r.get("clicks") or 0)
        sections.append({
            "section_slug": r.get("section_slug"),
            "sends": sends,
            "opens": opens,
            "clicks": clicks,
            "open_rate_pct": round(opens / sends * 100, 1),
            "click_rate_pct": round(clicks / sends * 100, 1),
        })
    sections.sort(key=lambda s: -s["click_rate_pct"])
    return JSONResponse({
        "window_days": 30,
        "section_count": len(sections),
        "sections": sections,
    })

@router.get("/", response_class=HTMLResponse)
async def analytics_hub(request: Request):
    repo = get_repo()
    config = get_config()
    from weeklyamp.content.analytics_tools import calculate_nps, generate_content_report, forecast_revenue
    nps = calculate_nps(repo)
    content_report = generate_content_report(repo)
    forecasts = forecast_revenue(repo, months=12)
    return HTMLResponse(render("analytics_hub.html",
        nps=nps, content_report=content_report, forecasts=forecasts, config=config))

@router.get("/media-kit", response_class=HTMLResponse)
async def media_kit_download(request: Request):
    """A printable media kit for sponsor pitches.

    Every figure comes from the same source as the public /advertise page:
    the real list size, the editions DISPATCH sells, the rate card from
    config, and open/click rates only once sends have been measured. It used
    to carry a made-up audience breakdown and a fixed "3 editions"; a
    sponsor deciding whether to buy must never see invented numbers.
    """
    from html import escape

    from weeklyamp.content.sponsor_rates import RateCardEngine

    repo = get_repo()
    config = get_config()
    kit = RateCardEngine(repo, config.sponsor_portal).get_media_kit_data()
    e = lambda v: escape(str(v))

    tiles = [(f"{kit['total_subscribers']:,}", "Readers"), (str(kit["edition_count"]), "Editions"),
             (str(kit["issues_per_week"]), "Issues a week, each audience edition")]
    if kit["avg_open_rate"] is not None:
        tiles.append((f"{kit['avg_open_rate']}%",
                      f"Average opens, {kit['issues_measured']} issues measured"))
    tile_html = "".join(f'<div class="stat-box"><div class="number">{n}</div><div class="label">{e(l)}</div></div>' for n, l in tiles)
    ed_rows = "".join(f"<tr><td><strong>{e(ed['name'])}</strong></td><td>{e(ed['description'])}</td></tr>" for ed in kit["editions"])
    rate_rows = "".join(
        f"<tr><td>{e(r['label'])}</td><td>${r['cpm']:,.2f}</td><td>${r['per_issue']:,.2f}</td><td>${r['per_week']:,.2f}</td><td>${r['per_month']:,.2f}</td></tr>"
        for r in kit["rates"].values())
    weekly_off = int(round((1 - config.sponsor_portal.weekly_discount) * 100))
    monthly_off = int(round((1 - config.sponsor_portal.monthly_discount) * 100))
    measured = ("" if kit["avg_open_rate"] is not None else
                "<p><em>Open and click rates appear here once issues have been sent and measured.</em></p>")

    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>TrueFans DISPATCH — Media Kit</title>
<link rel="stylesheet" href="/static/dispatch.css">
<style>
body {{ max-width: 820px; margin: 40px auto; padding: 0 24px; line-height: 1.6; }}
h1 {{ font: 900 clamp(32px, 6vw, 48px)/.95 var(--display, sans-serif); text-transform: uppercase; border-bottom: 3px solid #1F5E3D; padding-bottom: 12px; }}
h2 {{ font: 800 22px/1.1 var(--display, sans-serif); text-transform: uppercase; margin-top: 32px; }}
.stat-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 16px; margin: 24px 0; }}
.stat-box {{ background: #fff; border: 1px solid #D9D6CC; border-radius: 14px; padding: 20px; text-align: center; }}
.stat-box .number {{ font: 900 34px/1.05 var(--display, sans-serif); color: #1F5E3D; }}
.stat-box .label {{ font-size: 13px; color: #5C5A52; margin-top: 4px; }}
.wrap {{ overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; margin: 16px 0; }}
th, td {{ padding: 10px 12px; text-align: left; border-bottom: 1px solid #D9D6CC; font-size: 14px; }}
th {{ font: 500 11px/1.2 var(--font-mono, monospace); letter-spacing: .1em; text-transform: uppercase; color: #5C5A52; }}
.footer {{ margin-top: 40px; padding-top: 20px; border-top: 2px solid #D9D6CC; font-size: 13px; color: #5C5A52; }}
</style></head><body>
<h1>TrueFans DISPATCH — Media Kit</h1>
<p><strong>{e(config.newsletter.name)}</strong> — {e(config.newsletter.tagline)}</p>

<div class="stat-grid">{tile_html}</div>
{measured}
<h2>Our Editions</h2>
<div class="wrap"><table>
<tr><th>Edition</th><th>Who reads it</th></tr>
{ed_rows}
</table></div>

<h2>Sponsor Rates</h2>
<p>Priced at {kit['rates_priced_at']:,} readers{' (the card prices per 1,000 until the list passes that)' if kit['rates_per_thousand'] else ''}.</p>
<div class="wrap"><table>
<tr><th>Position</th><th>CPM</th><th>Per issue</th><th>Per week</th><th>Per month</th></tr>
{rate_rows}
</table></div>
<p><em>Volume discounts: {weekly_off}% off weekly bookings, {monthly_off}% off monthly commitments.</em></p>

<h2>Contact</h2>
<p>Website: <strong>{e(config.site_domain)}/advertise</strong></p>

<div class="footer">
<p>Generated on {__import__('datetime').datetime.utcnow().strftime('%B %d, %Y')} | {e(config.newsletter.name)}</p>
</div>
</body></html>"""

    return HTMLResponse(html)
