"""Framework-neutral, authorization-gated Match Centre read service.

An HTTP adapter must authenticate the request and pass its authenticated
principal to this service. No web framework, session scheme or token format is
assumed here.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Protocol, Sequence

from omegaplus_engine.data.fixture_store import FixtureStore

_PERMISSION = "match_centre:read"
_STATUSES = {"scheduled", "live", "completed", "postponed", "cancelled", "abandoned"}
_SORTS = {"kickoff_asc", "kickoff_desc"}


class MatchCentreAccessDenied(PermissionError):
    """Raised when the authenticated principal lacks Match Centre read access."""


class MatchCentreAuthorizer(Protocol):
    """Host-supplied authorization policy; authentication remains host-owned."""

    def authorize(self, principal: Any, permission: str) -> bool:
        """Return whether principal is allowed to perform the named operation."""


def _parse_utc(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


class MatchCentreReadService:
    """Query canonical fixtures without bypassing store trust/conflict controls."""

    def __init__(
        self,
        store: FixtureStore,
        authorizer: MatchCentreAuthorizer,
        *,
        freshness_window: timedelta = timedelta(hours=6),
        max_page_size: int = 100,
    ) -> None:
        if freshness_window <= timedelta(0):
            raise ValueError("freshness_window must be positive")
        if max_page_size < 1:
            raise ValueError("max_page_size must be positive")
        self._store = store
        self._authorizer = authorizer
        self._freshness_window = freshness_window
        self._max_page_size = max_page_size

    @property
    def store(self) -> FixtureStore:
        """Expose the backing store identity for host wiring validation."""
        return self._store

    def list_fixtures(
        self,
        *,
        principal: Any,
        as_of_utc: str,
        date_wat: str | None = None,
        statuses: Sequence[str] | None = None,
        competition_id: str | None = None,
        search: str | None = None,
        sort: str = "kickoff_asc",
        limit: int = 50,
        offset: int = 0,
        include_stale: bool = False,
    ) -> dict[str, Any]:
        """Return paginated fixtures plus freshness, trust and conflict metadata."""
        if not self._authorizer.authorize(principal, _PERMISSION):
            raise MatchCentreAccessDenied("principal is not authorized for Match Centre")
        as_of = _parse_utc(as_of_utc, "as_of_utc")
        if date_wat is not None:
            try:
                parsed_date = datetime.strptime(date_wat, "%Y-%m-%d").date()
            except ValueError as exc:
                raise ValueError("date_wat must use YYYY-MM-DD format") from exc
            if parsed_date.isoformat() != date_wat:
                raise ValueError("date_wat must use YYYY-MM-DD format")
        selected_statuses = set(statuses or ())
        unknown_statuses = selected_statuses - _STATUSES
        if unknown_statuses:
            raise ValueError(f"unsupported fixture statuses: {sorted(unknown_statuses)}")
        if sort not in _SORTS:
            raise ValueError(f"sort must be one of {sorted(_SORTS)}")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= self._max_page_size:
            raise ValueError(f"limit must be an integer between 1 and {self._max_page_size}")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        if competition_id is not None and not competition_id.strip():
            raise ValueError("competition_id cannot be blank")
        query = (search or "").strip().casefold()

        # Diagnostic reads let this service count conflicts, then explicitly
        # remove them from the normal result set. The store remains authoritative.
        diagnostic_rows = self._store.list_latest(
            date_wat=date_wat,
            include_identity_conflicts=True,
            include_source_conflicts=True,
        )
        identity_conflicts = sum(row["identity_conflict"] for row in diagnostic_rows)
        source_conflicts = sum(row["source_conflict"] for row in diagnostic_rows)
        summary = self._store.summary()
        candidates: list[dict[str, Any]] = []
        stale_count = 0
        newest_retrieval: datetime | None = None

        for row in diagnostic_rows:
            if row["identity_conflict"] or row["source_conflict"]:
                continue
            if selected_statuses and row["status"] not in selected_statuses:
                continue
            if competition_id and row["competition"]["id"] != competition_id:
                continue
            searchable = " ".join((
                row["competition"]["name"],
                row["competition"].get("country", ""),
                row["home_team"]["name"],
                row["away_team"]["name"],
                row["season"],
            )).casefold()
            if query and query not in searchable:
                continue

            retrieved = _parse_utc(
                row["source"]["retrieved_at_utc"], "source.retrieved_at_utc"
            )
            newest_retrieval = max(newest_retrieval, retrieved) if newest_retrieval else retrieved
            age = as_of - retrieved
            if age < timedelta(0):
                raise ValueError("source retrieval timestamp is later than as_of_utc")
            is_fresh = age <= self._freshness_window
            if not is_fresh:
                stale_count += 1
                if not include_stale:
                    continue
            candidates.append({
                **row,
                "freshness": "fresh" if is_fresh else "stale",
                "age_seconds": int(age.total_seconds()),
            })

        candidates.sort(
            key=lambda row: (row["kickoff_utc"], row["fixture_id"]),
            reverse=sort == "kickoff_desc",
        )
        total = len(candidates)
        page = candidates[offset:offset + limit]
        if summary["observations"] == 0:
            source_state = "disconnected"
        elif identity_conflicts or source_conflicts or stale_count:
            source_state = "degraded"
        else:
            source_state = "available"

        return {
            "data": page,
            "pagination": {
                "total": total,
                "limit": limit,
                "offset": offset,
                "has_more": offset + len(page) < total,
            },
            "source": {
                "state": source_state,
                "observation_count": summary["observations"],
                "fixture_count": summary["fixtures"],
                "verified_observations": summary["verified_observations"],
                "unverified_observations": summary["unverified_observations"],
                "newest_retrieved_at_utc": (
                    newest_retrieval.isoformat().replace("+00:00", "Z")
                    if newest_retrieval else None
                ),
                "freshness_window_seconds": int(self._freshness_window.total_seconds()),
                "stale_records_excluded": stale_count if not include_stale else 0,
                "identity_conflict_records": identity_conflicts,
                "source_conflict_records": source_conflicts,
                "unverified_records_in_page_scope": sum(not row["verified"] for row in page),
            },
            "query": {
                "date_wat": date_wat,
                "statuses": sorted(selected_statuses),
                "competition_id": competition_id,
                "search": search,
                "sort": sort,
                "include_stale": include_stale,
                "as_of_utc": as_of.isoformat().replace("+00:00", "Z"),
            },
        }
