from datetime import date, datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.labels.scoreline_labels import build_dixon_coles_scoreline_labels

UTC = timezone.utc
BASE = datetime(2025, 1, 1, 15, tzinfo=UTC)
FINGERPRINT = "a" * 64


def record(match_id, kickoff, home_goals=2, away_goals=1):
    return CanonicalMatchV2(
        match_id=match_id,
        competition_id="league-1",
        competition_name="League 1",
        country="Test",
        season="2024-25",
        round=None,
        match_date=kickoff.date(),
        kickoff_utc=kickoff,
        date_precision="timestamp",
        home_team=f"Home {match_id}",
        away_team=f"Away {match_id}",
        home_goals=home_goals,
        away_goals=away_goals,
        source="canonical",
        retrieved_at_utc=kickoff + timedelta(days=2),
        upstream_source="provider-a",
        upstream_source_url="https://example.test/match",
        upstream_licence="licence-a",
    )


def partitioned(ids=("m1", "m2", "m3")):
    splits = {}
    for split, match_id in zip(("train", "validation", "test"), ids):
        splits[split] = {"target_count": 1, "feature_rows": [{"target_match_id": match_id}]}
    return {
        "assembly_schema": "omegaplus-partitioned-point-in-time-features-v1",
        "assembly_fingerprint": FINGERPRINT,
        "partition_fingerprint": "b" * 64,
        "eligibility_dataset_fingerprint": "c" * 64,
        "splits": splits,
    }


def build(**overrides):
    records = [record("m1", BASE), record("m2", BASE + timedelta(days=1), 0, 0),
               record("m3", BASE + timedelta(days=2), 1, 2)]
    args = {
        "records": records,
        "partitioned_features": partitioned(),
        "label_cutoff": BASE + timedelta(days=10),
        "scoreline_approved_match_ids": {"m1", "m2", "m3"},
        "final_result_confirmed_match_ids": {"m1", "m2", "m3"},
        "label_available_at_by_match_id": {
            "m1": BASE + timedelta(hours=5),
            "m2": BASE + timedelta(days=1, hours=5),
            "m3": BASE + timedelta(days=2, hours=5),
        },
        "label_availability_evidence_by_match_id": {
            "m1": "evidence-1", "m2": "evidence-2", "m3": "evidence-3"
        },
    }
    args.update(overrides)
    return build_dixon_coles_scoreline_labels(**args)


def test_emits_separate_scoreline_labels_for_each_partition():
    result = build()
    assert result["counts"] == {"train": 1, "validation": 1, "test": 1}
    assert result["labels_by_split"]["train"]["m1"]["home_goals"] == 2
    assert result["labels_by_split"]["validation"]["m2"]["over_2_5"] is False
    assert result["labels_by_split"]["test"]["m3"]["over_2_5"] is True
    assert result["labels_embedded_in_features"] is False
    assert result["additional_market_enabled"] is False
    assert result["model_training_authorized"] is False


def test_requires_separate_scoreline_purpose_approval():
    result = build(scoreline_approved_match_ids={"m1", "m3"})
    assert "m2" not in result["labels_by_split"]["validation"]
    assert result["exclusions_by_split"]["validation"] == [
        {"match_id": "m2", "reason": "scoreline_purpose_rights_not_approved"}
    ]


def test_requires_final_result_confirmation_and_availability_after_kickoff():
    result = build(final_result_confirmed_match_ids={"m1", "m3"})
    assert result["exclusions_by_split"]["validation"][0]["reason"] == "final_result_not_confirmed"
    result = build(label_available_at_by_match_id={"m1": BASE - timedelta(seconds=1)})
    assert result["exclusions_by_split"]["train"][0]["reason"] == "scoreline_available_before_kickoff"


def test_rejects_label_availability_at_or_after_cutoff():
    result = build(label_available_at_by_match_id={"m1": BASE + timedelta(days=10)})
    assert result["exclusions_by_split"]["train"][0]["reason"] == "scoreline_not_available_by_cutoff"


def test_rejects_duplicate_target_across_splits():
    split_data = partitioned()
    split_data["splits"]["validation"]["feature_rows"].append({"target_match_id": "m1"})
    split_data["splits"]["validation"]["target_count"] = 2
    with pytest.raises(ValueError, match="multiple splits"):
        build(partitioned_features=split_data)


def test_rejects_unversioned_or_incomplete_partition_manifest():
    with pytest.raises(ValueError, match="schema"):
        build(partitioned_features={"assembly_schema": "wrong"})
    split_data = partitioned()
    split_data["partition_fingerprint"] = "not-a-sha"
    with pytest.raises(ValueError, match="partition_fingerprint"):
        build(partitioned_features=split_data)
