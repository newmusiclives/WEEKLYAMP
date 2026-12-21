"""DISPATCH ↔ GoHighLevel: contact mirroring and sending through GHL campaigns.

GHL's HTTP API is replaced by an httpx MockTransport that records every call.
"""

from __future__ import annotations

import json

import httpx
import pytest

LOC = "MJ8bh3jFKw3r0HeK91yA"


@pytest.fixture(autouse=True)
def _no_shell_ghl_env(monkeypatch):
    """A developer shell may export GHL_* for other projects; ignore them."""
    for var in ("GHL_API_KEY", "GHL_LOCATION_ID", "GHL_SEND_EMAIL", "GHL_FROM_EMAIL", "GHL_USER_ID"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture()
def ghl_api(monkeypatch):
    """Route GHLClient's HTTP calls to a fake GHL; returns the call log."""
    calls: list[tuple[str, str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        calls.append((request.method, request.url.path, body))
        path = request.url.path
        if path == "/contacts/upsert":
            return httpx.Response(200, json={"contact": {"id": "c_123"}})
        if path == f"/locations/{LOC}/tags":
            return httpx.Response(200, json={"tags": [
                {"id": "t_fan", "name": "newsletter-fan"},
                {"id": "t_artist", "name": "newsletter-artist"},
            ]})
        if path.endswith("/campaigns/emails"):
            return httpx.Response(201, json={"id": "camp_1", "status": "draft"})
        if path.endswith("/schedule"):
            return httpx.Response(201, json={"campaignId": "camp_1"})
        if path.endswith("/tags") and request.method == "DELETE":
            return httpx.Response(200, json={"tags": []})
        return httpx.Response(404, json={"message": "unexpected " + path})

    import weeklyamp.delivery.ghl as ghl_mod
    real_client = httpx.Client

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(ghl_mod.httpx, "Client", fake_client)
    return calls


def _ghl_cfg(**over):
    from weeklyamp.core.models import GHLConfig
    base = dict(api_key="pit-test", location_id=LOC, send_email=True,
                from_email="dispatch@truefansdispatch.com", user_id="u_1")
    base.update(over)
    return GHLConfig(**base)


def test_location_id_is_the_dispatch_sub_account():
    from weeklyamp.core.config import load_config
    assert load_config().ghl.location_id == LOC


def test_send_settings_come_from_env(monkeypatch):
    from weeklyamp.core.config import load_config
    monkeypatch.setenv("GHL_SEND_EMAIL", "true")
    monkeypatch.setenv("GHL_FROM_EMAIL", "dispatch@truefansdispatch.com")
    monkeypatch.setenv("GHL_USER_ID", "u_9")
    g = load_config().ghl
    assert g.send_email and g.from_email == "dispatch@truefansdispatch.com" and g.user_id == "u_9"


def test_links_use_the_contacts_dispatch_token():
    from weeklyamp.delivery.css_inliner import inline_css
    from weeklyamp.delivery.ghl_email import fill_links_for_ghl
    html = inline_css('<a href="{{ unsubscribe_url }}">U</a><a href="{{ preferences_url }}">P</a>')
    out = fill_links_for_ghl(html, "https://d.example/", "dispatch_token")
    assert 'href="https://d.example/unsubscribe?token={{contact.dispatch_token}}"' in out
    assert 'href="https://d.example/preferences/{{contact.dispatch_token}}"' in out
    assert "unsubscribe_url" not in out and "preferences_url" not in out


def test_send_issue_creates_campaign_and_sends_to_edition_tag(ghl_api):
    from weeklyamp.core.config import load_config
    from weeklyamp.delivery.ghl_email import send_issue_via_ghl
    cfg = load_config()
    cfg.ghl = _ghl_cfg()
    res = send_issue_via_ghl(cfg, name="DISPATCH Fan #3", subject="S",
                             html='<a href="{{ unsubscribe_url }}">U</a>',
                             edition_slug="fan", preview_text="P")
    assert res == {"campaign_id": "camp_1", "tags": ["newsletter-fan"]}
    (_, _, create), (_, _, sched) = [c for c in ghl_api if c[0] == "POST"]
    assert create["editorType"] == "html" and create["userId"] == "u_1"
    assert "{{contact.dispatch_token}}" in create["editorContent"]
    assert sched["recipients"] == {"type": "tag", "tagIds": ["t_fan"], "freezeList": True}
    assert sched["scheduleType"] == "immediate"
    assert sched["emailMeta"]["fromEmail"] == "dispatch@truefansdispatch.com"
    assert sched["emailMeta"]["previewText"] == "P"


def test_send_refuses_when_tag_missing_in_ghl(ghl_api):
    from weeklyamp.core.config import load_config
    from weeklyamp.delivery.ghl_email import send_issue_via_ghl
    cfg = load_config()
    cfg.ghl = _ghl_cfg()
    with pytest.raises(RuntimeError, match="newsletter-venue"):
        send_issue_via_ghl(cfg, name="n", subject="s", html="h", edition_slug="venue")
    assert not any(c[1].endswith("/campaigns/emails") for c in ghl_api)   # nothing sent


def test_send_names_missing_settings():
    from weeklyamp.delivery.ghl_email import ghl_send_ready
    assert ghl_send_ready(_ghl_cfg(api_key="", from_email="", user_id="")) == [
        "GHL_API_KEY", "GHL_FROM_EMAIL", "GHL_USER_ID"]
    assert ghl_send_ready(_ghl_cfg()) == []


def test_signup_mirrors_contact_with_edition_tags_and_token(client, ghl_api, monkeypatch):
    monkeypatch.setenv("GHL_API_KEY", "pit-test")
    r = client.post("/subscribe", data={"email": "new@example.com", "first_name": "Ana",
                                        "editions": ["fan", "artist"]}, follow_redirects=False)
    assert r.status_code == 303
    (method, path, body), = [c for c in ghl_api if c[1] == "/contacts/upsert"]
    assert body["email"] == "new@example.com" and body["locationId"] == LOC
    assert sorted(body["tags"]) == ["newsletter-artist", "newsletter-fan"]
    (field,) = body["customFields"]
    assert field["key"] == "dispatch_token" and len(field["field_value"]) > 20
    from weeklyamp.web.deps import get_repo
    assert get_repo().get_subscriber_by_email("new@example.com")["ghl_contact_id"] == "c_123"

    # ... and unsubscribing takes the newsletter tags off that contact
    token = field["field_value"]
    assert client.get(f"/unsubscribe?token={token}").status_code == 200
    (method, path, body), = [c for c in ghl_api if c[0] == "DELETE"]
    assert path == "/contacts/c_123/tags" and "newsletter-fan" in body["tags"]


def test_signup_still_works_when_ghl_is_down(client, monkeypatch):
    import weeklyamp.delivery.ghl as ghl_mod
    real_client = httpx.Client
    monkeypatch.setattr(ghl_mod.httpx, "Client", lambda *a, **k: real_client(
        *a, **{**k, "transport": httpx.MockTransport(lambda req: httpx.Response(503))}))
    monkeypatch.setenv("GHL_API_KEY", "pit-test")
    r = client.post("/subscribe", data={"email": "x@example.com", "editions": ["fan"]},
                    follow_redirects=False)
    assert r.status_code == 303


def test_signup_skips_ghl_without_api_key(client, ghl_api, monkeypatch):
    monkeypatch.delenv("GHL_API_KEY", raising=False)
    client.post("/subscribe", data={"email": "y@example.com", "editions": ["fan"]})
    assert ghl_api == []


def test_publish_push_explains_missing_ghl_settings(client, monkeypatch):
    monkeypatch.setenv("GHL_SEND_EMAIL", "true")
    monkeypatch.delenv("GHL_API_KEY", raising=False)
    from weeklyamp.web.deps import get_repo
    from weeklyamp.web.routes import publish
    from weeklyamp.core.config import load_config
    repo = get_repo()
    cfg = load_config()
    html = publish._push_via_ghl(cfg, repo, {"id": 1, "issue_number": 1, "edition_slug": "fan"},
                                 {"id": 1, "html_content": "<p>x</p>"})
    body = html.body.decode() if hasattr(html, "body") else str(html)
    assert "GHL_API_KEY" in body and "GHL_FROM_EMAIL" in body


# ---- Publish → Send Test Email through GHL ----

def _publish_setup(client, monkeypatch, tmp_db, ghl):
    from weeklyamp.core.config import load_config
    from weeklyamp.db.repository import Repository
    from weeklyamp.web import security
    from weeklyamp.web.routes import publish
    monkeypatch.setattr(security, "is_authenticated", lambda request: True)
    repo = Repository(tmp_db)
    issue_id = repo.create_issue_with_schedule(1, "One", edition_slug="fan")
    repo.save_assembled(issue_id, "<html><body><p>Hello readers.</p></body></html>", "Hello readers.")
    cfg = load_config()
    cfg.ghl = ghl
    monkeypatch.setattr(publish, "get_config", lambda: cfg)
    client.cookies.set("_csrf", "tok")
    return repo, issue_id


def test_test_send_goes_to_one_address_through_ghl(client, monkeypatch, tmp_db, ghl_api):
    sent = []
    from weeklyamp.delivery import safety
    monkeypatch.setattr(safety, "_ghl_message", lambda cfg, **kw: sent.append(kw))
    repo, issue_id = _publish_setup(client, monkeypatch, tmp_db, _ghl_cfg())
    r = client.post("/publish/test-send", data={"test_to": "me@example.com"}, headers={"X-CSRF-Token": "tok"})
    assert r.status_code == 200, r.text
    assert "through GoHighLevel" in r.text
    assert [s["email"] for s in sent] == ["me@example.com"]
    assert sent[0]["subject"].startswith("[TEST]")
    assert repo.get_issue(issue_id)["status"] != "published"
    assert not [c for c in ghl_api if "campaigns" in c[1]]       # never a campaign to a tag


def test_test_send_through_ghl_needs_an_address(client, monkeypatch, tmp_db, ghl_api):
    _publish_setup(client, monkeypatch, tmp_db, _ghl_cfg())
    r = client.post("/publish/test-send", data={"test_to": ""}, headers={"X-CSRF-Token": "tok"})
    assert "Type the address" in r.text
    assert ghl_api == []


def test_test_send_message_hits_conversations_endpoint(client, monkeypatch, tmp_db):
    """The real helper: upsert the contact, then one email message to it."""
    import weeklyamp.delivery.ghl as ghl_mod
    calls = []
    real_client = ghl_mod.httpx.Client

    def handler(request):
        body = json.loads(request.content) if request.content else {}
        calls.append((request.url.path, body))
        if request.url.path == "/contacts/upsert":
            return httpx.Response(200, json={"contact": {"id": "c_9"}})
        return httpx.Response(201, json={"messageId": "m_1"})
    monkeypatch.setattr(ghl_mod.httpx, "Client", lambda *a, **k: real_client(*a, **{**k, "transport": httpx.MockTransport(handler)}))
    _publish_setup(client, monkeypatch, tmp_db, _ghl_cfg(from_name="TrueFans DISPATCH"))
    r = client.post("/publish/test-send", data={"test_to": "me@example.com"}, headers={"X-CSRF-Token": "tok"})
    assert "through GoHighLevel" in r.text, r.text
    assert [c[0] for c in calls] == ["/contacts/upsert", "/conversations/messages"]
    msg = calls[1][1]
    assert msg["type"] == "Email" and msg["contactId"] == "c_9"
    assert msg["emailFrom"] == "TrueFans DISPATCH <dispatch@truefansdispatch.com>"
