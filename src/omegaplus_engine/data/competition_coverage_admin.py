"""Read-only administration projection for global competition coverage.

This service reports persisted catalogue and evidence state only. It does not
infer fixture completeness, provider entitlement, legal rights, or prediction
readiness from registration counts.
"""
from __future__ import annotations

from typing import Any

from omegaplus_engine.markets.compatibility import require_research_eligible_market


class CompetitionCoverageAdminService:
    """Build a deterministic, read-only coverage view from the registry store."""

    def __init__(self, store: Any) -> None:
        required = ("list_competitions", "count_competitions", "list_seasons")
        if any(not callable(getattr(store, name, None)) for name in required):
            raise TypeError("store must provide list_competitions, count_competitions and list_seasons")
        self._store = store

    @staticmethod
    def _evidence_gaps(item: dict[str, Any]) -> list[str]:
        coverage = item.get("coverage") or {}
        gaps: list[str] = []
        if not item.get("provider_references"):
            gaps.append("provider_mapping_missing")
        if not coverage.get("fixtures_available"):
            gaps.append("fixture_availability_unverified")
        if not coverage.get("results_available"):
            gaps.append("result_availability_unverified")
        if not coverage.get("kickoff_timestamps_verified"):
            gaps.append("kickoff_timestamp_evidence_missing")
        if not coverage.get("result_availability_timestamps_verified"):
            gaps.append("result_availability_timestamp_evidence_missing")
        if not coverage.get("rights_review_reference"):
            gaps.append("rights_review_reference_missing")
        if not coverage.get("chronological_validation_reference"):
            gaps.append("chronological_validation_missing")
        if not coverage.get("validated_market_ids"):
            gaps.append("validated_market_missing")
        return gaps

    @staticmethod
    def _market_status(sport_id: str, coverage: dict[str, Any]) -> list[dict[str, str]]:
        statuses = []
        for market_id in sorted(set(coverage.get("validated_market_ids") or [])):
            try:
                require_research_eligible_market(sport_id, market_id)
            except (KeyError, ValueError):
                statuses.append({"market_id": market_id, "status": "not_eligible"})
            else:
                statuses.append({"market_id": market_id, "status": "research_eligible"})
        return statuses

    def snapshot(
        self,
        *,
        sport_id: str | None = None,
        country_code: str | None = None,
        gender: str | None = None,
        age_group: str | None = None,
        coverage_level: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Return a bounded page of catalogue records and page-scoped summaries."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        filters = {
            "sport_id": sport_id,
            "country_code": country_code,
            "gender": gender,
            "age_group": age_group,
            "coverage_level": coverage_level,
        }
        total = self._store.count_competitions(**filters)
        competitions = self._store.list_competitions(
            **filters, limit=limit, offset=offset
        )
        bulk_season_reader = getattr(self._store, "list_seasons_for_competitions", None)
        if callable(bulk_season_reader):
            season_map = bulk_season_reader([
                (str(item["sport_id"]), str(item["competition_id"]))
                for item in competitions
            ])
        else:
            season_map = None
        rows = []
        by_level: dict[str, int] = {}
        by_country: dict[str, int] = {}
        by_sport: dict[str, int] = {}
        by_gender: dict[str, int] = {}
        by_age_group: dict[str, int] = {}
        by_scope: dict[str, int] = {}
        by_competition_type: dict[str, int] = {}
        by_provider: dict[str, int] = {}
        evidence_gap_counts: dict[str, int] = {}
        for item in competitions:
            level = str(item.get("coverage_level", "unknown"))
            country = str(item.get("country_code") or "international_or_unspecified")
            sport = str(item["sport_id"])
            by_level[level] = by_level.get(level, 0) + 1
            by_country[country] = by_country.get(country, 0) + 1
            by_sport[sport] = by_sport.get(sport, 0) + 1
            for counts, key in (
                (by_gender, str(item.get("gender") or "unspecified")),
                (by_age_group, str(item.get("age_group") or "unspecified")),
                (by_scope, str(item.get("scope") or "unspecified")),
                (by_competition_type, str(item.get("competition_type") or "unspecified")),
            ):
                counts[key] = counts.get(key, 0) + 1
            for reference in item.get("provider_references") or []:
                provider = str(reference.get("provider") or "unspecified")
                by_provider[provider] = by_provider.get(provider, 0) + 1
            identity = (sport, str(item["competition_id"]))
            seasons = (
                season_map[identity]
                if season_map is not None
                else self._store.list_seasons(*identity)
            )
            season_statuses: dict[str, int] = {}
            for season in seasons:
                status = str(season.get("status", "unknown"))
                season_statuses[status] = season_statuses.get(status, 0) + 1
            coverage = item.get("coverage") or {}
            gaps = self._evidence_gaps(item)
            for gap in gaps:
                evidence_gap_counts[gap] = evidence_gap_counts.get(gap, 0) + 1
            rows.append({
                "sport_id": sport,
                "competition_id": str(item["competition_id"]),
                "name": str(item["name"]),
                "country_code": item.get("country_code"),
                "country_name": item.get("country_name"),
                "region": item.get("region"),
                "gender": str(item["gender"]),
                "age_group": str(item["age_group"]),
                "scope": str(item["scope"]),
                "coverage_level": level,
                "provider_reference_count": len(item.get("provider_references") or []),
                "season_count": len(seasons),
                "season_status_counts": dict(sorted(season_statuses.items())),
                "market_status": self._market_status(sport, coverage),
                "evidence_gaps": gaps,
            })
        return {
            "filters": {
                "sport_id": sport_id,
                "country_code": country_code,
                "gender": gender,
                "age_group": age_group,
                "coverage_level": coverage_level,
            },
            "total_competitions": total,
            "returned_competitions": len(rows),
            "page": {
                "limit": limit,
                "offset": offset,
                "has_more": offset + len(rows) < total,
                "next_offset": offset + len(rows) if offset + len(rows) < total else None,
                "summary_scope": "current_page",
            },
            "by_sport": dict(sorted(by_sport.items())),
            "by_gender": dict(sorted(by_gender.items())),
            "by_age_group": dict(sorted(by_age_group.items())),
            "by_scope": dict(sorted(by_scope.items())),
            "by_competition_type": dict(sorted(by_competition_type.items())),
            "provider_reference_counts": dict(sorted(by_provider.items())),
            "evidence_gap_counts": dict(sorted(evidence_gap_counts.items())),
            "by_country": dict(sorted(by_country.items())),
            "by_coverage_level": dict(sorted(by_level.items())),
            "competitions": rows,
            "interpretation": "catalogue_and_declared_evidence_only_not_fixture_completeness_or_prediction_readiness",
        }
