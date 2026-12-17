from datetime import datetime, timezone
import hashlib
import json
import sqlite3

import pytest

from omegaplus_engine.learning.champion_governance import (
    ChampionGovernanceRegistry, build_governance_event,
)

NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc).isoformat()


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def validation_report():
    payload = {
        "report_schema": "omegaplus-retraining-validation-report-v1",
        "evaluation_id": "eval-001",
        "evaluated_at_utc": NOW,
        "evidence_fingerprint": sha("evidence-package"),
        "holdout_dataset_fingerprint": sha("holdout"),
        "baseline_model_fingerprint": sha("baseline-model"),
        "candidate_model_fingerprint": sha("candidate-model"),
        "paired_sample_size": 500,
        "observed_improvement": 0.06,
        "paired_confidence_interval_lower_bound": 0.01,
        "paired_test_p_value": 0.02,
        "checks": {"minimum_sample_size_met": True},
        "validation_passed": True,
        "research_only": True,
        "model_fit_executed": False,
        "holdout_rows_accessed": False,
        "champion_selection_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": ["Caller-attested evidence."],
    }
    fingerprint = hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()).hexdigest()
    return {
        **payload,
        "report_id": "retrainval_" + fingerprint[:24],
        "report_fingerprint": fingerprint,
    }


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
        "validation_report": validation_report(),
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


def test_champion_approval_binds_report_model_and_evidence():
    event = build_governance_event(approval())
    assert event["action"] == "approve_champion"
    assert event["authorization_scope"] == "champion_selection_only"
    assert event["validation_report_fingerprint"] == validation_report()["report_fingerprint"]
    assert "forecasting_authorized" not in event
    assert "production_authorized" not in event


def test_approval_rejects_report_for_a_different_model():
    data = approval()
    data["model_fingerprint"] = sha("unrelated-model")
    with pytest.raises(ValueError, match="does not match validated candidate"):
        build_governance_event(data)


def test_approval_rejects_report_for_different_evidence():
    data = approval()
    data["evidence_fingerprint"] = sha("other-evidence")
    with pytest.raises(ValueError, match="does not match validation report evidence"):
        build_governance_event(data)


def test_approval_rejects_tampered_validation_report():
    data = approval()
    data["validation_report"]["validation_passed"] = False
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        build_governance_event(data)


def test_rollback_requires_distinct_target_and_scoped_authorization():
    event = build_governance_event(rollback())
    assert event["action"] == "approve_rollback"
    assert event["model_fingerprint"] == event["rollback_target_fingerprint"]


def test_champion_approval_rejects_failed_validation():
    data = approval()
    report = data["validation_report"]
    report["validation_passed"] = False
    payload = {k: v for k, v in report.items() if k not in {"report_id", "report_fingerprint"}}
    fingerprint = hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()).hexdigest()
    report["report_fingerprint"] = fingerprint
    report["report_id"] = "retrainval_" + fingerprint[:24]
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
