"""Train-only maximum-likelihood estimation for the Dixon-Coles rho parameter.

Expected-goals rates must be generated strictly before each fixture kickoff
(for example, by rolling-origin predictions). This module estimates only rho;
it does not make in-sample rate estimates leakage-safe on its own.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Iterable


@dataclass(frozen=True, slots=True)
class DixonColesTrainingExample:
    match_id: str
    kickoff_utc: datetime
    result_available_at_utc: datetime
    home_goals: int
    away_goals: int
    home_expected_goals: float
    away_expected_goals: float


@dataclass(frozen=True, slots=True)
class DixonColesRhoFit:
    rho: float
    fit_cutoff_utc: datetime
    training_rows: int
    log_likelihood_adjustment: float
    feasible_rho_lower: float
    feasible_rho_upper: float
    optimizer_iterations: int
    method: str = "bounded_golden_section_conditional_mle"


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _rate(value: float, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be finite and in (0, 100]")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be finite and in (0, 100]") from exc
    if not math.isfinite(result) or not 0.0 < result <= 100.0:
        raise ValueError(f"{name} must be finite and in (0, 100]")
    return result


def _tau(home_rate: float, away_rate: float, home_goals: int, away_goals: int, rho: float) -> float:
    if home_goals == 0 and away_goals == 0:
        return 1.0 - home_rate * away_rate * rho
    if home_goals == 0 and away_goals == 1:
        return 1.0 + home_rate * rho
    if home_goals == 1 and away_goals == 0:
        return 1.0 + away_rate * rho
    if home_goals == 1 and away_goals == 1:
        return 1.0 - rho
    return 1.0


def _objective(rows: tuple[DixonColesTrainingExample, ...], rho: float) -> float:
    total = 0.0
    for row in rows:
        adjustment = _tau(
            row.home_expected_goals,
            row.away_expected_goals,
            row.home_goals,
            row.away_goals,
            rho,
        )
        if adjustment <= 0.0 or not math.isfinite(adjustment):
            return float("-inf")
        total += math.log(adjustment)
    return total


def fit_dixon_coles_rho(
    examples: Iterable[DixonColesTrainingExample],
    *,
    fit_cutoff_utc: datetime,
    tolerance: float = 1e-10,
    max_iterations: int = 500,
) -> DixonColesRhoFit:
    """Estimate rho using examples whose outcomes were available before cutoff.

    The independent-Poisson likelihood terms do not depend on rho, so the
    conditional log-likelihood contribution is the sum of log(tau). Inputs
    must contain pre-kickoff expected-goals rates produced without using the
    target fixture's result. All supplied rows must be strictly eligible;
    ineligible rows are rejected rather than silently dropped.
    """
    cutoff = _utc(fit_cutoff_utc, "fit_cutoff_utc")
    if isinstance(tolerance, bool):
        raise ValueError("tolerance must be finite and positive")
    try:
        tolerance_value = float(tolerance)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("tolerance must be finite and positive") from exc
    if not math.isfinite(tolerance_value) or tolerance_value <= 0:
        raise ValueError("tolerance must be finite and positive")
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or max_iterations < 1:
        raise ValueError("max_iterations must be a positive integer")

    rows = tuple(examples)
    if not rows:
        raise ValueError("at least one training example is required")
    seen: set[str] = set()
    normalized: list[DixonColesTrainingExample] = []
    for index, row in enumerate(rows):
        if not isinstance(row, DixonColesTrainingExample):
            raise ValueError(f"examples[{index}] must be a DixonColesTrainingExample")
        if not row.match_id or row.match_id in seen:
            raise ValueError("match_id values must be unique and non-empty")
        seen.add(row.match_id)
        kickoff = _utc(row.kickoff_utc, f"examples[{index}].kickoff_utc")
        available = _utc(row.result_available_at_utc, f"examples[{index}].result_available_at_utc")
        if available < kickoff:
            raise ValueError(f"example {row.match_id} result availability cannot precede kickoff")
        if kickoff >= cutoff or available >= cutoff:
            raise ValueError(f"example {row.match_id} is not strictly available before fit cutoff")
        for name, goals in (("home_goals", row.home_goals), ("away_goals", row.away_goals)):
            if isinstance(goals, bool) or not isinstance(goals, int) or goals < 0:
                raise ValueError(f"examples[{index}].{name} must be a non-negative integer")
        normalized.append(DixonColesTrainingExample(
            match_id=row.match_id,
            kickoff_utc=kickoff,
            result_available_at_utc=available,
            home_goals=row.home_goals,
            away_goals=row.away_goals,
            home_expected_goals=_rate(row.home_expected_goals, f"examples[{index}].home_expected_goals"),
            away_expected_goals=_rate(row.away_expected_goals, f"examples[{index}].away_expected_goals"),
        ))

    training = tuple(normalized)
    low_score_rows = sum(
        (row.home_goals, row.away_goals) in {(0, 0), (0, 1), (1, 0), (1, 1)}
        for row in training
    )
    if low_score_rows == 0:
        raise ValueError("rho is not identifiable without low-score observations")

    lower = max(
        max(-1.0 / row.home_expected_goals, -1.0 / row.away_expected_goals)
        for row in training
    )
    upper = min(
        min(1.0, 1.0 / (row.home_expected_goals * row.away_expected_goals))
        for row in training
    )
    if not lower < upper:
        raise ValueError("training rates do not admit a feasible Dixon-Coles rho interval")

    # Keep tau strictly positive, avoiding undefined log-likelihood at boundaries.
    margin = max((upper - lower) * 1e-12, 1e-14)
    left, right = lower + margin, upper - margin
    if not left < right:
        raise ValueError("feasible Dixon-Coles rho interval is numerically too narrow")

    ratio = (math.sqrt(5.0) - 1.0) / 2.0
    x1 = right - ratio * (right - left)
    x2 = left + ratio * (right - left)
    f1, f2 = _objective(training, x1), _objective(training, x2)
    iterations = 0
    for iterations in range(1, max_iterations + 1):
        if right - left <= tolerance_value:
            break
        if f1 < f2:
            left, x1, f1 = x1, x2, f2
            x2 = left + ratio * (right - left)
            f2 = _objective(training, x2)
        else:
            right, x2, f2 = x2, x1, f1
            x1 = right - ratio * (right - left)
            f1 = _objective(training, x1)

    if right - left > tolerance_value:
        raise ArithmeticError("rho optimizer did not converge within max_iterations")

    rho = (left + right) / 2.0
    score = _objective(training, rho)
    if not math.isfinite(score):
        raise ArithmeticError("rho optimizer did not find a finite likelihood")
    return DixonColesRhoFit(
        rho=rho,
        fit_cutoff_utc=cutoff,
        training_rows=len(training),
        log_likelihood_adjustment=score,
        feasible_rho_lower=lower,
        feasible_rho_upper=upper,
        optimizer_iterations=iterations,
    )
