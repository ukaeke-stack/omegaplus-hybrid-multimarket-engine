import copy

import pytest

from omegaplus_engine.labels.training_quality import assess_training_dataset_quality
from omegaplus_engine.labels.training_integrity import audit_training_dataset_integrity
from omegaplus_engine.labels.training_readiness import assess_historical_dataset_readiness


def _row(match_id, day, competition, home, away, source):
    return {
        "target_match_id": match_id,
        "target_kickoff_utc": f"2024-08-{day:02d}T15:00:00Z",
        "competition_id": competition,
        "home_team_id": home,
        "away_team_id": away,
        "features": {"form": {"home_goals": float(day), "away_goals": float(day + 1)}},
        "feature_provenance": {"home_team_overall": [{
            "match_id": f"source-{match_id}",
            "available_at_utc": f"2024-08-{day - 1:02d}T12:00:00Z",
            "availability_evidence_ref": "evidence:feature",
            "source_id": source,
            "source_url": "https://example.test/feature",
            "licence_reference": "licence-a",
        }]},
        "label": 1 if day % 2 else 0,
        "label_outcome": "over" if day % 2 else "under",
        "label_provenance": {
            "available_at_utc": f"2024-08-{day:02d}T18:00:00Z",
            "availability_evidence_ref": "evidence:result",
            "source_id": "results-provider",
            "source_url": "https://example.test/result",
            "licence_reference": "licence-b",
            "result_status": "final",
        },
    }


def _dataset():
    return {
        "dataset_fingerprint": "c" * 64,
        "splits": {
            "train": [_row("a", 5, "league-1", "t1", "t2", "provider-a"),
                      _row("b", 6, "league-2", "t3", "t4", "provider-b")],
            "validation": [_row("c", 7, "league-1", "t5", "t6", "provider-a"),
                           _row("d", 8, "league-2", "t7", "t8", "provider-b")],
            "test": [_row("e", 9, "league-1", "t9", "t10", "provider-a"),
                     _row("f", 10, "league-2", "t11", "t12", "provider-b")],
        },
    }


def _reports(data):
    quality = assess_training_dataset_quality(
        data, minimum_examples_per_split=2, minimum_examples_per_class=1,
        maximum_missing_feature_rate=0.0, maximum_exact_duplicate_rate=0.0,
    )
    integrity = audit_training_dataset_integrity(data, maximum_cross_split_duplicate_feature_rate=0.0)
    return quality, integrity


def _policy():
    return {
        "minimum_examples_per_split": 2,
        "minimum_competitions_per_split": 2,
        "minimum_unique_teams_per_split": 4,
        "minimum_calendar_years_per_split": 1,
        "minimum_distinct_feature_sources_per_split": 2,
        "maximum_unknown_competition_rate": 0.0,
        "minimum_feature_provenance_coverage": 1.0,
    }


def test_readiness_passes_explicit_historical_coverage_policy():
    data = _dataset()
    quality, integrity = _reports(data)
    report = assess_historical_dataset_readiness(data, quality_report=quality, integrity_report=integrity, policy=_policy())
    assert report["passed"] is True
    assert report["country_coverage_assessed"] is False
    assert report["source_reliability_assessed"] is False
    assert report["model_training_authorized"] is False


def test_upstream_report_missing_fingerprint_or_failed_is_fail_closed():
    data = _dataset()
    quality, integrity = _reports(data)
    integrity = dict(integrity, dataset_fingerprint="wrong")
    report = assess_historical_dataset_readiness(data, quality_report=quality, integrity_report=integrity, policy=_policy())
    assert report["passed"] is False
    assert "integrity_report_dataset_fingerprint_mismatch" in report["failures"]


def test_coverage_shortfalls_are_reported_per_split():
    data = _dataset()
    quality, integrity = _reports(data)
    policy = dict(_policy(), minimum_competitions_per_split=3, minimum_distinct_feature_sources_per_split=3)
    report = assess_historical_dataset_readiness(data, quality_report=quality, integrity_report=integrity, policy=policy)
    assert "train:competition_count_below_policy" in report["failures"]
    assert "train:distinct_feature_sources_below_policy" in report["failures"]


def test_report_is_deterministic_and_does_not_mutate_inputs():
    data = _dataset()
    quality, integrity = _reports(data)
    before = copy.deepcopy((data, quality, integrity))
    first = assess_historical_dataset_readiness(data, quality_report=quality, integrity_report=integrity, policy=_policy())
    second = assess_historical_dataset_readiness(data, quality_report=quality, integrity_report=integrity, policy=_policy())
    assert first["readiness_report_fingerprint"] == second["readiness_report_fingerprint"]
    assert (data, quality, integrity) == before


@pytest.mark.parametrize("key,value", [("minimum_examples_per_split", 0), ("maximum_unknown_competition_rate", 1.1)])
def test_policy_rejects_invalid_thresholds(key, value):
    data = _dataset()
    quality, integrity = _reports(data)
    policy = dict(_policy(), **{key: value})
    with pytest.raises(ValueError):
        assess_historical_dataset_readiness(data, quality_report=quality, integrity_report=integrity, policy=policy)
