"""Accuracy guardrails (content/factcheck.py): automatic tests, the
independent cross-check, the hard stop, sign-off, gaps and the pre-send
re-check."""

from __future__ import annotations

import json
from datetime import date

import pytest

from weeklyamp.content import factcheck as fc
from weeklyamp.content.factcheck import SourceDoc, rule_checks

REF = date(2026, 12, 13)
SRC = [SourceDoc("Corrales Comment", "https://example.com/a",
                 "Natasha Paremski plays Old San Ysidro Church on Saturday, January 23 at 6pm. "
                 "Tickets are $32. The tax pays for about 60% of the budget. "
                 "Mayor Fred Hashimoto said it will be “at least a few months.”")]


def _verdicts(results, kind):
    return [r.verdict for r in results if r.kind == kind]


# ---- 2. Automatic tests ------------------------------------------------------

def test_weekday_must_match_date():
    ok = rule_checks("<p>Saturday, January 23, 2027: piano.</p>", SRC, REF)
    bad = rule_checks("<p>Friday, January 23, 2027: piano.</p>", SRC, REF)
    assert _verdicts(ok, "weekday") == ["pass"]
    assert _verdicts(bad, "weekday") == ["fail"]
    assert "Saturday" in [r for r in bad if r.kind == "weekday"][0].detail


def test_year_is_inferred_from_the_issue_date():
    # No year given: January 23 nearest to Dec 13, 2026 is 2027, a Saturday.
    assert _verdicts(rule_checks("Sat, Jan 23: piano.", SRC, REF), "weekday") == ["pass"]


def test_impossible_date_fails():
    assert _verdicts(rule_checks("Doors on February 30 at 7pm.", SRC, REF), "date") == ["fail"]


def test_past_event_presented_as_upcoming_fails():
    out = rule_checks("Thursday, December 10, 7:30pm: jazz at the Outpost. Tickets $32.", SRC, REF)
    assert "fail" in _verdicts(out, "past_event")
    # Plain history is fine.
    assert not _verdicts(rule_checks("The bar was established in 1948.", SRC, REF), "past_event")


def test_quotes_must_be_word_for_word():
    good = rule_checks('The mayor said it will be "at least a few months."', SRC, REF)
    bad = rule_checks('The mayor said it will be "done by the spring at the latest."', SRC, REF)
    assert _verdicts(good, "quote") == ["pass"]
    assert _verdicts(bad, "quote") == ["fail"]


def test_amounts_and_percentages_must_be_in_a_source():
    out = rule_checks("Tickets are $32, or $45 at the door. About 60% of the budget.", SRC, REF)
    amounts = {r.claim: r.verdict for r in out if r.kind in ("amount", "percent")}
    assert amounts["$32"] == "pass"
    assert amounts["$45"] == "fail"
    assert amounts["60%"] == "pass"


def test_figures_match_whole_numbers_only():
    src = [SourceDoc("Sandia Bar", "", "4445 Corrales Rd. Open till 10.5 hours.")]
    assert _verdicts(rule_checks("Tickets are $45.", src, REF), "amount") == ["fail"]
    assert _verdicts(rule_checks("It was $1,670,000.", [SourceDoc("x", "", "about 1,670,000 in tax")], REF),
                     "amount") == ["pass"]


def test_no_sources_means_figures_fail():
    assert _verdicts(rule_checks("It costs $10.", [], REF), "amount") == ["fail"]


# ---- 3. Independent cross-check ---------------------------------------------

def _fake_checker(monkeypatch, payload):
    calls = {}

    def fake(prompt, config, max_tokens_override=None, system_prompt=None, model_override=None):
        calls["model"] = model_override
        calls["system"] = system_prompt
        return (payload if isinstance(payload, str) else json.dumps(payload)), model_override, 10

    monkeypatch.setattr("weeklyamp.content.generator.generate_draft_with_usage", fake)
    return calls


def test_crosscheck_uses_a_different_model_and_verifies_evidence(monkeypatch):
    from weeklyamp.core.config import load_config
    cfg = load_config()
    calls = _fake_checker(monkeypatch, {"claims": [
        {"claim": "Paremski plays Jan 23", "kind": "event", "verdict": "supported",
         "source": "S1", "evidence": "Natasha Paremski plays Old San Ysidro Church"},
        {"claim": "Sold out", "kind": "event", "verdict": "supported",
         "source": "S1", "evidence": "The show is sold out"},          # not in the source
        {"claim": "Opened in 1990", "kind": "date", "verdict": "unsupported"},
    ]})
    out = fc.crosscheck("<p>draft</p>", SRC, cfg)
    assert calls["model"] == cfg.factcheck.model != cfg.ai.model
    v = {c.claim: c.verdict for c in out}
    assert v["Paremski plays Jan 23"] == "supported"
    assert v["Sold out"] == "unsupported"          # invented evidence is caught
    assert v["Opened in 1990"] == "unsupported"


