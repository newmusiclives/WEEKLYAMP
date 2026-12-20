"""Review desk for the TrueFans AMP, Magazine edition (/admin/amp).

Generate an issue, watch it research and write, read both renders side by
side (DISPATCH email and Beehiiv draft body), work through the fact-check
flags, edit any section, approve, then deliver by either path.

The page bodies are built here, with every value escaped, and wrapped in
templates/web/amp_desk.html so the desk shares the admin's sidebar and
stylesheet (cards, data-table, btn, badge, alert). Nothing here needs JS,
which the CSP blocks inline anyway: while an issue is generating the page
refreshes itself with a meta tag.
"""

from __future__ import annotations

import html
import json
import logging
from datetime import date, datetime

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from weeklyamp.content import amp_magazine as amp
from weeklyamp.web.deps import get_config, get_repo, render
from weeklyamp.web.security import get_actor, is_authenticated

logger = logging.getLogger(__name__)

admin_router = APIRouter()

# Status -> admin badge class (style.css: .badge-*).
_STATUS_BADGES = {
    "queued": "badge-pending", "generating": "badge-drafting", "draft": "badge-revised",
    "approved": "badge-approved", "sent": "badge-approved", "failed": "badge-rejected",
}
_SEV_COLORS = {"high": "var(--red)", "medium": "var(--orange)", "low": "var(--text-muted)"}

# Button kinds -> admin button classes.
_BTN = {
    "primary": "btn btn-primary", "secondary": "btn btn-secondary",
    "ghost": "btn btn-ghost", "danger": "btn btn-danger",
}


def _e(v) -> str:
    return html.escape(str(v if v is not None else ""), quote=True)


def _guard(request: Request) -> Response | None:
    if not is_authenticated(request):
        return RedirectResponse("/login", status_code=302)
    return None


def _can(request: Request, perm: str) -> bool:
    """Owner: everything. Team members: what their role allows (web/team.py)."""
    actor = get_actor(request)
    return bool(actor and actor.can(perm))


def _who(request: Request) -> str:
    actor = get_actor(request)
    return actor.name if actor else ""


def _denied(request: Request, issue_id: int | None = None) -> HTMLResponse:
    msg = "Your role doesn't include that. Ask Paul."
    if issue_id is None:
        return _render_index(request, error=msg)
    return _render_issue(request, issue_id, error=msg)


def _csrf(request: Request) -> str:
    return f'<input type="hidden" name="csrf_token" value="{_e(request.cookies.get("_csrf", ""))}">'


def _form(request: Request, action: str, label: str, kind: str = "secondary",
          fields: str = "", confirm_note: str = "") -> str:
    note = f'<span class="text-muted" style="font-size:12px;">{_e(confirm_note)}</span>' if confirm_note else ""
    return (f'<form method="post" action="{action}">{_csrf(request)}{fields}'
            f'<button type="submit" class="{_BTN.get(kind, _BTN["secondary"])}">{_e(label)}</button>{note}</form>')


def _page(title: str, body: str, refresh: bool = False) -> HTMLResponse:
    return HTMLResponse(render("amp_desk.html", page_title=title, body=body, refresh=refresh))


def _banner(message: str = "", error: str = "") -> str:
    if message:
        return f'<div class="alert alert-success">{_e(message)}</div>'
    if error:
        return f'<div class="alert alert-error">{_e(error)}</div>'
    return ""


def _status_pill(status: str) -> str:
    return f'<span class="badge {_STATUS_BADGES.get(status, "badge-pending")}">{_e(status)}</span>'


