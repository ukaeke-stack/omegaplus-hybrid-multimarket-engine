from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.data.fixture_binding_registry import FixtureBindingRegistry


NOW = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)


def record(registry, decision="approved", canonical="canonical-1", **kwargs):
    return registry.record_decision(
        provider_id="api-football-results-poll",
        provider_fixture_id="12345",
        canonical_fixture_id=canonical,
        decision=decision,
        reviewer="reviewer@example.invalid",
        provenance="manual_fixture_review",
        rationale="Provider identity checked against official fixture record",
        decided_at=NOW,
        **kwargs,
    )


def test_unreviewed_fixture_is_not_eligible(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    assert registry.approved_binding(
        provider_id="api-football-results-poll", provider_fixture_id="12345"
    ) is None


def test_only_explicit_approval_returns_binding(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    record(registry)
    binding = registry.approved_binding(
        provider_id="api-football-results-poll", provider_fixture_id="12345"
    )
    assert binding is not None
    assert binding.canonical_fixture_id == "canonical-1"
    assert binding.reviewer == "reviewer@example.invalid"


@pytest.mark.parametrize("decision", ["rejected", "revoked"])
def test_rejected_or_revoked_binding_is_not_eligible(tmp_path, decision):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    record(registry, decision=decision)
    assert registry.approved_binding(
        provider_id="api-football-results-poll", provider_fixture_id="12345"
    ) is None


def test_later_revocation_supersedes_approval(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    record(registry)
    later = datetime(2026, 12, 21, 11, 0, tzinfo=timezone.utc)
    registry.record_decision(
        provider_id="api-football-results-poll", provider_fixture_id="12345",
        canonical_fixture_id="canonical-1", decision="revoked",
        reviewer="second-reviewer", provenance="manual_recheck",
        rationale="Identity no longer trusted", decided_at=later,
    )
    assert registry.approved_binding(
        provider_id="api-football-results-poll", provider_fixture_id="12345"
    ) is None
    assert len(registry.decisions(
        provider_id="api-football-results-poll", provider_fixture_id="12345"
    )) == 2


def test_provider_and_fixture_ids_must_match_exactly(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    record(registry)
    assert registry.approved_binding(
        provider_id="different-provider", provider_fixture_id="12345"
    ) is None
    assert registry.approved_binding(
        provider_id="api-football-results-poll", provider_fixture_id="123456"
    ) is None


def test_decisions_are_append_only(tmp_path):
    path = tmp_path / "bindings.sqlite"
    registry = FixtureBindingRegistry(path)
    record(registry)
    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE fixture_binding_decisions SET decision='revoked'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM fixture_binding_decisions")


def test_rejects_naive_timestamp_and_missing_review_provenance(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    with pytest.raises(ValueError, match="timezone-aware"):
        registry.record_decision(
            provider_id="p", provider_fixture_id="1", canonical_fixture_id="c",
            decision="approved", reviewer="r", provenance="p", rationale="r",
            decided_at=datetime(2026, 12, 21),
        )
    with pytest.raises(ValueError, match="reviewer"):
        registry.record_decision(
            provider_id="p", provider_fixture_id="1", canonical_fixture_id="c",
            decision="approved", reviewer=" ", provenance="p", rationale="r",
            decided_at=NOW,
        )


def test_duplicate_decision_id_is_rejected(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    record(registry, decision_id="decision-1")
    with pytest.raises(sqlite3.IntegrityError):
        record(registry, decision_id="decision-1")


def test_approved_bindings_returns_only_latest_approved_exact_ids(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    record(registry, decision="approved", canonical="canonical-1")
    registry.record_decision(
        provider_id="api-football-results-poll", provider_fixture_id="456",
        canonical_fixture_id="canonical-456", decision="rejected",
        reviewer="reviewer", provenance="manual_review", rationale="Mismatch",
        decided_at=NOW,
    )
    registry.record_decision(
        provider_id="api-football-results-poll", provider_fixture_id="12345",
        canonical_fixture_id="canonical-1", decision="revoked",
        reviewer="reviewer", provenance="manual_recheck", rationale="Revoked",
        decided_at=datetime(2026, 12, 21, 11, 0, tzinfo=timezone.utc),
    )
    assert registry.approved_bindings(provider_id="api-football-results-poll") == ()
