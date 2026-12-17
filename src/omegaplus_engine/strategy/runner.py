"""Executable, leakage-aware time-decayed goal-rate strategy runner.

This runner fits only the existing venue-split Poisson/Dixon-Coles strategy
families. It produces research probabilities, not validated or production-ready
predictions.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from collections.abc import Mapping
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.source_registry import DataSource, require_source_permission
from omegaplus_engine.markets.goal_distribution import goal_market_probabilities
from omegaplus_engine.strategy.contracts import StrategyCandidate


@dataclass(frozen=True, slots=True)
class _WeightedStats:
    weight: float = 0.0
    goals_for: float = 0.0
    goals_against: float = 0.0


@dataclass(frozen=True, slots=True)
class DecayedGoalRateModel:
    fit_cutoff_utc: datetime
    half_life_days: float
    prior_strength: float
    rho: float
    global_home_rate: float
    global_away_rate: float
    competition_rates: dict[str, tuple[float, float]]
    home_stats: dict[tuple[str, str], _WeightedStats]
    away_stats: dict[tuple[str, str], _WeightedStats]
    training_rows: int
    training_fingerprint: str

    def predict(self, *, home_team: str, away_team: str, competition: str) -> dict:
        home, away, comp = _key(home_team), _key(away_team), _key(competition)
        if not home or not away or home == away or not comp:
            raise ValueError("distinct home/away teams and a competition are required")
        base_home, base_away = self.competition_rates.get(
            comp, (self.global_home_rate, self.global_away_rate)
        )
        h_attack = _smoothed(self.home_stats.get((comp, home)), base_home, self.prior_strength, "for")
        a_defence = _smoothed(self.away_stats.get((comp, away)), base_home, self.prior_strength, "against")
        a_attack = _smoothed(self.away_stats.get((comp, away)), base_away, self.prior_strength, "for")
        h_defence = _smoothed(self.home_stats.get((comp, home)), base_away, self.prior_strength, "against")
        home_rate = h_attack * a_defence / base_home
        away_rate = a_attack * h_defence / base_away
        distribution = goal_market_probabilities(
            home_rate, away_rate, dixon_coles_rho=self.rho, total_goal_lines=(2.5,)
        )
        return {
            "home_expected_goals": home_rate,
            "away_expected_goals": away_rate,
            "over_2_5_probability": distribution["markets"]["total_goals"]["2.5"]["over"],
            "fit_cutoff_utc": self.fit_cutoff_utc.isoformat().replace("+00:00", "Z"),
            "training_rows": self.training_rows,
            "training_fingerprint": self.training_fingerprint,
            "half_life_days": self.half_life_days,
            "prior_strength": self.prior_strength,
            "dixon_coles_rho": self.rho,
            "method": "time_decayed_venue_split_dixon_coles" if self.rho else "time_decayed_venue_split_poisson",
        }


def _key(value: str) -> str:
    return value.strip().casefold()


def _smoothed(stats: _WeightedStats | None, prior: float, strength: float, field: str) -> float:
    if stats is None or stats.weight <= 0:
        return prior
    observed = stats.goals_for if field == "for" else stats.goals_against
    return (observed + strength * prior) / (stats.weight + strength)


def fit_decayed_goal_rate_model(
    history: Iterable[MatchRecord],
    *,
    fit_cutoff_utc: datetime,
    half_life_days: float,
    prior_strength: float = 8.0,
    rho: float = 0.0,
    source_registry: Mapping[str, DataSource] | None = None,
) -> DecayedGoalRateModel:
    """Fit exponential-decay rates using only results available before cutoff."""
    if not isinstance(fit_cutoff_utc, datetime) or fit_cutoff_utc.tzinfo is None or fit_cutoff_utc.utcoffset() is None:
        raise ValueError("fit_cutoff_utc must be timezone-aware")
    for name, value, lower, upper in (
        ("half_life_days", half_life_days, 0.01, 3650.0),
        ("prior_strength", prior_strength, 0.000001, 1_000_000.0),
        ("rho", rho, -0.2, 0.2),
    ):
        if isinstance(value, bool):
            raise ValueError(f"{name} must be finite and in range")
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{name} must be finite and in range") from exc
        if not math.isfinite(number) or not lower <= number <= upper:
            raise ValueError(f"{name} must be finite and in range")
        if name == "half_life_days":
            half_life_days = number
        elif name == "prior_strength":
            prior_strength = number
        else:
            rho = number

    if not isinstance(source_registry, Mapping):
        raise PermissionError("source_registry is required for decayed strategy fitting")
    cutoff = fit_cutoff_utc.astimezone(timezone.utc)
    selected = []
    seen_match_ids: set[str] = set()
    for row in history:
        if not isinstance(row, MatchRecord):
            raise ValueError("history must contain only MatchRecord values")
        if row.kickoff_utc.tzinfo is None or row.retrieved_at_utc.tzinfo is None:
            raise ValueError("historical timestamps must be timezone-aware")
        if not isinstance(row.match_id, str) or not row.match_id.strip() or row.match_id in seen_match_ids:
            raise ValueError("training history must contain unique non-empty match IDs")
        seen_match_ids.add(row.match_id)
        kickoff = row.kickoff_utc.astimezone(timezone.utc)
        available = row.retrieved_at_utc.astimezone(timezone.utc)
        if kickoff < cutoff and available < cutoff:
            source = source_registry.get(row.source)
            if not isinstance(source, DataSource) or source.source_id != row.source:
                raise PermissionError(f"training source {row.source!r} is missing or mismatched in the source registry")
            require_source_permission(source, "model_training")
            age_days = (cutoff - kickoff).total_seconds() / 86400
            selected.append((row, math.exp(-math.log(2) * age_days / half_life_days)))
    if not selected:
        raise ValueError("no results were available before fit_cutoff_utc")

    total_weight = sum(weight for _, weight in selected)
    global_home = sum(row.home_goals * weight for row, weight in selected) / total_weight
    global_away = sum(row.away_goals * weight for row, weight in selected) / total_weight
    if global_home <= 0 or global_away <= 0:
        raise ValueError("training data must have positive weighted home and away goal averages")

    comp_totals: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    home: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    away: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    for row, weight in selected:
        comp, h, a = _key(row.competition), _key(row.home_team), _key(row.away_team)
        comp_totals[comp][0] += row.home_goals * weight
        comp_totals[comp][1] += row.away_goals * weight
        comp_totals[comp][2] += weight
        hs, ass = home[(comp, h)], away[(comp, a)]
        hs[0] += row.home_goals * weight
        hs[1] += row.away_goals * weight
        hs[2] += weight
        ass[0] += row.away_goals * weight
        ass[1] += row.home_goals * weight
        ass[2] += weight

    competition_rates = {
        key: (values[0] / values[2], values[1] / values[2])
        for key, values in comp_totals.items() if values[2] > 0
    }
    ordered_training = sorted((row for row, _ in selected), key=lambda row: (row.kickoff_utc, row.match_id))
    training_payload = {
        "fit_cutoff_utc": cutoff.isoformat(),
        "half_life_days": half_life_days,
        "prior_strength": prior_strength,
        "rho": rho,
        "training_rows": [
            [row.match_id, row.kickoff_utc.astimezone(timezone.utc).isoformat(),
             row.retrieved_at_utc.astimezone(timezone.utc).isoformat(), row.source,
             row.competition, row.home_team, row.away_team, row.home_goals, row.away_goals]
            for row in ordered_training
        ],
    }
    training_fingerprint = hashlib.sha256(json.dumps(
        training_payload, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")).hexdigest()
    return DecayedGoalRateModel(
        fit_cutoff_utc=cutoff, half_life_days=half_life_days, prior_strength=prior_strength,
        rho=rho, global_home_rate=global_home, global_away_rate=global_away,
        competition_rates=competition_rates,
        home_stats={key: _WeightedStats(*values) for key, values in home.items()},
        away_stats={key: _WeightedStats(*values) for key, values in away.items()},
        training_rows=len(selected), training_fingerprint=training_fingerprint,
    )


def run_strategy_candidate(
    candidate: StrategyCandidate,
    history: Iterable[MatchRecord],
    *,
    fit_cutoff_utc: datetime,
    home_team: str,
    away_team: str,
    competition: str,
    source_registry: Mapping[str, DataSource] | None = None,
) -> dict:
    """Fit and execute one supported Over 2.5 candidate."""
    if not isinstance(candidate, StrategyCandidate):
        raise ValueError("candidate must be a StrategyCandidate")
    if candidate.market_id != "over_2_5":
        raise ValueError("this runner currently supports only the over_2_5 market contract")
    if candidate.strategy_family not in {"poisson_decay", "dixon_coles_decay"}:
        raise ValueError("candidate family is not yet executable by this runner")
    parameters = dict(candidate.parameters)
    allowed = {"half_life_days", "prior_strength"}
    if candidate.strategy_family == "dixon_coles_decay":
        allowed.add("rho")
    if set(parameters) != allowed:
        raise ValueError("candidate parameters do not match the executable family contract")
    model = fit_decayed_goal_rate_model(
        history, fit_cutoff_utc=fit_cutoff_utc,
        half_life_days=parameters["half_life_days"],
        prior_strength=parameters["prior_strength"], rho=parameters.get("rho", 0.0),
        source_registry=source_registry,
    )
    prediction = model.predict(home_team=home_team, away_team=away_team, competition=competition)
    return {
        "candidate_id": candidate.candidate_id, "market_id": candidate.market_id,
        "strategy_family": candidate.strategy_family, "prediction": prediction,
        "training_fingerprint": model.training_fingerprint,
        "status": "research_forecast_not_validated",
    }
