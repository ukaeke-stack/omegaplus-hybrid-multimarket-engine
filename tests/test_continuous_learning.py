from datetime import datetime, timedelta, timezone
import hashlib
import json
import sqlite3

import pytest

from omegaplus_engine.learning.continuous_learning import (
    ContinuousLearningRegistry,
    assess_continuous_learning_trigger,
    create_training_snapshot,
)


NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)


def fp(value):
    return hashlib.sha256(value.encode()).hexdigest()


def snapshot(snapshot_id, *, cutoff, generated, count, partition):
    return create_training_snapshot(
        snapshot_id=snapshot_id,
        market_id="over_2_5",
        feature_version="historical-pit-assembly-v1",
        label_schema="historical-outcome-label-v1",
        training_partition_fingerprint=fp(partition),
        source_audit_fingerprint=fp("source-audit-" + partition),
        training_cutoff_utc=cutoff,
        generated_at_utc=generated,
        example_count=count,
    )


def pair():
    previous = snapshot(
        "snapshot-previous", cutoff=NOW - timedelta(days=14),
        generated=NOW - timedelta(days=13), count=1000, partition="train-a",
    )
    current = snapshot(
        "snapshot-current", cutoff=NOW - timedelta(days=2),
        generated=NOW - timedelta(days=1), count=1150, partition="train-b",
    )
    return previous, current


def test_retraining_proposal_requires_new_examples_and_elapsed_interval():
    previous, current = pair()
    result = assess_continuous_learning_trigger(
        previous, current, evaluated_at_utc=NOW,
        minimum_new_examples=100, minimum_interval_hours=168,
    )
    assert result["retraining_proposed"] is True
    assert result["new_training_examples"] == 150
    assert result["research_only"] is True
    assert result["model_fit_executed"] is False
    assert result["holdout_accessed"] is False
    assert result["forecasting_authorized"] is False


def test_insufficient_new_examples_does_not_propose_retraining():
    previous, current = pair()
    result = assess_continuous_learning_trigger(
        previous, current, evaluated_at_utc=NOW,
        minimum_new_examples=200, minimum_interval_hours=24,
    )
    assert result["retraining_proposed"] is False
    assert result["reasons"] == ["new eligible training examples are below the configured threshold"]


def test_minimum_interval_is_enforced():
    previous, current = pair()
    result = assess_continuous_learning_trigger(
        previous, current, evaluated_at_utc=NOW,
        minimum_new_examples=100, minimum_interval_hours=1000,
    )
    assert result["retraining_proposed"] is False
    assert "minimum retraining interval has not elapsed" in result["reasons"]


def test_snapshot_fingerprint_tampering_is_rejected():
    previous, current = pair()
    current["example_count"] += 1
    with pytest.raises(ValueError, match="snapshot fingerprint mismatch"):
        assess_continuous_learning_trigger(previous, current, evaluated_at_utc=NOW)


def test_market_or_schema_change_is_rejected():
    previous, current = pair()
    current["market_id"] = "both_teams_to_score"
    payload = {k: v for k, v in current.items() if k != "snapshot_fingerprint"}
    current["snapshot_fingerprint"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()
    with pytest.raises(ValueError, match="market_id must remain unchanged"):
        assess_continuous_learning_trigger(previous, current, evaluated_at_utc=NOW)


def test_non_monotonic_snapshot_is_rejected():
    previous, current = pair()
    current["training_cutoff_utc"] = previous["training_cutoff_utc"]
    payload = {k: v for k, v in current.items() if k != "snapshot_fingerprint"}
    current["snapshot_fingerprint"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()
    with pytest.raises(ValueError, match="chronologically newer"):
        assess_continuous_learning_trigger(previous, current, evaluated_at_utc=NOW)


def test_registry_is_idempotent_and_append_only():
    previous, current = pair()
    proposal = assess_continuous_learning_trigger(previous, current, evaluated_at_utc=NOW)
    registry = ContinuousLearningRegistry()
    try:
        assert registry.record(proposal) == proposal["proposal_id"]
        assert registry.record(proposal) == proposal["proposal_id"]
        assert registry.get(proposal["proposal_id"]) == proposal
        assert len(registry.records()) == 1
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            registry._db.execute("UPDATE learning_proposals SET proposal_json = '{}' ")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            registry._db.execute("DELETE FROM learning_proposals")
    finally:
        registry.close()


def test_registry_rejects_modified_proposal():
    previous, current = pair()
    proposal = assess_continuous_learning_trigger(previous, current, evaluated_at_utc=NOW)
    proposal["new_training_examples"] = 999
    registry = ContinuousLearningRegistry()
    try:
        with pytest.raises(ValueError, match="proposal fingerprint mismatch"):
            registry.record(proposal)
    finally:
        registry.close()


def test_non_training_partition_scope_is_rejected():
    previous, current = pair()
    current["partition_scope"] = "validation"
    with pytest.raises(ValueError, match="does not match"):
        assess_continuous_learning_trigger(previous, current, evaluated_at_utc=NOW)


def test_non_finite_retraining_interval_is_rejected():
    previous, current = pair()
    with pytest.raises(ValueError, match="minimum_interval_hours"):
        assess_continuous_learning_trigger(
            previous, current, evaluated_at_utc=NOW, minimum_interval_hours=float("nan")
        )
