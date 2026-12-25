"""Strict outcome adapter from verified final scores to catalog market IDs.

Only markets derivable from full-time goals are supported. Event-statistics,
half-time and other markets fail closed rather than receiving fabricated labels.
"""
from __future__ import annotations

from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.models.market_targets import derive_market_targets


# Catalog identifiers mapped explicitly to canonical score-derived targets.
_SCORE_TARGETS = {
    "over_0_5": "over_0_5",
    "over_1_5": "over_1_5",
    "over_2_5": "over_2_5",
    "over_3_5": "over_3_5",
    "over_4_5": "over_4_5",
    "both_teams_to_score": "btts",
    "home_team_over_0_5": "home_over_0_5",
    "away_team_over_0_5": "away_over_0_5",
}


def derive_binary_market_outcome(market_id: str, home_goals: int, away_goals: int) -> bool:
    """Return the catalog market's 'over/yes' binary outcome from a final score.

    The caller must supply an independently verified full-time score. This
    function does not verify the source, settlement status, or licensing.
    """
    market = get_market(market_id)
    if market.probability_kind != "binary":
        raise ValueError(f"{market_id} is not a binary market")
    target_key = _SCORE_TARGETS.get(market_id)
    if target_key is None:
        raise ValueError(
            f"{market_id} requires event data or a dedicated settlement adapter; "
            "a full-time score is insufficient"
        )
    targets = derive_market_targets(home_goals, away_goals)
    value = targets[target_key]
    if market_id == "both_teams_to_score":
        if value not in {"yes", "no"}:
            raise TypeError(f"configured target for {market_id} is not yes/no")
        return value == "yes"
    if not isinstance(value, bool):
        raise TypeError(f"configured target for {market_id} is not boolean")
    return value
