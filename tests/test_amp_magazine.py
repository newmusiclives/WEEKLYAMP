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
        if prompt.startswith("You are fact-checking"):
            c.text = json.dumps({"flags": verify_flags or []})
        elif "already been recommended in the AMP" in prompt:
            c.text = '```json\n' + json.dumps({"subject": f"fresh pick {len(calls)}", "angle": "a",
                                                  "source_urls": [f"https://example.org/fresh-{len(calls)}"]}) + '\n```'
        elif "Plan Magazine Issue" in prompt or "Plan Saturday Issue" in prompt:
            c.searches = 2
            c.search_urls = [{"url": SOURCE_URL, "title": "Withers"}]
            keys = amp.SAT_AI if "Plan Saturday Issue" in prompt else amp.AI_SECTIONS
            if plan_ok:
                plan = {"theme": "Appreciation", "theme_line": "Notice what's right.",
                        "sections": {k: {"subject": f"subject {k}", "angle": "a", "source_urls": [SOURCE_URL]}
                                     for k in keys}}
                c.text = "Notes.\n```json\n" + json.dumps(plan) + "\n```"
            else:
                c.text = "I couldn't plan this."
        elif "Write the **" in prompt:
            key = next(k for k in amp.AI_SECTIONS + amp.SAT_AI if f"**{amp.SECTION_NAMES[k]}**" in prompt)
            # Pieces without research (P.S., Script, Checklist) read nothing.
            if amp.SECTION_SPECS[key].get("research", True):
                c.evidence = [{"url": SOURCE_URL, "title": "Withers", "text": SOURCE_TEXT}]
            sec = (sections or {}).get(key) or _section(key, with_quote=(key == "greatest"))
            c.text = "```json\n" + json.dumps(sec) + "\n```"
        else:
            raise AssertionError("unexpected prompt: " + prompt[:80])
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


FAKE_PHOTO = {"url": "https://upload.wikimedia.org/thumb/withers.jpg", "page_url": "https://commons.wikimedia.org/wiki/File:Withers.jpg",
              "alt": "Bill Withers", "author": "Jane Doe", "license": "CC BY-SA 4.0", "license_url": "",
              "credit": "Photo: Jane Doe, CC BY-SA 4.0, via Wikimedia Commons"}


_REAL_PHOTO_LOOKUP = amp.find_free_artist_image


@pytest.fixture(autouse=True)
def _no_wikimedia(monkeypatch):
    """No test reaches Wikimedia; _generate and the lookup test set their own."""
    monkeypatch.setattr(amp, "find_free_artist_image", lambda name, url="": dict(FAKE_PHOTO))


def _generate(repo, cfg, monkeypatch, photo=FAKE_PHOTO, **stub_kw):
    stub = _stub_factory(**stub_kw)
    monkeypatch.setattr(amp, "call_claude", stub)
    monkeypatch.setattr(amp, "find_free_artist_image", lambda name, url="": dict(photo) if photo else None)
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


def test_lines_to_remember_and_unattributed_quotes_are_centred():
    html = amp.amp_markup_to_html(
        "***How many eyes did you make shine today?***\n\n"
        "• ***Lovely Day*** **(1977)** — an anthem.\n\n"
        '> "A line."\n> — Someone\n\n> "No speaker."',
        styles=amp.EMAIL_STYLES)
    blocks = html.split("\n")
    assert "text-align:center" in blocks[0]          # stand-alone bold italic
    assert "text-align:center" not in blocks[1]      # bulleted bold italic stays left
    assert "text-align:center" not in blocks[2]      # quote with a speaker stays left
    assert "text-align:center" in blocks[3]          # quote with no speaker


def test_image_line_renders_as_a_centred_image_and_is_not_a_link():
    html = amp.amp_markup_to_html("Text before.\n![Album cover](https://upload.wikimedia.org/a.jpg)\nText after.",
                                  styles=amp.EMAIL_STYLES)
    assert '<img src="https://upload.wikimedia.org/a.jpg"' in html
    assert "<a href" not in html
    assert html.count("<p") == 3


