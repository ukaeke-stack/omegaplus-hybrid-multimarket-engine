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
) -> dict:
    """Evaluate one exact binary/categorical catalogue contract.

    Labels are integer positions in the catalogue's declared outcome order.
    Overlapping event-set markets are rejected because their selections are not
    one mutually-exclusive normalized class distribution.
    """
    market = get_market(market_id)
    if market.probability_kind not in {"binary", "categorical"}:
        raise ValueError(
            f"market {market_id!r} uses {market.probability_kind!r}; "
            "calibration requires mutually exclusive categorical outcomes"
        )
    expected_width = len(market.outcomes)
    for name, labels, rows in (
        ("calibration", calibration_labels, calibration_probabilities),
        ("test", test_labels, test_probabilities),
    ):
        if len(labels) != len(rows):
            raise ValueError(f"{name} labels and probabilities must have equal length")
        for index, row in enumerate(rows):
            if len(row) != expected_width:
                raise ValueError(
                    f"{name}_probabilities[{index}] must contain {expected_width} "
                    f"outcomes for market {market_id!r}"
                )
        for index, label in enumerate(labels):
            if isinstance(label, bool) or not isinstance(label, int) or not 0 <= label < expected_width:
                raise ValueError(f"{name}_labels[{index}] is outside the market outcome range")

    result = evaluate_temperature_calibration(
        calibration_labels,
        calibration_probabilities,
        test_labels,
        test_probabilities,
        calibration_end_utc=calibration_end_utc,
        test_start_utc=test_start_utc,
        minimum_calibration_samples=minimum_calibration_samples,
    )
    result["market"] = {
        "market_id": market.market_id,
        "label": market.label,
        "probability_kind": market.probability_kind,
        "outcomes": list(market.outcomes),
        "lifecycle_status": market.status,
    }
    result["evaluation_scope"] = (
        "One market contract only. Do not generalize this result to another market, "
        "line, competition, season, or future period."
    )
    return result