def test_crosscheck_fails_closed(monkeypatch):
    from weeklyamp.core.config import load_config
    _fake_checker(monkeypatch, "")
    out = fc.crosscheck("<p>draft</p>", SRC, load_config())
    assert len(out) == 1 and out[0].kind == "system" and out[0].verdict == "fail"


# ---- 4. The hard stop, sign-off, edits ---------------------------------------

@pytest.fixture()
def cfg():
    from weeklyamp.core.config import load_config
    c = load_config()
    c.factcheck.ai_check = True
    return c


def _draft(repo, content, sources=SRC, slug="backstage_pass"):
    issue_id = repo.create_issue(901, "t")
    draft_id = repo.create_draft(issue_id, slug, content, ai_model="test")
    fc.save_source_pack(repo, draft_id, sources)
    return issue_id, draft_id


def test_unchecked_draft_is_blocked(repo):
    issue_id, draft_id = _draft(repo, "<p>Anything.</p>")
    assert fc.issue_gate(repo, issue_id)
    assert "hasn't been fact-checked" in fc.issue_gate(repo, issue_id)[0]


def test_blocked_claim_clears_only_with_a_reason(repo, cfg, monkeypatch):
    _fake_checker(monkeypatch, {"claims": [
        {"claim": "Tickets are $32", "kind": "number", "verdict": "supported",
         "source": "S1", "evidence": "Tickets are $32."}]})
    issue_id, draft_id = _draft(repo, "<p>Tickets are $32, or $45 at the door.</p>")
    out = fc.run_factcheck(repo, cfg, draft_id)
    assert out.status == "blocked"
    gate = fc.issue_gate(repo, issue_id)
    assert any("$45" in r for r in gate)

    claim = [c for c in fc.report_for_draft(repo, fc._get_draft(repo, draft_id))["blockers"]][0]
    with pytest.raises(ValueError):
        fc.resolve_claim(repo, claim["id"], by="Paul", note="ok")
    fc.resolve_claim(repo, claim["id"], by="Paul", note="Called the venue box office on Dec 13")
    assert fc.issue_gate(repo, issue_id) == []

    # Sign-off survives a re-check of the same text...
    fc.run_factcheck(repo, cfg, draft_id)
    assert fc.issue_gate(repo, issue_id) == []
    # ...but editing the text makes the check stale until it's re-run.
    repo.update_draft_content(draft_id, "<p>Tickets are $32.</p>")
    assert "edited since" in fc.issue_gate(repo, issue_id)[0]
    fc.run_factcheck(repo, cfg, draft_id)
    assert fc.issue_gate(repo, issue_id) == []


def test_rejected_sections_dont_block(repo):
    issue_id, draft_id = _draft(repo, "<p>x</p>")
    repo.update_draft_status(draft_id, "rejected")
    assert fc.issue_gate(repo, issue_id) == []


def test_enforce_off_disables_the_gate(repo, cfg):
    issue_id, _ = _draft(repo, "<p>x</p>")
    cfg.factcheck.enforce = False
    assert fc.issue_gate(repo, issue_id, cfg) == []


def test_signed_pieces_get_date_checks_only(repo, cfg, monkeypatch):
    called = _fake_checker(monkeypatch, {"claims": []})
    issue_id, draft_id = _draft(repo, "<p>I've played 300 shows. See me Friday, January 23, 2027.</p>", [])
    out = fc.run_factcheck(repo, cfg, draft_id, author="Jane Guest")
    assert "model" not in called                      # no cross-check
    assert out.status == "blocked"                     # Jan 23, 2027 is a Saturday
    repo.update_draft_content(draft_id, "<p>I've played 300 shows. See me Saturday, January 23, 2027.</p>")
    assert fc.run_factcheck(repo, cfg, draft_id).status == "passed"   # stays a signed piece


# ---- 5. Remove unverified claims -> gaps box ---------------------------------

