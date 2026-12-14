from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.data.conflict_resolution import FixtureIdentity, ResolutionDecision
from omegaplus_engine.data.conflict_resolution_registry import ConflictDecisionRegistry


def decision(decision_id="d1", selected="match-a", supersedes=None,
             timestamp=datetime(2025, 8, 3, tzinfo=timezone.utc), rationale="Verified official report"):
    fixture = FixtureIdentity(datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
                              "example league", "home fc", "away fc")
    return ResolutionDecision(decision_id, fixture, selected, "issuer|reviewer-7",
                              timestamp, rationale, supersedes)


def test_registry_persists_and_reads_history_after_reopen(tmp_path):
    path = tmp_path / "decisions.sqlite"
    registry = ConflictDecisionRegistry(path)
    first = decision()
    assert registry.record(first) is True
    assert registry.record(first) is False
    registry.close()

    reopened = ConflictDecisionRegistry(path)
    assert reopened.list_for_fixture(first.fixture) == (first,)
    reopened.close()


def test_decision_id_reuse_with_changed_content_is_rejected():
    registry = ConflictDecisionRegistry()
    registry.record(decision())
    with pytest.raises(ValueError, match="different decision content"):
        registry.record(decision(selected="match-b"))
    registry.close()


def test_supersession_is_transactional_and_requires_current_head():
    registry = ConflictDecisionRegistry()
    first = decision()
    assert registry.record(first)
    second = decision("d2", "match-b", "d1",
                      datetime(2025, 8, 4, tzinfo=timezone.utc))
    assert registry.record(second)
    assert registry.list_for_fixture(first.fixture) == (first, second)
    with pytest.raises(ValueError, match="current decision"):
        registry.record(decision("d3", "match-a", "d1",
                                 datetime(2025, 8, 5, tzinfo=timezone.utc)))
    registry.close()


def test_first_decision_cannot_claim_supersession():
    registry = ConflictDecisionRegistry()
    with pytest.raises(ValueError, match="no current decision"):
        registry.record(decision(supersedes="missing"))
    registry.close()


@pytest.mark.parametrize("operation", ["UPDATE", "DELETE"])
def test_database_triggers_enforce_append_only_rows(operation):
    registry = ConflictDecisionRegistry()
    registry.record(decision())
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        if operation == "UPDATE":
            registry._connection.execute(
                "UPDATE fixture_conflict_decisions SET rationale = 'changed'"
            )
        else:
            registry._connection.execute("DELETE FROM fixture_conflict_decisions")
    registry.close()


def test_failed_insert_rolls_back_without_partial_history():
    registry = ConflictDecisionRegistry()
    first = decision()
    registry.record(first)
    invalid = decision("d2", "match-b", "not-current",
                       datetime(2025, 8, 4, tzinfo=timezone.utc))
    with pytest.raises(ValueError, match="current decision"):
        registry.record(invalid)
    assert registry.list_for_fixture(first.fixture) == (first,)
    registry.close()

from omegaplus_engine.data.ingest import MatchRecord


def test_registry_reconcile_uses_persisted_decision():
    registry = ConflictDecisionRegistry()
    first = decision()
    registry.record(first)
    fixture_time = first.fixture.kickoff_utc
    rows = [
        MatchRecord("match-a", fixture_time, "Example League", "Home FC", "Away FC",
                    2, 1, "provider-a", datetime(2025, 8, 2, tzinfo=timezone.utc)),
        MatchRecord("match-b", fixture_time, "Example League", "Home FC", "Away FC",
                    1, 0, "provider-b", datetime(2025, 8, 2, tzinfo=timezone.utc)),
    ]
    result = registry.reconcile(rows)
    assert [item.match_id for item in result.records] == ["match-a"]
    assert result.unresolved_fixtures == ()
    assert result.applied_decision_ids == ("d1",)
    registry.close()
