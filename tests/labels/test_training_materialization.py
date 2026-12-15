from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.historical_eligibility import build_historical_eligibility_manifest
from omegaplus_engine.data.historical_partitioning import build_chronological_historical_partitions
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.features.partitioned_point_in_time import build_partitioned_point_in_time_features
from omegaplus_engine.labels.historical_outcomes import build_separate_historical_outcome_labels
from omegaplus_engine.labels.training_materialization import build_leakage_safe_training_dataset

UTC = timezone.utc
BASE = datetime(2025, 1, 1, 12, tzinfo=UTC)


def match(mid, day, hg=2, ag=1):
    kickoff = BASE + timedelta(days=day)
    return CanonicalMatchV2(
        match_id=mid, competition_id="league-a", competition_name="League A",
        country="Test", season="2024-25", round=None, match_date=kickoff.date(),
        kickoff_utc=kickoff, date_precision="timestamp", home_team="Alpha", away_team="Beta",
        home_goals=hg, away_goals=ag, source="test", retrieved_at_utc=BASE + timedelta(days=100),
        upstream_source="result-provider", upstream_source_url="https://example.test/results",
        upstream_licence="test-label-licence",
    )


def bundle(*, approve_labels=True):
    rows = [match("train", 2, 2, 1), match("validation", 12, 1, 1), match("test", 22, 0, 3)]
    eligibility = build_historical_eligibility_manifest(
        rows, dataset_cutoff=BASE + timedelta(days=50),
        available_at_by_match_id={r.match_id: r.kickoff_utc + timedelta(hours=1) for r in rows},
        availability_evidence_by_match_id={r.match_id: f"feature-evidence:{r.match_id}" for r in rows},
        commercially_approved_match_ids={r.match_id for r in rows},
        team_id_by_name={"Alpha": "team-alpha", "Beta": "team-beta"},
    )
    partitions = build_chronological_historical_partitions(
        rows, eligibility_manifest=eligibility,
        validation_start=BASE + timedelta(days=10), test_start=BASE + timedelta(days=20),
        test_end=BASE + timedelta(days=30),
    )
    features = build_partitioned_point_in_time_features(
        rows, eligibility_manifest=eligibility, partition_manifest=partitions
    )
    labels = build_separate_historical_outcome_labels(
        rows, partitioned_features=features, market_id="over_2_5",
        label_cutoff=BASE + timedelta(days=40),
        label_approved_match_ids={r.match_id for r in rows} if approve_labels else set(),
        final_result_confirmed_match_ids={r.match_id for r in rows},
        label_available_at_by_match_id={r.match_id: r.kickoff_utc + timedelta(hours=3) for r in rows},
        label_availability_evidence_by_match_id={r.match_id: f"label-evidence:{r.match_id}" for r in rows},
    )
    return rows, eligibility, partitions, features, labels


def build(data):
    rows, eligibility, partitions, features, labels = data
    return build_leakage_safe_training_dataset(
        rows, eligibility_manifest=eligibility, partition_manifest=partitions,
        partitioned_features=features, label_artifact=labels, market_id="over_2_5",
    )


def test_materializes_one_confirmed_label_per_aligned_target_and_preserves_splits():
    result = build(bundle())
    assert result["example_counts"] == {"train": 1, "validation": 1, "test": 1}
    assert result["class_counts"] == {
        "train": {"under": 0, "over": 1},
        "validation": {"under": 1, "over": 0},
        "test": {"under": 0, "over": 1},
    }
    assert result["splits"]["train"][0]["label"] == 1
    assert result["splits"]["validation"][0]["label"] == 0
    assert result["splits"]["test"][0]["label"] == 1
    assert result["split_membership_preserved"] is True
    assert result["model_training_authorized"] is False
    assert result["production_ready"] is False


def test_keeps_feature_and_label_provenance_separate_and_preserves_nulls():
    result = build(bundle())
    example = result["splits"]["train"][0]
    assert "feature_provenance" in example
    assert "label_provenance" in example
    assert "outcome" not in example["features"]
    assert example["features"]["home_team_overall"]["goals_for_avg"] is None


def test_rejects_incomplete_label_coverage_before_materializing():
    with pytest.raises(ValueError, match="complete feature-label coverage"):
        build(bundle(approve_labels=False))


def test_materialization_is_deterministic_and_does_not_mutate_inputs():
    data = bundle()
    before = deepcopy(data[3])
    first = build(data)
    second = build(data)
    assert first["dataset_fingerprint"] == second["dataset_fingerprint"]
    assert data[3] == before


def test_each_target_appears_in_exactly_one_split():
    result = build(bundle())
    ids = [
        row["target_match_id"]
        for split in ("train", "validation", "test")
        for row in result["splits"][split]
    ]
    assert len(ids) == len(set(ids)) == 3
