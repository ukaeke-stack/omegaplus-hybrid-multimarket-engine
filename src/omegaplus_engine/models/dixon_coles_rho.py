"""Leakage-safe Dixon-Coles rho estimation from archived pre-match forecasts.

Expected-goals inputs must be forecasts generated before each match kickoff.
The paired result must have been retrieved before the requested fit cutoff.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.dixon_coles import _validate_rho
from omegaplus_engine.models.poisson import _validate_rate, poisson_pmf


@dataclass(frozen=True, slots=True)
class HistoricalGoalForecast:
    match_id: str
    forecast_generated_at_utc: datetime
    model_fit_cutoff_utc: datetime
    home_expected_goals: float
    away_expected_goals: float
    source: str | None = None
    source_record_id: str | None = None
    archive_retrieved_at_utc: datetime | None = None


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _correction(home_rate: float, away_rate: float, home_goals: int, away_goals: int, rho: float) -> float:
    if home_goals == 0 and away_goals == 0:
        return 1.0 - home_rate * away_rate * rho
    if home_goals == 0 and away_goals == 1:
        return 1.0 + home_rate * rho
    if home_goals == 1 and away_goals == 0:
        return 1.0 + away_rate * rho
    if home_goals == 1 and away_goals == 1:
        return 1.0 - rho
    return 1.0


def fit_dixon_coles_rho(
    forecasts: Iterable[HistoricalGoalForecast],
    results: Iterable[MatchRecord],
    *,
    fit_cutoff_utc: datetime,
    minimum_matches: int = 50,
    iterations: int = 160,
) -> dict:
    """Fit rho by conditional likelihood using only archived, point-in-time forecasts."""
    cutoff = _utc(fit_cutoff_utc, "fit_cutoff_utc")
    if isinstance(minimum_matches, bool) or not isinstance(minimum_matches, int) or minimum_matches < 1:
        raise ValueError("minimum_matches must be a positive integer")
    if isinstance(iterations, bool) or not isinstance(iterations, int) or iterations < 40:
        raise ValueError("iterations must be an integer of at least 40")

    result_map = {}
    for row in results:
        if not isinstance(row.match_id, str) or not row.match_id.strip() or row.match_id in result_map:
            raise ValueError("result match IDs must be unique and non-empty")
        kickoff = _utc(row.kickoff_utc, "kickoff_utc")
        retrieved = _utc(row.retrieved_at_utc, "retrieved_at_utc")
        if retrieved < kickoff:
            raise ValueError(f"result {row.match_id} was retrieved before kickoff")
        if (isinstance(row.home_goals, bool) or isinstance(row.away_goals, bool)
                or not isinstance(row.home_goals, int) or not isinstance(row.away_goals, int)
                or row.home_goals < 0 or row.away_goals < 0):
            raise ValueError(f"result {row.match_id} has invalid goals")
        result_map[row.match_id] = row

    forecast_ids = set()
    observations = []
    lower, upper = -math.inf, math.inf
    for forecast in forecasts:
        if not isinstance(forecast.match_id, str) or not forecast.match_id.strip() or forecast.match_id in forecast_ids:
            raise ValueError("forecast match IDs must be unique and non-empty")
        forecast_ids.add(forecast.match_id)
        row = result_map.get(forecast.match_id)
        if row is None:
            raise ValueError(f"forecast {forecast.match_id} has no paired result")
        kickoff = _utc(row.kickoff_utc, "kickoff_utc")
        retrieved = _utc(row.retrieved_at_utc, "retrieved_at_utc")
        generated = _utc(forecast.forecast_generated_at_utc, "forecast_generated_at_utc")
        model_cutoff = _utc(forecast.model_fit_cutoff_utc, "model_fit_cutoff_utc")
        if not (model_cutoff <= generated < kickoff):
            raise ValueError(f"forecast {forecast.match_id} was not generated after its fit cutoff and before kickoff")
        if (not isinstance(forecast.source, str) or not forecast.source.strip()
                or not isinstance(forecast.source_record_id, str) or not forecast.source_record_id.strip()):
            raise ValueError(f"forecast {forecast.match_id} is missing source provenance")
        if forecast.archive_retrieved_at_utc is None:
            raise ValueError(f"forecast {forecast.match_id} is missing archive retrieval provenance")
        archive_retrieved = _utc(forecast.archive_retrieved_at_utc, "archive_retrieved_at_utc")
        if not (generated <= archive_retrieved < kickoff):
            raise ValueError(f"forecast {forecast.match_id} archive must be retrieved after generation and before kickoff")
        if not (generated <= archive_retrieved < kickoff):
            raise ValueError(f"forecast {forecast.match_id} archive must be retrieved after generation and before kickoff")
        if not (kickoff < cutoff and retrieved < cutoff and archive_retrieved < cutoff):
            continue
        home = _validate_rate(forecast.home_expected_goals, "home_expected_goals")
        away = _validate_rate(forecast.away_expected_goals, "away_expected_goals")
        lower = max(lower, -1.0 / home, -1.0 / away)
        upper = min(upper, 1.0, 1.0 / (home * away))
        base = poisson_pmf(home, row.home_goals) * poisson_pmf(away, row.away_goals)
        if base <= 0 or not math.isfinite(base):
            raise ValueError(f"forecast {forecast.match_id} has unusable likelihood")
        observations.append((home, away, row.home_goals, row.away_goals))

    if len(observations) < minimum_matches:
        raise ValueError(f"insufficient eligible forecast/result pairs: {len(observations)} < {minimum_matches}")
    if not lower < upper:
        raise ValueError("historical expected-goals rates have no common admissible rho interval")

    # Keep the search strictly inside every observation's positive-tau interval.
    span = upper - lower
    left, right = lower + span * 1e-10, upper - span * 1e-10
    def log_likelihood(rho: float) -> float:
        total = 0.0
        for home, away, hg, ag in observations:
            tau = _correction(home, away, hg, ag, rho)
            if tau <= 0:
                return -math.inf
            total += math.log(tau)
        return total

    ratio = (math.sqrt(5.0) - 1.0) / 2.0
    x1, x2 = right - ratio * (right - left), left + ratio * (right - left)
    f1, f2 = log_likelihood(x1), log_likelihood(x2)
    for _ in range(iterations):
        if f1 < f2:
            left, x1, f1 = x1, x2, f2
            x2 = left + ratio * (right - left)
            f2 = log_likelihood(x2)
        else:
            right, x2, f2 = x2, x1, f1
            x1 = right - ratio * (right - left)
            f1 = log_likelihood(x1)
    rho = (left + right) / 2.0
    _validate_rho(rho, *observations[0][:2])
    return {
        "rho": rho,
        "fit_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "training_matches": len(observations),
        "log_likelihood": log_likelihood(rho),
        "method": "dixon_coles_conditional_mle_from_archived_pre_match_forecasts",
        "forecast_provenance_required": True,
    }
