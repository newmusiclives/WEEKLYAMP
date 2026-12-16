"""The shared reserved-names list blocks typed addresses and varies made-up ones."""

import json

import pytest

from weeklyamp.core import reserved_names as rn


@pytest.fixture
def listed(tmp_path, monkeypatch):
    f = tmp_path / "reserved-names.json"
    f.write_text(json.dumps({
        "rules": {"must_not_contain": ["truefans"], "allowed_pattern": "^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$"},
        "all_domains": {"business": ["contact"], "state": ["georgia"]},
    }))
    monkeypatch.setenv("RESERVED_NAMES_FILE", str(f))
    monkeypatch.setattr(rn, "_cache", {"mtime": None, "names": frozenset(), "rules": None})


def test_typed_names(listed):
    for bad in ("contact", "Georgia", "my-truefans", "ab"):
        assert rn.name_problem(bad)
    assert rn.name_problem("storm-and-star") is None


def test_made_names(listed):
    assert rn.unreserved("georgia", "music") == "georgia-music"
    assert rn.unreserved("truefans", "music") == "music"
    assert rn.unreserved("storm", "music") == "storm"


def test_no_file_blocks_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("RESERVED_NAMES_FILE", str(tmp_path / "none.json"))
    monkeypatch.setattr(rn, "_cache", {"mtime": None, "names": frozenset(), "rules": None})
    assert rn.name_problem("contact") is None
