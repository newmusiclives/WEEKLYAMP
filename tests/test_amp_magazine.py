"""Tests for the AMP Magazine builder (content/amp_magazine.py).

Claude is never called: ``call_claude`` is replaced with a stub that
returns canned plan / section / fact-check replies, including the pages
it "fetched", so the evidence-based checks run for real.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from weeklyamp.content import amp_magazine as amp


SOURCE_URL = "https://example.org/bill-withers"
SOURCE_TEXT = (
    "Bill Withers was born in Slab Fork, West Virginia, in 1938. "
    "He said: \"Let your reward be in the doing of it.\" "
    "His debut album Just As I Am was released in 1971."
)


def _body(words: int, extra: str = "") -> str:
    filler = " ".join(["Music Artists build careers one Conversation at a time."] * (words // 9))
    return f"{filler}\n\n{extra}".strip()


def _section(key: str, extra: str = "", with_quote: bool = False) -> dict:
    lo, _hi = amp.SECTION_SPECS[key]["words"]
    sec = {
        "teaser": [f"A teaser for {key}."],
        "title": f"Title for {key}",
        "subtitle": "",
        "body": _body(lo + 50, extra),
        "sources": [{"url": SOURCE_URL, "used_for": "dates"}],
    }
    if with_quote:
        sec["opening_quote"] = {"text": "Let your reward be in the doing of it.",
                                "speaker": "Bill Withers", "source_url": SOURCE_URL}
    return sec


def _stub_factory(sections: dict | None = None, plan_ok: bool = True, verify_flags=None):
    """Build a call_claude stub that answers by prompt type."""
    calls = []

    def stub(config, system, prompt, **kw):
        c = amp.AmpCall()
        c.input_tokens, c.output_tokens = 1000, 500
        calls.append(prompt)
        if prompt.startswith("Plan Magazine Issue"):
            c.searches = 2
            c.search_urls = [{"url": SOURCE_URL, "title": "Withers"}]
            if plan_ok:
                plan = {"theme": "Appreciation", "theme_line": "Notice what's right.",
                        "sections": {k: {"subject": f"subject {k}", "angle": "a", "source_urls": [SOURCE_URL]}
                                     for k in amp.AI_SECTIONS}}
                c.text = "Notes.\n```json\n" + json.dumps(plan) + "\n```"
            else:
                c.text = "I couldn't plan this."
        elif prompt.startswith("Write the"):
            key = next(k for k in amp.AI_SECTIONS if f"**{amp.SECTION_NAMES[k]}**" in prompt)
            # The P.S. runs without web tools, so it reads nothing.
            if key != "ps":
                c.evidence = [{"url": SOURCE_URL, "title": "Withers", "text": SOURCE_TEXT}]
            sec = (sections or {}).get(key) or _section(key, with_quote=(key == "greatest"))
            c.text = "```json\n" + json.dumps(sec) + "\n```"
        else:  # fact-check
            c.text = json.dumps({"flags": verify_flags or []})
        return c

    stub.calls = calls
    return stub


@pytest.fixture()
def amp_repo(tmp_db):
    from weeklyamp.db.repository import Repository
    return Repository(tmp_db)


@pytest.fixture()
def amp_config():
    from weeklyamp.core.config import load_config
    cfg = load_config()
    cfg.amp.check_links = False
    cfg.amp.beehiiv_api_key = ""
    return cfg


def _generate(repo, cfg, monkeypatch, **stub_kw):
    stub = _stub_factory(**stub_kw)
    monkeypatch.setattr(amp, "call_claude", stub)
    issue = amp.create_issue(repo, date(2027, 1, 6))
    result = amp.generate_issue(repo, cfg, issue["id"])
    return amp.get_issue(repo, issue["id"]), result, stub


# ---- Style pack ----

def test_style_pack_ships_with_the_package():
    pack = amp.load_style_pack()
    assert pack["last_issue_number"] >= 171
    assert pack["partners"], "partner blocks missing"
    assert pack["covered"]["greatest"], "covered artists missing"
    assert "Voice" in pack["voice"]
    for key in amp.AI_SECTIONS:
        assert pack["sections"][key], f"no structure examples for {key}"


def test_partner_rotation_and_override(amp_config):
    a = amp.pick_partner(amp_config, 1)
    b = amp.pick_partner(amp_config, 2)
    assert a and b and a["name"] != b["name"]
    assert amp.pick_partner(amp_config, 1, "SongTown On Songwriting")["name"] == "SongTown On Songwriting"
    assert amp.pick_partner(amp_config, 1, "Nobody We Know") is None


# ---- Helpers ----

def test_next_send_date_is_the_coming_wednesday(amp_config):
    assert amp.next_send_date(amp_config, date(2026, 12, 7)) == date(2026, 12, 9)   # Mon -> Wed
    assert amp.next_send_date(amp_config, date(2026, 12, 9)) == date(2026, 12, 16)  # Wed -> next Wed


def test_extract_json_prefers_the_last_fenced_block():
    text = 'Looked at ```json\n{"a": 1}\n``` then\n```json\n{"a": 2}\n```'
    assert amp.extract_json(text) == {"a": 2}
    assert amp.extract_json('prose {"b": 3} more') == {"b": 3}
    assert amp.extract_json("no json here") is None


def test_reading_stats_match_the_archive():
    # Issue 171: 4,766 words -> "18 pages (about 27ish minutes)".
    assert amp.reading_stats(4766) == (18, 27)


# ---- Mechanical checks ----

def _flags(key, sec, allowed=(SOURCE_URL,), evidence=None):
    ev = evidence if evidence is not None else [{"url": SOURCE_URL, "title": "", "text": SOURCE_TEXT}]
    return amp.mechanical_checks(key, sec, ev, {amp._norm_url(u) for u in allowed})


def test_link_outside_research_is_flagged():
    sec = _section("recommends", extra="[Watch it](https://invented.example.com/talk)")
    assert any("link" in f["problem"].lower() and f["severity"] == "high" for f in _flags("recommends", sec))


def test_researched_link_passes_even_with_utm_tags():
    sec = _section("recommends", extra=f"[Read it]({SOURCE_URL}?utm_source=chatgpt.com)")
    assert not any("link" in f["problem"].lower() for f in _flags("recommends", sec))


def test_pull_quote_must_be_verbatim_in_a_source():
    good = _section("greatest", extra='> "Let your reward be in the doing of it."\n> — Bill Withers')
    bad = _section("greatest", extra='> "Music is the only thing that ever paid me back."\n> — Bill Withers')
    assert not any("quotation" in f["problem"] for f in _flags("greatest", good))
    assert any("quotation" in f["problem"] and f["severity"] == "high" for f in _flags("greatest", bad))


def test_opening_quote_is_checked_too():
    sec = _section("greatest")
    sec["opening_quote"] = {"text": "A line nobody ever said, anywhere at all.", "speaker": "X"}
    assert any("quotation" in f["problem"] for f in _flags("greatest", sec))


def test_banned_phrases_old_split_and_tip_are_flagged():
    sec = _section("your_biz", extra="This will unlock your career. Artists keep 80% on CONNECT if fans tip.")
    problems = " ".join(f["problem"] for f in _flags("your_biz", sec))
    assert "voice guide" in problems
    assert "80/20" in problems
    assert "donation" in problems


def test_word_count_outside_range_is_low_severity():
    sec = _section("ps")
    sec["body"] = "Too short."
    f = [x for x in _flags("ps", sec) if "words" in x["problem"]]
    assert f and f[0]["severity"] == "low"


# ---- Rendering ----

def test_inline_escapes_html_and_only_links_http():
    out = amp._inline('<script>x</script> [bad](javascript:alert(1)) [ok](https://a.example/b?x=1&y=2)')
    assert "<script>" not in out
    assert 'href="javascript' not in out
    assert 'href="https://a.example/b?x=1&amp;y=2"' in out


def test_markup_renders_quotes_bullets_and_marks():
    html = amp.amp_markup_to_html('**Mini Head.**\nText ***bold italic*** and *Title*.\n\n'
                                  '> "Quoted."\n> — Someone\n\n• one\n• two')
    assert "<strong>Mini Head.</strong>" in html
    assert "<strong><em>bold italic</em></strong>" in html and "<em>Title</em>" in html
    assert "<strong><em>&quot;Quoted.&quot;</em></strong>" in html or "<strong><em>\"Quoted.\"</em></strong>" in html
    assert "• one<br>• two" in html


# ---- Generation ----

def test_generate_issue_produces_a_reviewable_draft(amp_repo, amp_config, monkeypatch):
    issue, result, stub = _generate(amp_repo, amp_config, monkeypatch)
    assert result.get("ok"), result
    assert issue["status"] == "draft"
    assert issue["theme"] == "Appreciation"
    assert issue["issue_number"] >= 172
    sections = json.loads(issue["sections_json"])
    assert set(sections) == set(amp.AI_SECTIONS)
    # Both renders, with the AMP's furniture.
    assert "Magazine Issue" in issue["html_content"]
    assert "{{ unsubscribe_url }}" in issue["html_content"]
    assert "Let your reward be in the doing of it." in issue["html_content"]  # opening quote
    assert "in partnership with" in issue["html_content"].lower()
    assert "unsubscribe_url" not in issue["beehiiv_html"]
    assert "P.S. from PS" in issue["beehiiv_html"]
    assert issue["cost_cents"] > 0 and issue["input_tokens"] > 0
    # plan + 5 writes + fact-checks (P.S. has no sources, so 4) = 10 calls
    assert len(stub.calls) == 10


def test_fact_check_flags_are_stored_and_counted(amp_repo, amp_config, monkeypatch):
    issue, _r, _s = _generate(amp_repo, amp_config, monkeypatch, verify_flags=[
        {"severity": "high", "excerpt": "1938", "problem": "Year not in sources."}])
    flags = json.loads(issue["flags_json"])
    assert any(f["check"] == "fact-check" for f in flags["greatest"])
    assert issue["flag_count"] >= 4


def test_failed_plan_marks_issue_failed(amp_repo, amp_config, monkeypatch):
    issue, result, _s = _generate(amp_repo, amp_config, monkeypatch, plan_ok=False)
    assert "error" in result
    assert issue["status"] == "failed"
    assert issue["error"]


def test_unusable_section_is_flagged_not_fatal(amp_repo, amp_config, monkeypatch):
    issue, result, _s = _generate(amp_repo, amp_config, monkeypatch,
                                  sections={"feature": {"title": "x", "body": ""}})
    assert result.get("ok")
    flags = json.loads(issue["flags_json"])["feature"]
    assert flags[0]["check"] == "generation" and flags[0]["severity"] == "high"


def test_rewrite_one_section_keeps_the_rest(amp_repo, amp_config, monkeypatch):
    issue, _r, _s = _generate(amp_repo, amp_config, monkeypatch)
    before = json.loads(issue["sections_json"])
    new_ps = _section("ps")
    new_ps["title"] = "A new P.S."
    stub = _stub_factory(sections={"ps": new_ps})
    monkeypatch.setattr(amp, "call_claude", stub)
    amp.generate_issue(amp_repo, amp_config, issue["id"], sections_only=["ps"])
    after = json.loads(amp.get_issue(amp_repo, issue["id"])["sections_json"])
    assert after["ps"]["title"] == "A new P.S."
    assert after["greatest"] == before["greatest"]
    assert len(stub.calls) == 1  # no plan call, no fact-check for an unsourced P.S.


def test_edit_rechecks_and_unapproves(amp_repo, amp_config, monkeypatch):
    issue, _r, _s = _generate(amp_repo, amp_config, monkeypatch)
    assert amp.approve(amp_repo, issue["id"])
    sec = json.loads(issue["sections_json"])["recommends"]
    flags = amp.save_section_edit(amp_repo, amp_config, issue["id"], "recommends", "Edited", "",
                                  "Teaser one.\n\nTeaser two.",
                                  sec["body"] + "\n\n[Made up](https://nope.example.com)")
    updated = amp.get_issue(amp_repo, issue["id"])
    assert updated["status"] == "draft"
    assert json.loads(updated["sections_json"])["recommends"]["teaser"] == ["Teaser one.", "Teaser two."]
    assert "Edited" in updated["html_content"]
    assert any("link" in f["problem"].lower() for f in flags)


# ---- Delivery ----

def test_send_needs_approval_and_enabled(amp_repo, amp_config, monkeypatch):
    issue, _r, _s = _generate(amp_repo, amp_config, monkeypatch)
    assert amp.send_issue(amp_repo, amp_config, issue["id"])["skipped"] == "approve it first"
    amp.approve(amp_repo, issue["id"])
    amp_config.amp.enabled = False
    assert "amp.enabled" in amp.send_issue(amp_repo, amp_config, issue["id"])["skipped"]
    amp_config.amp.enabled = True
    assert "no subscribers" in amp.send_issue(amp_repo, amp_config, issue["id"])["skipped"]


def test_test_send_explains_when_email_is_off(amp_repo, amp_config, monkeypatch):
    issue, _r, _s = _generate(amp_repo, amp_config, monkeypatch)
    amp_config.email.enabled = False
    assert "Email sending is off" in amp.send_test(amp_repo, amp_config, issue["id"], ["a@b.co"])["error"]


def test_beehiiv_push_creates_a_draft(amp_repo, amp_config, monkeypatch):
    issue, _r, _s = _generate(amp_repo, amp_config, monkeypatch)
    assert "BEEHIIV_API_KEY" in amp.push_to_beehiiv(amp_repo, amp_config, issue["id"])["error"]

    sent = {}

    class FakeClient:
        def __init__(self, key, pub):
            sent["pub"] = pub

        def create_draft(self, title, body_html, subtitle=""):
            sent.update(title=title, body=body_html)
            return {"id": "post_123", "web_url": "https://newmusiclives.beehiiv.com/p/x"}

    import weeklyamp.delivery.beehiiv as bh
    monkeypatch.setattr(bh, "BeehiivClient", FakeClient)
    amp_config.amp.beehiiv_api_key = "k"
    assert amp.push_to_beehiiv(amp_repo, amp_config, issue["id"])["ok"]
    assert sent["pub"].startswith("pub_") and "Magazine Issue" in sent["title"]
    assert amp.get_issue(amp_repo, issue["id"])["beehiiv_post_id"] == "post_123"


def test_beehiiv_client_sends_a_draft_never_a_send(monkeypatch):
    import httpx
    from weeklyamp.delivery import beehiiv as bh

    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["json"] = json.loads(request.content)
        return httpx.Response(201, json={"data": {"id": "post_1"}})

    client = bh.BeehiivClient("key", "pub_x")
    client._client = httpx.Client(base_url=bh.API_BASE, transport=httpx.MockTransport(handler))
    assert client.create_draft("T", "<p>x</p>")["id"] == "post_1"
    assert seen["url"].endswith("/publications/pub_x/posts")
    assert seen["json"]["status"] == "draft"

    client = bh.BeehiivClient("key", "pub_x")
    client._client = httpx.Client(base_url=bh.API_BASE,
                                  transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    with pytest.raises(bh.BeehiivError, match="Pro or"):
        client.create_draft("T", "<p>x</p>")


# ---- Review desk ----

def test_review_desk_pages_render(client, monkeypatch):
    from weeklyamp.web.deps import get_config, get_repo
    repo, cfg = get_repo(), get_config()
    cfg.amp.check_links = False
    monkeypatch.setattr(amp, "call_claude", _stub_factory())
    issue = amp.create_issue(repo, date(2027, 1, 13))
    amp.generate_issue(repo, cfg, issue["id"])

    r = client.get("/admin/amp")
    assert r.status_code == 200 and "Magazine builder" in r.text
    r = client.get(f"/admin/amp/{issue['id']}")
    assert r.status_code == 200 and "Side by side" in r.text and "Approve" in r.text
    for kind in ("email", "beehiiv"):
        r = client.get(f"/admin/amp/preview/{issue['id']}/{kind}")
        assert r.status_code == 200
        assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert client.get("/admin/amp").headers["X-Frame-Options"] == "DENY"


def test_orphaned_generation_can_be_restarted(amp_repo, amp_config, monkeypatch):
    issue = amp.create_issue(amp_repo, date(2027, 1, 20))
    amp.update_issue(amp_repo, issue["id"], status="generating")
    monkeypatch.setattr(amp.threading, "Thread", lambda *a, **k: type("T", (), {"start": lambda self: None})())
    assert amp.start_generation(amp_repo, amp_config, issue["id"]) is False   # fresh: refuse
    conn = amp_repo._conn()
    conn.execute("UPDATE amp_issues SET updated_at = '2026-01-01T00:00:00+00:00' WHERE id = ?", (issue["id"],))
    conn.commit(); conn.close()
    assert amp.start_generation(amp_repo, amp_config, issue["id"]) is True    # stale: restart


def test_dashboard_shows_amp_card_with_both_delivery_options(client):
    """The admin dashboard links to the AMP desk and shows both delivery paths."""
    from weeklyamp.web.deps import get_repo
    repo = get_repo()
    issue = amp.create_issue(repo, date(2027, 1, 6))
    amp.update_issue(repo, issue["id"], theme="Commitment", status="draft")

    r = client.get("/dashboard")
    assert r.status_code == 200
    html = r.text
    assert "TrueFans AMP Magazine" in html and "Open the AMP desk" in html
    assert "Option A &middot; Beehiiv draft" in html
    assert "Option B &middot; Send via DISPATCH" in html
    assert f'href="/admin/amp/{issue["id"]}"' in html
