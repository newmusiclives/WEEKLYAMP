"""Team members: their own logins, kept to their areas (today: the AMP),
with what their role allows there; plus original articles in AMP issues.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from weeklyamp.content import amp_magazine as amp
from weeklyamp.web import team
from weeklyamp.web.security import hash_password, invalidate_admin_hash_cache

OWNER_PW = "OwnerPassword12345"
MEMBER_PW = "WriterPassword123"


@pytest.fixture()
def site(client, repo, monkeypatch):
    """App with an owner password set; returns (client, repo)."""
    monkeypatch.setattr("weeklyamp.web.deps.get_repo", lambda: repo)
    repo.set_admin_setting("admin_password_hash", hash_password(OWNER_PW))
    invalidate_admin_hash_cache()
    yield client, repo
    invalidate_admin_hash_cache()


def _add(repo, email="john@example.com", role="writer", areas=("amp",)):
    return team.create_member(repo, email, "John Fogg", role, list(areas), hash_password(MEMBER_PW))


def _login(client, email="", password=MEMBER_PW):
    data = {"password": password}
    if email:
        data["email"] = email
    return client.post("/login", data=data, follow_redirects=False)


def _csrf(client, path="/admin/amp"):
    client.get(path)
    return {"X-CSRF-Token": client.cookies.get("_csrf", "")}


def _issue(repo, config, sections=None, status="draft"):
    issue = amp.create_issue(repo, date(2027, 1, 6))
    secs = sections or {k: {"title": f"T {k}", "body": "Words here.", "teaser": []} for k in amp.AI_SECTIONS}
    amp.update_issue(repo, issue["id"], sections_json=json.dumps(secs), status=status)
    amp.rerender(repo, config, issue["id"])
    return issue["id"]


# ---- Sign-in and where a member can go ----

def test_member_signs_in_and_lands_on_the_amp(site):
    client, repo = site
    _add(repo)
    r = _login(client, "John@Example.com")
    assert r.status_code == 302 and r.headers["location"] == "/admin/amp"
    assert team.get_member_by_email(repo, "john@example.com")["last_login"]


def test_wrong_member_password_is_refused(site):
    client, repo = site
    _add(repo)
    r = _login(client, "john@example.com", "not-it")
    assert r.status_code == 401
    assert client.get("/admin/amp", follow_redirects=False).status_code == 302  # back to login


def test_owner_password_with_an_email_does_not_sign_in(site):
    client, repo = site
    assert _login(client, "john@example.com", OWNER_PW).status_code == 401


@pytest.mark.parametrize("path", ["/dashboard", "/admin/feature-flags", "/admin/2fa", "/admin/change-password",
                                  "/admin/users/", "/subscribers/", "/webhooks/", "/admin/security-log",
                                  "/revenue", "/admin/daily-action", "/admin/launch/"])
def test_member_is_kept_out_of_everything_but_the_amp(site, path):
    client, repo = site
    _add(repo)
    _login(client, "john@example.com")
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/admin/amp", path


def test_member_cannot_post_to_admin_only_pages(site):
    client, repo = site
    _add(repo)
    _login(client, "john@example.com")
    h = _csrf(client)
    r = client.post("/admin/users/create", headers=h,
                    data={"email": "x@example.com", "role": "editor", "areas": "amp", "password": "x" * 12})
    assert r.status_code == 403
    assert team.get_member_by_email(repo, "x@example.com") is None


def test_member_sidebar_shows_only_their_area(site):
    client, repo = site
    _add(repo)
    _login(client, "john@example.com")
    page = client.get("/admin/amp").text
    assert "AMP Magazine" in page and "My Account" in page and "John Fogg" in page
    for hidden in ("Feature Flags", "Two-Factor Auth", "Integrations", "Admin Only", "/dashboard"):
        assert hidden not in page, hidden


def test_owner_sidebar_has_the_admin_only_group(site):
    client, repo = site
    _login(client, password=OWNER_PW)
    page = client.get("/dashboard").text
    assert "Admin Only" in page and "Feature Flags" in page and "Team Members" in page


def test_removed_member_is_signed_out(site):
    client, repo = site
    mid = _add(repo)
    _login(client, "john@example.com")
    assert client.get("/admin/amp").status_code == 200
    team.update_member(repo, mid, is_active=0)
    assert client.get("/admin/amp", follow_redirects=False).status_code == 302


def test_other_signed_cookies_are_not_an_admin_session(site):
    """The pre-2FA, licensee and advertiser cookies share the signing key."""
    client, repo = site
    from weeklyamp.web.security import _get_signer
    for value in ("pre2fa", "licensee:1", "advertiser:1", "member:999"):
        client.cookies.set("_session", _get_signer().sign(value).decode())
        assert client.get("/dashboard", follow_redirects=False).status_code == 302, value


def test_member_changes_own_password(site):
    client, repo = site
    _add(repo)
    _login(client, "john@example.com")
    h = _csrf(client, "/team/account")
    bad = client.post("/team/account", headers=h, data={"current": "wrong", "new": "N" * 12, "confirm": "N" * 12})
    assert bad.status_code == 400
    ok = client.post("/team/account", headers=h, data={"current": MEMBER_PW, "new": "N" * 12, "confirm": "N" * 12})
    assert ok.status_code == 200 and "Password changed" in ok.text
    client.get("/logout")
    assert _login(client, "john@example.com", "N" * 12).status_code == 302


# ---- Owner manages the team ----

def test_owner_adds_and_updates_a_member(site):
    client, repo = site
    _login(client, password=OWNER_PW)
    h = _csrf(client, "/admin/users/")
    r = client.post("/admin/users/create", headers=h, follow_redirects=False,
                    data={"email": "John@Example.com", "display_name": "John Fogg", "role": "editor",
                          "areas": "amp", "password": "x" * 12})
    assert r.status_code == 303
    m = team.get_member_by_email(repo, "john@example.com")
    assert m["role"] == "editor" and m["areas"] == "amp"
    r = client.post(f"/admin/users/{m['id']}/update", headers=h, follow_redirects=False,
                    data={"display_name": "John Fogg", "role": "writer", "areas": "amp"})
    assert r.status_code == 303 and team.get_member(repo, m["id"])["role"] == "writer"
    assert "John Fogg" in client.get("/admin/users/").text


def test_owner_add_rejects_short_password_and_no_area(site):
    client, repo = site
    _login(client, password=OWNER_PW)
    h = _csrf(client, "/admin/users/")
    assert client.post("/admin/users/create", headers=h, data={
        "email": "a@example.com", "role": "writer", "areas": "amp", "password": "short"}).status_code == 400
    assert client.post("/admin/users/create", headers=h, data={
        "email": "a@example.com", "role": "writer", "password": "x" * 12}).status_code == 400


# ---- Roles inside the AMP ----

@pytest.fixture()
def amp_cfg():
    from weeklyamp.core.config import load_config
    return load_config()


def test_writer_adds_an_original_but_cannot_approve_or_send(site, amp_cfg):
    client, repo = site
    _add(repo, role="writer")
    iid = _issue(repo, amp_cfg)
    _login(client, "john@example.com")
    page = client.get(f"/admin/amp/{iid}").text
    assert "Write an article" in page and "Edit this section" in page
    assert ">Approve<" not in page and "Send via DISPATCH" not in page and "Rewrite this section" not in page
    h = _csrf(client)
    r = client.post(f"/admin/amp/{iid}/original", headers=h, data={
        "label": "From the Editor's Desk", "title": "Why the Room Matters", "byline": "John Fogg",
        "body": "A first paragraph.\n\nA second.", "after": "feature"})
    assert r.status_code == 200 and "Saved" in r.text
    issue = amp.get_issue(repo, iid)
    secs = json.loads(issue["sections_json"])
    assert secs["orig_1"]["created_by"] == "John Fogg"
    assert "From the Editor&#x27;s Desk" in issue["html_content"] and "By John Fogg" in issue["html_content"]
    assert "Why the Room Matters" in issue["text_content"]
    r = client.post(f"/admin/amp/{iid}/approve", headers=h)
    assert "Ask Paul" in r.text and amp.get_issue(repo, iid)["status"] == "draft"
    r = client.post(f"/admin/amp/{iid}/send", headers=h)
    assert "Ask Paul" in r.text
    assert client.post("/admin/amp/generate", headers=h, data={"issue_date": "2027-02-03"}).status_code == 200
    assert amp.get_issue_for_date(repo, date(2027, 2, 3)) is None


def test_editor_can_generate_amp_and_saturday_issues(site, amp_cfg):
    client, repo = site
    _add(repo, role="editor")
    iid = _issue(repo, amp_cfg)
    _login(client, "john@example.com")
    page = client.get("/admin/amp").text
    assert "Research &amp; write the issue" in page
    assert "Research &amp; write the Saturday issue" in page
    assert "Rewrite whole issue" in client.get(f"/admin/amp/{iid}").text
    # Sending to subscribers stays with the owner.
    h = _csrf(client)
    assert "Ask Paul" in client.post(f"/admin/amp/{iid}/send", headers=h).text


def test_writer_cannot_generate(site, amp_cfg):
    client, repo = site
    _add(repo, role="writer")
    _login(client, "john@example.com")
    page = client.get("/admin/amp").text
    assert "Research &amp; write the issue" not in page
    assert "Research &amp; write the Saturday issue" not in page


def test_editor_can_approve_and_edits_are_attributed(site, amp_cfg):
    client, repo = site
    _add(repo, role="editor")
    iid = _issue(repo, amp_cfg)
    _login(client, "john@example.com")
    h = _csrf(client)
    client.post(f"/admin/amp/{iid}/section/feature", headers=h,
                data={"title": "New title", "subtitle": "", "teaser": "", "body": "Edited words."})
    sec = json.loads(amp.get_issue(repo, iid)["sections_json"])["feature"]
    assert sec["edited_by"] == "John Fogg" and sec["title"] == "New title"
    client.post(f"/admin/amp/{iid}/approve", headers=h)
    assert amp.get_issue(repo, iid)["status"] == "approved"
    page = client.get(f"/admin/amp/{iid}").text
    assert "Send via DISPATCH" not in page   # sending stays with the owner


# ---- Original articles in the issue ----

def test_display_order_slots_originals_after_their_section():
    secs = {k: {} for k in amp.SECTION_ORDER}
    secs["orig_1"] = {"after": "greatest"}
    secs["orig_2"] = {"after": "greatest"}
    secs["orig_3"] = {}                       # default: before the P.S.
    order = amp.display_order("magazine", secs)
    assert order.index("orig_1") == order.index("greatest") + 1
    assert order.index("orig_2") == order.index("orig_1") + 1
    assert order[-2:] == ["orig_3", "ps"]


def test_regenerating_the_issue_keeps_originals(repo, amp_cfg, monkeypatch):
    from tests.test_amp_magazine import _stub_factory
    amp_cfg.amp.check_links = False
    monkeypatch.setattr(amp, "call_claude", _stub_factory())
    monkeypatch.setattr(amp, "find_free_artist_image", lambda name, url="": None)
    issue = amp.create_issue(repo, date(2027, 1, 6))
    amp.generate_issue(repo, amp_cfg, issue["id"])
    key = amp.save_original(repo, amp_cfg, issue["id"], label="From the Editor", title="Mine",
                            body="Human words.", edited_by="John Fogg")
    amp.generate_issue(repo, amp_cfg, issue["id"])
    after = amp.get_issue(repo, issue["id"])
    assert json.loads(after["sections_json"])[key]["title"] == "Mine"
    assert "Human words." in after["html_content"]


def test_original_checks_and_removal(repo, amp_cfg):
    iid = _issue(repo, amp_cfg, status="approved")
    key = amp.save_original(repo, amp_cfg, iid, label="X", title="T",
                            body="Use TrueFans CONNECT to send a tip tonight.")
    issue = amp.get_issue(repo, iid)
    assert issue["status"] == "draft"          # saving un-approves
    assert any(f["problem"].startswith("TrueFans CONNECT is a donation")
               for f in json.loads(issue["flags_json"])[key])
    assert amp.remove_original(repo, amp_cfg, iid, key)
    assert key not in json.loads(amp.get_issue(repo, iid)["sections_json"])
    assert not amp.remove_original(repo, amp_cfg, iid, "feature")   # AI sections can't be removed


def test_with_the_amp_off_the_team_page_never_mentions_it_and_nobody_loses_it(site):
    from weeklyamp.core import feature_flags as ff
    client, repo = site
    mid = _add(repo)
    _login(client, password=OWNER_PW)
    assert "AMP Magazine" in client.get("/admin/users/").text
    repo.set_feature_flag("amp_magazine", False)
    ff.invalidate_cache()
    try:
        page = client.get("/admin/users/").text
        assert "AMP" not in page and "Beehiiv drafts" not in page and 'name="role"' not in page and "My city" in page
        h = _csrf(client, "/admin/users/")
        assert client.post("/admin/users/create", headers=h, data={"email": "b@example.com", "areas": "amp", "password": "x" * 12}).status_code == 400
        assert client.post(f"/admin/users/{mid}/update", headers=h, follow_redirects=False, data={"display_name": "J"}).status_code == 303
        m = team.get_member(repo, mid)
        assert m["areas"] == "amp" and m["role"] == "writer"
        client.cookies.clear()
        _login(client, "john@example.com")
        assert client.get("/admin/amp", follow_redirects=False).headers["location"] == "/team/account"
        assert "AMP" not in client.get("/team/account").text
    finally:
        repo.set_feature_flag("amp_magazine", True)
        ff.invalidate_cache()
    assert client.get("/admin/amp", follow_redirects=False).status_code == 200
