"""Convert decimal bookmaker odds into overround-adjusted fair probabilities.

This module handles ordinary mutually exclusive, exhaustive outcomes. It does
not settle Asian quarter-lines, pushes, dead heats, or void/refund contracts.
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
    """Remove the bookmaker overround using proportional normalization.

    Input keys are canonical outcome identifiers and values are decimal odds.
    Proportional normalization is transparent, but it is not guaranteed to
    recover the bookmaker's true margin allocation or the market's true odds.
    """
    if not isinstance(decimal_odds, Mapping) or len(decimal_odds) < 2:
        raise ValueError("decimal_odds must contain at least two outcomes")
    if any(not isinstance(key, str) or not key.strip() for key in decimal_odds):
        raise ValueError("outcome identifiers must be non-empty strings")

    odds = {key: _positive_finite(value, f"odds[{key}]") for key, value in decimal_odds.items()}
    if any(value <= 1.0 for value in odds.values()):
        raise ValueError("decimal odds must be greater than 1.0")

    raw = {key: 1.0 / value for key, value in odds.items()}
    overround = sum(raw.values())
    if not math.isfinite(overround) or overround <= 0:
        raise ValueError("invalid implied probability total")
    fair = {key: value / overround for key, value in raw.items()}
    return {
        "decimal_odds": odds,
        "raw_implied_probabilities": raw,
        "overround": overround - 1.0,
        "book_percentage": overround * 100.0,
        "fair_probabilities": fair,
        "method": "proportional_overround_normalization",
        "outcome_count": len(odds),
    }


def compare_model_to_bookmaker(
    model_probabilities: Mapping[str, float],
    decimal_odds: Mapping[str, float],
) -> dict:
    """Compare a complete model distribution with a matching odds market.

    Expected net return is per unit stake for a standard win/loss contract;
    markets with void, push, half-win, or half-loss settlement are unsupported.
    """
    if not isinstance(model_probabilities, Mapping) or set(model_probabilities) != set(decimal_odds):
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
    for outcome, model_probability in model.items():
        odds = book["decimal_odds"][outcome]
        fair_probability = book["fair_probabilities"][outcome]
        comparisons[outcome] = {
            "model_probability": model_probability,
            "bookmaker_fair_probability": fair_probability,
            "probability_edge": model_probability - fair_probability,
            "expected_net_return_per_unit": model_probability * odds - 1.0,
            "decimal_odds": odds,
        }
    return {
        "comparisons": comparisons,
        "bookmaker_overround": book["overround"],
        "book_percentage": book["book_percentage"],
        "de_vig_method": book["method"],
        "settlement_scope": "standard_win_loss_only",
    }
