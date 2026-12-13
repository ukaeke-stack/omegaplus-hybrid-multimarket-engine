"""Strict chronological generation of comparable forecasts for multiple markets."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from omegaplus_engine.data.availability import ResultAvailability
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.schema_v2 import CanonicalResultVersion
from omegaplus_engine.evaluation.backtest import (
    ForecastRow, evaluate_comparable_forecasts,
)
from omegaplus_engine.evaluation.model_predictors import make_model_predictor
from omegaplus_engine.evaluation.walk_forward import (
    WalkForwardForecast, generate_walk_forward_forecasts,
)

_BINARY_MARKET_KEYS = {
    "over_0_5": "over_0_5",
    "over_1_5": "over_1_5",
    "over_2_5": "over_2_5",
    "over_3_5": "over_3_5",
    "over_4_5": "over_4_5",
    "btts": "btts_yes",
    "home_win": "home_win",
    "draw": "draw",
    "away_win": "away_win",
}


def _market_outcome(forecast: WalkForwardForecast, market: str) -> str:
    home, away = forecast.actual_home_goals, forecast.actual_away_goals
    if market == "1x2":
        return "H" if home > away else "D" if home == away else "A"
    total = home + away
    if market.startswith("over_"):
        threshold = float(market.removeprefix("over_").replace("_", "."))
        return "yes" if total > threshold else "no"
    if market == "btts":
        return "yes" if home > 0 and away > 0 else "no"
    if market == "home_win":
        return "yes" if home > away else "no"
    if market == "draw":
        return "yes" if home == away else "no"
    if market == "away_win":
        return "yes" if away > home else "no"
    raise ValueError(f"unsupported market {market!r}")


def _market_probabilities(
    forecast: WalkForwardForecast, market: str,
) -> dict[str, float]:
    source = forecast.probabilities
    if market == "1x2":
        result = {
            "H": float(source["home_win"]),
            "D": float(source["draw"]),
            "A": float(source["away_win"]),
        }
    else:
        key = _BINARY_MARKET_KEYS.get(market)
        if key is None:
            raise ValueError(f"unsupported market {market!r}")
        positive = float(source[key])
        result = {"no": 1.0 - positive, "yes": positive}
    return result


def forecast_rows_for_model(
    model_name: str,
    forecasts: Sequence[WalkForwardForecast],
    markets: Sequence[str],
) -> tuple[ForecastRow, ...]:
    """Convert one model's scoreline-derived forecasts into settled market rows."""
    if not model_name.strip():
        raise ValueError("model_name must be non-empty")
    if not markets or len(set(markets)) != len(markets):
        raise ValueError("markets must be a non-empty sequence without duplicates")
    rows: list[ForecastRow] = []
    for forecast in forecasts:
        for market in markets:
            probabilities = _market_probabilities(forecast, market)
            outcome = _market_outcome(forecast, market)
            if outcome not in probabilities:
                raise ValueError(f"outcome {outcome!r} missing from {market!r} probability classes")
            rows.append(ForecastRow(
                model=model_name,
                match_id=forecast.match_id,
                market=market,
                outcome=outcome,
                probabilities=probabilities,
            ))
    return tuple(rows)


def run_chronological_multimarket_backtest(
    history: Sequence[MatchRecord],
    test_fixtures: Sequence[MatchRecord],
    *,
    candidates: Mapping[str, Mapping[str, Any]],
    markets: Sequence[str],
    availability_ledger: Sequence[ResultAvailability],
    result_versions: Sequence[CanonicalResultVersion],
    minimum_training_rows: int = 30,
) -> dict[str, Any]:
    """Generate and score strict evidence-backed rolling-origin forecasts.

    Every fixture prediction is generated from results evidenced as publicly
    available by that fixture's kickoff cutoff. No random split is performed.
    All candidate models are evaluated on the same test fixtures; the scoring
    layer further intersects coverage within each market. This is final-period
    evaluation only: candidates and parameters must be frozen beforehand.
    """
    if not candidates:
        raise ValueError("at least one frozen candidate configuration is required")
    if not test_fixtures:
        raise ValueError("test_fixtures must not be empty")
    if not availability_ledger:
        raise ValueError("strict chronological backtesting requires result availability evidence")
    if result_versions is None:
        raise ValueError("strict chronological backtesting requires result-version score snapshots")
    if not markets or len(set(markets)) != len(markets):
        raise ValueError("markets must be a non-empty sequence without duplicates")

    all_rows: list[ForecastRow] = []
    model_counts: dict[str, int] = {}
    for candidate_name, config in candidates.items():
        if not isinstance(candidate_name, str) or not candidate_name.strip():
            raise ValueError("candidate names must be non-empty strings")
        if not isinstance(config, Mapping):
            raise TypeError(f"candidate {candidate_name!r} config must be a mapping")
        values = dict(config)
        model_name = values.pop("model_name", None)
        rho = values.pop("rho", 0.0)
        weight = values.pop("dixon_coles_weight", 0.5)
        if values:
            raise ValueError(f"candidate {candidate_name!r} has unsupported keys: {sorted(values)}")
        predictor = make_model_predictor(
            model_name, rho=rho, dixon_coles_weight=weight,
        )
        forecasts = generate_walk_forward_forecasts(
            history,
            test_fixtures,
            predictor=predictor,
            minimum_training_rows=minimum_training_rows,
            availability_ledger=availability_ledger,
            require_result_availability=True,
            result_versions=result_versions,
        )
        converted = forecast_rows_for_model(candidate_name, forecasts, markets)
        all_rows.extend(converted)
        model_counts[candidate_name] = len(forecasts)

    report = evaluate_comparable_forecasts(tuple(all_rows))
    report["execution"] = {
        "mode": "strict_rolling_origin",
        "result_availability_required": True,
        "result_version_snapshots_required": True,
        "test_fixture_count": len(test_fixtures),
        "model_fixture_counts": model_counts,
        "minimum_training_rows": minimum_training_rows,
        "markets_requested": list(markets),
        "candidate_parameters_must_be_frozen_before_test": True,
    }
    return report
