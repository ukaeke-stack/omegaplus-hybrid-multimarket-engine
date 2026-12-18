"""Season-by-season coverage audits from provider-supplied evidence snapshots.

This module performs no network requests. A coverage flag is a provider claim,
not proof of complete match-level delivery. Actual record counts and independent
reconciliation remain separate audit dimensions.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable


FEATURE_PATHS = {
    "fixtures": ("fixtures",),
    "events": ("fixtures", "events"),
    "lineups": ("fixtures", "lineups"),
    "fixture_statistics": ("fixtures", "statistics_fixtures"),
    "player_statistics": ("fixtures", "statistics_players"),
    "standings": ("standings",),
    "players": ("players",),
    "top_scorers": ("top_scorers",),
    "injuries": ("injuries",),
    "predictions": ("predictions",),
    "odds": ("odds",),
}


@dataclass(frozen=True, slots=True)
class SeasonCoverageAudit:
    provider_id: str
    competition_id: str
    competition_name: str
    country: str
    season: int
    checked_at: date
    flags: dict[str, bool | None]
    observed_fixture_count: int | None = None
    expected_fixture_count: int | None = None
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("provider_id", "competition_id", "competition_name", "country"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} must be non-empty")
        if self.season < 1900 or self.season > 2200:
            raise ValueError("season is outside supported range")
        if self.observed_fixture_count is not None and self.observed_fixture_count < 0:
            raise ValueError("observed_fixture_count cannot be negative")
        if self.expected_fixture_count is not None and self.expected_fixture_count < 0:
            raise ValueError("expected_fixture_count cannot be negative")
        if (
            self.observed_fixture_count is not None
            and self.expected_fixture_count is not None
            and self.observed_fixture_count > self.expected_fixture_count
        ):
            raise ValueError("observed fixture count cannot exceed expected count")
        if set(self.flags) - set(FEATURE_PATHS):
            raise ValueError("unknown coverage feature")
        if any(value not in (True, False, None) for value in self.flags.values()):
            raise ValueError("coverage flags must be true, false or null")


def _nested_value(value: dict[str, Any], path: tuple[str, ...]) -> Any:
    current: Any = value
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def audit_league_season_payload(
    payload: dict[str, Any],
    *,
    provider_id: str,
    checked_at: date,
) -> tuple[SeasonCoverageAudit, ...]:
    """Convert an API-Football /leagues response into auditable season records."""
    if not isinstance(payload, dict) or not isinstance(payload.get("response"), list):
        raise ValueError("payload must contain a response array")
    audits: list[SeasonCoverageAudit] = []
    for entry in payload["response"]:
        if not isinstance(entry, dict):
            raise ValueError("league response entries must be objects")
        league = entry.get("league") or {}
        country_data = entry.get("country") or {}
        if not isinstance(league, dict) or not isinstance(country_data, dict):
            raise ValueError("league and country metadata must be objects")
        league_id = league.get("id")
        name = league.get("name")
        country = country_data.get("name")
        if league_id is None or not name or not country:
            raise ValueError("league id, name and country are required")
        seasons = entry.get("seasons")
        if not isinstance(seasons, list):
            raise ValueError("each league entry must contain a seasons array")
        for season_data in seasons:
            if not isinstance(season_data, dict) or not isinstance(season_data.get("year"), int):
                raise ValueError("season entries must contain integer year")
            raw_coverage = season_data.get("coverage") or {}
            if not isinstance(raw_coverage, dict):
                raise ValueError("season coverage must be an object")
            flags = {
                feature: _nested_value(raw_coverage, path)
                for feature, path in FEATURE_PATHS.items()
            }
            # The provider's fixtures field is a nested feature object, not a
            # boolean assertion that fixture coverage is complete.
            if isinstance(flags.get("fixtures"), dict):
                flags["fixtures"] = None
            for feature, flag in flags.items():
                if flag not in (True, False, None):
                    raise ValueError(f"invalid provider coverage flag for {feature}")
            audits.append(SeasonCoverageAudit(
                provider_id=provider_id,
                competition_id=str(league_id),
                competition_name=str(name),
                country=str(country),
                season=season_data["year"],
                checked_at=checked_at,
                flags=flags,
            ))
    return tuple(sorted(audits, key=lambda a: (a.country, a.competition_name, a.season)))


def summarize_coverage(audits: Iterable[SeasonCoverageAudit], *, as_of: date,
                       max_age_days: int = 30) -> dict[str, Any]:
    """Summarize coverage without converting unknown or stale flags into support."""
    if max_age_days < 0:
        raise ValueError("max_age_days cannot be negative")
    rows = tuple(audits)
    fresh = [row for row in rows if 0 <= (as_of - row.checked_at).days <= max_age_days]
    stale = [row for row in rows if row not in fresh]
    by_feature: dict[str, dict[str, int]] = {}
    for feature in FEATURE_PATHS:
        values = [row.flags.get(feature) for row in fresh]
        by_feature[feature] = {
            "supported": sum(value is True for value in values),
            "unsupported": sum(value is False for value in values),
            "unknown": sum(value is None for value in values),
        }
    return {
        "total_seasons": len(rows),
        "fresh_seasons": len(fresh),
        "stale_or_future_seasons": len(stale),
        "features": by_feature,
        "complete_fixture_count_observations": sum(
            row.observed_fixture_count is not None and row.expected_fixture_count is not None
            and row.observed_fixture_count == row.expected_fixture_count
            for row in fresh
        ),
        "warning": "Provider coverage flags do not guarantee complete match-level data.",
    }
