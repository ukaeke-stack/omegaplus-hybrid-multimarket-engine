"""Immutable, availability-aware result revisions.

A result's recorded_at_utc is when this engine first observed that revision.
It is deliberately distinct from kickoff and from any provider-claimed update
time: historical backfills must not make a result appear knowable earlier.
"""
from __future__ import annotations

import hashlib
import json
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Literal

ResultStatus = Literal["provisional", "final", "void"]


def _aware_utc(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class ResultVersion:
    match_id: str
    source: str
    source_result_id: str
    status: ResultStatus
    home_goals: int | None
    away_goals: int | None
    recorded_at_utc: datetime
    source_updated_at_utc: datetime | None = None
    source_url: str = ""
    licence: str = ""
    supersedes_version_id: str | None = None

    def __post_init__(self) -> None:
        if not self.match_id.strip() or not self.source.strip() or not self.source_result_id.strip():
            raise ValueError("match_id, source and source_result_id must be non-empty")
        if self.status not in {"provisional", "final", "void"}:
            raise ValueError("status must be provisional, final or void")
        if self.status == "void":
            if self.home_goals is not None or self.away_goals is not None:
                raise ValueError("void results cannot contain scores")
        else:
            if self.home_goals is None or self.away_goals is None:
                raise ValueError("provisional and final results require both scores")
            for name, score in (("home_goals", self.home_goals), ("away_goals", self.away_goals)):
                if isinstance(score, bool) or not isinstance(score, int) or score < 0:
                    raise ValueError(f"{name} must be a non-negative integer")
        object.__setattr__(self, "recorded_at_utc", _aware_utc(self.recorded_at_utc, "recorded_at_utc"))
        if self.source_updated_at_utc is not None:
            object.__setattr__(
                self, "source_updated_at_utc",
                _aware_utc(self.source_updated_at_utc, "source_updated_at_utc"),
            )

    @property
    def version_id(self) -> str:
        """Content-addressed revision ID; identical imports produce identical IDs."""
        payload = {
            "match_id": self.match_id,
            "source": self.source,
            "source_result_id": self.source_result_id,
            "status": self.status,
            "home_goals": self.home_goals,
            "away_goals": self.away_goals,
            "recorded_at_utc": self.recorded_at_utc.isoformat(),
            "source_updated_at_utc": (
                self.source_updated_at_utc.isoformat() if self.source_updated_at_utc else None
            ),
            "source_url": self.source_url,
            "licence": self.licence,
            "supersedes_version_id": self.supersedes_version_id,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


def validate_result_ledger(versions: Iterable[ResultVersion]) -> tuple[ResultVersion, ...]:
    """Validate immutable revision links and return deterministic ledger order."""
    rows = tuple(versions)
    by_id: dict[str, ResultVersion] = {}
    for row in rows:
        if row.version_id in by_id:
            raise ValueError("duplicate result version ID")
        by_id[row.version_id] = row
    for row in rows:
        if row.supersedes_version_id is None:
            continue
        prior = by_id.get(row.supersedes_version_id)
        if prior is None:
            raise ValueError("superseded result version does not exist in ledger")
        if prior.match_id != row.match_id or prior.source != row.source:
            raise ValueError("a result revision can supersede only the same match and source")
        if prior.recorded_at_utc >= row.recorded_at_utc:
            raise ValueError("superseding revision must be recorded after the prior revision")
    return tuple(sorted(rows, key=lambda item: (item.recorded_at_utc, item.source, item.version_id)))


class ResultVersionIndex:
    """Validated provider-scoped result lookup with logarithmic as-of queries.

    Construct once per dataset build. This avoids re-validating and scanning
    the full immutable ledger for every fixture in a historical season.
    """

    def __init__(self, versions: Iterable[ResultVersion]) -> None:
        grouped: dict[tuple[str, str], list[ResultVersion]] = {}
        for row in validate_result_ledger(versions):
            grouped.setdefault((row.match_id, row.source), []).append(row)
        self._groups = {
            key: (
                tuple(row.recorded_at_utc for row in rows),
                tuple(rows),
            )
            for key, rows in grouped.items()
        }

    def as_of(self, *, match_id: str, source: str, as_of_utc: datetime) -> ResultVersion | None:
        """Return the latest observed revision at or before an aware cutoff."""
        cutoff = _aware_utc(as_of_utc, "as_of_utc")
        group = self._groups.get((match_id, source))
        if group is None:
            return None
        times, rows = group
        position = bisect_right(times, cutoff) - 1
        if position < 0:
            return None
        latest_time = times[position]
        first_at_time = bisect_left(times, latest_time)
        if position != first_at_time:
            raise ValueError("ambiguous result revisions share the latest recorded_at_utc")
        return rows[position]


def result_as_of(
    versions: Iterable[ResultVersion],
    *,
    match_id: str,
    source: str,
    as_of_utc: datetime,
) -> ResultVersion | None:
    """Convenience wrapper; reuse ResultVersionIndex for repeated lookups."""
    return ResultVersionIndex(versions).as_of(
        match_id=match_id, source=source, as_of_utc=as_of_utc
    )
