from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.labels.scoreline_training_materialization import (
    materialize_dixon_coles_scoreline_dataset,
)

UTC = timezone.utc
BASE = datetime(2025, 1, 1, 15, tzinfo=UTC)
FP = "a" * 64


def record(mid, kickoff, home, away):
    return CanonicalMatchV2(
        match_id=mid, competition_id="league", competition_name="League",
        country="Test", season="2024-25", round=None, match_date=kickoff.date(),
        kickoff_utc=kickoff, date_precision="timestamp", home_team="Home",
        away_team="Away", home_goals=home, away_goals=away, source="canonical",
        retrieved_at_utc=kickoff + timedelta(days=2), upstream_source="provider",
        upstream_source_url="https://example.test/match",
        upstream_licence="licence",
    )


def inputs():
    records = [
        record("m1", BASE, 2, 1),
        record("m2", BASE + timedelta(days=1), 0, 0),
        record("m3", BASE + timedelta(days=2), 1, 2),
    ]
    features = {}
    labels = {}
    for split, mid, kickoff, home, away in (
        ("train", "m1", BASE, 2, 1),
        ("validation", "m2", BASE + timedelta(days=1), 0, 0),
        ("test", "m3", BASE + timedelta(days=2), 1, 2),
    ):
        features[split] = {"target_count": 1, "feature_rows": [{
            "target_match_id": mid,
            "target_kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "competition_id": "league", "home_team_id": "home", "away_team_id": "away",
            "feature_version": "pit-v1", "source_match_count": 8,
            "features": {"home_form": 0.5}, "provenance": {"source_ids": ["s1"]},
        }]}
        labels[split] = {mid: {
            "target_match_id": mid, "label_schema": "dixon-coles-scoreline-label-v1",
            "result_status": "final", "home_goals": home, "away_goals": away,
            "over_2_5": home + away >= 3,
            "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "available_at_utc": (kickoff + timedelta(hours=4)).isoformat().replace("+00:00", "Z"),
            "availability_evidence_ref": f"evidence-{mid}", "label_source_id": "provider",
            "label_source_url": "https://example.test/match", "label_licence_reference": "licence",
        }}
    partitioned_features = {
        "assembly_schema": "omegaplus-partitioned-point-in-time-features-v1",
        "assembly_fingerprint": FP, "partition_fingerprint": "b" * 64,
        "eligibility_dataset_fingerprint": "c" * 64, "splits": features,
    }
    label_artifact = {
        "label_schema": "omegaplus-dixon-coles-scoreline-labels-v1",
        "model_target": "dixon_coles_full_time_scoreline", "market_scope": "over_2_5",
        "label_fingerprint": "d" * 64, "label_cutoff_utc": (BASE + timedelta(days=3)).isoformat().replace("+00:00", "Z"), "assembly_fingerprint": FP,
        "partition_fingerprint": "b" * 64, "eligibility_dataset_fingerprint": "c" * 64,
        "counts": {split: 1 for split in ("train", "validation", "test")},
        "labels_by_split": labels,
    }
    return records, partitioned_features, label_artifact


def test_materializes_scoreline_targets_without_crossing_splits():
    records, features, labels = inputs()
    result = materialize_dixon_coles_scoreline_dataset(
        records, partitioned_features=features, scoreline_label_artifact=labels,
    )
    assert result["example_counts"] == {"train": 1, "validation": 1, "test": 1}
    assert result["splits"]["train"][0]["target"] == {"home_goals": 2, "away_goals": 1}
    assert result["splits"]["validation"][0]["target"] == {"home_goals": 0, "away_goals": 0}
    assert result["over_2_5_counts"] == {"train": 1, "validation": 0, "test": 1}
    assert result["split_membership_preserved"] is True
    assert result["model_training_authorized"] is False
    assert result["additional_market_enabled"] is False


def test_rejects_incomplete_feature_label_pairing():
    records, features, labels = inputs()
    del labels["labels_by_split"]["test"]["m3"]
    labels["counts"]["test"] = 0
    with pytest.raises(ValueError, match="one-to-one"):
        materialize_dixon_coles_scoreline_dataset(
            records, partitioned_features=features, scoreline_label_artifact=labels,
        )


def test_rejects_score_conflicting_with_canonical_record():
    records, features, labels = inputs()
    labels["labels_by_split"]["train"]["m1"]["home_goals"] = 3
    with pytest.raises(ValueError, match="conflicts with canonical"):
        materialize_dixon_coles_scoreline_dataset(
            records, partitioned_features=features, scoreline_label_artifact=labels,
        )


def test_rejects_feature_label_fingerprint_mismatch():
    records, features, labels = inputs()
    labels["partition_fingerprint"] = "e" * 64
    with pytest.raises(ValueError, match="different partition_fingerprint"):
        materialize_dixon_coles_scoreline_dataset(
            records, partitioned_features=features, scoreline_label_artifact=labels,
        )


def test_rejects_other_market_scope():
    records, features, labels = inputs()
    labels["market_scope"] = "correct_score"
    with pytest.raises(ValueError, match="Over 2.5"):
        materialize_dixon_coles_scoreline_dataset(
            records, partitioned_features=features, scoreline_label_artifact=labels,
        )


def test_rejects_labels_unavailable_by_upstream_cutoff():
    records, features, labels = inputs()
    labels["labels_by_split"]["test"]["m3"]["available_at_utc"] = (
        BASE + timedelta(days=4)
    ).isoformat().replace("+00:00", "Z")
    with pytest.raises(ValueError, match="upstream label cutoff"):
        materialize_dixon_coles_scoreline_dataset(
            records, partitioned_features=features, scoreline_label_artifact=labels,
        )


def test_rejects_label_provenance_conflicting_with_canonical_record():
    records, features, labels = inputs()
    labels["labels_by_split"]["train"]["m1"]["label_licence_reference"] = "different-licence"
    with pytest.raises(ValueError, match="provenance"):
        materialize_dixon_coles_scoreline_dataset(
            records, partitioned_features=features, scoreline_label_artifact=labels,
        )


def test_rejects_boolean_source_match_count():
    records, features, labels = inputs()
    features["splits"]["train"]["feature_rows"][0]["source_match_count"] = True
    with pytest.raises(ValueError, match="source_match_count"):
        materialize_dixon_coles_scoreline_dataset(
            records, partitioned_features=features, scoreline_label_artifact=labels,
        )
