from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.models.dixon_coles_training import (
    DixonColesTrainingExample,
    fit_dixon_coles_rho,
)


def _examples():
    base = datetime(2023, 1, 1, tzinfo=timezone.utc)
    scores = [(0, 0), (1, 1), (0, 1), (1, 0), (2, 1), (1, 2)] * 8
    return [
        DixonColesTrainingExample(
            match_id=f"m-{i}",
            kickoff_utc=base + timedelta(days=i),
            result_available_at_utc=base + timedelta(days=i, hours=3),
            home_goals=score[0],
            away_goals=score[1],
            home_expected_goals=1.45 + (i % 3) * 0.05,
            away_expected_goals=1.10 + (i % 2) * 0.05,
        )
        for i, score in enumerate(scores)
    ]


def test_rho_fit_is_finite_and_respects_feasible_interval():
    rows = _examples()
    cutoff = datetime(2024, 1, 1, tzinfo=timezone.utc)
    fit = fit_dixon_coles_rho(rows, fit_cutoff_utc=cutoff)
    assert fit.training_rows == len(rows)
    assert fit.feasible_rho_lower < fit.rho < fit.feasible_rho_upper
    assert float('-inf') < fit.log_likelihood_adjustment < float('inf')
    assert fit.optimizer_iterations > 0


def test_rho_fit_rejects_result_not_available_before_cutoff():
    rows = _examples()
    original = rows[0]
    rows[0] = DixonColesTrainingExample(
        match_id=original.match_id,
        kickoff_utc=original.kickoff_utc,
        result_available_at_utc=datetime(2025, 1, 1, tzinfo=timezone.utc),
        home_goals=original.home_goals,
        away_goals=original.away_goals,
        home_expected_goals=original.home_expected_goals,
        away_expected_goals=original.away_expected_goals,
    )
    with pytest.raises(ValueError, match="strictly available"):
        fit_dixon_coles_rho(
            rows,
            fit_cutoff_utc=datetime(2024, 1, 1, tzinfo=timezone.utc),
        )


def test_rho_fit_rejects_duplicate_match_ids():
    rows = _examples()
    rows[1] = rows[0]
    with pytest.raises(ValueError, match="unique"):
        fit_dixon_coles_rho(
            rows,
            fit_cutoff_utc=datetime(2024, 1, 1, tzinfo=timezone.utc),
        )
