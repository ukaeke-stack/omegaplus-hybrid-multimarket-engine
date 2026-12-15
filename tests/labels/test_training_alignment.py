from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.historical_eligibility import build_historical_eligibility_manifest
from omegaplus_engine.data.historical_partitioning import build_chronological_historical_partitions
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.features.partitioned_point_in_time import build_partitioned_point_in_time_features
from omegaplus_engine.labels.historical_outcomes import build_separate_historical_outcome_labels
from omegaplus_engine.labels.training_alignment import validate_feature_label_alignment

UTC = timezone.utc
BASE = datetime(2025, 1, 1, 12, tzinfo=UTC)


def row(mid, day, hg=2, ag=1):
    kickoff = BASE + timedelta(days=day)
    return CanonicalMatchV2(
        match_id=mid, competition_id="league-a", competition_name="League A",
        country="Test", season="2024-25", round=None, match_date=kickoff.date(),
        kickoff_utc=kickoff, date_precision="timestamp", home_team="Alpha", away_team="Beta",
        home_goals=hg, away_goals=ag, source="test", retrieved_at_utc=BASE + timedelta(days=100),
        upstream_source="result-provider", upstream_source_url="https://example.test/results",
        upstream_licence="test-label-licence",
    )


def artifacts():
    rows = [row("train", 2, 2, 1), row("validation", 12, 1, 1), row("test", 22, 0, 3)]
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
        label_approved_match_ids={r.match_id for r in rows},
        final_result_confirmed_match_ids={r.match_id for r in rows},
        label_available_at_by_match_id={r.match_id: r.kickoff_utc + timedelta(hours=3) for r in rows},
        label_availability_evidence_by_match_id={r.match_id: f"label-evidence:{r.match_id}" for r in rows},
    )
    return rows, eligibility, partitions, features, labels


def validate(bundle):
    rows, eligibility, partitions, features, labels = bundle
    return validate_feature_label_alignment(
        rows, eligibility_manifest=eligibility, partition_manifest=partitions,
        partitioned_features=features, label_artifact=labels, market_id="over_2_5",
    )


def test_valid_artifacts_align_exactly_by_chronological_split():
    report = validate(artifacts())
    assert report["alignment_complete"] is True
    assert report["feature_counts"] == {"train": 1, "validation": 1, "test": 1}
    assert report["label_counts"] == report["feature_counts"]
    assert report["aligned_target_ids_by_split"] == {
        "train": ["train"], "validation": ["validation"], "test": ["test"]
    }
    assert report["feature_label_values_joined"] is False
    assert report["training_examples_materialized"] is False


def test_tampered_partition_membership_or_fingerprint_is_rejected():
    bundle = list(artifacts())
    partitions = dict(bundle[2])
    partitions["partition_fingerprint"] = "0" * 64
    bundle[2] = partitions
    with pytest.raises(ValueError, match="partition fingerprint"):
        validate(tuple(bundle))


def test_cross_split_feature_target_is_rejected():
    bundle = list(artifacts())
    features = dict(bundle[3])
    splits = dict(features["splits"])
    train = dict(splits["train"])
    validation = dict(splits["validation"])
    train["feature_rows"] = list(train["feature_rows"]) + list(validation["feature_rows"])
    train["target_count"] = len(train["feature_rows"])
    splits["train"] = train
    features["splits"] = splits
    bundle[3] = features
    with pytest.raises(ValueError, match="exactly match partition"):
        validate(tuple(bundle))


def test_label_fingerprint_detects_outcome_or_provenance_tampering():
    bundle = list(artifacts())
    labels = dict(bundle[4])
    labels_by_split = {k: dict(v) for k, v in labels["labels_by_split"].items()}
    labels_by_split["test"]["test"] = dict(labels_by_split["test"]["test"], outcome="under")
    labels["labels_by_split"] = labels_by_split
    bundle[4] = labels
    with pytest.raises(ValueError, match="label fingerprint"):
        validate(tuple(bundle))


def test_missing_label_is_not_silently_accepted_as_complete():
    bundle = list(artifacts())
    labels = dict(bundle[4])
    labels_by_split = {k: dict(v) for k, v in labels["labels_by_split"].items()}
    labels_by_split["validation"] = {}
    labels["labels_by_split"] = labels_by_split
    exclusions = {k: list(v) for k, v in labels["exclusions_by_split"].items()}
    exclusions["validation"] = [{"match_id": "validation", "reason": "not_approved"}]
    labels["exclusions_by_split"] = exclusions
    labels["counts"] = dict(labels["counts"], validation=0)
    # Re-fingerprint the internally consistent artifact to test alignment policy rather than hash checking.
    from omegaplus_engine.labels.historical_outcomes import _fingerprint
    labels["label_fingerprint"] = _fingerprint({
        "label_schema": labels["label_schema"], "market_id": labels["market_id"],
        "label_cutoff_utc": labels["label_cutoff_utc"],
        "feature_assembly_fingerprint": labels["feature_assembly_fingerprint"],
        "partition_fingerprint": labels["partition_fingerprint"],
        "eligibility_dataset_fingerprint": labels["eligibility_dataset_fingerprint"],
        "labels_by_split": labels_by_split, "exclusions_by_split": exclusions,
    })
    bundle[4] = labels
    report = validate(tuple(bundle))
    assert report["alignment_complete"] is False
    assert report["label_counts"]["validation"] == 0
