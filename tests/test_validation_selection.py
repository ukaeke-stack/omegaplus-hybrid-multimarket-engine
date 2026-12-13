from datetime import datetime, timezone

import pytest

from omegaplus_engine.evaluation.selection import (
    binary_market_outcome,
    select_validation_candidate,
)
from omegaplus_engine.evaluation.walk_forward import WalkForwardForecast


def forecast(match_id, home, away, probability):
    return WalkForwardForecast(
        match_id=match_id,
        kickoff_utc=datetime(2024, 1, int(match_id), tzinfo=timezone.utc),
        training_rows=100,
        actual_home_goals=home,
        actual_away_goals=away,
        probabilities={"over_2_5": probability},
    )


def test_validation_selection_uses_proper_score_and_identical_fixtures():
    fixtures = [forecast("1", 3, 1, 0.8), forecast("2", 0, 0, 0.2)]
    weaker = [forecast("1", 3, 1, 0.55), forecast("2", 0, 0, 0.45)]
    result = select_validation_candidate(
        {"well_calibrated": fixtures, "weak": weaker},
        probability_key="over_2_5",
        market="over_2_5",
        objective="log_loss",
    )
    assert result["selected_candidate"] == "well_calibrated"
    assert result["selection_scope"] == "validation_only"
    assert result["final_test_evaluated"] is False


def test_candidate_fixture_mismatch_is_rejected():
    a = [forecast("1", 3, 1, 0.8)]
    b = [forecast("2", 0, 0, 0.2)]
    with pytest.raises(ValueError, match="identical validation fixtures"):
        select_validation_candidate(
            {"a": a, "b": b},
            probability_key="over_2_5",
            market="over_2_5",
        )


def test_binary_market_outcomes_are_score_derived():
    row = forecast("1", 2, 1, 0.7)
    assert binary_market_outcome(row, "over_2_5") == 1
    assert binary_market_outcome(row, "btts") == 1
    assert binary_market_outcome(row, "home_win") == 1
