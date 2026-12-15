"""Explicit training eligibility audit for canonical match schema v2.

Canonical storage is not training authorization. Callers must provide a reviewed
row-level licence allowlist; date-only rows are excluded from kickoff-ordered
feature generation rather than assigned fabricated timestamps.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Iterable

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


@dataclass(frozen=True, slots=True)
class ExcludedV2Record:
    match_id: str
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class V2TrainingEligibilityAudit:
    eligible_records: tuple[CanonicalMatchV2, ...]
    excluded_records: tuple[ExcludedV2Record, ...]
    input_count: int
    eligible_count: int
    excluded_count: int
    date_only_count: int
    unapproved_licence_count: int
    counts_by_licence: dict[str, int]
    counts_by_competition: dict[str, int]

    def to_dict(self) -> dict:
        return {
            "input_count": self.input_count,
            "eligible_count": self.eligible_count,
            "excluded_count": self.excluded_count,
            "date_only_count": self.date_only_count,
            "unapproved_licence_count": self.unapproved_licence_count,
            "counts_by_licence": dict(sorted(self.counts_by_licence.items())),
            "counts_by_competition": dict(sorted(self.counts_by_competition.items())),
            "excluded_records": [
                {"match_id": item.match_id, "reasons": list(item.reasons)}
                for item in self.excluded_records
            ],
        }


def audit_v2_training_eligibility(
    records: Iterable[CanonicalMatchV2],
    *,
    training_licence_allowlist: Iterable[str],
) -> V2TrainingEligibilityAudit:
    """Return kickoff-ordered training candidates and explicit exclusions.

    The allowlist is mandatory and supplied by the caller after rights review.
    Matching is case-insensitive after trimming, but original licence strings
    remain unchanged in the canonical records and audit counts.
    """
    allowlist = set()
    for value in training_licence_allowlist:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("training licence allowlist entries must be non-empty strings")
        allowlist.add(value.strip().casefold())
    if not allowlist:
        raise ValueError("an explicit non-empty training licence allowlist is required")

    materialized = tuple(records)
    ids = [record.match_id for record in materialized]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate match_id values in canonical v2 training input")

    eligible: list[CanonicalMatchV2] = []
    excluded: list[ExcludedV2Record] = []
    licence_counts: Counter[str] = Counter()
    competition_counts: Counter[str] = Counter()
    date_only_count = 0
    unapproved_count = 0

    for record in materialized:
        licence_key = record.upstream_licence.strip().casefold()
        licence_counts[record.upstream_licence] += 1
        competition_counts[record.competition_id] += 1
        reasons: list[str] = []
        if record.date_precision != "timestamp" or record.kickoff_utc is None:
            reasons.append("date_only_no_verified_kickoff")
            date_only_count += 1
        if licence_key not in allowlist:
            reasons.append("upstream_licence_not_allowlisted")
            unapproved_count += 1
        if reasons:
            excluded.append(ExcludedV2Record(record.match_id, tuple(reasons)))
        else:
            eligible.append(record)

    eligible.sort(key=lambda item: (item.kickoff_utc, item.match_id))
    excluded.sort(key=lambda item: item.match_id)
    return V2TrainingEligibilityAudit(
        eligible_records=tuple(eligible),
        excluded_records=tuple(excluded),
        input_count=len(materialized),
        eligible_count=len(eligible),
        excluded_count=len(excluded),
        date_only_count=date_only_count,
        unapproved_licence_count=unapproved_count,
        counts_by_licence=dict(licence_counts),
        counts_by_competition=dict(competition_counts),
    )
