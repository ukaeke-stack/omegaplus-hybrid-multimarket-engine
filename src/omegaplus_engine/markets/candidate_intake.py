"""Orchestrate untrusted provider lead discovery into durable review intake.

Search results are leads only. This workflow persists them as unreviewed
candidates and never changes the provider allowlist or feed authorization.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from .provider_candidate_registry import ProviderCandidateRegistry
from .provider_sources import (
    ProviderCandidateSearchAdapter,
    ProviderSourceCandidate,
    RightsStatus,
    discover_provider_candidates,
)


@dataclass(frozen=True, slots=True)
class ProviderCandidateIntakeResult:
    discovered_count: int
    inserted_count: int
    unchanged_count: int
    provider_ids: tuple[str, ...]


def _candidate_from_registry(record: dict) -> ProviderSourceCandidate:
    values = {
        field: record[field]
        for field in ProviderSourceCandidate.__dataclass_fields__
    }
    values["rights_status"] = RightsStatus(values["rights_status"])
    if values["reviewed_at"] is not None:
        values["reviewed_at"] = datetime.fromisoformat(values["reviewed_at"])
    return ProviderSourceCandidate(**values)


def discover_and_record_provider_candidates(
    adapters: Iterable[ProviderCandidateSearchAdapter],
    registry: ProviderCandidateRegistry,
    *,
    queries: tuple[str, ...],
    discovered_at_utc: datetime,
) -> ProviderCandidateIntakeResult:
    """Discover leads and persist them idempotently for explicit human review.

    The complete result is checked for conflicting identities before the first
    write. Existing provider IDs are immutable: changed evidence is rejected
    rather than silently replacing the original candidate. Re-running the same
    search is safe and does not create duplicate review records.
    """
    if not isinstance(registry, ProviderCandidateRegistry):
        raise TypeError("registry must be ProviderCandidateRegistry")
    if not isinstance(discovered_at_utc, datetime) or (
        discovered_at_utc.tzinfo is None or discovered_at_utc.utcoffset() is None
    ):
        raise ValueError("discovered_at_utc must be timezone-aware")

    candidates = discover_provider_candidates(adapters, queries=queries)
    by_provider: dict[str, ProviderSourceCandidate] = {}
    for candidate in candidates:
        if candidate.rights_status is not RightsStatus.UNREVIEWED:
            raise ValueError("candidate discovery cannot import pre-approved providers")
        prior = by_provider.get(candidate.provider_id)
        if prior is not None and prior != candidate:
            raise ValueError(
                "discovery returned conflicting evidence for one provider identity"
            )
        by_provider[candidate.provider_id] = candidate

    # Preflight all known identities before writing any new candidate.
    for provider_id, candidate in by_provider.items():
        existing = registry.get_candidate(provider_id)
        if existing is not None and _candidate_from_registry(existing) != candidate:
            raise ValueError(
                "provider candidate identity already exists with different evidence"
            )

    inserted = 0
    unchanged = 0
    for candidate in by_provider.values():
        if registry.record_discovery(
            candidate, discovered_at_utc=discovered_at_utc
        ):
            inserted += 1
        else:
            unchanged += 1

    provider_ids = tuple(sorted(by_provider))
    return ProviderCandidateIntakeResult(
        discovered_count=len(provider_ids),
        inserted_count=inserted,
        unchanged_count=unchanged,
        provider_ids=provider_ids,
    )
