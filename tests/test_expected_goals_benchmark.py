import pytest

from datetime import datetime, timedelta, timezone

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.validation.expected_goals_benchmark import benchmark_expected_goals_models

UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)


def synthetic_history(count=48):
    teams = ["A", "B", "C", "D"]
    rows = []
    for index in range(count):
        kickoff = START + timedelta(days=index)
        home = teams[index % 4]
        away = teams[(index + 1) % 4]
        rows.append(MatchRecord(
            f"m{index}", kickoff, "League", home, away,
            2 if home in {"A", "B"} else 1,
            1 if away in {"A", "B"} else 0,
            "synthetic-benchmark-test", kickoff + timedelta(hours=3), kickoff + timedelta(hours=3),
            (f"evidence-{index}",),
        ))
    return rows


def test_rolling_origin_benchmark_scores_only_future_fixtures():
    history = synthetic_history()
    result = benchmark_expected_goals_models(
        history,
        competition="League",
        fold_cutoffs_utc=[
            START + timedelta(days=24),
            START + timedelta(days=36),
        ],
        decayed_half_life_days=180.0,
        decayed_prior_strength=8.0,
    )
    assert result["fold_count"] == 2
    assert [fold["training_rows"] for fold in result["folds"]] == [24, 36]
    assert [fold["test_rows"] for fold in result["folds"]] == [11, 11]
    assert result["input_quality"] == {
        "input_rows": 48,
        "competition_rows": 48,
        "non_competition_rows_ignored": 0,
        "duplicate_competition_match_ids": 0,
    }
    assert [fold["data_quality"]["test_scoring_coverage"] for fold in result["folds"]] == [1.0, 1.0]
    assert [fold["data_quality"]["training_rows_excluded_result_unavailable_at_cutoff"] for fold in result["folds"]] == [0, 0]
    assert set(result["overall"]) == {
        "model_11_attack_defence",
        "venue_split_shrinkage",
        "time_decayed_venue_split",
        "competition_average",
    }
    for metrics in result["overall"].values():
        assert metrics["sample_size"] == 22
        assert metrics["home_goals"]["mae"] >= 0
        assert metrics["away_goals"]["rmse"] >= 0
        assert 0 <= metrics["over_2_5"]["brier_score"] <= 1
        assert metrics["over_2_5"]["log_loss"] >= 0
    assert result["protocol"]["promotion_authorized"] is False
    assert set(result["paired_comparisons"]) == {
        "venue_split_shrinkage", "time_decayed_venue_split", "competition_average"
    }
    for comparison in result["paired_comparisons"].values():
        assert comparison["goals_mae"]["paired_fixture_count"] == 22
        assert len(comparison["goals_mae"]["bootstrap_95_percent_interval"]) == 2
        assert comparison["over_2_5_brier"]["interpretation"].startswith("negative favours")


def test_benchmark_rejects_missing_or_non_chronological_folds():
    history = synthetic_history()
    try:
        benchmark_expected_goals_models(
            history, competition="League", fold_cutoffs_utc=[],
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
        )
    except ValueError as error:
        assert "non-empty" in str(error)
    else:
        raise AssertionError("empty folds should be rejected")
    try:
        benchmark_expected_goals_models(
            history, competition="League",
            fold_cutoffs_utc=[START + timedelta(days=30), START + timedelta(days=20)],
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
        )
    except ValueError as error:
        assert "ascending" in str(error)
    else:
        raise AssertionError("unordered folds should be rejected")



