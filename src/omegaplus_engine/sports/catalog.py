"""Sport-neutral domain catalogue for independently implemented sport engines.

The catalogue describes event structure only. It does not imply that a sport,
market, provider feed, model, or forecast is enabled or validated.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable


_SPORT_ID = re.compile(r"^[a-z][a-z0-9_]{1,47}$")
_LIFECYCLE = frozenset({"research", "planned"})


@dataclass(frozen=True, slots=True)
class SportDefinition:
    sport_id: str
    label: str
    participant_type: str
    participants_per_event: int
    scoring_unit: str
    periods: tuple[str, ...]
    regulation_periods: int
    status: str
    market_families: tuple[str, ...]

    def __post_init__(self) -> None:
        if not _SPORT_ID.fullmatch(self.sport_id):
            raise ValueError("sport_id must be a stable lowercase identifier")
        if not self.label.strip() or not self.participant_type.strip() or not self.scoring_unit.strip():
            raise ValueError("sport label, participant type and scoring unit must be non-empty")
        if self.participants_per_event < 2:
            raise ValueError("an event must have at least two participants")
        if not self.periods or any(not p.strip() for p in self.periods):
            raise ValueError("periods must contain non-empty labels")
        if not 1 <= self.regulation_periods <= len(self.periods):
            raise ValueError("regulation_periods must be within the declared periods")
        if self.status not in _LIFECYCLE:
            raise ValueError("status must be research or planned")
        if len(set(self.market_families)) != len(self.market_families) or any(
            not family.strip() for family in self.market_families
        ):
            raise ValueError("market_families must be unique non-empty values")


class SportRegistry:
    """Explicit registry; registration never replaces an existing sport."""

    def __init__(self, definitions: Iterable[SportDefinition] = ()) -> None:
        self._definitions: dict[str, SportDefinition] = {}
        for definition in definitions:
            self.register(definition)

    def register(self, definition: SportDefinition) -> None:
        if definition.sport_id in self._definitions:
            raise ValueError(f"Sport already registered: {definition.sport_id}")
        self._definitions[definition.sport_id] = definition

    def get(self, sport_id: str) -> SportDefinition:
        try:
            return self._definitions[sport_id]
        except KeyError as exc:
            raise KeyError(f"Unknown sport_id: {sport_id}") from exc

    def list(self, *, status: str | None = None) -> tuple[SportDefinition, ...]:
        if status is not None and status not in _LIFECYCLE:
            raise ValueError("status must be research or planned")
        return tuple(
            definition for definition in self._definitions.values()
            if status is None or definition.status == status
        )


SPORTS = SportRegistry((
    SportDefinition(
        "football", "Association football", "team", 2, "goals",
        ("first_half", "second_half", "extra_time_first_half", "extra_time_second_half", "penalties"),
        2, "research",
        ("result", "goals_total", "goals_team", "half_time", "scoreline", "corners", "cards", "shots_total", "shots_on_target", "team_shots", "team_shots_on_target", "team_shots_half", "handicap"),
    ),
    SportDefinition(
        "basketball", "Basketball", "team", 2, "points",
        ("quarter_1", "quarter_2", "quarter_3", "quarter_4", "overtime"),
        4, "planned", ("moneyline", "spread", "total_points", "player_props"),
    ),
    SportDefinition(
        "tennis", "Tennis", "player_or_pair", 2, "games",
        ("set_1", "set_2", "set_3", "set_4", "set_5", "match_tiebreak"),
        5, "planned", ("match_winner", "set_winner", "total_games", "handicap", "player_props"),
    ),
    SportDefinition(
        "baseball", "Baseball", "team", 2, "runs",
        ("inning_1", "inning_2", "inning_3", "inning_4", "inning_5", "inning_6", "inning_7", "inning_8", "inning_9", "extra_innings"),
        9, "planned", ("moneyline", "run_line", "total_runs", "player_props"),
    ),
    SportDefinition(
        "cricket", "Cricket", "team", 2, "runs",
        ("innings_1", "innings_2", "super_over"),
        2, "planned", ("match_winner", "innings_total", "top_batter", "top_bowler"),
    ),
    SportDefinition(
        "ice_hockey", "Ice hockey", "team", 2, "goals",
        ("period_1", "period_2", "period_3", "overtime", "shootout"),
        3, "planned", ("moneyline", "puck_line", "total_goals", "player_props"),
    ),
    SportDefinition(
        "american_football", "American football", "team", 2, "points",
        ("quarter_1", "quarter_2", "quarter_3", "quarter_4", "overtime"),
        4, "planned", ("moneyline", "spread", "total_points", "player_props"),
    ),
))


def list_sports(*, status: str | None = None) -> tuple[SportDefinition, ...]:
    """Return sport definitions; planned sports are catalogue entries, not active engines."""
    return SPORTS.list(status=status)


def get_sport(sport_id: str) -> SportDefinition:
    """Resolve one exact sport identifier."""
    return SPORTS.get(sport_id)
