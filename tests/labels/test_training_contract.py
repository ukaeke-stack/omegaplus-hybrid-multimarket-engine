from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.historical_eligibility import build_historical_eligibility_manifest
from omegaplus_engine.data.historical_partitioning import build_chronological_historical_partitions
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.features.partitioned_point_in_time import build_partitioned_point_in_time_features
from omegaplus_engine.labels.historical_outcomes import build_separate_historical_outcome_labels
from omegaplus_engine.labels.training_alignment import validate_feature_label_alignment
from omegaplus_engine.labels.training_contract import validate_training_dataset_contract

UTC = timezone.utc
BASE = datetime(2025, 1, 1, 12, tzinfo=UTC)


def make_row(mid, day, hg=2, ag=1):
    kickoff = BASE + timedelta(days=day)
    return CanonicalMatchV2(
        match_id=mid, competition_id="league-a", competition_name="League A",
        country="Test", season="2024-25", round=None, match_date=kickoff.date(),
        kickoff_utc=kickoff, date_precision="timestamp", home_team="Alpha", away_team="Beta",
        home_goals=hg, away_goals=ag, source="test", retrieved_at_utc=BASE + timedelta(days=100),
        upstream_source="result-provider", upstream_source_url="https://example.test/results",
        upstream_licence="test-label-licence",
    )


def build_inputs():
    rows = [make_row("train", 2, 2, 1), make_row("validation", 12, 1, 1), make_row("test", 22, 0, 3)]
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
    alignment = validate_feature_label_alignment(
        rows, eligibility_manifest=eligibility, partition_manifest=partitions,
        partitioned_features=features, label_artifact=labels, market_id="over_2_5",
    )
    return features, labels, alignment


def validate(bundle=None):
    features, labels, alignment = bundle or build_inputs()
    return validate_training_dataset_contract(
        alignment_report=alignment, partitioned_features=features,
        label_artifact=labels, market_id="over_2_5",
    )


def test_valid_contract_is_reproducible_and_does_not_materialize_examples():
    first = validate()
    second = validate()
    assert first["contract_fingerprint"] == second["contract_fingerprint"]
    assert first["feature_count"] == 27
    assert first["label_encoding"] == {"under": 0, "over": 1}
    assert first["training_examples_materialized"] is False
    assert first["model_training_authorized"] is False
    assert first["split_receipts"]["train"]["target_count"] == 1


def test_incomplete_alignment_is_rejected():
    features, labels, alignment = build_inputs()
    alignment = dict(alignment, alignment_complete=False)
    with pytest.raises(ValueError, match="complete feature-label alignment"):
        validate((features, labels, alignment))


def test_nonfinite_and_out_of_range_feature_values_are_rejected():
    features, labels, alignment = build_inputs()
    features = dict(features)
    splits = dict(features["splits"])
    train = dict(splits["train"])
    rows = [dict(row) for row in train["feature_rows"]]
    row = rows[0]
    nested = {key: dict(value) for key, value in row["features"].items()}
    nested["home_team_overall"]["over_2_5_rate"] = 1.2
    row["features"] = nested
    train["feature_rows"] = rows
    splits["train"] = train
    features["splits"] = splits
    with pytest.raises(ValueError, match="between 0 and 1"):
        validate((features, labels, alignment))


def test_target_outcome_or_unknown_feature_fields_are_rejected():
    features, labels, alignment = build_inputs()
    features = dict(features)
    splits = dict(features["splits"])
    train = dict(splits["train"])
    rows = [dict(row) for row in train["feature_rows"]]
    rows[0]["home_goals"] = 2
    train["feature_rows"] = rows
    splits["train"] = train
    features["splits"] = splits
    with pytest.raises(ValueError, match="target-outcome fields"):
        validate((features, labels, alignment))


def test_future_or_target_self_referencing_feature_provenance_is_rejected():
    features, labels, alignment = build_inputs()
    features = dict(features)
    splits = dict(features["splits"])
    train = dict(splits["train"])
    rows = [dict(row) for row in train["feature_rows"]]
    row = rows[0]
    provenance = {key: list(value) for key, value in row["provenance"].items()}
    provenance["home_team_overall"] = [{
        "match_id": row["target_match_id"],
        "available_at_utc": row["target_kickoff_utc"],
        "availability_evidence_ref": "evidence",
        "source_id": "source",
        "source_url": "https://example.test/source",
        "licence_reference": "licence",
    }]
    row["provenance"] = provenance
    nested = {key: dict(value) for key, value in row["features"].items()}
    nested["home_team_overall"].update({
        "matches": 1, "goals_for_avg": 1.0, "goals_against_avg": 0.0,
        "points_per_match": 3.0, "clean_sheet_rate": 1.0, "over_2_5_rate": 0.0,
    })
    row["features"] = nested
    features["splits"] = {**splits, "train": {**train, "feature_rows": rows}}
    with pytest.raises(ValueError, match="target self-reference or duplicate"):
        validate((features, labels, alignment))


def test_null_aggregates_are_measured_without_implicit_imputation():
    features, labels, alignment = build_inputs()
    features = dict(features)
    splits = dict(features["splits"])
    train = dict(splits["train"])
    rows = [dict(row) for row in train["feature_rows"]]
    row = rows[0]
    nested = {key: dict(value) for key, value in row["features"].items()}
    nested["home_team_overall"]["goals_for_avg"] = None
    row["features"] = nested
    # Zero-observation families are valid nulls; use a zero-count family fixture.
    nested["home_team_overall"]["matches"] = 0
    nested["home_team_overall"]["goals_against_avg"] = None
    nested["home_team_overall"]["points_per_match"] = None
    nested["home_team_overall"]["clean_sheet_rate"] = None
    nested["home_team_overall"]["over_2_5_rate"] = None
    provenance = {key: list(value) for key, value in row["provenance"].items()}
    provenance["home_team_overall"] = []
    row["provenance"] = provenance
    train["feature_rows"] = rows
    features["splits"] = {**splits, "train": train}
    report = validate((features, labels, alignment))
    assert report["missing_value_policy"].startswith("preserve_null")
    assert report["split_receipts"]["train"]["missing_values_by_feature"]["home_team_overall.goals_for_avg"] == 1