def test_remove_unverified_records_gaps(repo, cfg, monkeypatch):
    issue_id, draft_id = _draft(repo, "<p>Tickets are $32, or $45 at the door.</p>")
    fc.run_factcheck(repo, cfg, draft_id, use_ai=False)

    def fake(prompt, config, max_tokens_override=None, system_prompt=None, model_override=None):
        if system_prompt == fc.CHECKER_SYSTEM:
            return json.dumps({"claims": [{"claim": "Tickets are $32", "kind": "number",
                                           "verdict": "supported", "source": "S1",
                                           "evidence": "Tickets are $32."}]}), model_override, 1
        return "<p>Tickets are $32.</p>", "writer", 1

    monkeypatch.setattr("weeklyamp.content.generator.generate_draft_with_usage", fake)
    out = fc.remove_unverified(repo, cfg, draft_id)
    assert out.status == "passed"
    gaps = fc.gaps_for_issue(repo, issue_id)
    assert any("$45" in g["claim"] for g in gaps)
    assert "What we couldn't verify" in fc.gaps_html(gaps)


# ---- 6. Pre-send re-check -----------------------------------------------------

def test_presend_recheck_catches_an_event_that_has_passed(repo, cfg, monkeypatch):
    _fake_checker(monkeypatch, {"claims": []})
    issue_id, draft_id = _draft(repo, "<p>Thursday, December 10, 2026, 7:30pm: jazz. Tickets $32.</p>")
    fc.run_factcheck(repo, cfg, draft_id, ref=date(2026, 12, 1))
    assert fc.issue_gate(repo, issue_id) == []          # fine when drafted on Dec 1
    reasons = fc.presend_recheck(repo, cfg, issue_id, refetch=False)
    assert reasons and "has passed" in reasons[0]       # not fine on send day


# ---- Editor agent and web routes ----------------------------------------------

def test_editor_agent_never_approves_past_the_check(repo, cfg, monkeypatch):
    from weeklyamp.agents.editor import EditorInChiefAgent
    _fake_checker(monkeypatch, {"claims": []})
    issue_id, bad = _draft(repo, "<p>Unchecked.</p>")
    good = repo.create_draft(issue_id, "the_lede", "<p>Plain words.</p>", ai_model="t")
    fc.save_source_pack(repo, good, SRC)
    fc.run_factcheck(repo, cfg, good)
    agent = EditorInChiefAgent(repo, cfg)
    monkeypatch.setattr(agent, "log_output", lambda *a, **k: None)
    result = agent.approve_issue(task_id=0, issue_id=issue_id)
    assert result["approved"] == 1
    assert "backstage_pass" in result["held_for_factcheck"]
    assert fc._get_draft(repo, bad)["status"] == "pending"
    assert fc._get_draft(repo, good)["status"] == "approved"


def test_review_approve_is_refused_until_the_check_passes(client, repo, monkeypatch):
    issue_id = repo.create_issue_with_schedule(issue_number=902, week_id="2026-W50",
                                               send_day="monday", edition_slug="fan")
    draft_id = repo.create_draft(issue_id, "backstage_pass", "<p>Tickets are $45.</p>", ai_model="t")
    monkeypatch.setattr(repo.__class__, "get_current_issue", lambda self: self.get_issue(issue_id))
    client.get("/review/")
    headers = {"X-CSRF-Token": client.cookies.get("_csrf", "")}
    r = client.post("/review/approve/backstage_pass", headers=headers)
    assert r.status_code == 200
    assert "Can&#39;t approve yet" in r.text or "Can't approve yet" in r.text
    assert fc._get_draft(repo, draft_id)["status"] == "pending"

    r = client.post("/publish/assemble", headers=headers)
    assert "fact-check" in r.text


def test_accuracy_page_and_corrections(client, repo):
    r = client.get("/admin/accuracy/")
    assert r.status_code == 200 and "Corrections log" in r.text
    r = client.post("/admin/accuracy/corrections",
                    data={"what_was_wrong": "Wrong date for the Paremski show",
                          "correction": "It is Saturday, January 23.",
                          "csrf_token": client.cookies.get("_csrf", "")},
                    headers={"X-CSRF-Token": client.cookies.get("_csrf", "")},
                    follow_redirects=False)
    assert r.status_code == 303
    assert fc.accuracy_stats(repo)["reader_corrections"] == 1


def test_thinking_off_is_sent_the_way_each_model_accepts():
    from weeklyamp.content.generator import supports_sampling_params, thinking_param
    assert thinking_param("claude-sonnet-5-5", "disabled") == {"type": "between_tools"}
    assert thinking_param("claude-opus-5-5", "disabled") is None
    assert thinking_param("claude-fable-5-2", "disabled") is None
    assert thinking_param("claude-sonnet-5", "disabled") == {"type": "disabled"}
    assert thinking_param("claude-sonnet-5-5", "adaptive") == {"type": "adaptive"}
    assert not supports_sampling_params("claude-haiku-5-5")
