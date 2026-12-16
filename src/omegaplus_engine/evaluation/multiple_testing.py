"""Family-wise error control for pre-registered Over 2.5 candidate tests.

The Holm step-down procedure adjusts externally computed valid p-values. This
module does not generate p-values, select a champion, or authorize promotion.
"""
from __future__ import annotations

from collections.abc import Mapping
import math


def holm_adjust_pvalues(
    p_values: Mapping[str, float],
    *,
    family_alpha: float = 0.05,
) -> dict:
    """Return Holm-adjusted p-values and family-wise rejection decisions.

    Hypothesis IDs must be declared before examining holdout outcomes. The
    caller is responsible for supplying valid p-values from a pre-specified
    test family; adjusted values cannot repair invalid or selectively reported
    tests.
    """
    if not isinstance(p_values, Mapping) or not p_values:
        raise ValueError("p_values must be a non-empty mapping")
    if not isinstance(family_alpha, (int, float)) or isinstance(family_alpha, bool):
        raise ValueError("family_alpha must be finite and between 0 and 1")
    alpha = float(family_alpha)
    if not math.isfinite(alpha) or not 0 < alpha < 1:
        raise ValueError("family_alpha must be finite and between 0 and 1")

    validated: dict[str, float] = {}
    for hypothesis_id, value in p_values.items():
        if not isinstance(hypothesis_id, str) or not hypothesis_id.strip():
            raise ValueError("hypothesis IDs must be non-empty strings")
        if isinstance(value, bool):
            raise ValueError(f"p-value for {hypothesis_id} must be finite and in [0, 1]")
        try:
            probability = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(
                f"p-value for {hypothesis_id} must be finite and in [0, 1]"
            ) from exc
        if not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ValueError(f"p-value for {hypothesis_id} must be finite and in [0, 1]")
        validated[hypothesis_id] = probability

    ordered = sorted(validated.items(), key=lambda item: (item[1], item[0]))
    count = len(ordered)
    running_adjusted = 0.0
    adjusted: dict[str, float] = {}
    decisions: dict[str, bool] = {}
    for rank, (hypothesis_id, p_value) in enumerate(ordered):
        multiplier = count - rank
        running_adjusted = max(running_adjusted, min(1.0, multiplier * p_value))
        adjusted[hypothesis_id] = running_adjusted
        decisions[hypothesis_id] = running_adjusted <= alpha

    return {
        "method": "holm_bonferroni_step_down",
        "family_alpha": alpha,
        "hypothesis_count": count,
        "adjusted_p_values": adjusted,
        "reject_at_family_alpha": decisions,
        "ordered_hypothesis_ids": [key for key, _ in ordered],
        "status": "multiple_testing_adjustment_only",
        "champion_selected": False,
        "promotion_eligible": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "The caller must pre-register the complete hypothesis family before examining evaluation outcomes.",
            "Input p-values must be valid for their pre-specified tests; adjustment cannot correct selective reporting, test-set reuse, invalid assumptions, or data leakage.",
            "Family-wise rejection is not evidence of practical value, prospective stability, or profitability.",
            "This function does not rank models for deployment or select a production champion.",
        ],
    }
