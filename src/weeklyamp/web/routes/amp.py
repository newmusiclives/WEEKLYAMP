"""Review desk for the TrueFans AMP, Magazine edition (/admin/amp).

Generate an issue, watch it research and write, read both renders side by
side (DISPATCH email and Beehiiv draft body), work through the fact-check
flags, edit any section, approve, then deliver by either path.

Pages are plain server-rendered HTML with inline styles: the CSP blocks
inline script, and nothing here needs JS. While an issue is generating
the page refreshes itself with a meta tag.
"""

from __future__ import annotations

import html
import json
import logging
from datetime import date, datetime

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from weeklyamp.content import amp_magazine as amp
from weeklyamp.web.deps import get_config, get_repo
from weeklyamp.web.security import is_authenticated

logger = logging.getLogger(__name__)

admin_router = APIRouter()

_STATUS_COLORS = {
    "queued": "#9ca3af", "generating": "#d97706", "draft": "#2563eb",
    "approved": "#16a34a", "sent": "#0B0A0A", "failed": "#dc2626",
}
_SEV_COLORS = {"high": "#dc2626", "medium": "#d97706", "low": "#6b7280"}

_BTN = ("border:none;padding:8px 16px;border-radius:6px;cursor:pointer;font-size:13px;"
        "font-family:inherit;")


def _e(v) -> str:
    return html.escape(str(v if v is not None else ""), quote=True)


def _guard(request: Request) -> Response | None:
    if not is_authenticated(request):
        return RedirectResponse("/login", status_code=302)
    return None


def _csrf(request: Request) -> str:
    return f'<input type="hidden" name="csrf_token" value="{_e(request.cookies.get("_csrf", ""))}">'


def _form(request: Request, action: str, label: str, color: str = "#0B0A0A",
          fields: str = "", confirm_note: str = "") -> str:
    note = f'<span style="font-size:12px;color:#6b7280;margin-left:8px;">{_e(confirm_note)}</span>' if confirm_note else ""
    return (f'<form method="post" action="{action}" style="display:inline-block;margin:0 8px 8px 0;">'
            f'{_csrf(request)}{fields}<button type="submit" style="{_BTN}background:{color};color:#fff;">'
            f'{_e(label)}</button>{note}</form>')


def _page(title: str, body: str, refresh: bool = False) -> HTMLResponse:
    meta = '<meta http-equiv="refresh" content="10">' if refresh else ""
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">{meta}
<title>{_e(title)} &mdash; AMP Magazine</title></head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;background:#f9fafb;
             margin:0;padding:28px 20px;color:#1a1a1a;">
