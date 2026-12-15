from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.models.dixon_coles_fit import (
    DixonColesTrainingObservation,
    fit_dixon_coles_rho,
)


CUTOFF = datetime(2025, 1, 1, tzinfo=timezone.utc)


def sample_rows(count=120):
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    # A reproducible low-score-heavy sample; supplied rates are fixed PIT inputs.
    scores = [(0, 0), (1, 0), (0, 1), (1, 1), (2, 1), (1, 2)] * (count // 6)
    scores += [(0, 0)] * (count - len(scores))
    return [
        DixonColesTrainingObservation(
            kickoff_utc=start + timedelta(days=i),
            home_goals=score[0],
            away_goals=score[1],
            home_expected_goals=1.45,
            away_expected_goals=1.10,
        )
        for i, score in enumerate(scores)
    ]


def test_fit_returns_finite_rho_within_feasible_bounds():
    fit = fit_dixon_coles_rho(sample_rows(), fit_cutoff_utc=CUTOFF)
    assert fit.training_rows == 120
    assert fit.rho_lower_bound < fit.rho < fit.rho_upper_bound
    assert fit.log_likelihood < 0
    assert fit.fitted_parameters == ("rho",)
    assert fit.converged


def test_fit_is_deterministic():
    first = fit_dixon_coles_rho(sample_rows(), fit_cutoff_utc=CUTOFF)
    second = fit_dixon_coles_rho(sample_rows(), fit_cutoff_utc=CUTOFF)
    assert first.rho == second.rho
    assert first.log_likelihood == second.log_likelihood


def test_rejects_future_or_cutoff_equal_observations():
    rows = sample_rows()
    rows[0] = DixonColesTrainingObservation(CUTOFF, 0, 0, 1.4, 1.1)
    with pytest.raises(ValueError, match="strictly before"):
        fit_dixon_coles_rho(rows, fit_cutoff_utc=CUTOFF)


def test_rejects_naive_timestamp_and_invalid_rate():
    rows = sample_rows()
    rows[0] = DixonColesTrainingObservation(datetime(2024, 1, 1), 0, 0, 1.4, 1.1)
    with pytest.raises(ValueError, match="timezone-aware"):
        fit_dixon_coles_rho(rows, fit_cutoff_utc=CUTOFF)
    rows = sample_rows()
    rows[0] = DixonColesTrainingObservation(rows[0].kickoff_utc, 0, 0, 0.0, 1.1)
    with pytest.raises(ValueError, match="finite"):
        fit_dixon_coles_rho(rows, fit_cutoff_utc=CUTOFF)


def test_rejects_insufficient_history():
    with pytest.raises(ValueError, match="at least 100"):
        fit_dixon_coles_rho(sample_rows(12), fit_cutoff_utc=CUTOFF)


def test_rho_bounds_keep_all_tau_factors_nonnegative():
    fit = fit_dixon_coles_rho(sample_rows(), fit_cutoff_utc=CUTOFF)
    assert fit.rho_lower_bound >= -1 / 1.10
    assert fit.rho_upper_bound <= 1 / (1.45 * 1.10)
