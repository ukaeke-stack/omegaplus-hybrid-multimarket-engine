"""Explicit market definitions; planned markets cannot emit predictions."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MarketDefinition:
    market_id: str
    label: str
    family: str
    outcomes: tuple[str, ...]
    probability_kind: str
    status: str
    settlement_basis: str
    description: str

    def __post_init__(self) -> None:
        if not self.market_id or not self.label or not self.family:
            raise ValueError("market identity fields must be non-empty")
        if len(self.outcomes) < 2 or len(set(self.outcomes)) != len(self.outcomes):
            raise ValueError("market outcomes must contain at least two unique values")
        if self.probability_kind not in {"binary", "categorical", "event_set"}:
            raise ValueError("unsupported probability_kind")
        if self.status not in {"research", "planned"}:
            raise ValueError("market status must be research or planned")
        if self.probability_kind == "binary" and len(self.outcomes) != 2:
            raise ValueError("binary markets must define exactly two outcomes")


_RESEARCH = "research"
_PLANNED = "planned"

_MARKETS = (
    MarketDefinition("over_2_5", "Total goals over/under 2.5", "goals_total", ("over", "under"), "binary", _RESEARCH, "90 minutes plus stoppage time; extra time excluded", "Initial research market; not approved for live use."),
    MarketDefinition("over_0_5", "Total goals over/under 0.5", "goals_total", ("over", "under"), "binary", _PLANNED, "90 minutes plus stoppage time; extra time excluded", "Separate line-specific model and evaluation required."),
    MarketDefinition("over_1_5", "Total goals over/under 1.5", "goals_total", ("over", "under"), "binary", _PLANNED, "90 minutes plus stoppage time; extra time excluded", "Separate line-specific model and evaluation required."),
    MarketDefinition("over_3_5", "Total goals over/under 3.5", "goals_total", ("over", "under"), "binary", _PLANNED, "90 minutes plus stoppage time; extra time excluded", "Separate line-specific model and evaluation required."),
    MarketDefinition("over_4_5", "Total goals over/under 4.5", "goals_total", ("over", "under"), "binary", _PLANNED, "90 minutes plus stoppage time; extra time excluded", "Separate line-specific model and evaluation required."),
    MarketDefinition("match_result_1x2", "Full-time match result", "result", ("home", "draw", "away"), "categorical", _PLANNED, "Regulation time including stoppage time", "Three-way 1X2 result."),
    MarketDefinition("double_chance", "Full-time double chance", "result", ("home_or_draw", "draw_or_away", "home_or_away"), "event_set", _PLANNED, "Regulation time including stoppage time", "Three overlapping selections; each probability is the union of two 1X2 outcomes and the selections do not sum to one."),
    MarketDefinition("draw_no_bet", "Draw no bet", "result", ("home", "away"), "categorical", _PLANNED, "Regulation time; draw is void", "Two-way outcome with draw void settlement."),
    MarketDefinition("both_teams_to_score", "Both teams to score", "goals_team", ("yes", "no"), "binary", _PLANNED, "Both teams score at least one regulation-time goal", "BTTS yes/no."),
    MarketDefinition("home_team_over_0_5", "Home team over/under 0.5 goals", "goals_team", ("over", "under"), "binary", _PLANNED, "Home team regulation-time goals", "Team-specific total goals line."),
    MarketDefinition("away_team_over_0_5", "Away team over/under 0.5 goals", "goals_team", ("over", "under"), "binary", _PLANNED, "Away team regulation-time goals", "Team-specific total goals line."),
    MarketDefinition("half_time_result", "Half-time result", "half_time", ("home", "draw", "away"), "categorical", _PLANNED, "Half-time score at end of first-half stoppage time", "Three-way half-time result."),
    MarketDefinition("half_time_full_time", "Half-time/full-time result", "half_time", ("HH", "HD", "HA", "DH", "DD", "DA", "AH", "AD", "AA"), "categorical", _PLANNED, "Half-time and full-time regulation results", "Nine-outcome HT/FT market."),
    MarketDefinition("total_corners_9_5", "Total corners over/under 9.5", "corners", ("over", "under"), "binary", _PLANNED, "Provider-defined corner settlement; source rules required", "Requires a separately governed corners dataset."),
    MarketDefinition("total_cards_4_5", "Total cards over/under 4.5", "cards", ("over", "under"), "binary", _PLANNED, "Provider-defined card settlement; source rules required", "Requires a separately governed cards dataset."),
    MarketDefinition("total_shots_over_under", "Total match shots over/under", "shots_total", ("over", "under"), "binary", _PLANNED, "Full-match total shots by the selected event-data provider; regulation time including stoppage time, extra time excluded unless the offer explicitly states otherwise", "Dormant discovery candidate. The numeric line and provider's shot definition are offer-level contract fields; no prediction or model is enabled."),
    MarketDefinition("total_shots_on_target_over_under", "Total match shots on target over/under", "shots_on_target", ("over", "under"), "binary", _PLANNED, "Full-match total shots on target by the selected event-data provider; regulation time including stoppage time, extra time excluded unless the offer explicitly states otherwise", "Dormant discovery candidate. Provider rules for blocked shots, woodwork and goalkeeper saves must be reconciled before eligibility; no prediction or model is enabled."),
    MarketDefinition("home_team_shots_over_under", "Home team shots over/under", "team_shots", ("over", "under"), "binary", _PLANNED, "Home team full-match shots per selected event-data provider; regulation time including stoppage time, extra time excluded unless the offer explicitly states otherwise", "Dormant discovery candidate; line and provider shot definition are offer-level contract fields; no prediction or model is enabled."),
    MarketDefinition("away_team_shots_over_under", "Away team shots over/under", "team_shots", ("over", "under"), "binary", _PLANNED, "Away team full-match shots per selected event-data provider; regulation time including stoppage time, extra time excluded unless the offer explicitly states otherwise", "Dormant discovery candidate; line and provider shot definition are offer-level contract fields; no prediction or model is enabled."),
    MarketDefinition("home_team_shots_on_target_over_under", "Home team shots on target over/under", "team_shots_on_target", ("over", "under"), "binary", _PLANNED, "Home team full-match shots on target per selected event-data provider; regulation time including stoppage time, extra time excluded unless the offer explicitly states otherwise", "Dormant discovery candidate; reconcile blocked attempts, woodwork, goalkeeper saves and provider corrections; no prediction or model is enabled."),
    MarketDefinition("away_team_shots_on_target_over_under", "Away team shots on target over/under", "team_shots_on_target", ("over", "under"), "binary", _PLANNED, "Away team full-match shots on target per selected event-data provider; regulation time including stoppage time, extra time excluded unless the offer explicitly states otherwise", "Dormant discovery candidate; reconcile blocked attempts, woodwork, goalkeeper saves and provider corrections; no prediction or model is enabled."),
    MarketDefinition("home_team_shots_first_half_over_under", "Home team first half shots over/under", "team_shots_half", ("over", "under"), "binary", _PLANNED, "Home team first half shots per selected event-data provider; first-half stoppage time included for first half; extra time excluded", "Dormant discovery candidate; half-specific event timestamps and provider shot definition are required; no prediction or model is enabled."),
    MarketDefinition("home_team_shots_second_half_over_under", "Home team second half shots over/under", "team_shots_half", ("over", "under"), "binary", _PLANNED, "Home team second half shots per selected event-data provider; first-half stoppage time included for first half; extra time excluded", "Dormant discovery candidate; half-specific event timestamps and provider shot definition are required; no prediction or model is enabled."),
    MarketDefinition("away_team_shots_first_half_over_under", "Away team first half shots over/under", "team_shots_half", ("over", "under"), "binary", _PLANNED, "Away team first half shots per selected event-data provider; first-half stoppage time included for first half; extra time excluded", "Dormant discovery candidate; half-specific event timestamps and provider shot definition are required; no prediction or model is enabled."),
    MarketDefinition("away_team_shots_second_half_over_under", "Away team second half shots over/under", "team_shots_half", ("over", "under"), "binary", _PLANNED, "Away team second half shots per selected event-data provider; first-half stoppage time included for first half; extra time excluded", "Dormant discovery candidate; half-specific event timestamps and provider shot definition are required; no prediction or model is enabled."),
    MarketDefinition("correct_score", "Correct score", "scoreline", ("home_win_score", "draw_score", "away_win_score"), "event_set", _PLANNED, "Exact regulation-time scoreline", "Scoreline classes require a separately specified score grid."),
    MarketDefinition("asian_handicap", "Asian handicap", "handicap", ("home_cover", "push", "away_cover"), "categorical", _PLANNED, "Line-specific handicap settlement", "Each handicap line is a distinct contract and dataset target."),
)

_MARKET_BY_ID = {market.market_id: market for market in _MARKETS}


def list_markets(*, status: str | None = None) -> tuple[MarketDefinition, ...]:
    """Return the immutable catalogue, optionally filtered by lifecycle status."""
    if status is not None and status not in {_RESEARCH, _PLANNED}:
        raise ValueError("status must be research or planned")
    return tuple(market for market in _MARKETS if status is None or market.status == status)


def get_market(market_id: str) -> MarketDefinition:
    """Resolve one exact market identifier; never guess a nearby market."""
    try:
        return _MARKET_BY_ID[market_id]
    except KeyError as exc:
        raise KeyError(f"Unknown market_id: {market_id}") from exc