<div style="max-width:1400px;margin:0 auto;">{body}</div></body></html>""")


def _banner(message: str = "", error: str = "") -> str:
    if message:
        return (f'<div style="background:#dcfce7;color:#166534;padding:12px 16px;border-radius:6px;'
                f'margin-bottom:18px;">{_e(message)}</div>')
    if error:
        return (f'<div style="background:#fee2e2;color:#991b1b;padding:12px 16px;border-radius:6px;'
                f'margin-bottom:18px;">{_e(error)}</div>')
    return ""


def _status_pill(status: str) -> str:
    return (f'<span style="background:{_STATUS_COLORS.get(status, "#9ca3af")};color:#fff;padding:2px 10px;'
            f'border-radius:12px;font-size:11px;text-transform:uppercase;">{_e(status)}</span>')


def _card(inner: str) -> str:
    return f'<div style="background:#fff;border-radius:8px;padding:20px;margin-bottom:20px;">{inner}</div>'


# ---------------------------------------------------------------------
# Index
# ---------------------------------------------------------------------

def _render_index(request: Request, message: str = "", error: str = "") -> HTMLResponse:
    repo, config = get_repo(), get_config()
    issues = amp.list_issues(repo)
    pack = amp.load_style_pack()
    next_date = amp.next_send_date(config)
    partner = amp.pick_partner(config, amp.next_issue_number(repo))
    partners = [p["name"] for p in pack.get("partners", []) if any(c.isalpha() for c in p.get("name", ""))]
    partner_opts = '<option value="">Rotation' + (f" (this week: {_e(partner['name'])})" if partner else "") + "</option>"
    partner_opts += "".join(f'<option value="{_e(n)}">{_e(n)}</option>' for n in partners)
    generating = any(i["status"] in ("generating", "queued") for i in issues)

    rows = []
    for i in issues:
        cost = f"${(i.get('cost_cents') or 0) / 100:.2f}"
        rows.append(
            f"<tr><td style='padding:10px;border-bottom:1px solid #eee;white-space:nowrap;'>{_e(i['issue_date'])}</td>"
            f"<td style='padding:10px;border-bottom:1px solid #eee;'>#{i['issue_number']}</td>"
            f"<td style='padding:10px;border-bottom:1px solid #eee;'>{_e(i['theme'])}</td>"
            f"<td style='padding:10px;border-bottom:1px solid #eee;'>{_status_pill(i['status'])}"
            f"<div style='font-size:12px;color:#6b7280;margin-top:4px;'>{_e(i['progress'])}</div></td>"
            f"<td style='padding:10px;border-bottom:1px solid #eee;text-align:right;'>{i.get('flag_count') or 0}</td>"
            f"<td style='padding:10px;border-bottom:1px solid #eee;text-align:right;'>{cost}</td>"
            f"<td style='padding:10px;border-bottom:1px solid #eee;'>"
            f"<a href='/admin/amp/{i['id']}' style='color:#2563eb;text-decoration:none;'>Review &rarr;</a></td></tr>"
        )
    notes = "".join(
        f'<label style="display:block;font-size:13px;margin:8px 0 2px;color:#374151;">{_e(amp.SECTION_NAMES[k])} '
        f'<span style="color:#9ca3af;">(optional note)</span></label>'
        f'<input name="hint_{k}" style="width:100%;padding:7px;border:1px solid #d1d5db;border-radius:4px;" '
        f'placeholder="e.g. a subject, a link, an angle">'
        for k in amp.AI_SECTIONS
    )
    beehiiv_state = "set" if config.amp.beehiiv_api_key else "not set"
    email_state = "on" if config.email.enabled else "off"
    body = f"""
