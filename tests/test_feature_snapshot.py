from dataclasses import dataclass
import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.feature_snapshot import (
    FeatureValueSnapshot,
    build_feature_value_snapshot,
    verify_feature_value_snapshot,
)


@dataclass
class Example:
    match_id: str
    kickoff_utc: datetime
    competition_id: str
    home_team: str
    away_team: str
    features: dict
    sport_id: str | None = None


def examples():
    return [
        Example(
            "fixture-b", datetime(2025, 8, 2, 15, tzinfo=timezone.utc),
            "league-1", "Home B", "Away B",
            {"home": {"matches": 3, "goals_for_per_match": 1.25}, "flags": [True, None]},
        ),
        Example(
            "fixture-a", datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
            "league-1", "Home A", "Away A",
            {"home": {"matches": 5, "goals_for_per_match": 2.0}},
        ),
    ]


def build(rows=None):
    return build_feature_value_snapshot(
        examples() if rows is None else rows,
        dataset_id="over25-historical-v1",
        feature_generation_version="team-form-v3",
        source_dataset_sha256="a" * 64,
    )


def test_snapshot_contains_actual_feature_values_and_is_deterministic():
    first = build()
    second = build(list(reversed(examples())))
    assert first == second
    payload = first.as_dict()
    assert payload["example_count"] == 2
    assert payload["examples"][0]["match_id"] == "fixture-a"
    assert payload["examples"][1]["features"]["home"]["goals_for_per_match"] == 1.25
    assert "target_over_2_5" not in payload["examples"][0]
    verify_feature_value_snapshot(first, expected_sha256=first.sha256)


def test_equivalent_timezone_offsets_produce_identical_utc_snapshot():
    utc_row = examples()[0]
    offset_row = examples()[0]
    offset_row.kickoff_utc = datetime(
        2025, 8, 2, 16, tzinfo=timezone(timedelta(hours=1)))
    assert build([utc_row]) == build([offset_row])
    assert build([offset_row]).as_dict()["examples"][0]["kickoff_utc"] == (
        "2025-08-02T15:00:00+00:00"
    )


def test_changed_feature_value_changes_digest():
    original = build()
    changed = examples()
    changed[0].features["home"]["goals_for_per_match"] = 9.75
    revised = build(changed)
    assert original.sha256 != revised.sha256


def test_payload_tampering_is_detected():
    original = build()
    altered = original.payload_json.replace("1.25", "1.75")
    tampered = FeatureValueSnapshot(payload_json=altered, sha256=original.sha256)
    with pytest.raises(ValueError, match="SHA-256 verification failed"):
        verify_feature_value_snapshot(tampered)


def test_expected_digest_mismatch_is_detected():
    snapshot = build()
    with pytest.raises(ValueError, match="expected SHA-256"):
        verify_feature_value_snapshot(snapshot, expected_sha256="b" * 64)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_feature_values_are_rejected(bad):
    rows = examples()
    rows[0].features["bad"] = bad
    with pytest.raises(ValueError, match="non-finite"):
        build(rows)


def test_rejects_naive_kickoff_timestamp():
    rows = examples()
    rows[0].kickoff_utc = datetime(2025, 8, 2, 15)
    with pytest.raises(ValueError, match="timezone-aware"):
        build(rows)


def test_rejects_duplicate_fixture_ids():
    rows = examples()
    rows[1].match_id = rows[0].match_id
    with pytest.raises(ValueError, match="duplicate match_id"):
        build(rows)


def test_rejects_non_json_feature_values():
    rows = examples()
    rows[0].features["unsupported"] = object()
    with pytest.raises(ValueError, match="not JSON-compatible"):
        build(rows)


def test_snapshot_rejects_noncanonical_payload_even_if_digest_matches():
    snapshot = build()
    spaced = snapshot.payload_json.replace('{"dataset_id"', '{ "dataset_id"', 1)
    noncanonical = FeatureValueSnapshot(
        payload_json=spaced, sha256=hashlib.sha256(spaced.encode("utf-8")).hexdigest())
    with pytest.raises(ValueError, match="canonically encoded"):
        verify_feature_value_snapshot(noncanonical)



def _rehash_payload(payload):
    encoded = __import__("json").dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return FeatureValueSnapshot(
        payload_json=encoded,
        sha256=hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
    )


def test_verifier_rejects_missing_payload_metadata_even_with_valid_digest():
    payload = build().as_dict()
    del payload["dataset_id"]
    with pytest.raises(ValueError, match="missing or unexpected fields"):
        verify_feature_value_snapshot(_rehash_payload(payload))


@pytest.mark.parametrize("bad_count", [True, 0, 99, "2"])
def test_verifier_rejects_invalid_example_count(bad_count):
    payload = build().as_dict()
    payload["example_count"] = bad_count
    with pytest.raises(ValueError, match="example_count"):
        verify_feature_value_snapshot(_rehash_payload(payload))


def test_verifier_rejects_duplicate_fixture_ids_even_with_valid_digest():
    payload = build().as_dict()
    payload["examples"][1]["match_id"] = payload["examples"][0]["match_id"]
    with pytest.raises(ValueError, match="duplicate match_id"):
        verify_feature_value_snapshot(_rehash_payload(payload))


