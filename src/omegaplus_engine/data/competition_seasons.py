"""Competition-season identity and date-aware season metadata."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re

_SEASON_ID = re.compile(r"^[a-z0-9][a-z0-9._:-]{1,127}$")
_SEASON_STATUSES = frozenset({"unknown", "scheduled", "in_progress", "completed"})


@dataclass(frozen=True, slots=True)
class CompetitionSeason:
    """A season belongs to exactly one sport-scoped competition identity."""

    sport_id: str
    competition_id: str
    season_id: str
    label: str
    start_date: date | None = None
    end_date: date | None = None
    status: str = "unknown"
    source_reference: str | None = None

    def __post_init__(self) -> None:
        from omegaplus_engine.sports.catalog import get_sport

        get_sport(self.sport_id)
        for field_name in ("competition_id", "label"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be non-empty")
        if not isinstance(self.season_id, str) or not _SEASON_ID.fullmatch(self.season_id):
            raise ValueError("season_id must be a stable lowercase identifier")
        if self.start_date is not None and not isinstance(self.start_date, date):
            raise ValueError("start_date must be a date when supplied")
        if self.end_date is not None and not isinstance(self.end_date, date):
            raise ValueError("end_date must be a date when supplied")
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date cannot precede start_date")
        if self.status not in _SEASON_STATUSES:
            raise ValueError(f"status must be one of {sorted(_SEASON_STATUSES)}")
        if self.source_reference is not None and not self.source_reference.strip():
            raise ValueError("source_reference must be non-empty when supplied")

    @property
    def identity(self) -> tuple[str, str, str]:
        return self.sport_id, self.competition_id, self.season_id
