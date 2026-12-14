from dataclasses import FrozenInstanceError
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.conflict_resolution import (
    FixtureIdentity, ResolutionDecision, reconcile_conflicts,
)


def row(match_id, home, away, source, day=1):
    return MatchRecord(match_id, datetime(2025, 8, day, 15, tzinfo=timezone.utc),
        "Example League", "Home FC", "Away FC", home, away, source,
        datetime(2025, 8, 2, tzinfo=timezone.utc))


def make_decision(rows, selected, decision_id="d1", reviewer="issuer|subject-123",
                  timestamp=datetime(2025, 8, 3, tzinfo=timezone.utc), supersedes=None):
    return ResolutionDecision(decision_id, FixtureIdentity.from_record(rows[0]),
        selected, reviewer, timestamp, "Selected against official match report.", supersedes)


def test_unresolved_conflicts_are_excluded_and_agreeing_duplicates_collapse():
    conflict = [row("a", 2, 1, "one"), row("b", 1, 0, "two")]
    agreeing = [row("c", 3, 0, "one", 2), row("d", 3, 0, "two", 2)]
    result = reconcile_conflicts(conflict + agreeing)
    assert [item.match_id for item in result.records] == ["c"]
    assert len(result.unresolved_fixtures) == 1


def test_explicit_decision_selects_original_source_row_without_mutation():
    rows = [row("a", 2, 1, "one"), row("b", 1, 0, "two")]
    result = reconcile_conflicts(rows, [make_decision(rows, "a")])
    assert [item.match_id for item in result.records] == ["a"]
    assert result.applied_decision_ids == ("d1",)
    assert rows[1].home_goals == 1


@pytest.mark.parametrize("reviewer", ["", "  ", None])
def test_reviewer_subject_is_required(reviewer):
    rows = [row("a", 2, 1, "one"), row("b", 1, 0, "two")]
    with pytest.raises(ValueError, match="reviewer_subject"):
        make_decision(rows, "a", reviewer=reviewer)


def test_decision_requires_timezone_aware_utc_timestamp():
    rows = [row("a", 2, 1, "one"), row("b", 1, 0, "two")]
    with pytest.raises(ValueError, match="timezone"):
        make_decision(rows, "a", timestamp=datetime(2025, 8, 3))


def test_selected_source_row_must_belong_to_fixture():
    rows = [row("a", 2, 1, "one"), row("b", 1, 0, "two")]
    with pytest.raises(ValueError, match="selected_match_id"):
        reconcile_conflicts(rows, [make_decision(rows, "missing")])


def test_superseding_decision_preserves_history_and_uses_latest_choice():
    rows = [row("a", 2, 1, "one"), row("b", 1, 0, "two")]
    first = make_decision(rows, "a")
    second = make_decision(rows, "b", "d2", timestamp=datetime(2025, 8, 4, tzinfo=timezone.utc),
                           supersedes="d1")
    result = reconcile_conflicts(rows, [first, second])
    assert [item.match_id for item in result.records] == ["b"]
    assert result.applied_decision_ids == ("d2",)


def test_decision_is_immutable():
    rows = [row("a", 2, 1, "one"), row("b", 1, 0, "two")]
    item = make_decision(rows, "a")
    with pytest.raises(FrozenInstanceError):
        item.selected_match_id = "b"
