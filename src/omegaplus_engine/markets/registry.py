"""Declared market capabilities; registry entries do not imply model availability."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class MarketStatus(StrEnum):
    AVAILABLE = "available"
    EXPERIMENTAL = "experimental"
    PLANNED = "planned"
    DISABLED = "disabled"


@dataclass(frozen=True, slots=True)
class MarketDefinition:
    market_id: str
    display_name: str
    family: str
    status: MarketStatus
    required_labels: tuple[str, ...]
    required_data: tuple[str, ...]
    model_strategy: str
    notes: str = ""


def _market(
    market_id: str,
    display_name: str,
    family: str,
    required_labels: tuple[str, ...],
    required_data: tuple[str, ...],
    strategy: str,
    status: MarketStatus = MarketStatus.PLANNED,
    notes: str = "",
) -> MarketDefinition:
    return MarketDefinition(
        market_id, display_name, family, status, required_labels,
        required_data, strategy, notes,
    )


_DEFINITIONS = (
    _market("over_2_5", "Over 2.5 Goals", "goals", ("final_score",), ("timestamped_fixtures", "versioned_results"), "expected_goals_score_distribution", MarketStatus.EXPERIMENTAL, "First specialist validation track; not yet production validated."),
    _market("under_2_5", "Under 2.5 Goals", "goals", ("final_score",), ("timestamped_fixtures", "versioned_results"), "complement_of_over_2_5", MarketStatus.EXPERIMENTAL, "Must be the complement of the same coherent score distribution."),
    _market("match_result_1x2", "Match Result (1X2)", "result", ("final_score",), ("timestamped_fixtures", "versioned_results"), "score_matrix"),
    _market("double_chance", "Double Chance", "result", ("final_score",), ("timestamped_fixtures", "versioned_results"), "derived_from_1x2"),
    _market("goals_totals", "Goals Over/Under 0.5–4.5", "goals", ("final_score",), ("timestamped_fixtures", "versioned_results"), "score_matrix"),
    _market("btts", "Both Teams To Score", "goals", ("final_score",), ("timestamped_fixtures", "versioned_results"), "score_matrix"),
    _market("correct_score", "Correct Score", "score", ("final_score",), ("timestamped_fixtures", "versioned_results"), "score_matrix"),
    _market("team_goals", "Team Goals", "goals", ("home_score", "away_score"), ("timestamped_fixtures", "versioned_results"), "team_goal_distributions"),
    _market("winning_margin", "Winning Margin", "result", ("final_score",), ("timestamped_fixtures", "versioned_results"), "score_matrix"),
    _market("half_time_result", "Half-time Result", "half_time", ("half_time_score",), ("half_time_scores",), "specialist_half_time_model"),
    _market("half_time_goals", "Half-time Goals", "half_time", ("half_time_score",), ("half_time_scores",), "specialist_half_time_model"),
    _market("half_time_btts", "Half-time BTTS", "half_time", ("half_time_score",), ("half_time_scores",), "specialist_half_time_model"),
    _market("half_time_full_time", "Half-time / Full-time", "half_time", ("half_time_score", "final_score"), ("half_time_scores", "final_scores"), "joint_half_full_time_model"),
    _market("asian_handicap", "Asian Handicap", "handicap", ("final_score",), ("timestamped_fixtures", "versioned_results"), "score_margin_distribution"),
    _market("european_handicap", "European Handicap", "handicap", ("final_score",), ("timestamped_fixtures", "versioned_results"), "score_margin_distribution"),
    _market("corners", "Corners", "corners", ("corner_counts",), ("team_match_corner_data",), "specialist_count_model"),
    _market("cards", "Cards", "discipline", ("card_counts",), ("team_discipline_data", "referee_data"), "specialist_count_model"),
)

MARKET_REGISTRY: dict[str, MarketDefinition] = {
    definition.market_id: definition for definition in _DEFINITIONS
}


def get_market(market_id: str) -> MarketDefinition:
    """Return a declared market or raise a clear error for unknown identifiers."""
    try:
        return MARKET_REGISTRY[market_id]
    except KeyError as exc:
        raise KeyError(f"Unknown market_id: {market_id}") from exc


def markets_by_status(status: MarketStatus) -> tuple[MarketDefinition, ...]:
    return tuple(item for item in MARKET_REGISTRY.values() if item.status is status)
