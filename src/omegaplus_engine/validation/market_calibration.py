"""Market-catalogue-aware wrapper for chronological probability calibration."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.validation.calibration_evaluation import evaluate_temperature_calibration


def evaluate_market_calibration(
    market_id: str,
    calibration_labels: Sequence[int],
    calibration_probabilities: Sequence[Sequence[float]],
    test_labels: Sequence[int],
    test_probabilities: Sequence[Sequence[float]],
    *,
    calibration_end_utc: datetime,
    test_start_utc: datetime,
    minimum_calibration_samples: int = 20,
    calibration_bins: int = 10,
) -> dict:
    """Evaluate one categorical/binary market against its declared outcome schema.

    Event-set markets (for example overlapping double-chance selections) are
    deliberately rejected: their outcomes are not mutually exclusive and
    cannot be represented as one normalized multiclass distribution.
    """
    market = get_market(market_id)
    if market.probability_kind not in {"binary", "categorical"}:
        raise ValueError(
            f"market {market_id!r} uses {market.probability_kind!r}; "
            "this evaluator requires mutually exclusive categorical outcomes"
        )
    expected_classes = len(market.outcomes)
    for name, rows in (
        ("calibration_probabilities", calibration_probabilities),
        ("test_probabilities", test_probabilities),
    ):
        for index, row in enumerate(rows):
            if len(row) != expected_classes:
                raise ValueError(
                    f"{name}[{index}] must contain {expected_classes} outcomes "
                    f"for market {market_id!r}"
                )

    result = evaluate_temperature_calibration(
        calibration_labels,
        calibration_probabilities,
        test_labels,
        test_probabilities,
        calibration_end_utc=calibration_end_utc,
        test_start_utc=test_start_utc,
        minimum_calibration_samples=minimum_calibration_samples,
        calibration_bins=calibration_bins,
    )
    result["market"] = {
        "market_id": market.market_id,
        "label": market.label,
        "probability_kind": market.probability_kind,
        "outcomes": list(market.outcomes),
        "lifecycle_status": market.status,
    }
    result["evaluation_scope"] = (
        "One market contract only; results must not be generalized to other "
        "markets, lines, competitions, or future periods."
    )
    return result
