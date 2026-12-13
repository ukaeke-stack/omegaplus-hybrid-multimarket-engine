"""Convert decimal bookmaker odds into overround-adjusted fair probabilities.

Only ordinary mutually-exclusive, exhaustive win/loss outcomes are supported.
This does not settle pushes, voids, dead heats, or Asian quarter-lines.
"""
from __future__ import annotations

import math
from collections.abc import Mapping


def _positive_finite(value: float, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be finite and positive")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field} must be finite and positive") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{field} must be finite and positive")
    return number


def bookmaker_fair_probabilities(decimal_odds: Mapping[str, float]) -> dict:
    """Remove overround by proportional normalization; not a true-price oracle."""
    if not isinstance(decimal_odds, Mapping) or len(decimal_odds) < 2:
        raise ValueError("decimal_odds must contain at least two outcomes")
    if any(not isinstance(k, str) or not k.strip() for k in decimal_odds):
        raise ValueError("outcome identifiers must be non-empty strings")
    odds = {k: _positive_finite(v, f"odds[{k}]") for k, v in decimal_odds.items()}
    if any(v <= 1.0 for v in odds.values()):
        raise ValueError("decimal odds must be greater than 1.0")
    raw = {k: 1.0 / v for k, v in odds.items()}
    total = sum(raw.values())
    if not math.isfinite(total) or total <= 0:
        raise ValueError("invalid implied probability total")
    fair = {k: v / total for k, v in raw.items()}
    return {
        "decimal_odds": odds,
        "raw_implied_probabilities": raw,
        "overround": total - 1.0,
        "book_percentage": total * 100.0,
        "fair_probabilities": fair,
        "method": "proportional_overround_normalization",
        "outcome_count": len(odds),
    }


def compare_model_to_bookmaker(
    model_probabilities: Mapping[str, float],
    decimal_odds: Mapping[str, float],
) -> dict:
    """Compare a complete model distribution with a matching odds market."""
    if not isinstance(model_probabilities, Mapping) or not isinstance(decimal_odds, Mapping):
        raise ValueError("model probabilities and decimal odds must be mappings")
    if set(model_probabilities) != set(decimal_odds):
        raise ValueError("model and bookmaker outcomes must match exactly")
    model = {}
    for outcome, probability in model_probabilities.items():
        if isinstance(probability, bool):
            raise ValueError(f"model probability for {outcome} must be in [0, 1]")
        try:
            value = float(probability)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"model probability for {outcome} must be in [0, 1]") from exc
        if not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f"model probability for {outcome} must be in [0, 1]")
        model[outcome] = value
    if not math.isclose(sum(model.values()), 1.0, rel_tol=0.0, abs_tol=1e-8):
        raise ValueError("model probabilities must sum to 1")
    book = bookmaker_fair_probabilities(decimal_odds)
    comparisons = {}
    for outcome, probability in model.items():
        price = book["decimal_odds"][outcome]
        fair = book["fair_probabilities"][outcome]
        comparisons[outcome] = {
            "model_probability": probability,
            "bookmaker_fair_probability": fair,
            "probability_edge": probability - fair,
            "expected_net_return_per_unit": probability * price - 1.0,
            "decimal_odds": price,
        }
    return {
        "comparisons": comparisons,
        "bookmaker_overround": book["overround"],
        "book_percentage": book["book_percentage"],
        "de_vig_method": book["method"],
        "settlement_scope": "standard_win_loss_only",
    }
