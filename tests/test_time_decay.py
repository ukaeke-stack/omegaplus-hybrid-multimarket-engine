from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.time_decay import fit_time_weighted_expected_goals_model

UTC = timezone.utc
CUTOFF = datetime(2025, 8, 1, tzinfo=UTC)


def row(mid, days_old, home, away, hg, ag, retrieved=None):
    kickoff = CUTOFF - timedelta(days=days_old)
    return MatchRecord(
        mid, kickoff, "League", home, away, hg, ag, "test",
        retrieved or kickoff + timedelta(hours=2),
    )


def test_recent_results_receive_more_weight_than_old_results():
    history = [
        row("old", 365, "A", "B", 0, 0),
        row("recent", 1, "A", "B", 4, 2),
        row("support-1", 2, "C", "D", 2, 1),
        row("support-2", 3, "D", "C", 1, 2),
    ]
    model = fit_time_weighted_expected_goals_model(
        history, fit_cutoff_utc=CUTOFF, half_life_days=30
    )
    old_weight = 2 ** (-365 / 30)
    recent_weight = 2 ** (-1 / 30)
    assert recent_weight > old_weight
    assert model.team_home[("league", "a")].effective_matches == pytest.approx(
        old_weight + recent_weight
    )
    assert model.effective_sample_size < model.training_rows


def test_half_life_definition_is_exact_and_deterministic():
    history = [
        row("one", 0, "A", "B", 2, 1),
        row("two", 180, "B", "A", 1, 2),
        row("three", 360, "A", "C", 3, 0),
        row("four", 540, "C", "B", 1, 1),
    ]
    first = fit_time_weighted_expected_goals_model(
        history, fit_cutoff_utc=CUTOFF, half_life_days=180
    )
    second = fit_time_weighted_expected_goals_model(
        history, fit_cutoff_utc=CUTOFF, half_life_days=180
    )
    assert first == second
    assert first.team_home[("league", "b")].effective_matches == pytest.approx(0.5)


def test_late_available_result_is_excluded():
    history = [
        row("one", 10, "A", "B", 2, 1),
        row("two", 20, "B", "A", 1, 2),
        row("late", 1, "A", "C", 5, 0, retrieved=CUTOFF + timedelta(seconds=1)),
    ]
    model = fit_time_weighted_expected_goals_model(history, fit_cutoff_utc=CUTOFF)
    assert model.training_rows == 2
    assert ("league", "a") in model.team_home
    assert ("league", "a") not in {
        key for key in model.team_home if key == ("league", "a") and model.team_home[key].goals_for == 5
    }


def test_prediction_returns_effective_sample_size_and_positive_rates():
    history = [
        row("1", 1, "A", "B", 2, 1),
        row("2", 2, "B", "A", 0, 2),
        row("3", 3, "A", "C", 3, 0),
        row("4", 4, "C", "B", 1, 2),
    ]
    model = fit_time_weighted_expected_goals_model(history, fit_cutoff_utc=CUTOFF)
    prediction = model.predict(home_team="A", away_team="B", competition="League")
    assert prediction["home_expected_goals"] > 0
    assert prediction["away_expected_goals"] > 0
    assert prediction["effective_sample_size"] > 0
    assert prediction["method"] == "time_decayed_venue_split_poisson_rates"


@pytest.mark.parametrize("half_life", [0, -1, float("nan"), float("inf"), True, "bad"])
def test_invalid_half_life_is_rejected(half_life):
    history = [
        row("1", 1, "A", "B", 2, 1),
        row("2", 2, "B", "A", 0, 2),
    ]
    with pytest.raises(ValueError, match="half_life_days"):
        fit_time_weighted_expected_goals_model(
            history, fit_cutoff_utc=CUTOFF, half_life_days=half_life
        )
