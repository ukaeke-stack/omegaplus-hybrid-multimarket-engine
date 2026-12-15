"""Experimental season-aware MODEL-11 team effects.

Season labels are categorical grouping keys only. No temporal ordering,
recency weighting, backtesting, or publication-time inference is performed.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord
from omegaplus_engine.models.model_11_snapshot_training import (
    UnorderedHistoricalModel11,
    fit_model_11_unordered_historical_snapshot,
)


@dataclass(frozen=True, slots=True)
class SeasonTeamEffects:
    competition_id: str
    season: str
    attack: dict[str, float]
    defence: dict[str, float]
    training_rows: int
    distinct_teams: int
    shrinkage_weight: float
    fallback_to_competition_baseline: bool
    source_model_fingerprint: str


@dataclass(frozen=True, slots=True)
class SeasonAwareModel11:
    """Research-only season-grouped team effects with pooled shrinkage."""

    pooled_model: UnorderedHistoricalModel11
    season_effects: dict[str, SeasonTeamEffects]
    minimum_season_rows: int
    prior_strength_rows: float
    chronology_used: bool = False
    benchmark_eligible: bool = False
    forecasting_authorized: bool = False
    production_authorized: bool = False

    def effects_for_season(self, season: str) -> SeasonTeamEffects:
        """Return the exact categorical season or an explicit pooled fallback."""
        if season in self.season_effects:
            return self.season_effects[season]
        return SeasonTeamEffects(
            competition_id=self.pooled_model.competition_id,
            season=season,
            attack=dict(self.pooled_model.attack),
            defence=dict(self.pooled_model.defence),
            training_rows=0,
            distinct_teams=len(self.pooled_model.attack),
            shrinkage_weight=0.0,
            fallback_to_competition_baseline=True,
            source_model_fingerprint=self.pooled_model.dataset_fingerprint,
        )

    def estimate_fixture_rates(
        self, *, season: str, home_team: str, away_team: str
    ) -> dict[str, object]:
        """Estimate season-conditioned goal rates with explicit fallback metadata.

        These are experimental in-sample rates, not validated forecasts.
        """
        from omegaplus_engine.models.attack_defence_expected_goals import _key

        home, away = _key(home_team), _key(away_team)
        if not home or not away or home == away:
            raise ValueError("home_team and away_team must be distinct non-empty names")
        effects = self.effects_for_season(season)
        missing = [name for name, key in ((home_team, home), (away_team, away))
                   if key not in effects.attack]
        if missing:
            raise ValueError(f"both teams must exist in the competition baseline; unknown teams: {missing}")
        intercept = self.pooled_model.intercept
        home_eta = intercept + self.pooled_model.home_advantage + effects.attack[home] - effects.defence[away]
        away_eta = intercept + effects.attack[away] - effects.defence[home]
        if not (-8.0 <= home_eta <= math.log(50.0) and -8.0 <= away_eta <= math.log(50.0)):
            raise ArithmeticError("season-conditioned rate is outside the validated numerical range")
        return {
            "season": season,
            "home_team": home_team,
            "away_team": away_team,
            "home_expected_goals": math.exp(home_eta),
            "away_expected_goals": math.exp(away_eta),
            "season_training_rows": effects.training_rows,
            "shrinkage_weight": effects.shrinkage_weight,
            "fallback_to_competition_baseline": effects.fallback_to_competition_baseline,
            "dataset_fingerprint": effects.source_model_fingerprint,
            "chronology_used": False,
            "benchmark_eligible": False,
            "forecasting_authorized": False,
            "production_authorized": False,
            "warning": "Experimental season-conditioned in-sample rates; not a validated match forecast.",
        }


def fit_model_11_season_aware(
    records: Iterable[WorldFootballDatabaseRecord],
    *,
    source_release_sha256: str,
    canonical_snapshot_sha256: str,
    competition_id: str,
    approved_training_licences: Iterable[str],
    minimum_season_rows: int = 20,
    prior_strength_rows: float = 40.0,
    regularization: float = 0.05,
    max_iterations: int = 2000,
    tolerance: float = 1e-7,
    minimum_rows: int = 20,
) -> SeasonAwareModel11:
    """Fit pooled baseline then season-specific effects shrunk toward it.

    The shrinkage weight is n / (n + prior_strength_rows). Team effects for
    teams absent from a season remain at the pooled baseline. Season labels
    are never sorted or interpreted as a timeline.
    """
    if isinstance(minimum_season_rows, bool) or not isinstance(minimum_season_rows, int) or minimum_season_rows < 20:
        raise ValueError("minimum_season_rows must be an integer >= 20")
    if isinstance(prior_strength_rows, bool) or not isinstance(prior_strength_rows, (int, float)) or prior_strength_rows <= 0:
        raise ValueError("prior_strength_rows must be finite and positive")
    if not __import__("math").isfinite(float(prior_strength_rows)):
        raise ValueError("prior_strength_rows must be finite and positive")

    if isinstance(approved_training_licences, (str, bytes)):
        raise ValueError("approved_training_licences must be an iterable of exact licence strings")
    supplied = list(records)
    approved = tuple(approved_training_licences)
    approved_keys = {" ".join(x.strip().casefold().replace("_", " ").split()) for x in approved}
    competition_rows = [
        row for row in supplied
        if row.competition_id == competition_id
        and " ".join(row.upstream_licence.strip().casefold().replace("_", " ").split())
        in approved_keys
    ]
    pooled = fit_model_11_unordered_historical_snapshot(
        supplied,
        source_release_sha256=source_release_sha256,
        canonical_snapshot_sha256=canonical_snapshot_sha256,
        competition_id=competition_id,
        approved_training_licences=approved,
        regularization=regularization,
        max_iterations=max_iterations,
        tolerance=tolerance,
        minimum_rows=minimum_rows,
    )
    by_season: dict[str, list[WorldFootballDatabaseRecord]] = {}
    for row in competition_rows:
        season = row.season.strip()
        if season:
            by_season.setdefault(season, []).append(row)

    effects: dict[str, SeasonTeamEffects] = {}
    for season, rows in by_season.items():
        teams = {row.home_team.strip().casefold() for row in rows} | {
            row.away_team.strip().casefold() for row in rows
        }
        if len(rows) < minimum_season_rows or len(teams) < 4:
            effects[season] = SeasonTeamEffects(
                competition_id=competition_id,
                season=season,
                attack=dict(pooled.attack),
                defence=dict(pooled.defence),
                training_rows=len(rows),
                distinct_teams=len(teams),
                shrinkage_weight=0.0,
                fallback_to_competition_baseline=True,
                source_model_fingerprint=pooled.dataset_fingerprint,
            )
            continue
        seasonal = fit_model_11_unordered_historical_snapshot(
            rows,
            source_release_sha256=source_release_sha256,
            canonical_snapshot_sha256=canonical_snapshot_sha256,
            competition_id=competition_id,
            approved_training_licences=approved,
            regularization=regularization,
            max_iterations=max_iterations,
            tolerance=tolerance,
            minimum_rows=minimum_season_rows,
        )
        weight = len(rows) / (len(rows) + float(prior_strength_rows))
        attack = dict(pooled.attack)
        defence = dict(pooled.defence)
        for team in set(attack).intersection(seasonal.attack):
            attack[team] = (
                weight * seasonal.attack[team] + (1.0 - weight) * pooled.attack[team]
            )
            defence[team] = (
                weight * seasonal.defence[team] + (1.0 - weight) * pooled.defence[team]
            )
        effects[season] = SeasonTeamEffects(
            competition_id=competition_id,
            season=season,
            attack=attack,
            defence=defence,
            training_rows=len(rows),
            distinct_teams=len(teams),
            shrinkage_weight=weight,
            fallback_to_competition_baseline=False,
            source_model_fingerprint=seasonal.dataset_fingerprint,
        )
    return SeasonAwareModel11(
        pooled_model=pooled,
        season_effects=effects,
        minimum_season_rows=minimum_season_rows,
        prior_strength_rows=float(prior_strength_rows),
    )
