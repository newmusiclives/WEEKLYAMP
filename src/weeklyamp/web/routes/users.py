"""Team members (/admin/users): the owner adds writers and editors.

Owner only: AuthMiddleware keeps team members out of every path but their
own areas, and this page isn't one. Each member signs in at /login with
their email and their own password, and changes it at /team/account.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from weeklyamp.web import team
from weeklyamp.web.deps import get_repo, render
from weeklyamp.web.security import get_actor, hash_password, verify_password

router = APIRouter()
account_router = APIRouter()

MIN_PASSWORD = 10


def _owner_only(request: Request) -> Response | None:
    actor = get_actor(request)
    if not actor or not actor.is_owner:
        return Response("Owner only.", status_code=403)
    return None


def _page(request: Request, message: str = "", error: str = "", status: int = 200) -> HTMLResponse:
    return HTMLResponse(render("admin_users.html", members=team.list_members(get_repo()),
                               roles=team.ROLES, areas=team.open_areas(), message=message, error=error,
                               csrf_token=request.cookies.get("_csrf", "")), status_code=status)


@router.get("/", response_class=HTMLResponse)
async def users_page(request: Request):
    return _owner_only(request) or _page(request, message=request.query_params.get("msg", ""))


@router.post("/create", response_class=HTMLResponse)
async def create_member(request: Request):
    if (r := _owner_only(request)) is not None:
        return r
    form = await request.form()
    email = (form.get("email") or "").strip().lower()
    name = (form.get("display_name") or "").strip()
    role = form.get("role") or "writer"
    areas = form.getlist("areas")
    password = form.get("password") or ""
    repo = get_repo()
    if "@" not in email:
        return _page(request, error="Enter a valid email address.", status=400)
    if role not in team.ROLES:
        return _page(request, error="Pick a role.", status=400)
    if not any(team.area_open(a) for a in areas):
        return _page(request, error="Give them at least one area to work in.", status=400)
    if len(password) < MIN_PASSWORD:
        return _page(request, error=f"The password needs at least {MIN_PASSWORD} characters.", status=400)
    if team.get_member_by_email(repo, email):
        return _page(request, error=f"{email} is already on the team.", status=400)
    team.create_member(repo, email, name, role, areas, hash_password(password))
    return RedirectResponse(f"/admin/users/?msg=Added {name or email}. Send them the sign-in details.",
                            status_code=303)


@router.post("/{member_id}/update", response_class=HTMLResponse)
async def update_member(member_id: int, request: Request):
    if (r := _owner_only(request)) is not None:
        return r
    form = await request.form()
    repo = get_repo()
    member = team.get_member(repo, member_id)
    if not member:
        return _page(request, error="No such team member.", status=404)
    fields: dict = {}
    if (form.get("display_name") or "").strip():
        fields["display_name"] = form["display_name"].strip()
    if form.get("role") in team.ROLES:
        fields["role"] = form["role"]
    # A switched-off area isn't on the form, so keep it: saving mustn't take it away.
    hidden = [a for a in team.parse_areas(member["areas"]) if not team.area_open(a)]
    areas = [a for a in form.getlist("areas") if team.area_open(a)] + hidden
    if not areas:
        return _page(request, error="A team member needs at least one area.", status=400)
    fields["areas"] = ",".join(areas)
    if form.get("password"):
        if len(form["password"]) < MIN_PASSWORD:
            return _page(request, error=f"The password needs at least {MIN_PASSWORD} characters.", status=400)
        fields["password_hash"] = hash_password(form["password"])
    team.update_member(repo, member_id, **fields)
    return RedirectResponse(f"/admin/users/?msg=Saved {member.get('display_name') or member['email']}.",
                            status_code=303)


@router.post("/{member_id}/active", response_class=HTMLResponse)
async def set_active(member_id: int, request: Request):
    if (r := _owner_only(request)) is not None:
        return r
    form = await request.form()
    repo = get_repo()
    member = team.get_member(repo, member_id)
    if not member:
        return _page(request, error="No such team member.", status=404)
    active = 1 if form.get("active") == "1" else 0
    team.update_member(repo, member_id, is_active=active)
    who = member.get("display_name") or member["email"]
    return RedirectResponse(f"/admin/users/?msg={who} {'can sign in again' if active else 'can no longer sign in'}.",
                            status_code=303)


# ---- A member's own account (/team/account) ----

def _account(request: Request, message: str = "", error: str = "", status: int = 200) -> HTMLResponse:
    return HTMLResponse(render("team_account.html", me=get_actor(request), message=message, error=error,
                               csrf_token=request.cookies.get("_csrf", ""), min_password=MIN_PASSWORD),
                        status_code=status)


@account_router.get("/account", response_class=HTMLResponse)
async def account_page(request: Request):
    actor = get_actor(request)
    if actor and actor.is_owner:
        return RedirectResponse("/admin/change-password", status_code=302)
    return _account(request)


@account_router.post("/account", response_class=HTMLResponse)
async def account_change_password(request: Request):
    actor = get_actor(request)
    if not actor or not actor.is_member:
        return RedirectResponse("/admin/change-password", status_code=303)
    form = await request.form()
    repo = get_repo()
    row = team.get_member(repo, actor.id)
    if not row or not verify_password(form.get("current") or "", row["password_hash"]):
        return _account(request, error="Your current password isn't right.", status=400)
    new = form.get("new") or ""
    if len(new) < MIN_PASSWORD:
        return _account(request, error=f"The new password needs at least {MIN_PASSWORD} characters.", status=400)
    if new != (form.get("confirm") or ""):
        return _account(request, error="The two new passwords don't match.", status=400)
    team.update_member(repo, actor.id, password_hash=hash_password(new))
    return _account(request, message="Password changed.")
