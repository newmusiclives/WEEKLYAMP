"""Opening preferences and pressing Save must not change anything."""

from __future__ import annotations

import re

import pytest

from weeklyamp.core import feature_flags as ff


@pytest.fixture()
def prefs(tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    from weeklyamp.core.database import init_database, seed_editions
    from weeklyamp.db.repository import Repository
    from weeklyamp.web.app import create_app
    path = str(tmp_path / "prefs.db")
    init_database(path)
    seed_editions(path)
    monkeypatch.setenv("WEEKLYAMP_DB_PATH", path)
    ff.invalidate_cache()
    repo = Repository(path)
    sid = repo.subscribe_to_editions(
        "a@x.com", ["fan", "artist", "daily-action"],
        edition_days={"fan": ["saturday"], "artist": ["monday", "wednesday"], "daily-action": ["friday"]})
    repo.upsert_subscriber_preferences(sid, "weekly_digest", -1, "America/Phoenix", "folk")
    conn = repo._conn()
    conn.execute("UPDATE subscribers SET unsubscribe_token = 'tok' WHERE id = ?", (sid,))
    conn.commit()
    conn.close()

    def saved():
        conn = repo._conn()
        rows = conn.execute(
            "SELECT ne.slug, se.send_days FROM subscriber_editions se "
            "JOIN newsletter_editions ne ON ne.id = se.edition_id").fetchall()
        conn.close()
        p = repo.get_subscriber_preferences(sid)
        return ({r["slug"]: r["send_days"] for r in rows},
                p["content_frequency"], p["timezone"], p["interests"])

    yield TestClient(create_app()), saved
    ff.invalidate_cache()


def form_as_shown(html):
    """What a browser would submit if the reader just pressed Save."""
    data = {}
    for tag in re.findall(r"<input[^>]*>", html):
        name = re.search(r'name="(\w+)"', tag)
        if not name:
            continue
        if re.search(r'type="(checkbox|radio)"', tag) and not re.search(r"\bchecked\b", tag):
            continue
        value = re.search(r'value="([^"]*)"', tag)
        data.setdefault(name[1], []).append(value[1] if value else "")
    data["timezone"] = re.search(r'<option value="([^"]+)" selected', html)[1]
    return data


def test_saving_untouched_changes_nothing(prefs):
    client, saved = prefs
    before = saved()
    form = form_as_shown(client.get("/preferences/tok").text)
    assert sorted(form["editions"]) == ["artist", "fan"]
    assert client.post("/preferences/tok", data=form).status_code == 200
    assert saved() == before


def test_real_changes_are_saved(prefs):
    client, saved = prefs
    client.post("/preferences/tok", data={
        "editions": ["artist", "venue"], "send_days": ["saturday"], "timezone": "America/Denver"})
    editions, _, zone, _ = saved()
    assert editions == {"artist": "saturday", "venue": "saturday", "daily-action": "friday"}
    assert zone == "America/Denver"