def test_verifier_rejects_outcome_labels_in_model_input_snapshot():
    payload = build().as_dict()
    payload["examples"][0]["target_over_2_5"] = True
    with pytest.raises(ValueError, match="missing or unexpected fields"):
        verify_feature_value_snapshot(_rehash_payload(payload))


def test_verifier_rejects_naive_or_non_utc_kickoff():
    payload = build().as_dict()
    payload["examples"][0]["kickoff_utc"] = "2025-08-01T15:00:00"
    with pytest.raises(ValueError, match="timezone-aware"):
        verify_feature_value_snapshot(_rehash_payload(payload))
    payload["examples"][0]["kickoff_utc"] = "2025-08-01T16:00:00+01:00"
    with pytest.raises(ValueError, match="normalized to UTC"):
        verify_feature_value_snapshot(_rehash_payload(payload))


def test_verifier_rejects_empty_or_non_object_features():
    payload = build().as_dict()
    payload["examples"][0]["features"] = []
    with pytest.raises(ValueError, match="non-empty object"):
        verify_feature_value_snapshot(_rehash_payload(payload))


def test_verifier_rejects_examples_out_of_canonical_order():
    payload = build().as_dict()
    payload["examples"].reverse()
    with pytest.raises(ValueError, match="canonical kickoff order"):
        verify_feature_value_snapshot(_rehash_payload(payload))



@pytest.mark.parametrize("forbidden_key", [
    "target_over_2_5", "home_goals", "away_goals", "total_goals",
    "ft_result", "result", "score", "outcome", "label",
])
def test_builder_rejects_nested_outcome_and_label_fields(forbidden_key):
    rows = examples()
    rows[0].features["nested"] = {"deeper": {forbidden_key: 2}}
    with pytest.raises(ValueError, match="forbidden outcome or label"):
        build(rows)


@pytest.mark.parametrize("forbidden_key", [
    "target_over_2_5", "home_goals", "away_goals", "total_goals",
    "ft_result", "result", "score", "outcome", "label",
])
def test_verifier_rejects_nested_outcome_and_label_fields_even_with_valid_digest(forbidden_key):
    payload = build().as_dict()
    payload["examples"][0]["features"]["nested"] = {"deeper": {forbidden_key: 2}}
    with pytest.raises(ValueError, match="forbidden outcome or label"):
        verify_feature_value_snapshot(_rehash_payload(payload))



@pytest.mark.parametrize("forbidden_key", [
    "homeScore", "away-score", "full_time_result", "Final Score",
    "match_result", "targetOver2_5",
])
def test_builder_rejects_normalized_outcome_key_aliases(forbidden_key):
    rows = examples()
    rows[0].features["nested"] = {forbidden_key: 2}
    with pytest.raises(ValueError, match="forbidden outcome or label"):
        build(rows)


@pytest.mark.parametrize("forbidden_key", [
    "homeScore", "away-score", "full_time_result", "Final Score",
    "match_result", "targetOver2_5",
])
def test_verifier_rejects_normalized_outcome_key_aliases(forbidden_key):
    payload = build().as_dict()
    payload["examples"][0]["features"]["nested"] = {forbidden_key: 2}
    with pytest.raises(ValueError, match="forbidden outcome or label"):
        verify_feature_value_snapshot(_rehash_payload(payload))



def test_sport_scoped_snapshot_preserves_scope_and_allows_reused_match_ids():
    rows = [
        Example(
            "same-id", datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
            "league-football", "Home FC", "Away FC", {"form": {"matches": 2}},
            sport_id="football",
        ),
        Example(
            "same-id", datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
            "league-basketball", "Home BC", "Away BC", {"form": {"matches": 4}},
            sport_id="basketball",
        ),
    ]
    snapshot = build(rows)
    payload = snapshot.as_dict()
    assert payload["snapshot_schema"] == "omegaplus-feature-values-v2"
    assert [(row["sport_id"], row["match_id"]) for row in payload["examples"]] == [
        ("basketball", "same-id"), ("football", "same-id")
    ]
    verify_feature_value_snapshot(snapshot, expected_sha256=snapshot.sha256)


def test_sport_scoped_snapshot_rejects_missing_or_unknown_scope():
    rows = examples()
    rows[0].sport_id = "football"
    with pytest.raises(ValueError, match="explicit on every example"):
        build(rows)
    rows = examples()
    rows[0].sport_id = "unknown_sport"
    rows[1].sport_id = "football"
    with pytest.raises(ValueError, match="unknown sport_id"):
        build(rows)


def test_sport_scoped_snapshot_verifier_rejects_duplicate_composite_identity():
    snapshot = build([
        Example(
            "same-id", datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
            "league-1", "Home A", "Away A", {"form": {"matches": 2}},
            sport_id="football",
        ),
        Example(
            "same-id", datetime(2025, 8, 2, 15, tzinfo=timezone.utc),
            "league-1", "Home B", "Away B", {"form": {"matches": 3}},
            sport_id="basketball",
        ),
    ])
    payload = snapshot.as_dict()
    payload["examples"][1]["sport_id"] = payload["examples"][0]["sport_id"]
    with pytest.raises(ValueError, match="duplicate"):
        verify_feature_value_snapshot(_rehash_payload(payload))
