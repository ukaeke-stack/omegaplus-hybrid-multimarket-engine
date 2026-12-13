"""Validation-only candidate selection using pre-generated walk-forward forecasts."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from omegaplus_engine.evaluation.metrics import binary_probability_metrics
from omegaplus_engine.evaluation.walk_forward import WalkForwardForecast

BinaryMarket = Literal[
    "over_0_5", "over_1_5", "over_2_5", "over_3_5", "over_4_5",
    "btts", "home_win", "draw", "away_win",
]


def binary_market_outcome(forecast: WalkForwardForecast, market: BinaryMarket) -> int:
    """Derive a settled binary market outcome from a forecast's final score."""
    home, away = forecast.actual_home_goals, forecast.actual_away_goals
    total = home + away
    if market.startswith("over_"):
        threshold = float(market.removeprefix("over_").replace("_", "."))
        return int(total > threshold)
    if market == "btts":
        return int(home > 0 and away > 0)
    if market == "home_win":
        return int(home > away)
    if market == "draw":
        return int(home == away)
    if market == "away_win":
        return int(away > home)
    raise ValueError(f"unsupported binary market: {market}")


def select_validation_candidate(
    candidate_forecasts: Mapping[str, Sequence[WalkForwardForecast]],
    *,
    probability_key: str,
    market: BinaryMarket,
    objective: Literal["log_loss", "brier_score"] = "log_loss",
    calibration_bins: int = 10,
) -> dict[str, Any]:
    """Select the lowest-loss candidate on validation forecasts only.

    Candidate forecasts must cover exactly the same fixtures in the same order.
    This function deliberately accepts no test-set input. The caller is
    responsible for generating these forecasts on the validation period and
    freezing the selected configuration before final-test evaluation.
    """
    if not candidate_forecasts:
        raise ValueError("at least one validation candidate is required")
    if objective not in ("log_loss", "brier_score"):
        raise ValueError("objective must be log_loss or brier_score")

    names = list(candidate_forecasts)
    reference = list(candidate_forecasts[names[0]])
    if not reference:
        raise ValueError("validation forecasts must not be empty")
    reference_ids = [(row.match_id, row.kickoff_utc) for row in reference]
    if len({row.match_id for row in reference}) != len(reference):
        raise ValueError("validation forecasts contain duplicate fixture IDs")

    results: dict[str, Any] = {}
    for name in names:
        forecasts = list(candidate_forecasts[name])
        if [(row.match_id, row.kickoff_utc) for row in forecasts] != reference_ids:
            raise ValueError("all candidates must use identical validation fixtures in identical order")
        if [
            (row.actual_home_goals, row.actual_away_goals) for row in forecasts
        ] != [
            (row.actual_home_goals, row.actual_away_goals) for row in reference
        ]:
            raise ValueError("candidate forecasts disagree on settled validation scores")
        outcomes = [binary_market_outcome(row, market) for row in forecasts]
        try:
            probabilities = [row.probabilities[probability_key] for row in forecasts]
        except KeyError as exc:
            raise ValueError(f"candidate {name!r} lacks probability key {probability_key!r}") from exc
        metrics = binary_probability_metrics(
            outcomes, probabilities, calibration_bins=calibration_bins
        )
        results[name] = metrics

    selected = min(names, key=lambda name: results[name][objective])
    return {
        "selected_candidate": selected,
        "market": market,
        "probability_key": probability_key,
        "objective": objective,
        "validation_observations": results[selected]["observations"],
        "candidate_metrics": results,
        "selection_scope": "validation_only",
        "final_test_evaluated": False,
    }
