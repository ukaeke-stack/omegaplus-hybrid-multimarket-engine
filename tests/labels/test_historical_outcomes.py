from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.historical_eligibility import build_historical_eligibility_manifest
from omegaplus_engine.data.historical_partitioning import build_chronological_historical_partitions
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.features.partitioned_point_in_time import build_partitioned_point_in_time_features
from omegaplus_engine.labels.historical_outcomes import build_separate_historical_outcome_labels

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


def setup(rows):
    eligibility = build_historical_eligibility_manifest(
        rows, dataset_cutoff=BASE + timedelta(days=50),
        available_at_by_match_id={row.match_id: row.kickoff_utc + timedelta(hours=1) for row in rows},
        availability_evidence_by_match_id={row.match_id: f"feature-evidence:{row.match_id}" for row in rows},
        commercially_approved_match_ids={row.match_id for row in rows},
        team_id_by_name={"Alpha": "team-alpha", "Beta": "team-beta"},
    )
    partitions = build_chronological_historical_partitions(
        rows, eligibility_manifest=eligibility,
        validation_start=BASE + timedelta(days=10), test_start=BASE + timedelta(days=20),
        test_end=BASE + timedelta(days=30),
    )
    return build_partitioned_point_in_time_features(
        rows, eligibility_manifest=eligibility, partition_manifest=partitions
    )


def label(rows, features, *, approved=None, available=None, cutoff=None):
    return build_separate_historical_outcome_labels(
        rows, partitioned_features=features, market_id="over_2_5",
        label_cutoff=cutoff or BASE + timedelta(days=40),
        label_approved_match_ids=set(approved if approved is not None else [r.match_id for r in rows]),
        final_result_confirmed_match_ids={r.match_id for r in rows},
        label_available_at_by_match_id=available or {
            r.match_id: r.kickoff_utc + timedelta(hours=3) for r in rows
        },
        label_availability_evidence_by_match_id={
            r.match_id: f"label-evidence:{r.match_id}" for r in rows
        },
    )


def test_labels_are_separate_and_match_over_under_contract():
    rows = [match("train", 2, 2, 1), match("validation", 12, 1, 1), match("test", 22, 0, 3)]
    features = setup(rows)
    result = label(rows, features)
    assert result["counts"] == {"train": 1, "validation": 1, "test": 1}
    assert result["labels_by_split"]["train"]["train"]["outcome"] == "over"
    assert result["labels_by_split"]["validation"]["validation"]["outcome"] == "under"
    assert result["labels_by_split"]["test"]["test"]["outcome"] == "over"
    assert result["labels_embedded_in_features"] is False
    assert all("outcome" not in row for split in features["splits"].values() for row in split["feature_rows"])


def test_label_approval_and_result_availability_are_independent_gates():
    rows = [match("train", 2), match("validation", 12), match("test", 22)]
    features = setup(rows)
    available = {r.match_id: r.kickoff_utc + timedelta(hours=2) for r in rows}
    available["validation"] = rows[1].kickoff_utc - timedelta(minutes=1)
    available["test"] = BASE + timedelta(days=45)
    result = label(rows, features, approved={"train", "validation", "test"}, available=available)
    assert result["counts"] == {"train": 1, "validation": 0, "test": 0}
    assert result["exclusions_by_split"]["validation"][0]["reason"] == "label_available_before_kickoff"
    assert result["exclusions_by_split"]["test"][0]["reason"] == "label_not_available_by_cutoff"


def test_feature_history_approval_does_not_grant_label_approval():
    rows = [match("train", 2)]
    features = setup(rows)
    result = label(rows, features, approved=set())
    assert result["counts"]["train"] == 0
    assert result["exclusions_by_split"]["train"][0]["reason"] == "label_purpose_rights_not_approved"


def test_planned_market_cannot_emit_labels():
    rows = [match("train", 2)]
    features = setup(rows)
    with pytest.raises(ValueError, match="not enabled for research labels"):
        build_separate_historical_outcome_labels(
            rows, partitioned_features=features, market_id="both_teams_to_score",
            label_cutoff=BASE + timedelta(days=40), label_approved_match_ids={"train"},
            final_result_confirmed_match_ids={"train"},
            label_available_at_by_match_id={"train": BASE + timedelta(days=3)},
            label_availability_evidence_by_match_id={"train": "evidence:train"},
        )


def test_invalid_feature_manifest_or_duplicate_target_is_rejected():
    rows = [match("train", 2), match("validation", 12)]
    features = setup(rows)
    changed = dict(features)
    changed["assembly_fingerprint"] = "not-a-fingerprint"
    with pytest.raises(ValueError, match="invalid assembly_fingerprint"):
        label(rows, changed)
    duplicate = {
        **features,
        "splits": {
            **features["splits"],
            "validation": {
                **features["splits"]["validation"],
                "feature_rows": [
                    *features["splits"]["validation"]["feature_rows"],
                    features["splits"]["train"]["feature_rows"][0],
                ],
                "target_count": features["splits"]["validation"]["target_count"] + 1,
            },
        },
    }
    with pytest.raises(ValueError, match="more than one split"):
        label(rows, duplicate)



def test_unconfirmed_result_is_excluded_even_when_score_and_availability_exist():
    rows = [match("train", 2)]
    features = setup(rows)
    result = build_separate_historical_outcome_labels(
        rows, partitioned_features=features, market_id="over_2_5",
        label_cutoff=BASE + timedelta(days=40), label_approved_match_ids={"train"},
        final_result_confirmed_match_ids=set(),
        label_available_at_by_match_id={"train": rows[0].kickoff_utc + timedelta(hours=3)},
        label_availability_evidence_by_match_id={"train": "label-evidence:train"},
    )
    assert result["counts"]["train"] == 0
    assert result["exclusions_by_split"]["train"][0]["reason"] == "final_result_not_confirmed"