<a href="/dashboard" style="color:#6b7280;text-decoration:none;font-size:14px;">&larr; Dashboard</a>
<h1 style="font-size:26px;margin:12px 0 4px;">The TrueFans AMP &mdash; Magazine builder</h1>
<p style="color:#6b7280;font-size:14px;margin:0 0 20px;">
  Written in Paul's voice from the {pack.get("issue_count", 0)}-issue archive. Every issue waits here for approval.
  Style pack last issue: #{pack.get("last_issue_number", 0)} &middot; Model: {_e(config.amp.model)} &middot;
  Beehiiv key: {beehiiv_state} &middot; DISPATCH email: {email_state}</p>
{_banner(message, error)}
{_card(f'''<h2 style="font-size:16px;margin:0 0 12px;">Generate an issue</h2>
<form method="post" action="/admin/amp/generate">{_csrf(request)}
  <div style="display:flex;gap:16px;flex-wrap:wrap;">
    <div><label style="display:block;font-size:13px;margin-bottom:2px;">Send date</label>
      <input type="date" name="issue_date" value="{next_date.isoformat()}" style="padding:7px;border:1px solid #d1d5db;border-radius:4px;"></div>
    <div style="flex:1;min-width:220px;"><label style="display:block;font-size:13px;margin-bottom:2px;">Theme <span style="color:#9ca3af;">(blank = let it choose)</span></label>
      <input name="theme" style="width:100%;padding:7px;border:1px solid #d1d5db;border-radius:4px;" placeholder="e.g. Generosity"></div>
    <div><label style="display:block;font-size:13px;margin-bottom:2px;">Partner block</label>
      <select name="partner" style="padding:7px;border:1px solid #d1d5db;border-radius:4px;max-width:320px;">{partner_opts}</select></div>
  </div>
  {notes}
  <button type="submit" style="{_BTN}background:#0B0A0A;color:#FFCC00;margin-top:14px;">Research &amp; write the issue</button>
  <span style="font-size:12px;color:#6b7280;margin-left:8px;">Takes several minutes. About $5&ndash;8 of API usage per issue (first live run: ~$7).</span>
</form>''')}
{_card(f'''<h2 style="font-size:16px;margin:0 0 12px;">Issues</h2>
<table style="width:100%;border-collapse:collapse;font-size:14px;">
<tr style="text-align:left;color:#6b7280;font-size:12px;text-transform:uppercase;">
<th style="padding:10px;">Date</th><th style="padding:10px;">Issue</th><th style="padding:10px;">Theme</th>
<th style="padding:10px;">Status</th><th style="padding:10px;text-align:right;">Flags</th>
<th style="padding:10px;text-align:right;">Cost</th><th></th></tr>
{"".join(rows) or "<tr><td colspan='7' style='padding:16px;color:#9ca3af;'>Nothing yet.</td></tr>"}
</table>''')}"""
    return _page("AMP Magazine", body, refresh=generating)


@admin_router.get("/amp", response_class=HTMLResponse)
async def amp_index(request: Request) -> Response:
    return _guard(request) or _render_index(request)


@admin_router.post("/amp/generate")
async def amp_generate(request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    form = await request.form()
    repo, config = get_repo(), get_config()
    try:
        on_date = datetime.strptime(str(form.get("issue_date", "")), "%Y-%m-%d").date()
    except ValueError:
        return _render_index(request, error="Pick a valid send date.")
    hints = {k: str(form.get(f"hint_{k}", "")).strip() for k in amp.AI_SECTIONS}
    existing = amp.get_issue_for_date(repo, on_date)
    if existing and existing["status"] == "sent":
        return _render_index(request, error=f"The {on_date} issue has already been sent.")
    if existing and existing["status"] == "generating":
        return _render_index(request, error=f"The {on_date} issue is already being written.")
    if existing:
        # Regenerating a date reuses its number but takes the new request.
        conn = repo._conn()
        try:
            conn.execute("UPDATE amp_issues SET request_json = ? WHERE id = ?",
                         (json.dumps({"theme_hint": str(form.get("theme", "")).strip(),
                                      "partner": str(form.get("partner", "")), "hints": hints}),
                          existing["id"]))
            conn.commit()
        finally:
            conn.close()
        issue = existing
    else:
        issue = amp.create_issue(repo, on_date, theme_hint=str(form.get("theme", "")).strip(),
                                 partner_name=str(form.get("partner", "")), hints=hints)
    amp.start_generation(repo, config, issue["id"])
    return RedirectResponse(f"/admin/amp/{issue['id']}", status_code=303)


# ---------------------------------------------------------------------
# Review page
# ---------------------------------------------------------------------

def _flags_html(flags: list[dict]) -> str:
    if not flags:
        return '<p style="color:#16a34a;font-size:13px;margin:6px 0;">No flags.</p>'
    order = {"high": 0, "medium": 1, "low": 2}
    items = []
    for f in sorted(flags, key=lambda f: order.get(f.get("severity"), 3)):
        sev = f.get("severity", "low")
        excerpt = f'<div style="font-style:italic;color:#374151;margin-top:2px;">&ldquo;{_e(f.get("excerpt"))}&rdquo;</div>' \
            if f.get("excerpt") else ""
        note = f' <span style="color:#9ca3af;">({_e(f["note"])})</span>' if f.get("note") else ""
        items.append(
            f'<li style="margin:0 0 10px;font-size:13px;line-height:1.45;">'
            f'<strong style="color:{_SEV_COLORS.get(sev, "#6b7280")};text-transform:uppercase;font-size:11px;">'
            f'{_e(sev)}</strong> <span style="color:#9ca3af;font-size:11px;">{_e(f.get("check", ""))}</span>'
            f'{note}<div>{_e(f.get("problem"))}</div>{excerpt}</li>')
    return f'<ul style="padding-left:18px;margin:6px 0;">{"".join(items)}</ul>'


def _render_issue(request: Request, issue_id: int, message: str = "", error: str = "") -> HTMLResponse:
    repo, config = get_repo(), get_config()
    issue = amp.get_issue(repo, issue_id)
    if not issue:
        return HTMLResponse("<p>Not found.</p>", status_code=404)
    status = issue["status"]
    plan = json.loads(issue.get("plan_json") or "{}")
    sections = json.loads(issue.get("sections_json") or "{}")
    flags = json.loads(issue.get("flags_json") or "{}")
    partner = json.loads(issue.get("partner_json") or "null")
    busy = status in ("queued", "generating")
    iid = issue["id"]

    actions = []
    if not busy and status != "sent":
        if status == "draft":
            actions.append(_form(request, f"/admin/amp/{iid}/approve", "Approve", "#16a34a"))
        actions.append(_form(request, f"/admin/amp/{iid}/regenerate", "Rewrite whole issue", "#6b7280",
                             confirm_note="replaces every section"))
    if status in ("draft", "approved"):
        actions.append(_form(request, f"/admin/amp/{iid}/beehiiv", "Push to Beehiiv as draft", "#d97706"))
        tests = ", ".join(config.amp.test_recipients)
        actions.append(
            f'<form method="post" action="/admin/amp/{iid}/test" style="display:inline-block;margin:0 8px 8px 0;">'
            f'{_csrf(request)}<input name="emails" value="{_e(tests)}" placeholder="you@example.com" '
            f'style="padding:7px;border:1px solid #d1d5db;border-radius:4px;width:220px;"> '
            f'<button type="submit" style="{_BTN}background:#2563eb;color:#fff;">Send DISPATCH test</button></form>')
    if status == "approved":
        actions.append(_form(request, f"/admin/amp/{iid}/send", "Send via DISPATCH to AMP edition", "#0B0A0A",
                             confirm_note=f"edition '{config.amp.edition_slug}'"))

    beehiiv_line = ""
    if issue.get("beehiiv_post_id"):
        link = f' &middot; <a href="{_e(issue["beehiiv_url"])}" target="_blank">open</a>' if issue.get("beehiiv_url") else ""
        beehiiv_line = (f'<p style="font-size:13px;margin:6px 0 0;">Beehiiv draft created {_e(issue["beehiiv_pushed_at"][:16])} '
                        f'(post {_e(issue["beehiiv_post_id"])}){link}</p>')

    sec_cards = []
    for key in amp.AI_SECTIONS:
        sec = sections.get(key)
        if not sec:
            continue
        sec_flags = flags.get(key, [])
        n_serious = sum(1 for f in sec_flags if f.get("severity") in ("high", "medium"))
        teaser_text = "\n\n".join(sec.get("teaser") or [])
        edit = ""
        if status in ("draft", "approved", "failed"):
            edit = f"""<details style="margin-top:10px;"><summary style="cursor:pointer;font-size:13px;color:#2563eb;">Edit this section</summary>
