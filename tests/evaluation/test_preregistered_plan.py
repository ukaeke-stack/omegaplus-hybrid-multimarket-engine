from datetime import datetime, timezone

import pytest

from omegaplus_engine.evaluation.preregistered_plan import (
    create_preregistered_evaluation_plan,
)

UTC = timezone.utc
CANDIDATES = ["poisson-v1", "logistic-v1", "dc-v1"]
ARTIFACTS = {
    "poisson-v1": "a" * 64,
    "logistic-v1": "b" * 64,
    "dc-v1": "c" * 64,
}


def make_plan(**overrides):
    args = {
        "plan_id": "over25-holdout-2026q4-v1",
        "registered_at_utc": datetime(2026, 1, 1, tzinfo=UTC),
        "holdout_start_utc": datetime(2026, 2, 1, tzinfo=UTC),
        "holdout_end_utc": datetime(2026, 12, 1, tzinfo=UTC),
        "candidate_ids": CANDIDATES,
        "baseline_candidate_id": "poisson-v1",
        "candidate_artifact_fingerprints": ARTIFACTS,
        "dataset_fingerprint": "d" * 64,
        "primary_metric": "log_loss",
        "paired_test_method": "paired_block_permutation_v1",
    }
    args.update(overrides)
    return create_preregistered_evaluation_plan(**args)


def test_plan_is_fingerprinted_and_declares_complete_hypothesis_family():
    plan = make_plan()
    assert plan.hypothesis_ids == (
        "logistic-v1_vs_poisson-v1",
        "dc-v1_vs_poisson-v1",
    )
    assert len(plan.plan_fingerprint) == 64
    assert plan.metric_direction == "lower_is_better"
    assert plan.to_dict()["dataset_fingerprint"] == "d" * 64


def test_plan_fingerprint_is_deterministic():
    assert make_plan().plan_fingerprint == make_plan().plan_fingerprint


def test_plan_is_immutable():
    plan = make_plan()
    with pytest.raises(AttributeError):
        plan.plan_id = "changed"


def test_rejects_registration_after_holdout_begins():
    with pytest.raises(ValueError, match="strictly before"):
        make_plan(registered_at_utc=datetime(2026, 2, 1, tzinfo=UTC))


def test_rejects_naive_timestamps():
    with pytest.raises(ValueError, match="timezone-aware"):
        make_plan(registered_at_utc=datetime(2026, 1, 1))


def test_rejects_duplicate_candidates():
    with pytest.raises(ValueError, match="unique"):
        make_plan(candidate_ids=["poisson-v1", "poisson-v1"])


def test_rejects_incomplete_candidate_fingerprints():
    with pytest.raises(ValueError, match="exactly every candidate"):
        make_plan(candidate_artifact_fingerprints={"poisson-v1": "a" * 64})


def test_rejects_invalid_dataset_fingerprint():
    with pytest.raises(ValueError, match="SHA-256"):
        make_plan(dataset_fingerprint="not-a-hash")


def test_rejects_unsupported_primary_metric():
    with pytest.raises(ValueError, match="primary_metric"):
        make_plan(primary_metric="accuracy")


def test_rejects_non_string_primary_metric_without_type_error():
    with pytest.raises(ValueError, match="primary_metric"):
        make_plan(primary_metric=["log_loss"])


def test_rejects_invalid_holdout_window():
    with pytest.raises(ValueError, match="later"):
        make_plan(holdout_end_utc=datetime(2026, 2, 1, tzinfo=UTC))