def _card(inner: str, title: str = "") -> str:
    head = f'<h3 style="margin:0 0 14px;">{title}</h3>' if title else ""
    return f'<div class="card" style="margin-bottom:1.5rem">{head}{inner}</div>'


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
    sat = config.amp.saturday
    next_sat = amp.next_send_date(config, kind="saturday")
    specials = amp.upcoming_specials(config, weeks=56)
    special_opts = ('<option value="auto">Automatic by date</option><option value="none">None (regular issue)</option>'
                    + "".join(f'<option value="{_e(sp.key)}">{_e(sp.name)}</option>'
                              for sp in config.amp.specials))
    upcoming = "".join(
        f'<li><strong>{_e(x["date"].strftime("%a %b %d, %Y"))}</strong> &mdash; {_e(x["name"])}'
        f' <span class="text-muted">({_e(x["title_suffix"])})</span></li>' for x in specials[:6])

    can_generate = _can(request, "generate")
    rows = []
    for i in issues:
        cost = f"${(i.get('cost_cents') or 0) / 100:.2f}"
        rows.append(
            f"<tr><td style='white-space:nowrap;'>{_e(i['issue_date'])}</td>"
            f"<td>{'Sat ' if amp.issue_kind(i) == 'saturday' else ''}#{i['issue_number']}"
            f"{_special_badge(i)}</td>"
            f"<td>{_e(i['theme'])}</td>"
            f"<td>{_status_pill(i['status'])}"
            f"<div class='text-muted' style='font-size:12px;margin-top:4px;'>{_e(i['progress'])}</div></td>"
            f"<td style='text-align:right;'>{i.get('flag_count') or 0}</td>"
            f"<td style='text-align:right;'>{cost}</td>"
            f"<td style='text-align:right;'><a href='/admin/amp/{i['id']}' class='btn btn-sm btn-ghost'>Review &rarr;</a></td></tr>"
        )
    notes = "".join(
        f'<div class="form-group"><label>{_e(amp.SECTION_NAMES[k])} <span class="amp-hint">(optional note)</span></label>'
        f'<input name="hint_{k}" placeholder="e.g. a subject, a link, an angle"></div>'
        for k in amp.AI_SECTIONS
    )
    beehiiv_state = "set" if config.amp.beehiiv_api_key else "not set"
    email_state = "on" if config.email.enabled else "off"
    body = f"""
<div class="page-header">
  <h2>The TrueFans AMP &mdash; Magazine builder</h2>
  <p class="subtitle">Written in Paul's voice from the {pack.get("issue_count", 0)}-issue archive. Every issue waits here for approval.</p>
  <div class="amp-meta" style="margin-top:10px;">
    <span>Style pack last issue: <strong>#{pack.get("last_issue_number", 0)}</strong></span>
    <span>Model: <strong>{_e(config.amp.model)}</strong></span>
    <span>Beehiiv key: <strong>{beehiiv_state}</strong></span>
    <span>DISPATCH email: <strong>{email_state}</strong></span>
  </div>
</div>
{_banner(message, error)}
{(_card(f'''<form method="post" action="/admin/amp/generate">{_csrf(request)}
  <div class="amp-form-grid">
    <div class="form-group"><label>Send date</label>
      <input type="date" name="issue_date" value="{next_date.isoformat()}"></div>
    <div class="form-group"><label>Theme <span class="amp-hint">(blank = let it choose)</span></label>
      <input name="theme" placeholder="e.g. Generosity"></div>
    <div class="form-group"><label>Partner block</label>
      <select name="partner">{partner_opts}</select></div>
    <div class="form-group"><label>Special edition</label>
      <select name="special">{special_opts}</select></div>
    <div class="form-group"><label>Revisit a Greatest artist <span class="amp-hint">(optional: a deliberate deeper look; blank = someone new)</span></label>
      <input name="greatest_revisit" placeholder="e.g. Johnny Cash"></div>
  </div>
  <div class="amp-notes">{notes}</div>
  <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-top:20px;">
    <button type="submit" class="btn btn-primary">Research &amp; write the issue</button>
    <span class="text-muted" style="font-size:13px;">Takes several minutes. About $5&ndash;8 of API usage per issue (first live run: ~$7).</span>
  </div>
</form>''', "Generate a Wednesday magazine issue") if can_generate else "")}
{_card(f'''<p class="text-muted" style="font-size:13.5px;margin:0 0 10px;">These send dates become special editions automatically
(unless you choose otherwise above). Each still waits here for approval.</p>
<ul style="padding-left:18px;margin:0;font-size:14px;">{upcoming or "<li>None in the next year.</li>"}</ul>''', "Coming special editions")}
{(_card(f'''<p class="text-muted" style="font-size:13.5px;margin:0 0 12px;">The planned second weekly issue, replacing POSTED:
short and practical (This Week's Move, The Script, Tool Check, By the Numbers, Saturday Checklist), built on that week's
Wednesday theme. Drafting works now; DISPATCH sending is <strong>{"on" if sat.enabled else "off"}</strong>
and automatic drafting is <strong>{"on" if sat.auto_draft else "off"}</strong> (amp.saturday in config).</p>
<form method="post" action="/admin/amp/generate">{_csrf(request)}
  <input type="hidden" name="kind" value="saturday">
  <div class="amp-form-grid">
    <div class="form-group"><label>Send date</label>
      <input type="date" name="issue_date" value="{next_sat.isoformat()}"></div>
    <div class="form-group"><label>Focus <span class="amp-hint">(blank = Wednesday's theme)</span></label>
      <input name="theme" placeholder="e.g. Your mailing list"></div>
  </div>
  <div class="form-group"><label>From the Group <span class="amp-hint">(optional: one per line, Title | link | note)</span></label>
    <textarea name="group_links" rows="4" placeholder="Jane's release-week checklist | https://facebook.com/groups/... | worth stealing"></textarea></div>
  <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-top:12px;">
    <button type="submit" class="btn btn-secondary">Research &amp; write the Saturday issue</button>
    <span class="text-muted" style="font-size:13px;">Shorter than the magazine, so it should cost less; not measured yet.</span>
  </div>
</form>''', "Saturday issue (trial)") if can_generate else "")}
{_card(f'''<div class="table-wrap"><table class="data-table">
<thead><tr><th>Date</th><th>Issue</th><th>Theme</th><th>Status</th>
<th style="text-align:right;">Flags</th><th style="text-align:right;">Cost</th><th></th></tr></thead>
<tbody>{"".join(rows) or "<tr><td colspan='7' class='text-muted'>Nothing yet.</td></tr>"}</tbody>
</table></div>''', "Issues")}"""
    return _page("AMP Magazine", body, refresh=generating)


