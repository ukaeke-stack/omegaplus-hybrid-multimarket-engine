"""Failure-isolated provider candidate discovery.

Each adapter/query pair is an independent unit. A failed unit contributes no
candidate evidence; successful units can still be retained. Failure records
contain sanitized classifications only, never exception messages or payloads.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .provider_sources import (
    FailureDisposition,
    ProviderCandidateSearchAdapter,
    ProviderSourceCandidate,
    classify_provider_failure,
)


@dataclass(frozen=True, slots=True)
class ProviderCandidateObservation:
    provider_id: str
    adapter_id: str
    query: str


@dataclass(frozen=True, slots=True)
class ProviderDiscoveryFailure:
    adapter_id: str
    query: str
    error_code: str
    disposition: FailureDisposition


@dataclass(frozen=True, slots=True)
class ProviderDiscoveryBatch:
    candidates: tuple[ProviderSourceCandidate, ...]
    failures: tuple[ProviderDiscoveryFailure, ...]
    observations: tuple[ProviderCandidateObservation, ...] = ()


def discover_provider_candidates_resilient(
    adapters: Iterable[ProviderCandidateSearchAdapter],
    *,
    queries: tuple[str, ...],
) -> ProviderDiscoveryBatch:
    """Continue after isolated adapter/query failures; never trust partial batches."""
    if not queries or any(not isinstance(q, str) or not q.strip() for q in queries):
        raise ValueError("provider discovery requires non-empty search queries")

    collected: dict[str, ProviderSourceCandidate] = {}
    failures: list[ProviderDiscoveryFailure] = []
    observations: list[ProviderCandidateObservation] = []
    seen_adapters: set[str] = set()

    for adapter in adapters:
        adapter_id = getattr(adapter, "adapter_id", None)
        if not isinstance(adapter_id, str) or not adapter_id.strip():
            raise ValueError("provider search adapter must declare adapter_id")
        if adapter_id in seen_adapters:
            raise ValueError("duplicate provider search adapter")
        seen_adapters.add(adapter_id)

        for query in queries:
            try:
                raw = adapter.search_candidates(query)
                if raw is None:
                    raise TypeError("adapter returned no iterable")
                batch = tuple(raw)
                if any(not isinstance(item, ProviderSourceCandidate) for item in batch):
                    raise TypeError("adapter returned invalid candidate")
            except Exception as error:
                decision = classify_provider_failure(error)
                failures.append(ProviderDiscoveryFailure(
                    adapter_id=adapter_id,
                    query=query,
                    error_code=decision.error_code,
                    disposition=decision.disposition,
                ))
                continue

            # A conflicting identity is a cross-source integrity failure. Fail
            # closed for the entire discovery cycle instead of choosing a claim.
            for candidate in batch:
                prior = collected.get(candidate.provider_id)
                if prior is not None and prior != candidate:
                    raise ValueError(
                        "discovery returned conflicting evidence for one provider identity"
                    )
                collected[candidate.provider_id] = candidate
                observations.append(ProviderCandidateObservation(
                    provider_id=candidate.provider_id,
                    adapter_id=adapter_id,
                    query=query,
                ))

    return ProviderDiscoveryBatch(
        candidates=tuple(collected[key] for key in sorted(collected)),
        failures=tuple(failures),
        observations=tuple(observations),
    )
