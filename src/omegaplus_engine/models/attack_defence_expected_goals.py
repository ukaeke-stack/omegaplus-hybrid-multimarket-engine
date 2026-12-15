"""Regularized team attack/defence Poisson expected-goals rate model.

This is a distinct rate estimator from the existing venue-split shrinkage
baseline. It fits shared team attack/defence effects by penalized Poisson
likelihood and is research-only until chronological benchmarking is complete.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord


@dataclass(frozen=True, slots=True)
class AttackDefenceExpectedGoalsModel:
    fit_cutoff_utc: datetime
    competition: str
    intercept: float
    home_advantage: float
    attack: dict[str, float]
    defence: dict[str, float]
    training_rows: int
    regularization: float
    iterations: int
    converged: bool

    def predict(self, *, home_team: str, away_team: str) -> dict:
        home, away = _key(home_team), _key(away_team)
        if not home or not away or home == away:
            raise ValueError("home_team and away_team must be distinct non-empty names")
        eta_home = self.intercept + self.home_advantage + self.attack.get(home, 0.0) - self.defence.get(away, 0.0)
        eta_away = self.intercept + self.attack.get(away, 0.0) - self.defence.get(home, 0.0)
        if not -8.0 <= eta_home <= math.log(50.0) or not -8.0 <= eta_away <= math.log(50.0):
            raise ArithmeticError("prediction rate is outside the validated numerical range")
        home_rate, away_rate = math.exp(eta_home), math.exp(eta_away)
        return {
            "home_expected_goals": home_rate,
            "away_expected_goals": away_rate,
            "fit_cutoff_utc": self.fit_cutoff_utc.isoformat().replace("+00:00", "Z"),
            "training_rows": self.training_rows,
            "method": "regularized_team_attack_defence_poisson",
        }


def _key(value: str) -> str:
    return value.strip().casefold()


def _objective_gradient(rows, teams, params, regularization):
    count = len(teams)
    intercept, home_advantage = params[0], params[1]
    attack = params[2:2 + count]
    defence = params[2 + count:]
    gradient = [0.0] * len(params)
    loss = 0.0
    team_index = {team: i for i, team in enumerate(teams)}
    n = len(rows)
    for row in rows:
        h, a = team_index[_key(row.home_team)], team_index[_key(row.away_team)]
        eta_h = intercept + home_advantage + attack[h] - defence[a]
        eta_a = intercept + attack[a] - defence[h]
        # Bounded predictors keep malformed/extreme samples numerically safe.
        if not -8.0 <= eta_h <= math.log(50.0) or not -8.0 <= eta_a <= math.log(50.0):
            return math.inf, [math.nan] * len(params)
        rate_h, rate_a = math.exp(eta_h), math.exp(eta_a)
        loss += (rate_h - row.home_goals * eta_h + math.lgamma(row.home_goals + 1)
                 + rate_a - row.away_goals * eta_a + math.lgamma(row.away_goals + 1)) / n
        error_h, error_a = (rate_h - row.home_goals) / n, (rate_a - row.away_goals) / n
        gradient[0] += error_h + error_a
        gradient[1] += error_h
        gradient[2 + h] += error_h
        gradient[2 + a] += error_a
        gradient[2 + count + a] -= error_h
        gradient[2 + count + h] -= error_a
    for i in range(2, len(params)):
        loss += 0.5 * regularization * params[i] ** 2
        gradient[i] += regularization * params[i]
    return loss, gradient


def fit_attack_defence_expected_goals_model(
    history: Iterable[MatchRecord],
    *,
    fit_cutoff_utc: datetime,
    competition: str,
    regularization: float = 0.05,
    max_iterations: int = 5000,
    tolerance: float = 1e-7,
) -> AttackDefenceExpectedGoalsModel:
    """Fit one competition using only results both played and available pre-cutoff."""
    if not isinstance(fit_cutoff_utc, datetime) or fit_cutoff_utc.tzinfo is None or fit_cutoff_utc.utcoffset() is None:
        raise ValueError("fit_cutoff_utc must be timezone-aware")
    comp = _key(competition)
    if not comp:
        raise ValueError("competition must be non-empty")
    for name, value, minimum in (("regularization", regularization, 1e-8), ("tolerance", tolerance, 1e-12)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < minimum:
            raise ValueError(f"{name} must be finite and >= {minimum}")
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or max_iterations < 1:
        raise ValueError("max_iterations must be a positive integer")
    cutoff = fit_cutoff_utc.astimezone(timezone.utc)
    rows = []
    for row in history:
        if not isinstance(row, MatchRecord):
            raise ValueError("history must contain MatchRecord values")
        if row.kickoff_utc.tzinfo is None or row.retrieved_at_utc.tzinfo is None:
            raise ValueError("historical timestamps must be timezone-aware")
        availability = row.result_available_at_utc
        if availability is not None and (availability.tzinfo is None or availability.utcoffset() is None):
            raise ValueError("result_available_at_utc must be timezone-aware when supplied")
        if (_key(row.competition) == comp
                and row.kickoff_utc.astimezone(timezone.utc) < cutoff
                and availability is not None
                and availability.astimezone(timezone.utc) < cutoff):
            rows.append(row)
    if len(rows) < 20:
        raise ValueError("at least 20 competition matches with evidenced pre-cutoff result availability are required")
    teams = sorted({_key(row.home_team) for row in rows} | {_key(row.away_team) for row in rows})
    if len(teams) < 4:
        raise ValueError("at least four distinct teams are required for identifiable team effects")
    if any(row.home_goals < 0 or row.away_goals < 0 for row in rows):
        raise ValueError("goal counts cannot be negative")
    mean_goals = sum(row.home_goals + row.away_goals for row in rows) / (2 * len(rows))
    if mean_goals <= 0:
        raise ValueError("training data must contain goals")
    params = [math.log(mean_goals), 0.1] + [0.0] * (2 * len(teams))
    loss, gradient = _objective_gradient(rows, teams, params, float(regularization))
    converged = False
    iterations = 0
    for iterations in range(1, max_iterations + 1):
        norm_sq = sum(value * value for value in gradient)
        if math.sqrt(norm_sq) <= tolerance:
            converged = True
            break
        step = min(1.0, 1.0 / math.sqrt(norm_sq))
        accepted = False
        for _ in range(40):
            candidate = [value - step * grad for value, grad in zip(params, gradient)]
            next_loss, next_gradient = _objective_gradient(rows, teams, candidate, float(regularization))
            if math.isfinite(next_loss) and next_loss <= loss - 1e-4 * step * norm_sq:
                params, loss, gradient = candidate, next_loss, next_gradient
                accepted = True
                break
            step *= 0.5
        if not accepted:
            converged = math.sqrt(norm_sq) <= tolerance * 10
            break
    if not converged:
        raise RuntimeError("attack/defence Poisson optimizer did not converge")
    size = len(teams)
    return AttackDefenceExpectedGoalsModel(
        fit_cutoff_utc=cutoff, competition=comp, intercept=params[0], home_advantage=params[1],
        attack=dict(zip(teams, params[2:2 + size], strict=True)),
        defence=dict(zip(teams, params[2 + size:], strict=True)),
        training_rows=len(rows), regularization=float(regularization),
        iterations=iterations, converged=True,
    )
