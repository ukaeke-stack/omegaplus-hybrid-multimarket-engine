from dataclasses import replace
from datetime import timedelta

import pytest

from omegaplus_engine.strategy.evidence_partition import (
    FixturePartitionManifest,
    assess_promotion_eligibility_with_partitions,
)
from test_strategy_promotion import CANDIDATE, holdout, policy, research, shadow


def partitions():
    return FixturePartitionManifest(
        research_training_ids=tuple(f"research-{i}" for i in range(800)),
        protected_holdout_ids=tuple(f"holdout-{i}" for i in range(600)),
        shadow_forecast_ids=tuple(f"shadow-{i}" for i in range(400)),
        shadow_settled_ids=tuple(f"shadow-{i}" for i in range(350)),
    )


def test_fixture_partitions_are_disjoint_and_deterministic():
    first = partitions()
    second = FixturePartitionManifest(
        research_training_ids=tuple(reversed(first.research_training_ids)),
        protected_holdout_ids=tuple(reversed(first.protected_holdout_ids)),
        shadow_forecast_ids=tuple(reversed(first.shadow_forecast_ids)),
        shadow_settled_ids=tuple(reversed(first.shadow_settled_ids)),
    )
    assert first.fingerprint() == second.fingerprint()


def test_fixture_overlap_is_rejected_even_when_dataset_fingerprints_differ():
    with pytest.raises(ValueError, match="fixture leakage"):
        FixturePartitionManifest(
            research_training_ids=("match-1", "match-2"),
            protected_holdout_ids=("match-2", "match-3"),
            shadow_forecast_ids=("match-4",),
            shadow_settled_ids=("match-4",),
        )


def test_settled_shadow_ids_must_be_in_forecast_set():
    with pytest.raises(ValueError, match="subset"):
        FixturePartitionManifest(
            research_training_ids=("r1",),
            protected_holdout_ids=("h1",),
            shadow_forecast_ids=("s1",),
            shadow_settled_ids=("s2",),
        )


def test_partition_sample_counts_must_match_evidence():
    with pytest.raises(ValueError, match="holdout fixture count"):
        partitions().validate_sample_counts(holdout(sample_size=599), shadow())


def test_complete_assessment_requires_and_records_partition_evidence():
    result = assess_promotion_eligibility_with_partitions(
        CANDIDATE, research(), holdout(), shadow(), policy(), partitions(),
    )
    assert result["eligible_for_human_promotion_review"] is True
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["fixture_partition_verified"] is True
    assert result["fixture_partition_fingerprint"].startswith("sha256:")
    assert result["assessment_fingerprint"].startswith("sha256:")


def test_shadow_forecasts_cannot_reuse_holdout_fixture_ids():
    valid = partitions()
    with pytest.raises(ValueError, match="fixture leakage"):
        replace(
            valid,
            shadow_forecast_ids=valid.shadow_forecast_ids[:-1] + ("holdout-0",),
        )