<form method="post" action="/admin/amp/{iid}/section/{key}" style="margin-top:10px;">{_csrf(request)}
<label style="font-size:12px;color:#6b7280;">Title</label>
<input name="title" value="{_e(sec.get('title'))}" style="width:100%;padding:7px;border:1px solid #d1d5db;border-radius:4px;margin-bottom:8px;">
<label style="font-size:12px;color:#6b7280;">Subtitle (italic line, optional)</label>
<input name="subtitle" value="{_e(sec.get('subtitle'))}" style="width:100%;padding:7px;border:1px solid #d1d5db;border-radius:4px;margin-bottom:8px;">
<label style="font-size:12px;color:#6b7280;">Teaser (bold-italic lead-in; blank line between paragraphs)</label>
<textarea name="teaser" rows="4" style="width:100%;padding:7px;border:1px solid #d1d5db;border-radius:4px;margin-bottom:8px;font-family:inherit;">{_e(teaser_text)}</textarea>
<label style="font-size:12px;color:#6b7280;">Body (AMP markup: **bold**, ***bold italic***, *italic*, [label](url), lines starting "• ", pull quotes as &gt; lines)</label>
<textarea name="body" rows="22" style="width:100%;padding:7px;border:1px solid #d1d5db;border-radius:4px;font-family:ui-monospace,Menlo,monospace;font-size:13px;">{_e(sec.get('body'))}</textarea>
<button type="submit" style="{_BTN}background:#0B0A0A;color:#fff;margin-top:8px;">Save edit</button>
<span style="font-size:12px;color:#6b7280;">Re-runs the link/quote/banned-word checks. Saving un-approves the issue.</span>
</form></details>
<div style="margin-top:8px;">{_form(request, f"/admin/amp/{iid}/rewrite/{key}", "Rewrite this section", "#6b7280")}</div>"""
        sources = "".join(
            f'<li style="font-size:12px;"><a href="{_e(s.get("url"))}" target="_blank" style="color:#2563eb;">'
            f'{_e(s.get("url"))}</a> &mdash; {_e(s.get("used_for"))}</li>'
            for s in (sec.get("sources") or []) if isinstance(s, dict)
        )
        sec_cards.append(_card(
            f'<h3 style="font-size:15px;margin:0 0 2px;">{_e(amp.SECTION_NAMES[key])}: {_e(sec.get("title"))}</h3>'
            f'<div style="font-size:12px;color:#6b7280;margin-bottom:6px;">{amp.word_count(sec.get("body", ""))} words &middot; '
            f'{n_serious} flag(s) to review</div>'
            f'{_flags_html(sec_flags)}'
            + (f'<details><summary style="cursor:pointer;font-size:13px;color:#6b7280;">Sources the writer cited</summary>'
               f'<ul style="padding-left:18px;">{sources}</ul></details>' if sources else "")
            + edit
        ))

    plan_rows = "".join(
        f'<li style="font-size:13px;margin-bottom:4px;"><strong>{_e(amp.SECTION_NAMES.get(k, k))}:</strong> '
        f'{_e(v.get("subject"))} <span style="color:#6b7280;">&mdash; {_e(v.get("angle"))}</span></li>'
        for k, v in (plan.get("sections") or {}).items() if isinstance(v, dict)
    )
    tokens = f"{(issue.get('input_tokens') or 0):,} in / {(issue.get('output_tokens') or 0):,} out"
    previews = ""
    if issue.get("html_content"):
        previews = _card(f"""<h2 style="font-size:16px;margin:0 0 12px;">Side by side</h2>
