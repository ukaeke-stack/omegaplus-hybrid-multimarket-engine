"""Train-only, source-governed shrinkage-based expected-goals estimator."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.source_registry import DataSource, require_source_permission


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
    training_fingerprint: str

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
            "training_fingerprint": self.training_fingerprint,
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


def fit_expected_goals_model(
    history: Iterable[MatchRecord], *, fit_cutoff_utc: datetime,
    source_registry: dict[str, DataSource], prior_strength: float = 8.0,
) -> ExpectedGoalsModel:
    """Fit only pre-cutoff rows whose registered sources are approved for model training."""
    if fit_cutoff_utc.tzinfo is None or fit_cutoff_utc.utcoffset() is None:
        raise ValueError("fit_cutoff_utc must be timezone-aware")
    if not isinstance(source_registry, dict) or not source_registry:
        raise ValueError("source_registry must be a non-empty source registry")
    if isinstance(prior_strength, bool):
        raise ValueError("prior_strength must be finite and positive")
    try:
        strength = float(prior_strength)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("prior_strength must be finite and positive") from exc
    if not math.isfinite(strength) or strength <= 0:
        raise ValueError("prior_strength must be finite and positive")
    cutoff = fit_cutoff_utc.astimezone(timezone.utc)
    rows = [r for r in history if r.kickoff_utc < cutoff]
    if not rows:
        raise ValueError("no historical fixtures exist before fit_cutoff_utc")

    seen_ids: set[str] = set()
    provenance = []
    for row in rows:
        if not isinstance(row.match_id, str) or not row.match_id.strip() or row.match_id in seen_ids:
            raise ValueError("training rows must have unique non-empty match IDs")
        seen_ids.add(row.match_id)
        source_id = row.source.strip() if isinstance(row.source, str) else ""
        if not source_id or source_id not in source_registry:
            raise ValueError(f"training row {row.match_id!r} has an unregistered source")
        source = source_registry[source_id]
        if not isinstance(source, DataSource) or source.source_id != source_id:
            raise ValueError(f"training row {row.match_id!r} source registry identity mismatch")
        require_source_permission(source, "model_training")
        if row.retrieved_at_utc.tzinfo is None or row.retrieved_at_utc.utcoffset() is None:
            raise ValueError("training row retrieval timestamps must be timezone-aware")
        if row.retrieved_at_utc < row.kickoff_utc:
            raise ValueError("training row retrieval timestamp precedes kickoff")
        provenance.append({
            "match_id": row.match_id,
            "kickoff_utc": row.kickoff_utc.astimezone(timezone.utc).isoformat(),
            "retrieved_at_utc": row.retrieved_at_utc.astimezone(timezone.utc).isoformat(),
            "source_id": source_id,
            "competition": row.competition,
            "home_team": row.home_team,
            "away_team": row.away_team,
            "home_goals": row.home_goals,
            "away_goals": row.away_goals,
        })
    fingerprint_payload = {
        "fit_cutoff_utc": cutoff.isoformat(),
        "prior_strength": strength,
        "training_rows": provenance,
    }
    fingerprint = hashlib.sha256(
        json.dumps(fingerprint_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()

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
        training_rows=len(rows), training_fingerprint=fingerprint,
    )
