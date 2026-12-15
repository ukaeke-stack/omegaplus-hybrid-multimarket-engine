import copy

import pytest

from omegaplus_engine.labels.training_representativeness import audit_training_dataset_representativeness


def _row(match_id, day, competition, home, away, label):
    return {
        "target_match_id": match_id,
        "target_kickoff_utc": f"2024-08-{day:02d}T15:00:00Z",
        "competition_id": competition,
        "home_team_id": home,
        "away_team_id": away,
        "label": label,
    }


def _dataset():
    return {"dataset_fingerprint": "d" * 64, "splits": {
        "train": [
            _row("a", 5, "league-a", "t1", "t2", 0),
            _row("b", 6, "league-b", "t3", "t4", 1),
            _row("c", 7, "league-a", "t5", "t6", 0),
            _row("d", 8, "league-b", "t7", "t8", 1),
        ],
        "validation": [
            _row("e", 9, "league-a", "t9", "t10", 0),
            _row("f", 10, "league-b", "t11", "t12", 1),
        ],
        "test": [
            _row("g", 11, "league-a", "t13", "t14", 0),
            _row("h", 12, "league-b", "t15", "t16", 1),
        ],
    }}


def _policy():
    return {
        "maximum_top_competition_share": 0.6,
        "maximum_top_team_appearance_share": 0.1,
        "maximum_top_calendar_year_share": 1.0,
        "maximum_competition_distribution_tvd": 0.0,
        "maximum_over_class_rate_gap": 0.0,
    }


def test_balanced_observed_sample_passes_explicit_policy():
    report = audit_training_dataset_representativeness(_dataset(), policy=_policy())
    assert report["passed"] is True
    assert report["population_sampling_bias_assessed"] is False
    assert report["model_training_authorized"] is False


def test_competition_and_team_concentration_are_flagged():
    data = _dataset()
    data["splits"]["train"] = [
        _row("a", 5, "league-a", "same", "same", 0),
        _row("b", 6, "league-a", "same", "same", 1),
        _row("c", 7, "league-a", "same", "same", 0),
        _row("d", 8, "league-b", "same", "same", 1),
    ]
    report = audit_training_dataset_representativeness(data, policy=_policy())
    assert "train:top_competition_share_exceeded" in report["failures"]
    assert "train:top_team_appearance_share_exceeded" in report["failures"]


def test_cross_split_competition_drift_and_class_gap_are_flagged():
    data = _dataset()
    data["splits"]["test"] = [
        _row("g", 11, "league-c", "t13", "t14", 1),
        _row("h", 12, "league-c", "t15", "t16", 1),
    ]
    report = audit_training_dataset_representativeness(data, policy=_policy())
    assert "train_vs_test:competition_distribution_tvd_exceeded" in report["failures"]
    assert "cross_split_over_class_rate_gap_exceeded" in report["failures"]


def test_report_is_deterministic_and_does_not_mutate_dataset():
    data = _dataset()
    before = copy.deepcopy(data)
    first = audit_training_dataset_representativeness(data, policy=_policy())
    second = audit_training_dataset_representativeness(data, policy=_policy())
    assert first["representativeness_report_fingerprint"] == second["representativeness_report_fingerprint"]
    assert data == before


def test_invalid_policy_and_timezone_naive_kickoff_are_rejected():
    data = _dataset()
    with pytest.raises(ValueError):
        audit_training_dataset_representativeness(data, policy={})
    data["splits"]["train"][0]["target_kickoff_utc"] = "2024-08-05T15:00:00"
    with pytest.raises(ValueError):
        audit_training_dataset_representativeness(data, policy=_policy())