def test_image_must_appear_in_a_fetched_page():
    url = "https://upload.wikimedia.org/wikipedia/en/cover.jpg"
    sec = _section("greatest", extra=f"![Cover]({url})")
    assert any("image" in f["problem"].lower() and f["severity"] == "high" for f in _flags("greatest", sec))
    ev = [{"url": SOURCE_URL, "title": "", "text": SOURCE_TEXT + f" ![cover]({url})"}]
    assert not any("image" in f["problem"].lower() for f in _flags("greatest", sec, evidence=ev))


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
    assert "{{ preferences_url }}" in issue["html_content"]
    # The Beehiiv shell: masthead, title with its bullet, social bar, yellow footer.
    assert "TrueFans_AMP__NEW.png" in issue["html_content"]
    assert "• for MUSIC ARTISTS the TrueFans AMP — Magazine Issue" in issue["html_content"]
    assert "x_light.png" in issue["html_content"] and "#ffcc00" in issue["html_content"]
    assert "Corrales, New Mexico 87048, United States" in issue["html_content"]
    assert "#ffea96" in issue["html_content"] and "#ffea96" in issue["beehiiv_html"]  # partner box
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


# ---- Artist photo ----

def test_greatest_carries_a_credited_free_photo(amp_repo, amp_config, monkeypatch):
    issue, _r, _s = _generate(amp_repo, amp_config, monkeypatch)
    greatest = json.loads(issue["sections_json"])["greatest"]
    assert greatest["image"]["license"] == "CC BY-SA 4.0"
    html = issue["html_content"]
    assert '<img src="https://upload.wikimedia.org/thumb/withers.jpg"' in html
    assert "Photo: Jane Doe, CC BY-SA 4.0, via Wikimedia Commons" in html
    # after the piece's opening paragraph, not before its header
    assert html.index("withers.jpg") > html.index("• Greatest Music Artists of All Time")
    assert "withers.jpg" in issue["beehiiv_html"]
    assert "withers.jpg" not in issue["text_content"]


def test_missing_free_photo_is_flagged_not_fatal(amp_repo, amp_config, monkeypatch):
    issue, result, _s = _generate(amp_repo, amp_config, monkeypatch, photo=None)
    assert result.get("ok")
    flags = json.loads(issue["flags_json"])["greatest"]
    assert any(f["check"] == "image" for f in flags)


def test_photo_can_be_replaced_or_removed_by_hand(amp_repo, amp_config, monkeypatch):
    issue, _r, _s = _generate(amp_repo, amp_config, monkeypatch)
    sec = json.loads(issue["sections_json"])["greatest"]
    args = (amp_repo, amp_config, issue["id"], "greatest", sec["title"], sec.get("subtitle", ""),
            "\n\n".join(sec["teaser"]), sec["body"])
    amp.save_section_edit(*args, image_url="https://example.org/mine.jpg", image_credit="Photo: me")
    html = amp.get_issue(amp_repo, issue["id"])["html_content"]
    assert "https://example.org/mine.jpg" in html and "Photo: me" in html
    flags = amp.save_section_edit(*args, image_url="", image_credit="")
    assert "mine.jpg" not in amp.get_issue(amp_repo, issue["id"])["html_content"]
    assert any(f["check"] == "image" for f in flags)


class _FakeWiki:
    """Stands in for httpx.Client against the two Wikimedia APIs."""

    def __init__(self, on_commons=True, licence="CC BY-SA 4.0", image="Bill Withers 1976.jpg", missing=()):
        self.on_commons, self.licence, self.image, self.missing = on_commons, licence, image, set(missing)

    def __call__(self, *a, **kw):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, params=None):
        params = params or {}
        if params.get("list") == "search":
            data = {"query": {"search": [{"title": "John Carter Cash"}, {"title": "Bill Withers discography"},
                                          {"title": "Prince (musician)"}]}}
        elif str(params.get("prop", "")).startswith("pageimages"):
            if params.get("titles") in self.missing:
                data = {"query": {"pages": [{"title": params["titles"], "missing": True}]}}
            else:
                desc = "Title of nobility" if params["titles"] == "Prince" else "American singer-songwriter"
                data = {"query": {"pages": [{"title": params["titles"], "pageimage": self.image,
                                             "description": desc}]}}
        elif not self.on_commons:
            data = {"query": {"pages": [{"title": "File:" + self.image, "missing": True}]}}
        else:
            data = {"query": {"pages": [{"imageinfo": [{
                "thumburl": "https://upload.wikimedia.org/x/900px-w.jpg",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:W.jpg",
                "extmetadata": {"LicenseShortName": {"value": self.licence},
                                "Artist": {"value": '<a href="x">Jane <b>Doe</b></a>'}}}]}]}}

        class R:
            def raise_for_status(self):
                pass

            def json(self):
                return data
        return R()


