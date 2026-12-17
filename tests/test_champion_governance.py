from datetime import datetime, timezone
import hashlib
import sqlite3

import pytest

from omegaplus_engine.learning.champion_governance import (
    ChampionGovernanceRegistry, build_governance_event,
)

NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc).isoformat()


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def approval():
    return {
        "schema": "omegaplus-champion-governance-event-v1",
        "event_id": "decision-001",
        "action": "approve_champion",
        "model_fingerprint": sha("candidate-model"),
        "occurred_at_utc": NOW,
        "approver_id": "operator-001",
        "reason": "Reviewed reproducible evaluation package.",
        "explicit_authorization_attested": True,
        "authorization_scope": "champion_selection_only",
        "evidence_fingerprint": sha("evidence-package"),
        "validation_report_fingerprint": sha("validation-report"),
        "validation_passed": True,
    }


def rollback():
    return {
        "schema": "omegaplus-champion-governance-event-v1",
        "event_id": "decision-002",
        "action": "approve_rollback",
        "model_fingerprint": sha("previous-model"),
        "occurred_at_utc": NOW,
        "approver_id": "operator-001",
        "reason": "Approved rollback after documented regression.",
        "explicit_authorization_attested": True,
        "authorization_scope": "rollback_only",
        "evidence_fingerprint": sha("rollback-evidence"),
        "current_champion_fingerprint": sha("current-model"),
        "rollback_target_fingerprint": sha("previous-model"),
    }


def test_champion_approval_is_scoped_and_non_executing():
    event = build_governance_event(approval())
    assert event["action"] == "approve_champion"
    assert event["authorization_scope"] == "champion_selection_only"
    assert "forecasting_authorized" not in event
    assert "production_authorized" not in event


def test_rollback_requires_distinct_target_and_scoped_authorization():
    event = build_governance_event(rollback())
    assert event["action"] == "approve_rollback"
    assert event["model_fingerprint"] == event["rollback_target_fingerprint"]


def test_champion_approval_rejects_failed_validation():
    data = approval()
    data["validation_passed"] = False
    with pytest.raises(ValueError, match="passing validation"):
        build_governance_event(data)


def test_explicit_authorization_is_required():
    data = approval()
    data["explicit_authorization_attested"] = False
    with pytest.raises(ValueError, match="explicit operator authorization"):
        build_governance_event(data)


def test_approval_scope_cannot_authorize_deployment():
    data = approval()
    data["authorization_scope"] = "production_deployment"
    with pytest.raises(ValueError, match="champion_selection_only"):
        build_governance_event(data)


def test_rollback_target_must_be_different():
    data = rollback()
    data["rollback_target_fingerprint"] = data["current_champion_fingerprint"]
    data["model_fingerprint"] = data["rollback_target_fingerprint"]
    with pytest.raises(ValueError, match="must differ"):
        build_governance_event(data)


def test_unknown_fields_are_rejected():
    data = approval()
    data["forecasting_authorized"] = True
    with pytest.raises(ValueError, match="exact registered schema"):
        build_governance_event(data)


def test_registry_is_append_only_idempotent_and_hash_chained():
    registry = ChampionGovernanceRegistry()
    try:
        first = build_governance_event(approval())
        second = build_governance_event(rollback())
        assert registry.record(first) == first["event_id"]
        assert registry.record(first) == first["event_id"]
        assert registry.record(second) == second["event_id"]
        records = registry.records()
        assert len(records) == 2
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            registry._db.execute("DELETE FROM champion_governance_events")
    finally:
        registry.close()


def test_registry_rejects_tampered_event():
    event = build_governance_event(approval())
    event["reason"] = "tampered"
    registry = ChampionGovernanceRegistry()
    try:
        with pytest.raises(ValueError, match="fingerprint mismatch"):
            registry.record(event)
    finally:
        registry.close()


def test_registry_rejects_duplicate_id_with_different_decision():
    registry = ChampionGovernanceRegistry()
    try:
        event = build_governance_event(approval())
        registry.record(event)
        changed = approval()
        changed["reason"] = "Different decision"
        changed_event = build_governance_event(changed)
        with pytest.raises(ValueError, match="event ID collision"):
            registry.record(changed_event)
    finally:
        registry.close()
