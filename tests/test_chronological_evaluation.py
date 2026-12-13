from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.evaluation.chronological import chronological_partitions
from omegaplus_engine.evaluation.model_predictors import make_model_predictor
from omegaplus_engine.evaluation.walk_forward import generate_walk_forward_forecasts


BASE = datetime(2024, 1, 1, tzinfo=timezone.utc)


def record(i, day, home_goals=2, away_goals=1):
    kickoff = BASE + timedelta(days=day)
    return MatchRecord(
        match_id=f"m{i}", kickoff_utc=kickoff, competition="League",
        home_team="Home", away_team="Away", home_goals=home_goals,
        away_goals=away_goals, source="fixture-test",
        retrieved_at_utc=kickoff + timedelta(hours=1),
    )


def test_chronological_partitions_are_ordered_disjoint_and_complete():
    rows = [record(3, 3), record(0, 0), record(2, 2), record(1, 1)]
    parts = chronological_partitions(
        rows,
        training_end_utc=BASE + timedelta(days=1),
        validation_end_utc=BASE + timedelta(days=3),
    )
    assert [r.match_id for r in parts.training] == ["m0"]
    assert [r.match_id for r in parts.validation] == ["m1", "m2"]
    assert [r.match_id for r in parts.test] == ["m3"]


def test_empty_periods_and_bad_boundaries_fail_closed():
    with pytest.raises(ValueError, match="non-empty"):
        chronological_partitions(
            [record(0, 0), record(1, 1)],
            training_end_utc=BASE + timedelta(days=1),
            validation_end_utc=BASE + timedelta(days=2),
        )
    with pytest.raises(ValueError, match="later"):
        chronological_partitions(
            [record(0, 0), record(1, 1), record(2, 2)],
            training_end_utc=BASE + timedelta(days=2),
            validation_end_utc=BASE + timedelta(days=1),
        )


def test_statistical_model_adapters_generate_market_probabilities():
    history = [record(i, i) for i in range(1, 5)]
    targets = [record(10, 5)]
    for name in ("poisson", "dixon_coles", "hybrid"):
        predictor = make_model_predictor(name, rho=-0.05, dixon_coles_weight=0.4)
        forecasts = generate_walk_forward_forecasts(history, targets, predictor=predictor)
        probs = forecasts[0].probabilities
        assert 0 <= probs["home_win"] <= 1
        assert 0 <= probs["over_2_5"] <= 1
        assert abs(probs["home_win"] + probs["draw"] + probs["away_win"] - 1) < 1e-6
        assert probs["_training_rows"] == 4