def test_photo_lookup_takes_only_free_commons_files(monkeypatch):
    import httpx
    monkeypatch.setattr(httpx, "Client", _FakeWiki())
    img = _REAL_PHOTO_LOOKUP("Bill Withers")
    assert img and img["url"].startswith("https://upload.wikimedia.org/")
    assert img["credit"] == "Photo: Jane Doe, CC BY-SA 4.0, via Wikimedia Commons"
    monkeypatch.setattr(httpx, "Client", _FakeWiki(on_commons=False))  # Wikipedia's own non-free file
    assert _REAL_PHOTO_LOOKUP("Bill Withers") is None
    monkeypatch.setattr(httpx, "Client", _FakeWiki(licence="Fair use"))
    assert _REAL_PHOTO_LOOKUP("Bill Withers") is None
    monkeypatch.setattr(httpx, "Client", _FakeWiki(image="Signature.svg"))
    assert _REAL_PHOTO_LOOKUP("Bill Withers") is None
    # No exact page: a search hit is taken only if titled with the artist's name,
    # never a relative's page that happens to rank first.
    monkeypatch.setattr(httpx, "Client", _FakeWiki(missing={"Johnny Cash"}))
    assert _REAL_PHOTO_LOOKUP("Johnny Cash") is None
    monkeypatch.setattr(httpx, "Client", _FakeWiki(missing={"Bill Withers"}))
    assert _REAL_PHOTO_LOOKUP("Bill Withers") is None       # a discography page is not the artist
    monkeypatch.setattr(httpx, "Client", _FakeWiki())
    assert _REAL_PHOTO_LOOKUP("Prince") is not None         # "Prince" is the royal title; "Prince (musician)" is him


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


# ---- Never repeat a Greatest artist ----

def test_reviewed_list_covers_the_whole_archive():
    data = amp.reviewed_greatest()
    names = {e["name"] for e in data["profiled"]}
    assert data["through_issue"] >= 171
    for n in ("Hank Williams", "Johnny Cash", "Carole King", "Bill Withers", "Dolly Parton",
              "Smokey Robinson", "Bernie Taupin", "Miriam Makeba"):
        assert n in names, n
    assert {e["name"] for e in data["listed_not_profiled"]} >= {"Bob Dylan", "Joni Mitchell"}


@pytest.mark.parametrize("pick,expected", [
    ("Johnny Cash", True), ("Carol King", True), ("Ozzy Osborne", True), ("Yusuf Islam", True),
    ("Annie Lenox", True), ("Glenn Campbell", True), ("Aretha Franklin", False), ("Queen", False),
    ("Hank Williams Jr.", False), ("Bob Dylan", False),
])
def test_repeat_guard_matches_names_with_spelling_slack(pick, expected):
    assert bool(amp.repeat_of(pick, amp.covered_greatest())) is expected


def test_listed_only_artists_are_marked_not_blocked():
    assert "Issue 16" in amp.listed_only("Joni Mitchell")
    assert amp.listed_only("Johnny Cash") == ""


def test_repeat_pick_is_replanned_before_writing(amp_repo, amp_config, monkeypatch):
    base = _stub_factory()

    def stub(config, system, prompt, **kw):
        if "Plan Magazine Issue" in prompt:
            c = base(config, system, prompt, **kw)
            plan = amp.extract_json(c.text)
            plan["sections"]["greatest"]["subject"] = "Johnny Cash"
            c.text = "```json\n" + json.dumps(plan) + "\n```"
            return c
        if "already been profiled" in prompt:
            c = amp.AmpCall()
            c.text = '```json\n{"subject": "Sister Sledge", "angle": "a", "source_urls": []}\n```'
            return c
        return base(config, system, prompt, **kw)

    monkeypatch.setattr(amp, "call_claude", stub)
    issue = amp.create_issue(amp_repo, date(2027, 1, 6))
    amp.generate_issue(amp_repo, amp_config, issue["id"])
    plan = json.loads(amp.get_issue(amp_repo, issue["id"])["plan_json"])
    assert plan["sections"]["greatest"]["subject"] == "Sister Sledge"


# ---- Special editions ----

