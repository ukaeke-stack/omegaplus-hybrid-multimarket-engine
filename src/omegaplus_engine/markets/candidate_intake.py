"""Orchestrate untrusted provider lead discovery into durable review intake.

Search results are leads only. This workflow persists them as unreviewed
candidates and never changes the provider allowlist or feed authorization.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from datetime import datetime
from typing import Iterable

from .provider_candidate_registry import ProviderCandidateRegistry
from .candidate_discovery_resilience import (
    ProviderDiscoveryFailure,
    discover_provider_candidates_resilient,
)
from .provider_sources import (
    ProviderCandidateSearchAdapter,
    ProviderSourceCandidate,
    RightsStatus,
)


@dataclass(frozen=True, slots=True)
class ProviderCandidateIntakeResult:
    discovered_count: int
    inserted_count: int
    unchanged_count: int
    provider_ids: tuple[str, ...]
    failures: tuple[ProviderDiscoveryFailure, ...] = ()


def discover_and_record_provider_candidates(
    adapters: Iterable[ProviderCandidateSearchAdapter],
    registry: ProviderCandidateRegistry,
    *,
    queries: tuple[str, ...],
    discovered_at_utc: datetime,
) -> ProviderCandidateIntakeResult:
    """Discover leads and persist them idempotently for explicit human review.

    The complete result is checked for conflicting identities before the first
    write. Existing provider IDs are immutable: changed discovery evidence is
    rejected rather than silently replacing the original candidate. Re-running
    the same search is safe and does not create duplicate review records.
    """
    if not isinstance(registry, ProviderCandidateRegistry):
        raise TypeError("registry must be ProviderCandidateRegistry")
    if not isinstance(discovered_at_utc, datetime) or (
        discovered_at_utc.tzinfo is None or discovered_at_utc.utcoffset() is None
    ):
        raise ValueError("discovered_at_utc must be timezone-aware")

    discovery = discover_provider_candidates_resilient(adapters, queries=queries)
    candidates = discovery.candidates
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

    # One SQLite transaction prevents partial batches if another writer
    # changes an identity after discovery/preflight.
    outcomes = registry.record_discoveries(
        tuple(by_provider[key] for key in sorted(by_provider)),
        discovered_at_utc=discovered_at_utc,
    )
    fingerprints = {
        provider_id: hashlib.sha256(
            registry._candidate_payload(candidate).encode("utf-8")
        ).hexdigest()
        for provider_id, candidate in by_provider.items()
    }
    registry.record_sightings(
        discovery.observations,
        candidate_fingerprints=fingerprints,
        observed_at_utc=discovered_at_utc,
    )
    inserted = sum(outcomes)
    unchanged = len(outcomes) - inserted

    provider_ids = tuple(sorted(by_provider))
    return ProviderCandidateIntakeResult(
        discovered_count=len(provider_ids),
        inserted_count=inserted,
        unchanged_count=unchanged,
        provider_ids=provider_ids,
        failures=discovery.failures,
    )