<div style="display:flex;gap:16px;flex-wrap:wrap;">
  <div style="flex:1;min-width:380px;"><div style="font-size:13px;margin-bottom:6px;"><strong>DISPATCH email</strong>
    &middot; <a href="/admin/amp/preview/{iid}/email" target="_blank">open</a></div>
    <iframe src="/admin/amp/preview/{iid}/email" style="width:100%;height:900px;border:1px solid #e5e7eb;border-radius:6px;"></iframe></div>
  <div style="flex:1;min-width:380px;"><div style="font-size:13px;margin-bottom:6px;"><strong>Beehiiv draft body</strong>
    (Beehiiv adds its own header and footer) &middot; <a href="/admin/amp/preview/{iid}/beehiiv" target="_blank">open</a></div>
    <iframe src="/admin/amp/preview/{iid}/beehiiv" style="width:100%;height:900px;border:1px solid #e5e7eb;border-radius:6px;"></iframe></div>
</div>""")

    err = f'<p style="color:#dc2626;font-size:13px;">{_e(issue["error"])}</p>' if issue.get("error") else ""
    body = f"""
<a href="/admin/amp" style="color:#6b7280;text-decoration:none;font-size:14px;">&larr; All issues</a>
<h1 style="font-size:24px;margin:12px 0 4px;">{_e(amp.issue_title(config, issue["issue_number"]))}</h1>
<p style="margin:0 0 16px;font-size:14px;color:#6b7280;">{_e(issue["issue_date"])} &middot; {_status_pill(status)}
 &middot; {_e(issue["progress"])} &middot; Theme: <strong style="color:#1a1a1a;">{_e(issue["theme"] or "—")}</strong>
 &middot; Partner: {_e((partner or {}).get("name", "none"))} &middot; {issue.get("flag_count") or 0} flag(s)
 &middot; ${(issue.get("cost_cents") or 0) / 100:.2f} ({tokens}, {issue.get("web_searches") or 0} searches)</p>
{_banner(message, error)}{err}
{_card('<div>' + "".join(actions) + '</div>' + beehiiv_line) if actions or beehiiv_line else ""}
{_card(f'<h2 style="font-size:16px;margin:0 0 8px;">Plan</h2><p style="font-size:13px;margin:0 0 8px;">{_e(plan.get("theme_line"))}</p><ul style="padding-left:18px;margin:0;">{plan_rows}</ul>') if plan_rows else ""}
{previews}
{"".join(sec_cards)}"""
    return _page(f"Issue {issue['issue_number']}", body, refresh=busy)


@admin_router.get("/amp/{issue_id}", response_class=HTMLResponse)
async def amp_issue(issue_id: int, request: Request) -> Response:
    return _guard(request) or _render_issue(request, issue_id)


@admin_router.get("/amp/preview/{issue_id}/{kind}", response_class=HTMLResponse)
async def amp_preview(issue_id: int, kind: str, request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    issue = amp.get_issue(get_repo(), issue_id)
    if not issue:
        return HTMLResponse("<p>Not found.</p>", status_code=404)
    if kind == "email":
        return HTMLResponse(issue["html_content"].replace("{{ unsubscribe_url }}", "#"))
    if kind == "beehiiv":
        # Approximates Beehiiv's post page so the body can be judged in place.
        return HTMLResponse(
            '<!DOCTYPE html><html><head><meta charset="UTF-8"><style>'
            "body{margin:0;background:#fff;font-family:Verdana,Geneva,sans-serif;color:#222;}"
            ".wrap{max-width:670px;margin:0 auto;padding:24px 20px;font-size:16px;line-height:1.6;}"
            ".bar{background:#0B0A0A;color:#fff;padding:14px 20px;font-size:14px;}"
            ".bar b{color:#FFCC00;} a{color:#0B0A0A;} hr{border:none;border-top:1px solid #E5E7EB;margin:24px 0;}"
            "</style></head><body><div class='bar'>the TrueFans <b>AMP</b> &middot; Beehiiv preview</div>"
            f"<div class='wrap'><h1 style='font-size:26px;'>{_e(amp.issue_title(get_config(), issue['issue_number']))}</h1>"
            f"{issue['beehiiv_html']}</div></body></html>")
    return HTMLResponse("<p>Unknown preview.</p>", status_code=404)


# ---------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------

@admin_router.post("/amp/{issue_id}/approve")
async def amp_approve(issue_id: int, request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    ok = amp.approve(get_repo(), issue_id)
    return _render_issue(request, issue_id, message="Approved." if ok else "",
                         error="" if ok else "Only a draft can be approved.")


@admin_router.post("/amp/{issue_id}/regenerate")
async def amp_regenerate(issue_id: int, request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    started = amp.start_generation(get_repo(), get_config(), issue_id)
    if not started:
        return _render_issue(request, issue_id, error="Can't regenerate this issue right now.")
    return RedirectResponse(f"/admin/amp/{issue_id}", status_code=303)


@admin_router.post("/amp/{issue_id}/rewrite/{key}")
async def amp_rewrite_section(issue_id: int, key: str, request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    if key not in amp.AI_SECTIONS:
        return _render_issue(request, issue_id, error="Unknown section.")
    started = amp.start_generation(get_repo(), get_config(), issue_id, sections_only=[key])
    if not started:
        return _render_issue(request, issue_id, error="Can't rewrite right now.")
    return RedirectResponse(f"/admin/amp/{issue_id}", status_code=303)


@admin_router.post("/amp/{issue_id}/section/{key}")
async def amp_edit_section(issue_id: int, key: str, request: Request,
                           title: str = Form(""), subtitle: str = Form(""),
                           teaser: str = Form(""), body: str = Form("")) -> Response:
    if (r := _guard(request)) is not None:
        return r
    if key not in amp.AI_SECTIONS:
        return _render_issue(request, issue_id, error="Unknown section.")
    amp.save_section_edit(get_repo(), get_config(), issue_id, key, title, subtitle, teaser, body)
    return _render_issue(request, issue_id, message=f"Saved {amp.SECTION_NAMES[key]}.")


@admin_router.post("/amp/{issue_id}/beehiiv")
async def amp_beehiiv(issue_id: int, request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    result = amp.push_to_beehiiv(get_repo(), get_config(), issue_id)
    if result.get("error"):
        return _render_issue(request, issue_id, error=f"Beehiiv: {result['error']}")
    return _render_issue(request, issue_id,
                         message="Created as a draft in Beehiiv. Review and send it from Beehiiv.")


@admin_router.post("/amp/{issue_id}/test")
async def amp_test(issue_id: int, request: Request, emails: str = Form("")) -> Response:
    if (r := _guard(request)) is not None:
        return r
    addrs = [e.strip() for e in emails.replace(";", ",").split(",") if "@" in e]
    if not addrs:
        return _render_issue(request, issue_id, error="Enter at least one email address.")
    result = amp.send_test(get_repo(), get_config(), issue_id, addrs[:10])
    if result.get("error"):
        return _render_issue(request, issue_id, error=result["error"])
    return _render_issue(request, issue_id, message=f"Test sent to {result['sent']} of {len(addrs[:10])}.")


@admin_router.post("/amp/{issue_id}/send")
async def amp_send(issue_id: int, request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    result = amp.send_issue(get_repo(), get_config(), issue_id)
    if result.get("skipped"):
        return _render_issue(request, issue_id, error=f"Not sent: {result['skipped']}")
    return _render_issue(request, issue_id, message=f"Sent to {result.get('sent', 0)} subscriber(s).")