@admin_router.get("/amp", response_class=HTMLResponse)
async def amp_index(request: Request) -> Response:
    return _guard(request) or _render_index(request)


@admin_router.post("/amp/generate")
async def amp_generate(request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    if not _can(request, "generate"):
        return _denied(request)
    form = await request.form()
    repo, config = get_repo(), get_config()
    try:
        on_date = datetime.strptime(str(form.get("issue_date", "")), "%Y-%m-%d").date()
    except ValueError:
        return _render_index(request, error="Pick a valid send date.")
    hints = {k: str(form.get(f"hint_{k}", "")).strip() for k in amp.AI_SECTIONS}
    kind = "saturday" if str(form.get("kind", "")) == "saturday" else "magazine"
    special = str(form.get("special", "auto")) if kind == "magazine" else "none"
    group_links = str(form.get("group_links", "")).strip()
    revisit = str(form.get("greatest_revisit", "")).strip() if kind == "magazine" else ""
    existing = amp.get_issue_for_date(repo, on_date)
    if existing and existing["status"] == "sent":
        return _render_index(request, error=f"The {on_date} issue has already been sent.")
    if existing and existing["status"] == "generating":
        return _render_index(request, error=f"The {on_date} issue is already being written.")
    if existing and amp.issue_kind(existing) != kind:
        return _render_index(request, error=f"{on_date} already holds a {amp.issue_kind(existing)} issue.")
    if existing:
        # Regenerating a date reuses its number but takes the new request.
        conn = repo._conn()
        try:
            conn.execute("UPDATE amp_issues SET request_json = ? WHERE id = ?",
                         (amp.issue_request(str(form.get("theme", "")).strip(), str(form.get("partner", "")),
                                            hints, special, group_links, revisit),
                          existing["id"]))
            conn.commit()
        finally:
            conn.close()
        issue = existing
    else:
        issue = amp.create_issue(repo, on_date, theme_hint=str(form.get("theme", "")).strip(),
                                 partner_name=str(form.get("partner", "")), hints=hints,
                                 kind=kind, special=special, group_links=group_links, config=config,
                                 greatest_revisit=revisit)
    amp.start_generation(repo, config, issue["id"])
    return RedirectResponse(f"/admin/amp/{issue['id']}", status_code=303)


# ---------------------------------------------------------------------
# Review page
# ---------------------------------------------------------------------

def _special_badge(issue: dict) -> str:
    if amp.issue_kind(issue) == "saturday":
        return ' <span class="badge badge-draft">Saturday</span>'
    try:
        plan = json.loads(issue.get("plan_json") or "{}") or {}
        req = json.loads(issue.get("request_json") or "{}") or {}
    except ValueError:
        plan, req = {}, {}
    name = plan.get("special_name")
    if not name and req.get("special") not in (None, "", "auto", "none"):
        name = str(req["special"]).replace("_", " ").title()
    return f' <span class="badge badge-approved">{_e(name)} special</span>' if name else ""


def _edited_line(sec: dict) -> str:
    bits = []
    if sec.get("original") and sec.get("created_by"):
        bits.append(f"Written by {_e(sec['created_by'])}")
    if sec.get("edited_by"):
        bits.append(f"last edited by {_e(sec['edited_by'])}, {_e(str(sec.get('edited_at') or '')[:16].replace('T', ' '))} UTC")
    if not bits:
        return ""
    line = "; ".join(bits)
    return f'<p class="text-muted" style="font-size:12.5px;margin:6px 0 0;">{line[:1].upper() + line[1:]}.</p>'


def _original_form(request: Request, iid: int, kind: str, sections: dict, key: str = "",
                   sec: dict | None = None) -> str:
    """The add/edit form for an original article."""
    sec = sec or {}
    order = [k for k in amp.display_order(kind, sections) if k != key]
    after = sec.get("after") or amp.default_after(kind)
    opts = "".join(
        f'<option value="{_e(k)}"{" selected" if k == after else ""}>{_e(amp.section_label(k, sections.get(k)))}</option>'
        for k in amp.section_order(kind))
    teaser_text = "\n\n".join(sec.get("teaser") or [])
    action = f"/admin/amp/{iid}/original" + (f"/{key}" if key else "")
    return f"""<form method="post" action="{action}" class="amp-edit" style="margin-top:12px;">{_csrf(request)}
<div class="amp-notes" style="margin-top:0;">
<div class="form-group"><label>Section name <span class="amp-hint">(how it reads in the contents, e.g. From the Editor's Desk)</span></label>
<input name="label" value="{_e(sec.get('label') or 'TrueFans Original')}" required></div>
<div class="form-group"><label>Byline <span class="amp-hint">(printed as "By ..."; blank for none)</span></label>
<input name="byline" value="{_e(sec.get('byline', _who(request)) if key else _who(request))}"></div>
<div class="form-group"><label>Title</label><input name="title" value="{_e(sec.get('title'))}" required></div>
<div class="form-group"><label>Place after</label><select name="after">{opts}</select></div>
</div>
<div class="form-group" style="margin-top:12px;"><label>Subtitle <span class="amp-hint">(italic line, optional)</span></label>
<input name="subtitle" value="{_e(sec.get('subtitle'))}"></div>
<div class="form-group"><label>Teaser <span class="amp-hint">(centered bold-italic lead-in, optional; blank line between paragraphs)</span></label>
<textarea name="teaser" rows="3">{_e(teaser_text)}</textarea></div>
<div class="form-group"><label>Article <span class="amp-hint">(AMP markup: **bold**, *italic*, [label](url), ![alt](image url), lines starting "• ", pull quotes as &gt; lines; blank line between paragraphs)</span></label>
<textarea name="body" rows="22" class="mono" required>{_e(sec.get('body'))}</textarea></div>
<button type="submit" class="btn btn-secondary">{"Save article" if key else "Add to this issue"}</button>
<span class="text-muted" style="font-size:12px;margin-left:10px;">Saving un-approves the issue. The AI never rewrites an original.</span>
</form>"""


def _flags_html(flags: list[dict]) -> str:
    if not flags:
        return '<p style="color:var(--green);font-size:13.5px;margin:10px 0 0;font-weight:600;">No flags.</p>'
    order = {"high": 0, "medium": 1, "low": 2}
    items = []
    for f in sorted(flags, key=lambda f: order.get(f.get("severity"), 3)):
        sev = f.get("severity", "low")
        excerpt = f'<div class="excerpt">&ldquo;{_e(f.get("excerpt"))}&rdquo;</div>' if f.get("excerpt") else ""
        note = f' <span class="text-muted">({_e(f["note"])})</span>' if f.get("note") else ""
        items.append(
            f'<li style="border-left:3px solid {_SEV_COLORS.get(sev, "var(--text-muted)")};">'
            f'<strong style="color:{_SEV_COLORS.get(sev, "var(--text-muted)")};text-transform:uppercase;font-size:11px;'
            f'letter-spacing:.06em;">{_e(sev)}</strong> '
            f'<span class="text-muted" style="font-size:11px;">{_e(f.get("check", ""))}</span>'
            f'{note}<div>{_e(f.get("problem"))}</div>{excerpt}</li>')
    return f'<ul class="amp-flags">{"".join(items)}</ul>'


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
        if status == "draft" and _can(request, "approve"):
            actions.append(_form(request, f"/admin/amp/{iid}/approve", "Approve", "primary"))
        if _can(request, "generate"):
            actions.append(_form(request, f"/admin/amp/{iid}/regenerate", "Rewrite whole issue", "ghost",
                                 confirm_note="replaces every AI section; original articles stay"))
    if status in ("draft", "approved"):
        if _can(request, "beehiiv"):
            actions.append(_form(request, f"/admin/amp/{iid}/beehiiv", "Push to Beehiiv as draft", "secondary"))
        if _can(request, "test"):
            tests = ", ".join(config.amp.test_recipients) if _can(request, "send") else ""
            actions.append(
                f'<form method="post" action="/admin/amp/{iid}/test">'
                f'{_csrf(request)}<input name="emails" value="{_e(tests)}" placeholder="you@example.com"> '
                f'<button type="submit" class="btn btn-ghost">Send DISPATCH test</button></form>')
    if status == "approved" and _can(request, "send"):
        edition = config.amp.saturday.edition_slug if amp.issue_kind(issue) == "saturday" else config.amp.edition_slug
        actions.append(_form(request, f"/admin/amp/{iid}/send", "Send via DISPATCH to AMP edition", "primary",
                             confirm_note=f"edition '{edition}'"))

    beehiiv_line = ""
    if issue.get("beehiiv_post_id"):
        link = f' &middot; <a href="{_e(issue["beehiiv_url"])}" target="_blank">open</a>' if issue.get("beehiiv_url") else ""
        beehiiv_line = (f'<p class="text-muted" style="font-size:13px;margin:6px 0 0;">Beehiiv draft created '
                        f'{_e(str(issue["beehiiv_pushed_at"])[:16])} (post {_e(issue["beehiiv_post_id"])}){link}</p>')

    kind = amp.issue_kind(issue)
    sec_cards = []
    for key in amp.ai_sections(kind):
        sec = sections.get(key)
        if not sec:
            continue
        sec_flags = flags.get(key, [])
        n_serious = sum(1 for f in sec_flags if f.get("severity") in ("high", "medium"))
        teaser_text = "\n\n".join(sec.get("teaser") or [])
        edit = ""
        img = sec.get("image") or {}
        image_fields = ""
        if key == "greatest":
            image_fields = f"""<div class="form-group"><label>Artist photo URL <span class="amp-hint">(a freely licensed image; blank removes it)</span></label>
<input name="image_url" value="{_e(img.get('url'))}"></div>
<div class="form-group"><label>Photo credit <span class="amp-hint">(as the licence asks, e.g. Photo: Jane Doe, CC BY-SA 4.0, via Wikimedia Commons)</span></label>
<input name="image_credit" value="{_e(img.get('credit'))}"></div>"""
        if status in ("draft", "approved", "failed") and _can(request, "edit"):
            edit = f"""<details class="amp-edit" style="margin-top:14px;"><summary>Edit this section</summary>
<form method="post" action="/admin/amp/{iid}/section/{key}" style="margin-top:12px;">{_csrf(request)}
<div class="form-group"><label>Title</label><input name="title" value="{_e(sec.get('title'))}"></div>
<div class="form-group"><label>Subtitle <span class="amp-hint">(italic line, optional)</span></label>
<input name="subtitle" value="{_e(sec.get('subtitle'))}"></div>
<div class="form-group"><label>Teaser <span class="amp-hint">(centered bold-italic lead-in; blank line between paragraphs)</span></label>
<textarea name="teaser" rows="4">{_e(teaser_text)}</textarea></div>
<div class="form-group"><label>Body <span class="amp-hint">(AMP markup: **bold**, ***bold italic*** (alone on a line = centered), *italic*, [label](url), ![alt](image url), lines starting "• ", pull quotes as &gt; lines)</span></label>
<textarea name="body" rows="22" class="mono">{_e(sec.get('body'))}</textarea></div>
{image_fields}
<div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
<button type="submit" class="btn btn-secondary">Save edit</button>
<span class="text-muted" style="font-size:12px;">Re-runs the link/quote/banned-word checks. Saving un-approves the issue.</span></div>
</form></details>"""
        if status in ("draft", "approved", "failed") and _can(request, "rewrite"):
            edit += f"""
<div class="amp-actions" style="margin-top:12px;">{_form(request, f"/admin/amp/{iid}/rewrite/{key}",
    "Rewrite with a new artist" if key == "greatest" else "Rewrite this section", "ghost")}
{(f'<form method="post" action="/admin/amp/{iid}/revisit">{_csrf(request)}'
  f'<input name="artist" value="{_e((sec.get("revisit") or {}).get("name") or sec.get("artist_name") or "")}" placeholder="Artist" style="width:200px;"> '
  f'<button type="submit" class="btn btn-ghost">Rewrite as a revisit (deeper look)</button></form>') if key == "greatest" else ""}</div>"""
        sources = "".join(
            f'<li style="font-size:12.5px;margin-bottom:4px;"><a href="{_e(s.get("url"))}" target="_blank">'
            f'{_e(s.get("url"))}</a> &mdash; {_e(s.get("used_for"))}</li>'
            for s in (sec.get("sources") or []) if isinstance(s, dict)
        )
        flag_badge = (f'<span class="badge badge-pending">{n_serious} flag(s) to review</span>' if n_serious
                      else '<span class="badge badge-approved">clear</span>')
        sec_cards.append(_card(
            f'<div class="amp-section-head"><h3>{_e(amp.SECTION_NAMES[key])}: {_e(sec.get("title"))}</h3>'
            f'<div class="amp-meta"><span>{amp.word_count(sec.get("body", ""))} words</span>{flag_badge}</div></div>'
            + _edited_line(sec)
            + (f'<div style="display:flex;gap:14px;align-items:center;margin-top:12px;">'
               f'<img src="{_e(img["url"])}" alt="" style="width:96px;height:96px;object-fit:cover;border-radius:12px;">'
               f'<div class="text-muted" style="font-size:12.5px;">{_e(img.get("credit"))}'
               + (f'<br><a href="{_e(img["page_url"])}" target="_blank">licence and source &nearr;</a>' if img.get("page_url") else "")
               + '</div></div>' if key == "greatest" and img.get("url") else "")
            + f'{_flags_html(sec_flags)}'
            + (f'<details style="margin-top:12px;"><summary>Sources the writer cited</summary>'
               f'<ul style="padding-left:18px;margin-top:8px;">{sources}</ul></details>' if sources else "")
            + edit
        ))

    editable = status in ("draft", "approved", "failed")
    for key in amp.originals(sections):
        sec = sections[key]
        sec_flags = flags.get(key, [])
        n_serious = sum(1 for f in sec_flags if f.get("severity") in ("high", "medium"))
        flag_badge = (f'<span class="badge badge-pending">{n_serious} flag(s) to review</span>' if n_serious
                      else '<span class="badge badge-approved">clear</span>')
        after_label = amp.section_label(sec.get("after") or amp.default_after(kind), sections.get(sec.get("after")))
        controls = ""
        if editable and _can(request, "write"):
            controls = (f'<details class="amp-edit" style="margin-top:14px;"><summary>Edit this article</summary>'
                        f'{_original_form(request, iid, kind, sections, key, sec)}</details>'
                        f'<div class="amp-actions" style="margin-top:12px;">'
                        f'{_form(request, f"/admin/amp/{iid}/original/{key}/remove", "Remove from issue", "danger", confirm_note="deletes this article")}</div>')
        sec_cards.append(_card(
            f'<div class="amp-section-head"><h3>{_e(amp.section_label(key, sec))}: {_e(sec.get("title"))}</h3>'
            f'<div class="amp-meta"><span class="badge badge-info">Original</span>'
            f'<span>{amp.word_count(sec.get("body", ""))} words</span><span>after {_e(after_label)}</span>{flag_badge}</div></div>'
            + _edited_line(sec) + _flags_html(sec_flags) + controls))
    if editable and _can(request, "write"):
        sec_cards.append(_card(
            '<p class="text-muted" style="font-size:13.5px;margin:0;">Write a piece of your own for this issue. '
            'It goes in the contents and both renders like any section, with your byline.</p>'
            f'<details class="amp-edit" style="margin-top:10px;"><summary>Write an article</summary>'
            f'{_original_form(request, iid, kind, sections)}</details>', "Add an original article"))

    plan_rows = "".join(
        f'<li style="font-size:13.5px;margin-bottom:6px;"><strong>{_e(amp.SECTION_NAMES.get(k, k))}:</strong> '
        f'{_e(v.get("subject"))} <span class="text-muted">&mdash; {_e(v.get("angle"))}</span></li>'
        for k, v in (plan.get("sections") or {}).items() if isinstance(v, dict)
    )
    tokens = f"{(issue.get('input_tokens') or 0):,} in / {(issue.get('output_tokens') or 0):,} out"
    previews = ""
    if issue.get("html_content"):
        previews = _card(f"""<div class="amp-previews">
  <div><div class="amp-meta" style="margin-bottom:8px;"><strong>DISPATCH email</strong>
    <a href="/admin/amp/preview/{iid}/email" target="_blank">open &nearr;</a></div>
    <iframe src="/admin/amp/preview/{iid}/email" title="DISPATCH email preview"></iframe></div>
  <div><div class="amp-meta" style="margin-bottom:8px;"><strong>Beehiiv draft body</strong>
    <span>(Beehiiv adds its own header and footer)</span>
    <a href="/admin/amp/preview/{iid}/beehiiv" target="_blank">open &nearr;</a></div>
    <iframe src="/admin/amp/preview/{iid}/beehiiv" title="Beehiiv body preview"></iframe></div>
</div>""", "Side by side")

    err = f'<div class="alert alert-error">{_e(issue["error"])}</div>' if issue.get("error") else ""
    body = f"""
<a href="/admin/amp" class="text-muted" style="text-decoration:none;font-size:14px;">&larr; All issues</a>
<div class="page-header" style="margin-top:10px;">
  <h2>{_e(amp.issue_title(config, issue["issue_number"], issue))}</h2>
  <div class="amp-meta" style="margin-top:8px;">
    <span>{_e(issue["issue_date"])}</span>{_status_pill(status)}{_special_badge(issue)}<span>{_e(issue["progress"])}</span>
    <span>Theme: <strong>{_e(issue["theme"] or "—")}</strong></span>
    <span>Partner: <strong>{_e((partner or {}).get("name", "none"))}</strong></span>
    <span>{issue.get("flag_count") or 0} flag(s)</span>
    <span>${(issue.get("cost_cents") or 0) / 100:.2f} ({tokens}, {issue.get("web_searches") or 0} searches)</span>
  </div>
</div>
{_banner(message, error)}{err}
{_card('<div class="amp-actions">' + "".join(actions) + '</div>' + beehiiv_line) if actions or beehiiv_line else ""}
{_card(f'<p style="font-size:14px;margin:0 0 10px;">{_e(plan.get("theme_line"))}</p><ul style="padding-left:18px;margin:0;">{plan_rows}</ul>', "Plan") if plan_rows else ""}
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
        return HTMLResponse(issue["html_content"].replace("{{ unsubscribe_url }}", "#")
                            .replace("{{ preferences_url }}", "#"))
    if kind == "beehiiv":
        # Approximates Beehiiv's post page (its theme: Verdana 15px/1.5,
        # #222 text, bold blue links, 2px grey rules) so the body can be
        # judged in place.
        return HTMLResponse(
            '<!DOCTYPE html><html><head><meta charset="UTF-8"><style>'
            "body{margin:0;background:#d9d9d9;font-family:Verdana,Geneva,sans-serif;color:#222;}"
            ".wrap{max-width:630px;margin:10px auto;padding:20px;background:#fff;border-radius:10px;}"
            "p{font-size:15px;line-height:1.5;margin:0;padding:10px 0;}"
            "a{color:#0075ff;font-weight:bold;}"
            "hr{border:none;border-top:2px solid #4c4c4c;width:50%;margin:10px auto;}"
            "h1{font-size:20px;line-height:24px;margin:0 0 10px;}"
            ".bar{font-size:12px;color:#555;text-align:center;padding:8px;}"
            "</style></head><body><div class='bar'>Beehiiv body preview &middot; Beehiiv adds the masthead and footer</div>"
            f"<div class='wrap'><h1>{_e(amp.issue_title(get_config(), issue['issue_number'], issue))}</h1>"
            f"{issue['beehiiv_html']}</div></body></html>")
    return HTMLResponse("<p>Unknown preview.</p>", status_code=404)


# ---------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------

@admin_router.post("/amp/{issue_id}/approve")
async def amp_approve(issue_id: int, request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    if not _can(request, "approve"):
        return _denied(request, issue_id)
    ok = amp.approve(get_repo(), issue_id)
    return _render_issue(request, issue_id, message="Approved." if ok else "",
                         error="" if ok else "Only a draft can be approved.")


@admin_router.post("/amp/{issue_id}/regenerate")
async def amp_regenerate(issue_id: int, request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    if not _can(request, "generate"):
        return _denied(request, issue_id)
    started = amp.start_generation(get_repo(), get_config(), issue_id)
    if not started:
        return _render_issue(request, issue_id, error="Can't regenerate this issue right now.")
    return RedirectResponse(f"/admin/amp/{issue_id}", status_code=303)


@admin_router.post("/amp/{issue_id}/rewrite/{key}")
async def amp_rewrite_section(issue_id: int, key: str, request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    if not _can(request, "rewrite"):
        return _denied(request, issue_id)
    if key not in amp.ai_sections(amp.issue_kind(amp.get_issue(get_repo(), issue_id))):
        return _render_issue(request, issue_id, error="Unknown section.")
    if key == "greatest":
        amp.set_request(get_repo(), issue_id, greatest_revisit="")
    started = amp.start_generation(get_repo(), get_config(), issue_id, sections_only=[key])
    if not started:
        return _render_issue(request, issue_id, error="Can't rewrite right now.")
    return RedirectResponse(f"/admin/amp/{issue_id}", status_code=303)


@admin_router.post("/amp/{issue_id}/revisit")
async def amp_revisit(issue_id: int, request: Request, artist: str = Form("")) -> Response:
    """Rewrite the Greatest piece as a deliberate, labelled revisit."""
    if (r := _guard(request)) is not None:
        return r
    if not _can(request, "rewrite"):
        return _denied(request, issue_id)
    artist = artist.strip()
    if not artist:
        return _render_issue(request, issue_id, error="Name the artist to revisit.")
    repo = get_repo()
    amp.set_request(repo, issue_id, greatest_revisit=artist)
    if not amp.start_generation(repo, get_config(), issue_id, sections_only=["greatest"]):
        return _render_issue(request, issue_id, error="Can't rewrite right now.")
    return RedirectResponse(f"/admin/amp/{issue_id}", status_code=303)


@admin_router.post("/amp/{issue_id}/section/{key}")
async def amp_edit_section(issue_id: int, key: str, request: Request,
                           title: str = Form(""), subtitle: str = Form(""),
                           teaser: str = Form(""), body: str = Form(""),
                           image_url: str | None = Form(None), image_credit: str = Form("")) -> Response:
    if (r := _guard(request)) is not None:
        return r
    if not _can(request, "edit"):
        return _denied(request, issue_id)
    if key not in amp.ai_sections(amp.issue_kind(amp.get_issue(get_repo(), issue_id))):
        return _render_issue(request, issue_id, error="Unknown section.")
    amp.save_section_edit(get_repo(), get_config(), issue_id, key, title, subtitle, teaser, body,
                          image_url=image_url, image_credit=image_credit, edited_by=_who(request))
    return _render_issue(request, issue_id, message=f"Saved {amp.SECTION_NAMES[key]}.")


@admin_router.post("/amp/{issue_id}/beehiiv")
async def amp_beehiiv(issue_id: int, request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    if not _can(request, "beehiiv"):
        return _denied(request, issue_id)
    result = amp.push_to_beehiiv(get_repo(), get_config(), issue_id)
    if result.get("error"):
        return _render_issue(request, issue_id, error=f"Beehiiv: {result['error']}")
    return _render_issue(request, issue_id,
                         message="Created as a draft in Beehiiv. Review and send it from Beehiiv.")


@admin_router.post("/amp/{issue_id}/test")
async def amp_test(issue_id: int, request: Request, emails: str = Form("")) -> Response:
    if (r := _guard(request)) is not None:
        return r
    if not _can(request, "test"):
        return _denied(request, issue_id)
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
    if not _can(request, "send"):
        return _denied(request, issue_id)
    result = amp.send_issue(get_repo(), get_config(), issue_id)
    if result.get("skipped"):
        return _render_issue(request, issue_id, error=f"Not sent: {result['skipped']}")
    return _render_issue(request, issue_id, message=f"Sent to {result.get('sent', 0)} subscriber(s).")


# ---------------------------------------------------------------------
# Original articles (written by a team member)
# ---------------------------------------------------------------------

@admin_router.post("/amp/{issue_id}/original")
@admin_router.post("/amp/{issue_id}/original/{key}")
async def amp_save_original(issue_id: int, request: Request, key: str = "",
                            label: str = Form(""), title: str = Form(""), subtitle: str = Form(""),
                            teaser: str = Form(""), body: str = Form(""), byline: str = Form(""),
                            after: str = Form("")) -> Response:
    if (r := _guard(request)) is not None:
        return r
    if not _can(request, "write"):
        return _denied(request, issue_id)
    if not title.strip() or not body.strip():
        return _render_issue(request, issue_id, error="An article needs a title and some words.")
    actor = get_actor(request)
    saved = amp.save_original(get_repo(), get_config(), issue_id, key, label=label, title=title,
                              subtitle=subtitle, teaser=teaser, body=body, byline=byline, after=after,
                              author_id=actor.id if actor else 0, edited_by=_who(request))
    if not saved:
        return _render_issue(request, issue_id, error="Can't change this issue now (it's sent, or being written).")
    return _render_issue(request, issue_id, message=f"Saved \u201c{title.strip()}\u201d.")


@admin_router.post("/amp/{issue_id}/original/{key}/remove")
async def amp_remove_original(issue_id: int, key: str, request: Request) -> Response:
    if (r := _guard(request)) is not None:
        return r
    if not _can(request, "write"):
        return _denied(request, issue_id)
    if not amp.remove_original(get_repo(), get_config(), issue_id, key):
        return _render_issue(request, issue_id, error="Couldn't remove that article.")
    return _render_issue(request, issue_id, message="Article removed.")
