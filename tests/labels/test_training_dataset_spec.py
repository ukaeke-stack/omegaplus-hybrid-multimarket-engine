from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.historical_eligibility import build_historical_eligibility_manifest
from omegaplus_engine.data.historical_partitioning import build_chronological_historical_partitions
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.features.partitioned_point_in_time import build_partitioned_point_in_time_features
from omegaplus_engine.labels.historical_outcomes import build_separate_historical_outcome_labels
from omegaplus_engine.labels.training_dataset_spec import build_training_dataset_specification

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


def build(bundle_data):
    rows, eligibility, partitions, features, labels = bundle_data
    return build_training_dataset_specification(
        rows, eligibility_manifest=eligibility, partition_manifest=partitions,
        partitioned_features=features, label_artifact=labels, market_id="over_2_5",
    )


def test_emits_schema_only_spec_with_binary_label_encoding_and_lineage():
    result = build(bundle())
    assert result["label_schema"]["encoding"] == {"under": 0, "over": 1}
    assert result["target_counts"] == {"train": 1, "validation": 1, "test": 1}
    assert result["feature_label_values_joined"] is False
    assert result["training_examples_materialized"] is False
    assert result["missing_values_imputed"] is False
    assert len(result["dataset_spec_fingerprint"]) == 64


def test_rejects_incomplete_label_coverage():
    with pytest.raises(ValueError, match="complete feature-label coverage"):
        build(bundle(approve_labels=False))


def test_rejects_non_finite_or_wrongly_typed_feature_values():
    data = list(bundle())
    features = dict(data[3])
    splits = dict(features["splits"])
    train = dict(splits["train"])
    row = dict(train["feature_rows"][0])
    feature_values = dict(row["features"])
    home = dict(feature_values["home_team_overall"])
    home["goals_for_avg"] = float("nan")
    feature_values["home_team_overall"] = home
    row["features"] = feature_values
    train["feature_rows"] = [row]
    splits["train"] = train
    features["splits"] = splits
    data[3] = features
    with pytest.raises(ValueError, match="finite number"):
        build(tuple(data))


def test_rejects_missing_provenance_and_target_self_reference():
    data = list(bundle())
    features = dict(data[3])
    splits = dict(features["splits"])
    train = dict(splits["train"])
    row = dict(train["feature_rows"][0])
    provenance = dict(row["provenance"])
    provenance["home_team_overall"] = [{
        "match_id": row["target_match_id"],
        "available_at_utc": row["target_kickoff_utc"],
        "availability_evidence_ref": "evidence:self",
        "source_id": "provider",
        "source_url": "https://example.test",
        "licence_reference": "licence",
    }]
    row["provenance"] = provenance
    train["feature_rows"] = [row]
    splits["train"] = train
    features["splits"] = splits
    data[3] = features
    with pytest.raises(ValueError, match="invalid or repeated source IDs"):
        build(tuple(data))


def test_spec_fingerprint_is_deterministic():
    data = bundle()
    assert build(data)["dataset_spec_fingerprint"] == build(data)["dataset_spec_fingerprint"]


@pytest.mark.parametrize("rate_field", ["clean_sheet_rate", "over_2_5_rate"])
def test_rejects_proportion_rates_above_one(rate_field):
    data = list(bundle())
    features = dict(data[3])
    splits = dict(features["splits"])
    train = dict(splits["train"])
    row = dict(train["feature_rows"][0])
    feature_values = dict(row["features"])
    home = dict(feature_values["home_team_overall"])
    home[rate_field] = 1.01
    feature_values["home_team_overall"] = home
    row["features"] = feature_values
    train["feature_rows"] = [row]
    splits["train"] = train
    features["splits"] = splits
    data[3] = features
    with pytest.raises(ValueError, match="must be between zero and 1"):
        build(tuple(data))
