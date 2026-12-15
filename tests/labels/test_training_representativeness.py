from __future__ import annotations

import copy

import pytest

from omegaplus_engine.labels.training_representativeness import audit_dataset_representativeness


def _row(index, competition="league-a", month="2025-08", home=None, away=None, label=1, source="provider-a"):
    return {
        "target_match_id": f"match-{index}",
        "competition_id": competition,
        "season": "2025-26",
        "target_kickoff_utc": f"{month}-15T15:00:00Z",
        "home_team_id": home or f"team-{index * 2}",
        "away_team_id": away or f"team-{index * 2 + 1}",
        "market_labels": {"over_2_5": label, "home_win": index % 2},
        "feature_provenance": {"form": [{"source_id": source}]},
    }


def _dataset():
    rows = [_row(i, competition="league-a" if i < 4 else "league-b", month="2025-08" if i < 4 else "2025-09", label=i % 2, source=f"provider-{i % 4}") for i in range(8)]
    return {
        "dataset_fingerprint": "d" * 64,
        "expected_competition_seasons": [
            {"competition_id": "league-a", "season": "2025-26", "expected_match_count": 4},
            {"competition_id": "league-b", "season": "2025-26", "expected_match_count": 4},
        ],
        "expected_months": ["2025-08", "2025-09"],
        "splits": {"train": rows[:4], "validation": rows[4:6], "test": rows[6:]},
    }


def test_balanced_dataset_passes_and_reports_distribution():
    report = audit_dataset_representativeness(_dataset())
    assert report["passed"] is True
    assert report["row_count"] == 8
    assert report["team_coverage"]["distinct_team_count"] == 16
    assert report["market_label_distributions"]["over_2_5"]["outcome_distribution"] == {"0": 0.5, "1": 0.5}
    assert report["model_training_authorized"] is False


def test_missing_period_undercoverage_and_competition_concentration_are_flagged():
    data = _dataset()
    data["expected_months"].append("2025-10")
    data["expected_competition_seasons"][0]["expected_match_count"] = 20
    report = audit_dataset_representativeness(
        data, minimum_competition_season_coverage=0.8, minimum_month_coverage=0.8
    )
    assert "competition_season_underrepresented:league-a:2025-26" in report["violations"]
    assert "missing_calendar_month:2025-10" in report["violations"]
    assert "calendar_period_coverage_below_threshold" in report["violations"]


def test_market_imbalance_and_source_concentration_are_flagged():
    data = _dataset()
    for row in data["splits"]["train"] + data["splits"]["validation"] + data["splits"]["test"]:
        row["market_labels"]["over_2_5"] = 1
        row["feature_provenance"]["form"][0]["source_id"] = "single-source"
    report = audit_dataset_representativeness(
        data, maximum_binary_label_share=0.75, maximum_source_share=0.75
    )
    assert "binary_market_label_imbalance:over_2_5" in report["violations"]
    assert "feature_source_concentration_above_threshold:single-source" in report["violations"]


def test_input_is_unchanged_and_report_is_deterministic():
    data = _dataset()
    before = copy.deepcopy(data)
    first = audit_dataset_representativeness(data)
    second = audit_dataset_representativeness(data)
    assert first["report_fingerprint"] == second["report_fingerprint"]
    assert data == before


def test_duplicate_targets_and_malformed_rows_are_rejected():
    data = _dataset()
    data["splits"]["validation"][0]["target_match_id"] = data["splits"]["train"][0]["target_match_id"]
    with pytest.raises(ValueError, match="duplicate target_match_id"):
        audit_dataset_representativeness(data)


def test_thresholds_are_validated():
    with pytest.raises(ValueError, match="maximum_source_share"):
        audit_dataset_representativeness(_dataset(), maximum_source_share=1.5)
