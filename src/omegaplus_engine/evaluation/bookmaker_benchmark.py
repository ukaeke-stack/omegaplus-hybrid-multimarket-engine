"""Paired out-of-sample scoring against bookmaker fair odds."""
from __future__ import annotations
from collections.abc import Mapping, Sequence
from typing import Any
from omegaplus_engine.evaluation.metrics import multiclass_probability_metrics
from omegaplus_engine.markets.odds_analysis import bookmaker_fair_probabilities


def evaluate_model_against_bookmaker(
    market_id: str,
    outcomes: Sequence[str],
    model_probability_rows: Sequence[Mapping[str, float]],
    bookmaker_decimal_odds_rows: Sequence[Mapping[str, float]],
    *,
    labels: Sequence[str],
) -> dict[str, Any]:
    """Score model and de-vigged bookmaker distributions on identical outcomes."""
    if not isinstance(market_id, str) or not market_id.strip():
        raise ValueError("market_id must be a non-empty string")
    classes = tuple(labels)
    if len(classes) < 2 or len(set(classes)) != len(classes) or any(not isinstance(x, str) or not x for x in classes):
        raise ValueError("labels must contain at least two unique non-empty outcomes")
    if len(outcomes) != len(model_probability_rows) or len(outcomes) != len(bookmaker_decimal_odds_rows):
        raise ValueError("outcomes, model rows and bookmaker rows must have equal length")
    if not outcomes:
        raise ValueError("at least one paired observation is required")
    fair_rows = []
    for index, odds in enumerate(bookmaker_decimal_odds_rows):
        if not isinstance(odds, Mapping) or set(odds) != set(classes):
            raise ValueError(f"bookmaker odds row {index} must contain exactly the declared labels")
        fair_rows.append(bookmaker_fair_probabilities(odds)["fair_probabilities"])
    model_metrics = multiclass_probability_metrics(outcomes, model_probability_rows, labels=classes)
    bookmaker_metrics = multiclass_probability_metrics(outcomes, fair_rows, labels=classes)
    metrics = ("log_loss", "brier_score", "accuracy")
    deltas = {metric: model_metrics[metric] - bookmaker_metrics[metric] for metric in metrics}
    return {
        "market_id": market_id,
        "observations": len(outcomes),
        "outcome_contract": list(classes),
        "model_metrics": model_metrics,
        "bookmaker_fair_metrics": bookmaker_metrics,
        "model_minus_bookmaker": deltas,
        "interpretation": {
            "log_loss": "negative favours model; positive favours bookmaker",
            "brier_score": "negative favours model; positive favours bookmaker",
            "accuracy": "positive favours model; negative favours bookmaker",
        },
        "benchmark_method": "proportional_overround_normalization",
        "limitations": [
            "All rows must represent the same market contract and paired fixtures.",
            "Bookmaker odds must be complete and timestamp-matched to the decision.",
            "Caller must verify point-in-time provenance and catalogue outcome ordering.",
            "This comparison does not establish profitability or statistical significance.",
        ],
    }