@pytest.mark.parametrize("d,key", [
    (date(2026, 12, 23), "christmas"), (date(2026, 12, 30), "new_year"), (date(2027, 1, 6), None),
    (date(2026, 11, 25), "thanksgiving"), (date(2027, 11, 24), "thanksgiving"), (date(2027, 11, 17), None),
    (date(2027, 7, 28), "anniversary"), (date(2027, 8, 4), None), (date(2027, 12, 22), "christmas"),
    (date(2027, 12, 29), "new_year"),
])
def test_specials_claim_the_right_send_dates(amp_config, d, key):
    sp = amp.special_for(amp_config, d)
    assert (sp or {}).get("key") == key


def test_anniversary_counts_the_years(amp_config):
    sp = amp.special_for(amp_config, date(2027, 7, 28))
    assert sp["title_suffix"] == "— 4th Anniversary Special"
    assert "4 years ago" in sp["brief"] and "{" not in sp["brief"]


def test_special_choice_can_be_forced_or_switched_off(amp_config):
    assert amp.special_for_request(amp_config, date(2026, 12, 23), "none") is None
    assert amp.special_for_request(amp_config, date(2027, 1, 6), "christmas")["key"] == "christmas"
    amp_config.amp.specials[0].enabled = False
    assert amp.special_for(amp_config, date(2026, 12, 23)) is None


def test_christmas_issue_is_planned_and_titled_as_a_special(amp_repo, amp_config, monkeypatch):
    stub = _stub_factory()
    monkeypatch.setattr(amp, "call_claude", stub)
    issue = amp.create_issue(amp_repo, date(2026, 12, 23))
    amp.generate_issue(amp_repo, amp_config, issue["id"])
    issue = amp.get_issue(amp_repo, issue["id"])
    plan_prompt = next(p for p in stub.calls if "Plan Magazine Issue" in p)
    assert 'special_edition name="Christmas"' in plan_prompt
    assert any("Holiday Holyday" in p for p in stub.calls if "Write the **" in p)
    assert json.loads(issue["plan_json"])["special"] == "christmas"
    assert amp.issue_title(amp_config, issue["issue_number"], issue).endswith("— Holiday Holyday Special")
    assert "Holiday Holyday Special" in issue["html_content"]


# ---- The Saturday issue ----

def test_saturday_issue_builds_on_wednesday(amp_repo, amp_config, monkeypatch):
    _generate(amp_repo, amp_config, monkeypatch)            # Wednesday 2027-01-06
    stub = _stub_factory()
    monkeypatch.setattr(amp, "call_claude", stub)
    sat = amp.create_issue(amp_repo, date(2027, 1, 9), kind="saturday", config=amp_config,
                           group_links="Release-week checklist | https://example.org/post | worth stealing")
    assert sat["kind"] == "saturday" and sat["issue_number"] == amp_config.amp.saturday.first_number
    result = amp.generate_issue(amp_repo, amp_config, sat["id"])
    assert result.get("ok"), result
    sat = amp.get_issue(amp_repo, sat["id"])
    sections = json.loads(sat["sections_json"])
    assert set(sections) == set(amp.SAT_AI) | {"group"}
    plan_prompt = next(p for p in stub.calls if "Plan Saturday Issue" in p)
    assert '"Appreciation"' in plan_prompt                    # Wednesday's theme carried over
    assert not any("Greatest" in p for p in stub.calls if "Write the **" in p)
    html = sat["html_content"]
    assert "SATURDAY" in amp.issue_title(amp_config, sat["issue_number"], sat)
    assert "This Week&#x27;s Move" in html or "This Week's Move" in html
    assert 'href="https://example.org/post"' in html and "Wednesday was Appreciation" in html


def test_saturday_numbering_is_separate(amp_repo, amp_config):
    m = amp.create_issue(amp_repo, date(2027, 1, 6))
    s1 = amp.create_issue(amp_repo, date(2027, 1, 9), kind="saturday", config=amp_config)
    s2 = amp.create_issue(amp_repo, date(2027, 1, 16), kind="saturday", config=amp_config)
    assert m["issue_number"] >= 172 and (s1["issue_number"], s2["issue_number"]) == (1, 2)
    assert amp.next_issue_number(amp_repo) == m["issue_number"] + 1


