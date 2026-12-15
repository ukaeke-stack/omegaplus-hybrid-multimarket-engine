from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.historical_eligibility import build_historical_eligibility_manifest
from omegaplus_engine.data.historical_partitioning import build_chronological_historical_partitions
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2

UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)


def match(match_id, day, *, home="Alpha", away="Beta"):
    kickoff = BASE + timedelta(days=day)
    return CanonicalMatchV2(
        match_id=match_id, competition_id="league-a", competition_name="League A",
        country="Test", season="2024-25", round=None, match_date=kickoff.date(),
        kickoff_utc=kickoff, date_precision="timestamp", home_team=home, away_team=away,
        home_goals=1, away_goals=2, source="canonical", retrieved_at_utc=BASE + timedelta(days=30),
        upstream_source="provider-a", upstream_source_url="https://provider.test/data",
        upstream_licence="approved-contract",
    )


def eligible_manifest(rows, *, cutoff_day=30):
    ids = [row.match_id for row in rows]
    return build_historical_eligibility_manifest(
        rows,
        dataset_cutoff=BASE + timedelta(days=cutoff_day),
        available_at_by_match_id={mid: BASE + timedelta(days=cutoff_day - 1) for mid in ids},
        availability_evidence_by_match_id={mid: f"evidence:{mid}" for mid in ids},
        commercially_approved_match_ids=set(ids),
        team_id_by_name={"Alpha": "team:alpha", "Beta": "team:beta"},
    )


def partition(rows, **overrides):
    args = {
        "eligibility_manifest": eligible_manifest(rows),
        "validation_start": BASE + timedelta(days=10),
        "test_start": BASE + timedelta(days=20),
        "test_end": BASE + timedelta(days=30),
    }
    args.update(overrides)
    return build_chronological_historical_partitions(rows, **args)


def test_assigns_match_rows_to_non_overlapping_chronological_windows():
    rows = [match("m-test", 25), match("m-train", 2), match("m-val", 15)]
    result = partition(rows)
    assert [item["match_id"] for item in result["partitions"]["train"]] == ["m-train"]
    assert [item["match_id"] for item in result["partitions"]["validation"]] == ["m-val"]
    assert [item["match_id"] for item in result["partitions"]["test"]] == ["m-test"]
    assert result["counts"] == {"train": 1, "validation": 1, "test": 1}
    assert result["training_examples_built"] is False
    assert result["model_training_authorized"] is False


def test_matches_with_identical_kickoff_are_assigned_to_same_partition():
    rows = [match("same-a", 15), match("same-b", 15), match("before", 9)]
    result = partition(rows)
    validation_ids = {item["match_id"] for item in result["partitions"]["validation"]}
    assert validation_ids == {"same-a", "same-b"}


def test_ineligible_history_is_excluded_with_original_reasons():
    rows = [match("approved", 5), match("unapproved", 6)]
    manifest = eligible_manifest(rows)
    manifest["entries"][1]["eligible_for_point_in_time_feature_history"] = False
    manifest["entries"][1]["exclusion_reasons"] = ["commercial_rights_not_approved"]
    result = partition(rows, eligibility_manifest=manifest)
    assert result["counts"]["train"] == 1
    assert result["excluded_count"] == 1
    assert result["excluded"][0]["eligibility_exclusion_reasons"] == ["commercial_rights_not_approved"]


def test_rows_at_or_after_exclusive_test_end_are_excluded():
    rows = [match("inside", 29), match("end", 30)]
    result = partition(rows, eligibility_manifest=eligible_manifest(rows, cutoff_day=40))
    assert result["counts"]["test"] == 1
    assert result["excluded"][0]["match_id"] == "end"
    assert result["excluded"][0]["reason"] == "outside_partition_time_window"


def test_partition_fingerprint_is_reproducible_and_cutoff_sensitive():
    rows = [match("a", 5), match("b", 15), match("c", 25)]
    first = partition(rows)
    second = partition(rows)
    changed = partition(rows, test_end=BASE + timedelta(days=31))
    assert first["partition_fingerprint"] == second["partition_fingerprint"]
    assert first["partition_fingerprint"] != changed["partition_fingerprint"]


def test_rejects_invalid_boundaries_and_naive_timestamps():
    rows = [match("a", 5)]
    with pytest.raises(ValueError, match="validation_start < test_start < test_end"):
        partition(rows, validation_start=BASE + timedelta(days=20), test_start=BASE + timedelta(days=10))
    with pytest.raises(ValueError, match="timezone-aware"):
        partition(rows, test_end=datetime(2025, 2, 1))


def test_manifest_must_match_exact_input_records():
    rows = [match("a", 5)]
    other = [match("other", 6)]
    with pytest.raises(ValueError, match="cover exactly"):
        partition(rows, eligibility_manifest=eligible_manifest(other))


def test_duplicate_records_and_bad_manifest_fingerprint_are_rejected():
    row = match("a", 5)
    with pytest.raises(ValueError, match="duplicate match_id"):
        partition([row, row])
    manifest = eligible_manifest([row])
    manifest["dataset_fingerprint"] = "not-a-sha"
    with pytest.raises(ValueError, match="invalid dataset fingerprint"):
        partition([row], eligibility_manifest=manifest)
