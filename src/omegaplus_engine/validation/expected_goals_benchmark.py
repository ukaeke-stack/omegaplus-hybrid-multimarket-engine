"""Chronological rolling-origin benchmark for expected-goals rate estimators.

All models are refit from records available before each fold cutoff. Only
fixtures strictly after the cutoff are scored. This is a research benchmark,
not a promotion or market-authorization mechanism.
"""
from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Iterable, Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.markets.goal_distribution import goal_market_probabilities
from omegaplus_engine.models.attack_defence_expected_goals import (
    fit_attack_defence_expected_goals_model,
)
from omegaplus_engine.models.expected_goals import fit_expected_goals_model
from omegaplus_engine.strategy.runner import fit_decayed_goal_rate_model
from omegaplus_engine.validation.metrics import binary_classification_metrics


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("fold cutoffs must be timezone-aware datetimes")
    return value.astimezone(timezone.utc)


def _rate_metrics(actual: list[int], predicted: list[float]) -> dict:
    if not actual or len(actual) != len(predicted):
        raise ValueError("rate metrics require equally sized non-empty inputs")
    errors = [p - y for y, p in zip(actual, predicted, strict=True)]
    return {
        "sample_size": len(actual),
        "mae": sum(abs(error) for error in errors) / len(errors),
        "rmse": math.sqrt(sum(error * error for error in errors) / len(errors)),
    }


def _score_predictions(rows: list[MatchRecord], predictions: list[tuple[float, float]]) -> dict:
    home_actual = [row.home_goals for row in rows]
    away_actual = [row.away_goals for row in rows]
    home_pred = [pair[0] for pair in predictions]
    away_pred = [pair[1] for pair in predictions]
    over_probabilities = []
    for home_rate, away_rate in predictions:
        result = goal_market_probabilities(
            home_rate, away_rate, total_goal_lines=(2.5,)
        )
        over_probabilities.append(result["markets"]["total_goals"]["2.5"]["over"])
    over_metrics = binary_classification_metrics(
        [int(row.over_2_5) for row in rows], over_probabilities
    )
    return {
        "sample_size": len(rows),
        "home_goals": _rate_metrics(home_actual, home_pred),
        "away_goals": _rate_metrics(away_actual, away_pred),
        "over_2_5": {
            "brier_score": over_metrics["brier_score"],
            "log_loss": over_metrics["log_loss"],
            "expected_calibration_error": over_metrics["expected_calibration_error"],
            "calibration_bins": over_metrics["calibration_bins"],
        },
    }