def test_saturday_send_is_gated_by_its_own_switch(amp_repo, amp_config):
    sat = amp.create_issue(amp_repo, date(2027, 1, 9), kind="saturday", config=amp_config)
    amp.update_issue(amp_repo, sat["id"], status="approved")
    amp_config.amp.enabled = True
    assert "saturday" in amp.send_issue(amp_repo, amp_config, sat["id"])["skipped"]


def test_group_links_parse(amp_config):
    g = amp.group_section("A post | https://x.org/a | good\nhttps://x.org/b\n\nJust a note")
    assert "• [A post](https://x.org/a) — good" in g["body"]
    assert "• [https://x.org/b](https://x.org/b)" in g["body"]
    assert "• Just a note" in g["body"]
    assert amp.group_section("") is None


def test_rewriting_an_issue_still_blocks_an_archive_repeat(amp_repo, amp_config, monkeypatch):
    issue, _r, _s = _generate(amp_repo, amp_config, monkeypatch)
    sections = json.loads(issue["sections_json"])
    sections["greatest"]["artist_name"] = "Johnny Cash"
    amp.update_issue(amp_repo, issue["id"], sections_json=json.dumps(sections))
    # Its own row is skipped, but the Issue 78 feature still counts.
    assert amp.repeat_of("Johnny Cash", amp.covered_greatest(amp_repo, issue["id"]))


def test_greatest_can_be_rewritten_as_a_labelled_revisit(amp_repo, amp_config, monkeypatch):
    issue, _r, stub = _generate(amp_repo, amp_config, monkeypatch)
    amp.set_request(amp_repo, issue["id"], greatest_revisit="Johnny Cash")
    stub = _stub_factory()
    monkeypatch.setattr(amp, "call_claude", stub)
    amp.generate_issue(amp_repo, amp_config, issue["id"], sections_only=["greatest"])
    issue = amp.get_issue(amp_repo, issue["id"])
    sec = json.loads(issue["sections_json"])["greatest"]
    flags = json.loads(issue["flags_json"])["greatest"]
    assert sec["title"].endswith("(Revisited)") and sec["revisit"]["first"] == "2025-01-22"
    assert not any(f.get("check") == "repeat" for f in flags)
    assert not any("already been profiled" in p for p in stub.calls)
    assert any("REVISIT" in p and "January 22, 2025" in p for p in stub.calls if "Write the **" in p)


def test_closing_line_has_no_facebook_group_invite(amp_repo, amp_config, monkeypatch):
    issue, _r, _s = _generate(amp_repo, amp_config, monkeypatch)
    for html in (issue["html_content"], issue["beehiiv_html"]):
        assert "pass the TrueFans AMP" in html
        assert "Group on Facebook" not in html and "join us in the" not in html


@pytest.mark.parametrize("url,house", [
    ("https://truefansconnect.com/", True),
    ("https://www.paulksaunders.com/sixteen/", True),
    ("https://truefansconnect.com.evil.example/", False),
    ("https://example.com/truefansconnect.com", False),
])
def test_house_links_pass_the_link_check(url, house):
    flags = amp.mechanical_checks("tool", {"body": f"[Go]({url})"}, [], set())
    assert (not any("may be invented" in f["problem"] for f in flags)) == house


def test_edit_drops_fact_check_flags_for_cut_text(amp_repo, amp_config, monkeypatch):
    issue, _r, _s = _generate(amp_repo, amp_config, monkeypatch, verify_flags=[
        {"severity": "high", "excerpt": "1938", "problem": "Year not in sources."}])
    sec = json.loads(issue["sections_json"])["greatest"]
    teaser = "\n\n".join(sec.get("teaser") or [])
    kept = amp.save_section_edit(amp_repo, amp_config, issue["id"], "greatest", sec["title"],
                                 sec.get("subtitle", ""), teaser, sec["body"])
    assert any(f["check"] == "fact-check" and f["excerpt"] == "1938" for f in kept) == ("1938" in sec["body"])
    cut = amp.save_section_edit(amp_repo, amp_config, issue["id"], "greatest", sec["title"],
                                sec.get("subtitle", ""), teaser, sec["body"].replace("1938", "the late 1930s"))
    assert not any(f["excerpt"] == "1938" for f in cut)


# ---- Never recommend the same thing twice ----

