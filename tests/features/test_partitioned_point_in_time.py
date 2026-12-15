from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.historical_eligibility import build_historical_eligibility_manifest
from omegaplus_engine.data.historical_partitioning import build_chronological_historical_partitions
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.features.partitioned_point_in_time import build_partitioned_point_in_time_features

UTC = timezone.utc
BASE = datetime(2025, 1, 1, 12, tzinfo=UTC)


def match(mid, day, *, home="Alpha", away="Beta", hg=2, ag=1):
    kickoff = BASE + timedelta(days=day)
    return CanonicalMatchV2(
        match_id=mid, competition_id="league-a", competition_name="League A",
        country="Test", season="2024-25", round=None, match_date=kickoff.date(),
        kickoff_utc=kickoff, date_precision="timestamp", home_team=home, away_team=away,
        home_goals=hg, away_goals=ag, source="test", retrieved_at_utc=BASE + timedelta(days=100),
        upstream_source="test-provider", upstream_source_url="https://example.test/source",
        upstream_licence="test-only",
    )


def manifests(rows):
    eligibility = build_historical_eligibility_manifest(
        rows,
        dataset_cutoff=BASE + timedelta(days=50),
        available_at_by_match_id={row.match_id: row.kickoff_utc + timedelta(hours=2) for row in rows},
        availability_evidence_by_match_id={row.match_id: f"evidence:{row.match_id}" for row in rows},
        commercially_approved_match_ids={row.match_id for row in rows},
        team_id_by_name={"Alpha": "team-alpha", "Beta": "team-beta", "Gamma": "team-gamma"},
    )
    partitions = build_chronological_historical_partitions(
        rows, eligibility_manifest=eligibility,
        validation_start=BASE + timedelta(days=10),
        test_start=BASE + timedelta(days=20),
        test_end=BASE + timedelta(days=30),
    )
    return eligibility, partitions


def test_composes_train_validation_and_test_with_target_specific_history():
    rows = [
        match("train-a", 2, home="Alpha", away="Gamma", hg=3, ag=0),
        match("train-b", 5, home="Beta", away="Gamma", hg=0, ag=1),
        match("validation-a", 12, home="Alpha", away="Beta", hg=4, ag=2),
        match("validation-b", 15, home="Alpha", away="Beta", hg=0, ag=0),
        match("test-a", 22, home="Alpha", away="Beta", hg=1, ag=1),
        match("test-b", 25, home="Alpha", away="Beta", hg=2, ag=2),
    ]
    eligibility, partitions = manifests(rows)
    result = build_partitioned_point_in_time_features(
        rows, eligibility_manifest=eligibility, partition_manifest=partitions
    )
    assert result["counts"] == {"train": 2, "validation": 2, "test": 2}
    validation_rows = result["splits"]["validation"]["feature_rows"]
    test_rows = result["splits"]["test"]["feature_rows"]
    assert validation_rows[0]["target_match_id"] == "validation-a"
    assert validation_rows[0]["features"]["home_team_overall"]["matches"] == 1
    assert validation_rows[1]["features"]["home_team_overall"]["matches"] == 2
    assert test_rows[0]["features"]["home_team_overall"]["matches"] == 3
    assert test_rows[1]["features"]["home_team_overall"]["matches"] == 4
    assert result["training_examples_built"] is False
    assert result["model_training_authorized"] is False
    assert result["production_ready"] is False


def test_earlier_validation_result_can_enter_later_validation_history_only_after_availability():
    rows = [
        match("train", 2, home="Alpha", away="Gamma"),
        match("validation-first", 12, home="Alpha", away="Beta"),
        match("validation-next", 15, home="Alpha", away="Beta"),
    ]
    eligibility, partitions = manifests(rows)
    available = {row.match_id: row.kickoff_utc + timedelta(hours=2) for row in rows}
    available["validation-first"] = rows[1].kickoff_utc + timedelta(days=4)
    eligibility = build_historical_eligibility_manifest(
        rows, dataset_cutoff=BASE + timedelta(days=50), available_at_by_match_id=available,
        availability_evidence_by_match_id={row.match_id: f"evidence:{row.match_id}" for row in rows},
        commercially_approved_match_ids={row.match_id for row in rows},
        team_id_by_name={"Alpha": "team-alpha", "Beta": "team-beta", "Gamma": "team-gamma"},
    )
    partitions = build_chronological_historical_partitions(
        rows, eligibility_manifest=eligibility,
        validation_start=BASE + timedelta(days=10), test_start=BASE + timedelta(days=20),
        test_end=BASE + timedelta(days=30),
    )
    result = build_partitioned_point_in_time_features(
        rows, eligibility_manifest=eligibility, partition_manifest=partitions
    )
    later = result["splits"]["validation"]["feature_rows"][1]
    source_ids = [item["match_id"] for item in later["provenance"]["home_team_overall"]]
    assert "train" in source_ids
    assert "validation-first" not in source_ids


def test_rejects_tampered_partition_membership_and_wrong_eligibility_parent():
    rows = [match("train", 2), match("validation", 12), match("test", 22)]
    eligibility, partitions = manifests(rows)
    changed = {**partitions, "partition_fingerprint": "0" * 64}
    with pytest.raises(ValueError, match="fingerprint does not match"):
        build_partitioned_point_in_time_features(
            rows, eligibility_manifest=eligibility, partition_manifest=changed
        )
    other_eligibility = dict(eligibility)
    other_eligibility["dataset_fingerprint"] = "f" * 64
    with pytest.raises(ValueError, match="does not reference"):
        build_partitioned_point_in_time_features(
            rows, eligibility_manifest=other_eligibility, partition_manifest=partitions
        )


def test_rejects_duplicate_or_misplaced_targets():
    rows = [match("train", 2), match("validation", 12), match("test", 22)]
    eligibility, partitions = manifests(rows)
    changed = {**partitions, "partitions": {**partitions["partitions"]}}
    changed["partitions"]["validation"] = [
        *changed["partitions"]["validation"], changed["partitions"]["train"][0]
    ]
    with pytest.raises(ValueError, match="more than one partition"):
        build_partitioned_point_in_time_features(
            rows, eligibility_manifest=eligibility, partition_manifest=changed
        )


def test_empty_partition_is_supported_and_fingerprinted():
    rows = [match("train", 2)]
    eligibility = build_historical_eligibility_manifest(
        rows, dataset_cutoff=BASE + timedelta(days=50),
        available_at_by_match_id={row.match_id: row.kickoff_utc + timedelta(hours=1) for row in rows},
        availability_evidence_by_match_id={row.match_id: f"evidence:{row.match_id}" for row in rows},
        commercially_approved_match_ids={row.match_id for row in rows},
        team_id_by_name={"Alpha": "team-alpha", "Beta": "team-beta"},
    )
    partitions = build_chronological_historical_partitions(
        rows, eligibility_manifest=eligibility,
        validation_start=BASE + timedelta(days=10), test_start=BASE + timedelta(days=20),
        test_end=BASE + timedelta(days=30),
    )
    result = build_partitioned_point_in_time_features(
        rows, eligibility_manifest=eligibility, partition_manifest=partitions
    )
    assert result["counts"] == {"train": 1, "validation": 0, "test": 0}
    assert result["splits"]["validation"]["feature_rows"] == []
    assert result["splits"]["test"]["feature_rows"] == []
