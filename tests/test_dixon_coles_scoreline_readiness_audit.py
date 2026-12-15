from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.labels.scoreline_readiness_audit import (
    audit_dixon_coles_dataset_readiness,
)

UTC = timezone.utc
BASE = datetime(2020, 1, 1, tzinfo=UTC)


def dataset(counts=(3, 2, 2), *, feature=None):
    splits = {}
    cursor = 0
    for split, count in zip(("train", "validation", "test"), counts):
        rows = []
        for index in range(count):
            kickoff = BASE + timedelta(days=cursor)
            cursor += 1
            rows.append({
                "target_match_id": f"{split}-{index}",
                "target_kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
                "features": feature or {"home_form": float(index), "away_form": 0.25},
                "target": {"home_goals": 2, "away_goals": 1},
            })
        splits[split] = rows
    return {
        "dataset_schema": "omegaplus-dixon-coles-scoreline-training-dataset-v1",
        "model_target": "dixon_coles_full_time_scoreline",
        "market_scope": "over_2_5",
        "dataset_fingerprint": "a" * 64,
        "splits": splits,
    }


def test_reports_integrity_and_keeps_all_authorizations_false():
    result = audit_dixon_coles_dataset_readiness(
        dataset(), minimum_train_examples=1,
        minimum_validation_examples=1, minimum_test_examples=1,
    )
    assert result["readiness_status"] == "structurally_ready_for_governed_review"
    assert result["split_report"]["train"]["example_count"] == 3
    assert result["feature_count"] == 2
    assert result["model_training_authorized"] is False
    assert result["additional_market_enabled"] is False
    assert result["production_ready"] is False


def test_blocks_insufficient_split_sizes():
    result = audit_dixon_coles_dataset_readiness(dataset())
    assert result["readiness_status"] == "blocked"
    assert any("minimum required" in item for item in result["blockers"])


def test_rejects_cross_split_duplicate_ids():
    data = dataset((1, 1, 1))
    data["splits"]["validation"][0]["target_match_id"] = data["splits"]["train"][0]["target_match_id"]
    with pytest.raises(ValueError, match="duplicate or cross-split"):
        audit_dixon_coles_dataset_readiness(
            data, minimum_train_examples=1,
            minimum_validation_examples=1, minimum_test_examples=1,
        )


def test_blocks_non_chronological_split_boundaries():
    data = dataset((1, 1, 1))
    data["splits"]["validation"][0]["target_kickoff_utc"] = (
        BASE - timedelta(days=1)
    ).isoformat().replace("+00:00", "Z")
    result = audit_dixon_coles_dataset_readiness(
        data, minimum_train_examples=1,
        minimum_validation_examples=1, minimum_test_examples=1,
    )
    assert any("preceding split ends" in item for item in result["blockers"])


def test_blocks_suspicious_post_result_feature_names():
    data = dataset((1, 1, 1), feature={"home_goals": 2.0})
    result = audit_dixon_coles_dataset_readiness(
        data, minimum_train_examples=1,
        minimum_validation_examples=1, minimum_test_examples=1,
    )
    assert result["readiness_status"] == "blocked"
    assert result["potential_leakage_feature_names"]


def test_rejects_non_finite_and_non_numeric_feature_values():
    data = dataset((1, 1, 1), feature={"bad": float("nan")})
    with pytest.raises(ValueError, match="non-finite"):
        audit_dixon_coles_dataset_readiness(
            data, minimum_train_examples=1,
            minimum_validation_examples=1, minimum_test_examples=1,
        )
    data = dataset((1, 1, 1), feature={"bad": "text"})
    with pytest.raises(ValueError, match="not numeric"):
        audit_dixon_coles_dataset_readiness(
            data, minimum_train_examples=1,
            minimum_validation_examples=1, minimum_test_examples=1,
        )


def test_rejects_naive_timestamps_and_boolean_thresholds():
    data = dataset((1, 1, 1))
    data["splits"]["train"][0]["target_kickoff_utc"] = "2020-01-01T00:00:00"
    with pytest.raises(ValueError, match="timezone"):
        audit_dixon_coles_dataset_readiness(
            data, minimum_train_examples=1,
            minimum_validation_examples=1, minimum_test_examples=1,
        )
    with pytest.raises(ValueError, match="positive integers"):
        audit_dixon_coles_dataset_readiness(
            dataset(), minimum_train_examples=True,
        )
