"""The DISPATCH editions' past-use guard: never recommend the same thing twice."""

from __future__ import annotations

import pytest

from weeklyamp.content import past_use


@pytest.fixture()
def repo(tmp_db):
    from weeklyamp.db.repository import Repository
    return Repository(tmp_db)


def _issue_with(repo, number, slug, content, status="approved"):
    issue_id = repo.create_issue(number)
    draft_id = repo.create_draft(issue_id, slug, content, ai_model="test", prompt_used="")
    if status != "pending":
        conn = repo._conn()
        conn.execute("UPDATE drafts SET status = ? WHERE id = ?", (status, draft_id))
        conn.commit()
        conn.close()
    return issue_id


BOOK = """# The Book That Rewired My Practice

**Atomic Habits** by James Clear is the one. [Get it here](https://jamesclear.com/atomic-habits).

**Who this is for:** anyone stuck.
"""


def test_picks_come_from_headline_bold_and_links_not_run_in_labels():
    labels = [lbl for lbl, _u in past_use.extract_picks(BOOK, "recommends")]
    assert "The Book That Rewired My Practice" in labels and "Atomic Habits" in labels
    assert not any(lbl.lower().startswith("who this is for") for lbl in labels)


def test_history_spans_sister_sections_and_skips_rejected_and_own_issue(repo):
    _issue_with(repo, 1, "greatest_songwriters", "# Joni Mitchell: Both Sides\n\n**Joni Mitchell** wrote...")
    _issue_with(repo, 2, "artist_spotlight", "# Meet Brandi\n\n**Brandi Carlile** is...", status="rejected")
    current = _issue_with(repo, 3, "artist_spotlight", "# Meet Mavis\n\n**Mavis Staples**")
    picks = past_use.section_history(repo, "artist_spotlight", exclude_issue_id=current)
    labels = {p["label"] for p in picks}
    assert "Joni Mitchell" in labels                  # Greatest counts for Spotlight
    assert "Brandi Carlile" not in labels             # rejected drafts don't count
    assert "Mavis Staples" not in labels              # this issue's own draft doesn't count
    assert past_use.section_history(repo, "industry_pulse") == []   # news sections aren't tracked


def test_repeat_is_rewritten_once_with_the_repeat_named(repo):
    _issue_with(repo, 1, "recommends", BOOK)
    current = repo.create_issue(2)
    prompts = []

    def gen(p):
        prompts.append(p)
        if len(prompts) == 1:
            return ("# Small Steps, Big Songs\n\n**Atomic Habits** by James Clear, again.", "m")
        return ("# Practice Like a Pro\n\n**The Practicing Mind** by Thomas Sterner.", "m")

    (content, _m), used = past_use.draft_without_repeats(repo, "recommends", current, "Write it.", gen)
    assert "ALREADY FEATURED" in prompts[0] and "Atomic Habits" in prompts[0]
    assert len(prompts) == 2 and '"Atomic Habits"' in prompts[1]
    assert "Practicing Mind" in content and used == prompts[1]


def test_new_pick_passes_with_one_call_and_untracked_sections_pass_through(repo):
    _issue_with(repo, 1, "recommends", BOOK)
    calls = []
    gen = lambda p: (calls.append(p), ("# Fresh\n\n**The War of Art** by Steven Pressfield", "m"))[1]
    past_use.draft_without_repeats(repo, "recommends", None, "Write it.", gen)
    assert len(calls) == 1
    calls.clear()
    (_c, _m), used = past_use.draft_without_repeats(repo, "industry_pulse", None, "Write news.", gen)
    assert used == "Write news." and calls == ["Write news."]


def test_music_picks_rest_a_season_not_for_ever(repo):
    _issue_with(repo, 1, "vinyl_vault", "# Blue\n\n**Blue** by Joni Mitchell")
    conn = repo._conn()
    conn.execute("UPDATE drafts SET created_at = '2020-01-01 00:00:00'")
    conn.commit()
    conn.close()
    assert past_use.section_history(repo, "vinyl_vault") == []
    assert past_use.section_history(repo, "greatest_songwriters") == []


def test_call_to_action_links_match_by_address_only(repo):
    _issue_with(repo, 1, "recommends", BOOK)
    picks = past_use.section_history(repo, "recommends")
    assert not past_use.find_repeats("[Get it here](https://example.com/other-book)", picks, "recommends")
    assert past_use.find_repeats("[Grab it](https://jamesclear.com/atomic-habits/)", picks, "recommends")