@pytest.mark.parametrize("pick,expected", [
    ("The Artist's Way by Julia Cameron", True), ("How Music Works by David Byrne", True),
    ("Song Explorer", True), ("Stop Making Sense", True), ("Hit Songs Deconstructed", True),
    ("The Honest Broker", True), ("Made to Stick by Chip and Dan Heath", False),
    ("The Music Business", False), ("A TED Talk on creativity", False), ("Range by David Epstein", False),
])
def test_recommend_guard_knows_the_archive(pick, expected):
    assert bool(amp.pick_repeat(pick, "", amp.past_picks())) is expected


def test_same_page_counts_as_a_repeat_but_a_bare_site_does_not():
    picks = [{"key": "tool", "label": "Countdown Pages", "url": "https://www.example.com/help/countdown?utm=x",
              "date": "", "where": "Saturday 1"}]
    assert amp.pick_repeat("Something renamed", "http://example.com/help/countdown/", picks)
    assert not amp.pick_repeat("Something else", "https://example.com/", picks)


def _plan_with(base, overrides):
    def stub(config, system, prompt, **kw):
        c = base(config, system, prompt, **kw)
        if "Plan Magazine Issue" in prompt or "Plan Saturday Issue" in prompt:
            plan = amp.extract_json(c.text)
            for k, subj in overrides.items():
                if k in plan["sections"]:
                    plan["sections"][k]["subject"] = subj
            c.text = "```json\n" + json.dumps(plan) + "\n```"
        return c
    stub.calls = base.calls
    return stub


def test_repeat_recommendation_is_replanned_before_writing(amp_repo, amp_config, monkeypatch):
    stub = _plan_with(_stub_factory(), {"recommends": "The Artist's Way by Julia Cameron"})
    monkeypatch.setattr(amp, "call_claude", stub)
    issue = amp.create_issue(amp_repo, date(2027, 1, 6))
    amp.generate_issue(amp_repo, amp_config, issue["id"])
    plan = json.loads(amp.get_issue(amp_repo, issue["id"])["plan_json"])
    assert plan["sections"]["recommends"]["subject"].startswith("fresh pick")
    replan = next(p for p in stub.calls if "already been recommended in the AMP" in p)
    assert "Artist's Way" in replan


def test_editor_can_ask_for_a_repeat_and_gets_a_note(amp_repo, amp_config, monkeypatch):
    stub = _plan_with(_stub_factory(), {"recommends": "The Artist's Way by Julia Cameron"})
    monkeypatch.setattr(amp, "call_claude", stub)
    issue = amp.create_issue(amp_repo, date(2027, 1, 6), hints={"recommends": "The Artist's Way, again"})
    amp.generate_issue(amp_repo, amp_config, issue["id"])
    issue = amp.get_issue(amp_repo, issue["id"])
    assert json.loads(issue["plan_json"])["sections"]["recommends"]["subject"].startswith("The Artist's Way")
    flags = [f for f in json.loads(issue["flags_json"])["recommends"] if f["check"] == "repeat"]
    assert flags and flags[0]["severity"] == "medium" and "You asked for it" in flags[0]["problem"]


def test_saturday_tool_cannot_repeat_a_wednesday_recommendation(amp_repo, amp_config, monkeypatch):
    _generate(amp_repo, amp_config, monkeypatch)            # Wednesday 2027-01-06 recommends "subject recommends"
    stub = _plan_with(_stub_factory(), {"tool": "subject recommends"})
    monkeypatch.setattr(amp, "call_claude", stub)
    sat = amp.create_issue(amp_repo, date(2027, 1, 9), kind="saturday", config=amp_config)
    amp.generate_issue(amp_repo, amp_config, sat["id"])
    plan = json.loads(amp.get_issue(amp_repo, sat["id"])["plan_json"])
    assert plan["sections"]["tool"]["subject"].startswith("fresh pick")
    sat_plan = next(p for p in stub.calls if "Plan Saturday Issue" in p)
    assert "subject recommends" in sat_plan                  # the planner saw Wednesday's picks


def test_a_maker_who_keeps_coming_up_is_flagged_but_partners_are_not():
    picks = amp.past_picks()
    flags = amp.repeat_flags("recommends", "Anything You Want by Derek Sivers", "", "", picks)
    assert flags and flags[0]["severity"] == "medium" and "Derek Sivers" in flags[0]["problem"]
    assert amp.repeat_flags("feature", "A new lesson by Jason Blume", "", "", picks) == []
    assert amp.repeat_flags("recommends", "Something by Paul Saunders", "", "", picks) == []
