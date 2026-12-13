"""Train-only, shrinkage-based expected-goals estimator."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord


@dataclass(frozen=True, slots=True)
class RateStats:
    matches: int
    goals_for: int
    goals_against: int


@dataclass(frozen=True, slots=True)
class ExpectedGoalsModel:
    fit_cutoff_utc: datetime
    prior_strength: float
    global_home_goals: float
    global_away_goals: float
    competition_rates: dict[str, tuple[float, float]]
    team_home: dict[tuple[str, str], RateStats]
    team_away: dict[tuple[str, str], RateStats]
    training_rows: int
    excluded_unavailable_rows: int = 0

    def predict(self, *, home_team: str, away_team: str, competition: str) -> dict:
        """Estimate fixture goal rates using fitted league priors and team splits."""
        home_key, away_key, comp_key = _key(home_team), _key(away_team), _key(competition)
        if not home_key or not away_key or home_key == away_key:
            raise ValueError("home_team and away_team must be distinct non-empty names")
        if not comp_key:
            raise ValueError("competition must be non-empty")
        base_home, base_away = self.competition_rates.get(
            comp_key, (self.global_home_goals, self.global_away_goals)
        )
        home_attack = _smoothed_rate(self.team_home.get((comp_key, home_key)), base_home, self.prior_strength, "for")
        away_defence = _smoothed_rate(self.team_away.get((comp_key, away_key)), base_home, self.prior_strength, "against")
        away_attack = _smoothed_rate(self.team_away.get((comp_key, away_key)), base_away, self.prior_strength, "for")
        home_defence = _smoothed_rate(self.team_home.get((comp_key, home_key)), base_away, self.prior_strength, "against")
        home_rate = base_home * (home_attack / base_home) * (away_defence / base_home)
        away_rate = base_away * (away_attack / base_away) * (home_defence / base_away)
        if not all(math.isfinite(x) and x > 0 for x in (home_rate, away_rate)):
            raise ArithmeticError("estimator produced a non-positive or non-finite rate")
        return {
            "home_expected_goals": round(home_rate, 6),
            "away_expected_goals": round(away_rate, 6),
            "fit_cutoff_utc": self.fit_cutoff_utc.isoformat().replace("+00:00", "Z"),
            "training_rows": self.training_rows,
            "excluded_unavailable_rows": self.excluded_unavailable_rows,
            "competition_prior": "competition" if comp_key in self.competition_rates else "global_fallback",
            "method": "venue_split_poisson_rates_with_shrinkage",
        }


def _key(value: str) -> str:
    return value.strip().casefold()


def _smoothed_rate(stats: RateStats | None, prior: float, strength: float, field: str) -> float:
    if stats is None:
        return prior
    observed = stats.goals_for if field == "for" else stats.goals_against
    return (observed + strength * prior) / (stats.matches + strength)


def fit_expected_goals_model(history: Iterable[MatchRecord], *, fit_cutoff_utc: datetime, prior_strength: float = 8.0) -> ExpectedGoalsModel:
    """Fit venue-specific team rates using only fixtures before the supplied cutoff.

    Prior strength is the number of pseudo-matches represented by the league average.
    """
    if fit_cutoff_utc.tzinfo is None or fit_cutoff_utc.utcoffset() is None:
        raise ValueError("fit_cutoff_utc must be timezone-aware")
    if isinstance(prior_strength, bool):
        raise ValueError("prior_strength must be finite and positive")
    try:
        strength = float(prior_strength)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("prior_strength must be finite and positive") from exc
    if not math.isfinite(strength) or strength <= 0:
        raise ValueError("prior_strength must be finite and positive")
    cutoff = fit_cutoff_utc.astimezone(timezone.utc)
    history_rows = list(history)
    if len({r.match_id for r in history_rows}) != len(history_rows):
        raise ValueError("historical match_id values must be unique")
    for row in history_rows:
        if row.kickoff_utc.tzinfo is None or row.kickoff_utc.utcoffset() is None:
            raise ValueError(f"match {row.match_id} has a naive kickoff timestamp")
        if row.retrieved_at_utc.tzinfo is None or row.retrieved_at_utc.utcoffset() is None:
            raise ValueError(f"match {row.match_id} has a naive result retrieval timestamp")
        if row.retrieved_at_utc < row.kickoff_utc:
            raise ValueError(f"match {row.match_id} was retrieved before kickoff")
    rows = [
        row for row in history_rows
        if row.kickoff_utc.astimezone(timezone.utc) < cutoff
        and row.retrieved_at_utc.astimezone(timezone.utc) < cutoff
    ]
    excluded_unavailable = sum(
        row.kickoff_utc.astimezone(timezone.utc) < cutoff
        and row.retrieved_at_utc.astimezone(timezone.utc) >= cutoff
        for row in history_rows
    )
    if not rows:
        raise ValueError("no historical fixtures with available results exist before fit_cutoff_utc")
    global_home = sum(r.home_goals for r in rows) / len(rows)
    global_away = sum(r.away_goals for r in rows) / len(rows)
    if global_home <= 0 or global_away <= 0:
        raise ValueError("training data must have positive home and away goal averages")
    comp_totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    home_stats: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    away_stats: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    for r in rows:
        comp, home, away = _key(r.competition), _key(r.home_team), _key(r.away_team)
        comp_totals[comp][0] += r.home_goals
        comp_totals[comp][1] += r.away_goals
        comp_totals[comp][2] += 1
        hs, ass = home_stats[(comp, home)], away_stats[(comp, away)]
        hs[0] += r.home_goals; hs[1] += r.away_goals; hs[2] += 1
        ass[0] += r.away_goals; ass[1] += r.home_goals; ass[2] += 1
    comp_rates = {c: (v[0] / v[2], v[1] / v[2]) for c, v in comp_totals.items() if v[0] > 0 and v[1] > 0}
    return ExpectedGoalsModel(
        fit_cutoff_utc=cutoff, prior_strength=strength,
        global_home_goals=global_home, global_away_goals=global_away,
        competition_rates=comp_rates,
        team_home={k: RateStats(v[2], v[0], v[1]) for k, v in home_stats.items()},
        team_away={k: RateStats(v[2], v[0], v[1]) for k, v in away_stats.items()},
        training_rows=len(rows),
        excluded_unavailable_rows=excluded_unavailable,
    )