def benchmark_expected_goals_models(
    history: Iterable[MatchRecord],
    *,
    competition: str,
    fold_cutoffs_utc: Sequence[datetime],
    decayed_half_life_days: float,
    decayed_prior_strength: float,
) -> dict:
    """Evaluate three rate estimators and a competition-average baseline.

    Cutoffs are explicit rolling origins. The half-life is supplied by the
    caller and must be selected on separate validation folds, never these
    scored folds. Results availability and kickoff must both precede cutoff.
    """
    comp = competition.strip().casefold()
    if not comp:
        raise ValueError("competition must be non-empty")
    rows = list(history)
    if any(not isinstance(row, MatchRecord) for row in rows):
        raise ValueError("history must contain MatchRecord values")
    for row in rows:
        if (not isinstance(row.kickoff_utc, datetime)
                or row.kickoff_utc.tzinfo is None or row.kickoff_utc.utcoffset() is None
                or not isinstance(row.retrieved_at_utc, datetime)
                or row.retrieved_at_utc.tzinfo is None or row.retrieved_at_utc.utcoffset() is None):
            raise ValueError("all match timestamps must be timezone-aware datetimes")
        if row.home_goals < 0 or row.away_goals < 0:
            raise ValueError("historical goal counts cannot be negative")
    if (isinstance(decayed_half_life_days, bool)
            or not isinstance(decayed_half_life_days, (int, float))
            or not math.isfinite(decayed_half_life_days)
            or not 0.01 <= decayed_half_life_days <= 3650):
        raise ValueError("decayed_half_life_days must be finite and within [0.01, 3650]")
    if (isinstance(decayed_prior_strength, bool)
            or not isinstance(decayed_prior_strength, (int, float))
            or not math.isfinite(decayed_prior_strength)
            or not 0.000001 <= decayed_prior_strength <= 1_000_000):
        raise ValueError("decayed_prior_strength must be finite and within [0.000001, 1000000]")
    cutoffs = [_utc(value) for value in fold_cutoffs_utc]
    if not cutoffs or cutoffs != sorted(set(cutoffs)):
        raise ValueError("fold_cutoffs_utc must be non-empty, unique, and ascending")
    folds = []
    aggregate: dict[str, list[tuple[MatchRecord, tuple[float, float]]]] = {
        name: [] for name in (
            "model_11_attack_defence",
            "venue_split_shrinkage",
            "time_decayed_venue_split",
            "competition_average",
        )
    }
    for index, cutoff in enumerate(cutoffs):
        train = [
            row for row in rows
            if row.competition.strip().casefold() == comp
            and row.kickoff_utc.astimezone(timezone.utc) < cutoff
            and row.retrieved_at_utc.astimezone(timezone.utc) < cutoff
        ]
        next_cutoff = cutoffs[index + 1] if index + 1 < len(cutoffs) else None
        test = [
            row for row in rows
            if row.competition.strip().casefold() == comp
            and row.kickoff_utc.astimezone(timezone.utc) >= cutoff
            and (next_cutoff is None or row.kickoff_utc.astimezone(timezone.utc) < next_cutoff)
            and row.retrieved_at_utc.astimezone(timezone.utc) >= row.kickoff_utc.astimezone(timezone.utc)
        ]
        if len(train) < 20 or len({team for row in train for team in (row.home_team.casefold(), row.away_team.casefold())}) < 4:
            raise ValueError(f"fold {index} has insufficient eligible training history")
        if not test:
            raise ValueError(f"fold {index} has no later fixtures to score")

        attack_model = fit_attack_defence_expected_goals_model(
            train, fit_cutoff_utc=cutoff, competition=competition
        )
        shrinkage_model = fit_expected_goals_model(
            train, fit_cutoff_utc=cutoff
        )
        decay_model = fit_decayed_goal_rate_model(
            train, fit_cutoff_utc=cutoff,
            half_life_days=decayed_half_life_days,
            prior_strength=decayed_prior_strength,
        )
        comp_home = sum(row.home_goals for row in train) / len(train)
        comp_away = sum(row.away_goals for row in train) / len(train)
        predictions_by_model = {name: [] for name in aggregate}
        for fixture in test:
            predictions_by_model["model_11_attack_defence"].append(
                attack_model.predict(home_team=fixture.home_team, away_team=fixture.away_team)
            )
            predictions_by_model["venue_split_shrinkage"].append(
                shrinkage_model.predict(home_team=fixture.home_team, away_team=fixture.away_team, competition=competition)
            )
            predictions_by_model["time_decayed_venue_split"].append(
                decay_model.predict(home_team=fixture.home_team, away_team=fixture.away_team, competition=competition)
            )
            predictions_by_model["competition_average"].append({
                "home_expected_goals": comp_home, "away_expected_goals": comp_away
            })
        fold_result = {"fold": index + 1, "cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
                       "training_rows": len(train), "test_rows": len(test), "models": {}}
        for name, model_predictions in predictions_by_model.items():
            pairs = [(float(p["home_expected_goals"]), float(p["away_expected_goals"]))
                     for p in model_predictions]
            fold_result["models"][name] = _score_predictions(test, pairs)
            aggregate[name].extend(zip(test, pairs, strict=True))
        folds.append(fold_result)

    overall = {}
    for name, values in aggregate.items():
        overall[name] = _score_predictions(
            [row for row, _ in values], [pair for _, pair in values]
        )
    return {
        "competition": competition,
        "fold_count": len(folds),
        "folds": folds,
        "overall": overall,
        "protocol": {
            "type": "rolling_origin_chronological",
            "training_requires_kickoff_and_result_availability_before_cutoff": True,
            "test_fixtures_are_strictly_after_fold_cutoff": True,
            "time_decay_half_life_days": decayed_half_life_days,
            "time_decay_prior_strength": decayed_prior_strength,
            "hyperparameter_selection": "half-life and prior strength must be selected on separate validation data",
            "market_scope": "over_2_5_only",
            "promotion_authorized": False,
        },
    }
