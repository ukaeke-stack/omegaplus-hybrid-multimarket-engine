"""Time-decayed venue-split expected-goals estimator.

Weights are computed relative to the fit cutoff, not the current clock, so
retraining the same historical snapshot is deterministic and leakage-aware.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.expected_goals import fit_expected_goals_model, _key


@dataclass(frozen=True, slots=True)
class WeightedRateStats:
    effective_matches: float
    goals_for: float
    goals_against: float


@dataclass(frozen=True, slots=True)
class TimeWeightedExpectedGoalsModel:
    fit_cutoff_utc: datetime
    half_life_days: float
    prior_strength: float
    global_home_goals: float
    global_away_goals: float
    competition_rates: dict[str, tuple[float, float]]
    team_home: dict[tuple[str, str], WeightedRateStats]
    team_away: dict[tuple[str, str], WeightedRateStats]
    training_rows: int
    effective_sample_size: float

    def predict(self, *, home_team: str, away_team: str, competition: str) -> dict:
        home, away, comp = _key(home_team), _key(away_team), _key(competition)
        if not home or not away or home == away:
            raise ValueError("home_team and away_team must be distinct non-empty names")
        if not comp:
            raise ValueError("competition must be non-empty")
        base_home, base_away = self.competition_rates.get(
            comp, (self.global_home_goals, self.global_away_goals)
        )

        def rate(stats: WeightedRateStats | None, prior: float, field: str) -> float:
            if stats is None:
                return prior
            goals = stats.goals_for if field == "for" else stats.goals_against
            return (goals + self.prior_strength * prior) / (
                stats.effective_matches + self.prior_strength
            )

        home_attack = rate(self.team_home.get((comp, home)), base_home, "for")
        away_defence = rate(self.team_away.get((comp, away)), base_home, "against")
        away_attack = rate(self.team_away.get((comp, away)), base_away, "for")
        home_defence = rate(self.team_home.get((comp, home)), base_away, "against")
        home_xg = base_home * (home_attack / base_home) * (away_defence / base_home)
        away_xg = base_away * (away_attack / base_away) * (home_defence / base_away)
        if not all(math.isfinite(value) and value > 0 for value in (home_xg, away_xg)):
            raise ArithmeticError("time-weighted estimator produced invalid goal rates")
        return {
            "home_expected_goals": round(home_xg, 6),
            "away_expected_goals": round(away_xg, 6),
            "fit_cutoff_utc": self.fit_cutoff_utc.isoformat().replace("+00:00", "Z"),
            "training_rows": self.training_rows,
            "effective_sample_size": round(self.effective_sample_size, 6),
            "half_life_days": self.half_life_days,
            "method": "time_decayed_venue_split_poisson_rates",
        }


def fit_time_weighted_expected_goals_model(
    history: Iterable[MatchRecord],
    *,
    fit_cutoff_utc: datetime,
    half_life_days: float = 180.0,
    prior_strength: float = 8.0,
) -> TimeWeightedExpectedGoalsModel:
    """Fit goal rates with exponential half-life weights on available results.

    A fixture exactly one half-life old receives half the weight of a fixture
    at the cutoff. Results retrieved at or after the cutoff remain excluded.
    """
    if isinstance(half_life_days, bool):
        raise ValueError("half_life_days must be finite and positive")
    try:
        half_life = float(half_life_days)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("half_life_days must be finite and positive") from exc
    if not math.isfinite(half_life) or half_life <= 0:
        raise ValueError("half_life_days must be finite and positive")

    rows = list(history)
    # Reuse the baseline's complete timestamp, duplicate-ID, and goal-data checks.
    baseline = fit_expected_goals_model(
        rows, fit_cutoff_utc=fit_cutoff_utc, prior_strength=prior_strength
    )
    cutoff = baseline.fit_cutoff_utc
    eligible = [
        row for row in rows
        if row.kickoff_utc.astimezone(timezone.utc) < cutoff
        and row.retrieved_at_utc.astimezone(timezone.utc) < cutoff
    ]
    weighted = []
    for row in eligible:
        age_days = (cutoff - row.kickoff_utc.astimezone(timezone.utc)).total_seconds() / 86400
        weight = math.exp2(-age_days / half_life)
        if weight > 0:
            weighted.append((row, weight))
    if not weighted:
        raise ValueError("no historical fixtures retain a representable positive time weight")

    total_weight = sum(weight for _, weight in weighted)
    sum_squared_weights = sum(weight * weight for _, weight in weighted)
    home_goals = sum(row.home_goals * weight for row, weight in weighted)
    away_goals = sum(row.away_goals * weight for row, weight in weighted)
    global_home, global_away = home_goals / total_weight, away_goals / total_weight
    if global_home <= 0 or global_away <= 0:
        raise ValueError("weighted training data must have positive home and away goal averages")

    comp_totals: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    home_stats: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    away_stats: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    for row, weight in weighted:
        comp, home, away = _key(row.competition), _key(row.home_team), _key(row.away_team)
        comp_totals[comp][0] += row.home_goals * weight
        comp_totals[comp][1] += row.away_goals * weight
        comp_totals[comp][2] += weight
        hs, ass = home_stats[(comp, home)], away_stats[(comp, away)]
        hs[0] += row.home_goals * weight
        hs[1] += row.away_goals * weight
        hs[2] += weight
        ass[0] += row.away_goals * weight
        ass[1] += row.home_goals * weight
        ass[2] += weight

    comp_rates = {
        comp: (values[0] / values[2], values[1] / values[2])
        for comp, values in comp_totals.items()
        if values[0] > 0 and values[1] > 0
    }
    to_stats = lambda values: {
        key: WeightedRateStats(values_[2], values_[0], values_[1])
        for key, values_ in values.items()
    }
    return TimeWeightedExpectedGoalsModel(
        fit_cutoff_utc=cutoff,
        half_life_days=half_life,
        prior_strength=baseline.prior_strength,
        global_home_goals=global_home,
        global_away_goals=global_away,
        competition_rates=comp_rates,
        team_home=to_stats(home_stats),
        team_away=to_stats(away_stats),
        training_rows=len(weighted),
        effective_sample_size=(total_weight * total_weight) / sum_squared_weights,
    )
