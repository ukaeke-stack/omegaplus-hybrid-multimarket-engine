"""Point-in-time contracts for match statistics, odds, availability and context."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import math
from typing import Any, Iterable

DOMAINS = frozenset({
    "team_statistics", "player_statistics", "lineups", "injuries_suspensions",
    "pre_match_odds", "in_play_odds", "news", "weather", "match_events",
})
SCOPES = frozenset({"match", "team", "player", "competition"})
PERMISSION_STATES = frozenset({"unknown", "commercial_approved", "restricted"})


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _scalar(value: Any) -> bool:
    if value is None or isinstance(value, (str, bool, int)):
        return True
    return isinstance(value, float) and math.isfinite(value)


@dataclass(frozen=True, slots=True)
class PointInTimeObservation:
    """One sourced fact with event time, availability time and explicit rights state."""

    observation_id: str
    target_match_id: str
    domain: str
    feature_key: str
    scope_type: str
    scope_id: str
    value: Any
    observed_at: datetime
    available_at: datetime
    source_id: str
    source_url: str
    licence_reference: str
    availability_evidence_ref: str
    commercial_use_status: str = "unknown"

    def __post_init__(self) -> None:
        for field in (
            "observation_id", "target_match_id", "feature_key", "scope_id",
            "source_id", "source_url", "licence_reference", "availability_evidence_ref",
        ):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        if self.domain not in DOMAINS:
            raise ValueError(f"unsupported domain: {self.domain}")
        if self.scope_type not in SCOPES:
            raise ValueError(f"unsupported scope_type: {self.scope_type}")
        if self.commercial_use_status not in PERMISSION_STATES:
            raise ValueError("unsupported commercial_use_status")
        if not _scalar(self.value):
            raise ValueError("value must be a finite JSON scalar or null")
        observed = _utc(self.observed_at, "observed_at")
        available = _utc(self.available_at, "available_at")
        if available < observed:
            raise ValueError("available_at cannot precede observed_at")


def select_point_in_time_observations(
    observations: Iterable[PointInTimeObservation],
    *,
    target_match_id: str,
    prediction_at: datetime,
    include_restricted: bool = False,
    max_age: timedelta | None = None,
) -> list[dict[str, object]]:
    """Select facts demonstrably available before cutoff and preserve provenance.

    Commercial prediction use is fail-closed by default: only explicitly
    commercial_approved observations are returned. Restricted records can
    never be included. include_restricted is intentionally unsupported.
    """
    cutoff = _utc(prediction_at, "prediction_at")
    if not isinstance(target_match_id, str) or not target_match_id.strip():
        raise ValueError("target_match_id must be non-empty")
    if include_restricted:
        raise ValueError("restricted observations cannot be selected")
    if max_age is not None and (not isinstance(max_age, timedelta) or max_age < timedelta(0)):
        raise ValueError("max_age must be a non-negative timedelta")
    selected = []
    seen_ids: set[str] = set()
    for index, item in enumerate(observations):
        if not isinstance(item, PointInTimeObservation):
            raise ValueError(f"observations[{index}] must be a PointInTimeObservation")
        if item.observation_id in seen_ids:
            raise ValueError(f"duplicate observation_id: {item.observation_id}")
        seen_ids.add(item.observation_id)
        if item.target_match_id != target_match_id:
            continue
        if item.commercial_use_status != "commercial_approved":
            continue
        available = _utc(item.available_at, "available_at")
        if available >= cutoff:
            continue
        if _utc(item.observed_at, "observed_at") >= cutoff:
            continue
        if max_age is not None and cutoff - available > max_age:
            continue
        selected.append(item)
    selected.sort(key=lambda item: (
        item.domain, item.feature_key, item.scope_type, item.scope_id,
        item.available_at.astimezone(timezone.utc), item.observation_id,
    ))
    return [
        {
            **asdict(item),
            "observed_at": _utc(item.observed_at, "observed_at").isoformat().replace("+00:00", "Z"),
            "available_at": _utc(item.available_at, "available_at").isoformat().replace("+00:00", "Z"),
        }
        for item in selected
    ]