def test_benchmark_rejects_naive_match_timestamps_and_invalid_decay_parameters():
    history = synthetic_history()
    naive = history[0]
    history[0] = MatchRecord(
        naive.match_id, naive.kickoff_utc.replace(tzinfo=None), naive.competition,
        naive.home_team, naive.away_team, naive.home_goals, naive.away_goals,
        naive.source, naive.retrieved_at_utc, naive.result_available_at_utc,
        naive.result_availability_evidence_ids,
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        benchmark_expected_goals_models(
            history, competition="League",
            fold_cutoffs_utc=[START + timedelta(days=24)],
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
        )
    with pytest.raises(ValueError, match="decayed_half_life_days"):
        benchmark_expected_goals_models(
            synthetic_history(), competition="League",
            fold_cutoffs_utc=[START + timedelta(days=24)],
            decayed_half_life_days=0.0, decayed_prior_strength=8.0,
        )



def test_benchmark_reports_late_result_exclusions_and_rejects_duplicate_match_ids():
    history = synthetic_history()
    row = history[2]
    history[2] = MatchRecord(
        row.match_id, row.kickoff_utc, row.competition, row.home_team, row.away_team,
        row.home_goals, row.away_goals, row.source, START + timedelta(days=30), START + timedelta(days=30),
        row.result_availability_evidence_ids,
    )
    result = benchmark_expected_goals_models(
        history, competition="League",
        fold_cutoffs_utc=[START + timedelta(days=24)],
        decayed_half_life_days=180.0, decayed_prior_strength=8.0,
    )
    quality = result["folds"][0]["data_quality"]
    assert quality["training_rows_excluded_result_unavailable_at_cutoff"] == 1
    assert quality["training_candidates_before_result_availability_filter"] == 24
    assert quality["test_scoring_coverage"] == 1.0

    duplicate = history + [history[0]]
    with pytest.raises(ValueError, match="duplicate match_id"):
        benchmark_expected_goals_models(
            duplicate, competition="League",
            fold_cutoffs_utc=[START + timedelta(days=24)],
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
        )



def test_benchmark_uses_availability_not_dataset_retrieval_time():
    history = synthetic_history()
    history = [
        MatchRecord(
            row.match_id, row.kickoff_utc, row.competition, row.home_team,
            row.away_team, row.home_goals, row.away_goals, row.source,
            START + timedelta(days=90), row.result_available_at_utc,
            row.result_availability_evidence_ids,
        )
        for row in history
    ]
    result = benchmark_expected_goals_models(
        history, competition="League",
        fold_cutoffs_utc=[START + timedelta(days=24)],
        decayed_half_life_days=180.0, decayed_prior_strength=8.0,
    )
    assert result["folds"][0]["training_rows"] == 24
    assert result["folds"][0]["data_quality"]["training_rows_missing_result_availability_evidence"] == 0


def test_benchmark_counts_missing_availability_and_excludes_unknown_rows():
    history = synthetic_history()
    history = [
        MatchRecord(
            row.match_id, row.kickoff_utc, row.competition, row.home_team,
            row.away_team, row.home_goals, row.away_goals, row.source,
            row.retrieved_at_utc, None if index < 4 else row.result_available_at_utc,
            () if index < 4 else row.result_availability_evidence_ids,
        )
        for index, row in enumerate(history)
    ]
    result = benchmark_expected_goals_models(
        history, competition="League",
        fold_cutoffs_utc=[START + timedelta(days=24)],
        decayed_half_life_days=180.0, decayed_prior_strength=8.0,
    )
    quality = result["folds"][0]["data_quality"]
    assert quality["training_rows_missing_result_availability_evidence"] == 4
    assert result["folds"][0]["training_rows"] == 20


def test_benchmark_rejects_unsubstantiated_result_availability_timestamp():
    history = synthetic_history()
    row = history[0]
    history[0] = MatchRecord(
        row.match_id, row.kickoff_utc, row.competition, row.home_team,
        row.away_team, row.home_goals, row.away_goals, row.source,
        row.retrieved_at_utc, row.result_available_at_utc, (),
    )
    with pytest.raises(ValueError, match="require adjudicated evidence identifiers"):
        benchmark_expected_goals_models(
            history, competition="League",
            fold_cutoffs_utc=[START + timedelta(days=24)],
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
        )
