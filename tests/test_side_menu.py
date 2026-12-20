"""The admin side menu: every link opens, and links for switched-off features are hidden.

Checked by hand in Chrome on December 20, 2026 after the redesign; this keeps it true.
"""
import re
from pathlib import Path

import pytest

from weeklyamp.core import feature_flags as ff
from weeklyamp.core.feature_flags import FLAG_METADATA

BASE = Path("templates/web/base.html").read_text()


def _gated_links():
    """href -> the flags that show it, read from the {% if ff(...) %} blocks in base.html."""
    gated = {}
    for cond, body in re.findall(r"\{% if (ff\([^%]*?)%\}(.*?)\{% endif %\}", BASE, re.S):
        flags = re.findall(r'ff\("(\w+)"\)', cond)
        for href in re.findall(r'<a href="(/[^"]*)"', body):
            gated[href] = flags
    return gated


GATED = _gated_links()


def _set_all(repo, on):
    for key in FLAG_METADATA:
        repo.set_feature_flag(key, on)
    ff.invalidate_cache()


def _menu(client):
    page = client.get("/dashboard")
    assert page.status_code == 200
    nav = re.search(r"<nav>(.*?)</nav>", page.text, re.S)[1]
    return re.findall(r'<a href="(/[^"]*)"([^>]*)>', nav)


@pytest.fixture
def owner(client, repo, monkeypatch):
    monkeypatch.setattr("weeklyamp.web.deps.get_repo", lambda: repo)
    client.get("/dashboard")            # sets the CSRF cookie
    yield client
    ff.invalidate_cache()


def test_the_menu_knows_which_links_belong_to_a_switch():
    assert {"/trivia/", "/admin/daily-action", "/admin/amp", "/pricing/", "/admin/network"} <= set(GATED)
    assert all(flag in FLAG_METADATA for flags in GATED.values() for flag in flags)


@pytest.mark.parametrize("on", [True, False], ids=["flags-on", "flags-off"])
def test_every_menu_link_opens(owner, repo, on):
    _set_all(repo, on)
    links = _menu(owner)
    hrefs = [h for h, _ in links]
    assert len(hrefs) == len(set(hrefs)), "a link is in the menu twice"
    bad = []
    for href, attrs in links:
        if href == "/logout":
            continue
        r = owner.get(href, follow_redirects=True)
        if r.status_code != 200:
            bad.append(f"{href} -> {r.status_code}")
        elif "text/html" in r.headers.get("content-type", "") and "_blank" not in attrs and 'class="sidebar"' not in r.text:
            bad.append(f"{href} opens without the admin menu")
    assert not bad, bad


def test_links_for_switched_off_features_are_hidden(owner, repo):
    _set_all(repo, True)
    shown = {h for h, _ in _menu(owner)}
    assert set(GATED) <= shown, set(GATED) - shown
    _set_all(repo, False)
    shown = {h for h, _ in _menu(owner)}
    assert not set(GATED) & shown, set(GATED) & shown
    assert {"/dashboard", "/research/", "/subscribers/", "/admin/feature-flags"} <= shown


def test_each_page_lights_up_its_own_menu_item(owner, repo):
    _set_all(repo, True)
    wrong = []
    for href, attrs in _menu(owner):
        if href == "/logout" or "_blank" in attrs:
            continue
        r = owner.get(href, follow_redirects=True)
        if "text/html" not in r.headers.get("content-type", ""):
            continue
        nav = re.search(r"<nav>(.*?)</nav>", r.text, re.S)
        active = re.findall(r'<a href="(/[^"]*)"[^>]*class="active"', nav[1]) if nav else []
        if active and active != [href]:
            wrong.append(f"{href} lights up {active}")
    assert not wrong, wrong


# ---- Faults the menu review found and fixed (December 20, 2026) ----

def test_feature_flag_switches_send_their_change():
    """The trigger listened on the hidden 'key' input, which never changes, so flipping a switch did nothing."""
    row = Path("templates/web/admin_feature_flags_row.html").read_text()
    assert 'hx-trigger="change"' in row and "from:find" not in row


def test_the_sample_polls_work_without_inline_script_or_made_up_votes():
    for name in ("fan_monday", "artist_monday", "industry_monday", "corrales_artist", "tucson_artist"):
        page = Path(f"demo_{name}.html").read_text()
        assert "onclick" not in page and "votes:" not in page and "votePoll" not in page, name
        assert "data-sample-poll" in page and "/static/sample-poll.js" in page, name
    assert "votes" not in Path("templates/web/static/sample-poll.js").read_text().replace("vote counts", "")


def test_media_kit_shows_only_real_figures(owner, repo):
    kit = owner.get("/admin/analytics/media-kit").text
    assert "Venue Edition" in kit and "Primary Age Range" not in kit and "~35%" not in kit


def test_artist_buttons_swap_in_the_table_not_a_whole_page(owner, repo):
    pid = repo.create_artist_profile(slug="t-duo", artist_name="T Duo")
    tok = owner.cookies.get("_csrf")
    r = owner.post(f"/admin/artists/{pid}/approve", headers={"X-CSRF-Token": tok, "HX-Request": "true"})
    assert r.status_code == 200 and "T Duo" in r.text and 'class="sidebar"' not in r.text


def test_trivia_and_scheduled_sends_explain_a_missing_issue(owner, repo):
    repo.set_feature_flag("trivia", True)
    ff.invalidate_cache()
    tok = owner.cookies.get("_csrf")
    r = owner.post("/trivia/create", data={"question_type": "poll", "question_text": "Q?", "options": "a,b", "target_issue_id": "", "csrf_token": tok})
    assert r.status_code == 200 and "Created poll" in r.text
    r = owner.post("/schedule/scheduled-sends", data={"issue_id": "", "subject": "", "scheduled_at": ""}, headers={"X-CSRF-Token": tok})
    assert r.status_code == 200 and "Pick an issue first" in r.text


def test_bright_edition_colours_are_darkened_for_text():
    from weeklyamp.web.deps import _ink

    def contrast(hexc):
        rgb = [int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        lum = sum(w * (v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4) for w, v in zip((.2126, .7152, .0722), rgb))
        return 1.05 / (lum + .05)
    assert contrast(_ink("#F59E0B")) >= 4.5 and _ink("#1F5E3D") == "#1f5e3d" and _ink("var(--x)") == "var(--x)"
