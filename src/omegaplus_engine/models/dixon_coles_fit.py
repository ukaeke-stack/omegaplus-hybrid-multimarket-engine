"""Train-only estimation of the Dixon-Coles low-score correlation parameter.

Expected-goals rates must be generated point-in-time by an upstream process.
This module estimates rho only; it does not fit team attack/defence strengths.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Iterable

from omegaplus_engine.models.poisson import poisson_pmf


@dataclass(frozen=True, slots=True)
class DixonColesTrainingObservation:
    kickoff_utc: datetime
    home_goals: int
    away_goals: int
    home_expected_goals: float
    away_expected_goals: float


@dataclass(frozen=True, slots=True)
class DixonColesRhoFit:
    rho: float
    log_likelihood: float
    training_rows: int
    fit_cutoff_utc: datetime
    rho_lower_bound: float
    rho_upper_bound: float
    iterations: int
    converged: bool
    method: str = "bounded_golden_section_maximum_likelihood"
    fitted_parameters: tuple[str, ...] = ("rho",)
    training_status: str = "rho_parameter_fitted_rates_supplied_externally"


def _validate_observation(row: DixonColesTrainingObservation) -> None:
    if not isinstance(row, DixonColesTrainingObservation):
        raise ValueError("observations must be DixonColesTrainingObservation instances")
    if row.kickoff_utc.tzinfo is None or row.kickoff_utc.utcoffset() is None:
        raise ValueError("every kickoff_utc must be timezone-aware")
    for value, name in ((row.home_goals, "home_goals"), (row.away_goals, "away_goals")):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    for value, name in (
        (row.home_expected_goals, "home_expected_goals"),
        (row.away_expected_goals, "away_expected_goals"),
    ):
        if isinstance(value, bool):
            raise ValueError(f"{name} must be finite and in (0, 100]")
        try:
            rate = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{name} must be finite and in (0, 100]") from exc
        if not math.isfinite(rate) or not 0 < rate <= 100:
            raise ValueError(f"{name} must be finite and in (0, 100]")


def _rho_bounds(rows: list[DixonColesTrainingObservation]) -> tuple[float, float]:
    lower, upper = -math.inf, math.inf
    for row in rows:
        home, away = row.home_expected_goals, row.away_expected_goals
        lower = max(lower, -1.0 / home, -1.0 / away)
        upper = min(upper, 1.0, 1.0 / (home * away))
    if not lower < upper:
        raise ValueError("training rates imply an empty feasible rho interval")
    return lower, upper


def _log_likelihood(rows: list[DixonColesTrainingObservation], rho: float) -> float:
    total = 0.0
    for row in rows:
        home, away = row.home_expected_goals, row.away_expected_goals
        h, a = row.home_goals, row.away_goals
        tau = 1.0
        if (h, a) == (0, 0):
            tau = 1.0 - home * away * rho
        elif (h, a) == (0, 1):
            tau = 1.0 + home * rho
        elif (h, a) == (1, 0):
            tau = 1.0 + away * rho
        elif (h, a) == (1, 1):
            tau = 1.0 - rho
        if tau <= 0:
            return -math.inf
        probability = poisson_pmf(home, h) * poisson_pmf(away, a) * tau
        if probability <= 0 or not math.isfinite(probability):
            return -math.inf
        total += math.log(probability)
    return total


def fit_dixon_coles_rho(
    observations: Iterable[DixonColesTrainingObservation],
    *,
    fit_cutoff_utc: datetime,
    minimum_rows: int = 100,
    tolerance: float = 1e-8,
    max_iterations: int = 256,
) -> DixonColesRhoFit:
    """Estimate rho by maximizing train-only likelihood for supplied PIT rates.

    All observations must precede fit_cutoff_utc. Rows are rejected, not silently
    filtered, when their kickoff is at or after the cutoff. The caller is
    responsible for generating each expected-goals rate without future leakage.
    """
    if fit_cutoff_utc.tzinfo is None or fit_cutoff_utc.utcoffset() is None:
        raise ValueError("fit_cutoff_utc must be timezone-aware")
    if isinstance(minimum_rows, bool) or not isinstance(minimum_rows, int) or minimum_rows < 2:
        raise ValueError("minimum_rows must be an integer >= 2")
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or max_iterations < 1:
        raise ValueError("max_iterations must be a positive integer")
    if isinstance(tolerance, bool) or not math.isfinite(float(tolerance)) or tolerance <= 0:
        raise ValueError("tolerance must be finite and positive")

    cutoff = fit_cutoff_utc.astimezone(timezone.utc)
    rows = list(observations)
    if len(rows) < minimum_rows:
        raise ValueError(f"at least {minimum_rows} training observations are required")
    for row in rows:
        _validate_observation(row)
        if row.kickoff_utc.astimezone(timezone.utc) >= cutoff:
            raise ValueError("training observation is not strictly before fit cutoff")

    lower, upper = _rho_bounds(rows)
    # Keep the search strictly inside the feasible interval so log(0) is impossible.
    span = upper - lower
    left, right = lower + span * 1e-10, upper - span * 1e-10
    ratio = (math.sqrt(5.0) - 1.0) / 2.0
    x1, x2 = right - ratio * (right - left), left + ratio * (right - left)
    f1, f2 = _log_likelihood(rows, x1), _log_likelihood(rows, x2)
    iterations = 0
    while iterations < max_iterations and right - left > tolerance:
        if f1 < f2:
            left, x1, f1 = x1, x2, f2
            x2 = left + ratio * (right - left)
            f2 = _log_likelihood(rows, x2)
        else:
            right, x2, f2 = x2, x1, f1
            x1 = right - ratio * (right - left)
            f1 = _log_likelihood(rows, x1)
        iterations += 1
    rho = (left + right) / 2.0
    likelihood = _log_likelihood(rows, rho)
    if not math.isfinite(likelihood):
        raise ArithmeticError("rho optimization produced a non-finite likelihood")
    return DixonColesRhoFit(
        rho=rho,
        log_likelihood=likelihood,
        training_rows=len(rows),
        fit_cutoff_utc=cutoff,
        rho_lower_bound=lower,
        rho_upper_bound=upper,
        iterations=iterations,
        converged=(right - left <= tolerance),
    )
