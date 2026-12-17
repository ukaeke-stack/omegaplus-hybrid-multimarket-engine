from datetime import datetime, timedelta, timezone
import hashlib

import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.point_in_time_feature_audit import audit_point_in_time_features
from omegaplus_engine.learning.training_run_attestation import validate_training_run_attestation


def manifest(role, prefix, start):
    rows = []
    for i in range(2):
        kickoff = start + timedelta(days=i)
        rows.append({
            "fixture_id": f"{prefix}-{i}", "kickoff_at_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "settled_at_utc": (kickoff + timedelta(hours=3)).isoformat().replace("+00:00", "Z"),
            "target": 3 if i else 2, "source_reference": f"results-{prefix}-{i}",
        })
    end = start + timedelta(days=2)
    cutoff = end + timedelta(days=1)
    return build_dataset_manifest({
        "dataset_id": prefix, "dataset_role": role, "source_name": "provider",
        "source_reference": "export", "access_basis": "contract",
        "label_schema": "full_time_goals_v1",
        "window_start_utc": start.isoformat().replace("+00:00", "Z"),
        "window_end_utc": end.isoformat().replace("+00:00", "Z"),
        "settlement_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "created_at_utc": (cutoff + timedelta(days=1)).isoformat().replace("+00:00", "Z"),
    }, rows)


def setup():
    train = manifest("train", "train", datetime(2025, 1, 1, tzinfo=timezone.utc))
    hold = manifest("holdout", "hold", datetime(2025, 2, 1, tzinfo=timezone.utc))
    features = ["form", "scoring_rate"]
    train_rows, forecast_rows = [], []
    for row in train["rows"]:
        for feature in features:
            train_rows.append({
                "fixture_id": row["fixture_id"], "feature_name": feature, "value": 0.2,
                "source_reference": "train-source", "source_available_at_utc": "2025-01-01T00:00:00Z",
                "observed_at_utc": "2025-01-01T01:00:00Z",
            })
    for row in hold["rows"]:
        for feature in features:
            forecast_rows.append({
                "fixture_id": row["fixture_id"], "feature_name": feature, "value": 0.3,
                "source_reference": "forecast-source", "source_available_at_utc": "2025-01-31T00:00:00Z",
                "observed_at_utc": "2025-01-31T01:00:00Z",
                "forecast_generated_at_utc": "2025-01-31T02:00:00Z",
            })
    audit = audit_point_in_time_features(
        train, hold, train_rows, forecast_rows,
        training_cutoff_utc="2025-01-10T00:00:00Z", feature_catalogue=features,
    )
    att = {
        "schema": "omegaplus-training-run-attestation-v1",
        "training_run_id": "run-001", "provider": "ci-provider", "provider_run_id": "job-001",
        "source_commit_sha": "a" * 64, "training_config_fingerprint": "b" * 64,
        "training_manifest_fingerprint": train["manifest_fingerprint"],
        "feature_audit_fingerprint": audit["report_fingerprint"],
        "model_artifact_fingerprint": "c" * 64, "input_partition_roles": ["train"],
        "training_cutoff_utc": "2025-01-10T00:00:00Z",
        "training_started_at_utc": "2025-01-12T00:00:00Z",
        "training_completed_at_utc": "2025-01-12T01:00:00Z",
        "artifact_created_at_utc": "2025-01-12T01:05:00Z",
        "recorded_at_utc": "2025-01-12T01:06:00Z",
    }
    return train, hold, audit, att


def run(args):
    return validate_training_run_attestation(
        args[3], training_manifest=args[0], holdout_manifest=args[1], feature_audit_report=args[2]
    )


def test_validates_run_bindings_and_is_deterministic():
    args = setup()
    report = run(args)
    assert report == run(args)
    assert report["declared_training_inputs_train_only"] is True
    assert report["champion_selection_authorized"] is False


def test_rejects_wrong_training_manifest_fingerprint():
    args = setup()
    args[3]["training_manifest_fingerprint"] = "d" * 64
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        run(args)


def test_rejects_wrong_feature_audit_fingerprint():
    args = setup()
    args[3]["feature_audit_fingerprint"] = "d" * 64
    with pytest.raises(ValueError, match="feature audit fingerprint mismatch"):
        run(args)


def test_rejects_tampered_feature_audit():
    args = setup()
    args[2]["all_forecasts_generated_before_kickoff"] = False
    with pytest.raises(ValueError, match="fingerprint is invalid"):
        run(args)


def test_rejects_holdout_as_training_input():
    args = setup()
    args[3]["input_partition_roles"] = ["train", "holdout"]
    with pytest.raises(ValueError, match="exactly"):
        run(args)


def test_rejects_training_started_before_cutoff():
    args = setup()
    args[3]["training_started_at_utc"] = "2025-01-09T00:00:00Z"
    with pytest.raises(ValueError, match="started before"):
        run(args)


def test_rejects_artifact_created_before_training_completed():
    args = setup()
    args[3]["artifact_created_at_utc"] = "2025-01-12T00:30:00Z"
    with pytest.raises(ValueError, match="timestamps are out of order"):
        run(args)


def test_rejects_invalid_sha256_fingerprint():
    args = setup()
    args[3]["model_artifact_fingerprint"] = "not-a-hash"
    with pytest.raises(ValueError, match="SHA-256"):
        run(args)


def test_rejects_non_train_manifest():
    args = setup()
    args = (args[1], args[1], args[2], args[3])
    with pytest.raises(ValueError, match="dataset_role=train"):
        run(args)
