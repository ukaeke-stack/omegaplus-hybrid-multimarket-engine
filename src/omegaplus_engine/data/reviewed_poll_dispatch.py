"""Fail-closed bridge from discovered provider fixtures to prospective polling.

This dispatcher is deliberately not a scheduler. A scheduler may call it only
after its own lease/worker controls are in place. Collection is opt-in and every
provider fixture must have an exact, current approved binding.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Protocol

from .api_football_result_poller import (
    PROVIDER_ID,
    ApiFootballFixtureResultPoller,
    FixturePollResult,
)
from .fixture_binding_registry import FixtureBindingRegistry


@dataclass(frozen=True, slots=True)
class DiscoveredProviderFixture:
    provider_id: str
    provider_fixture_id: str
    discovery_snapshot_id: str | None = None
    fixture_observation_id: int | None = None
    observation_fingerprint: str | None = None


@dataclass(frozen=True, slots=True)
class PollDispatchOutcome:
    provider_fixture_id: str
    status: str
    result: FixturePollResult | None = None


class _BindingLookup(Protocol):
    def approved_binding(
        self, *, provider_id: str, provider_fixture_id: str
    ): ...


class _FixturePoller(Protocol):
    def poll_fixture(
        self, provider_fixture_id: str, *, canonical_fixture_id: str | None = None,
        provenance: dict[str, str] | None = None
    ) -> FixturePollResult: ...


def dispatch_approved_fixture_polls(
    candidates: Iterable[DiscoveredProviderFixture],
    *,
    enabled: bool = False,
    registry: _BindingLookup,
    poller: _FixturePoller,
    provider_id: str = PROVIDER_ID,
) -> tuple[PollDispatchOutcome, ...]:
    """Poll only exact, reviewed bindings; disabled is the default.

    Candidate duplicates are rejected rather than silently deduplicated so a
    scheduler bug cannot create ambiguous duplicate work. Polling/ledger errors
    propagate to the caller for worker-level retry and shutdown handling.
    """
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be an explicit boolean")
    if not isinstance(provider_id, str) or not provider_id.strip():
        raise ValueError("provider_id cannot be empty")

    materialized = tuple(candidates)
    identities: set[tuple[str, str]] = set()
    for candidate in materialized:
        if not isinstance(candidate, DiscoveredProviderFixture):
            raise TypeError("candidates must be DiscoveredProviderFixture values")
        if not candidate.provider_id.strip() or not candidate.provider_fixture_id.strip():
            raise ValueError("candidate provider and fixture IDs cannot be empty")
        identity = (candidate.provider_id, candidate.provider_fixture_id)
        if identity in identities:
            raise ValueError("duplicate discovered provider fixture")
        identities.add(identity)

    if not enabled:
        return tuple(
            PollDispatchOutcome(candidate.provider_fixture_id, "disabled")
            for candidate in materialized
        )

    outcomes: list[PollDispatchOutcome] = []
    for candidate in materialized:
        if candidate.provider_id != provider_id:
            outcomes.append(PollDispatchOutcome(candidate.provider_fixture_id, "provider_mismatch"))
            continue
        binding = registry.approved_binding(
            provider_id=provider_id,
            provider_fixture_id=candidate.provider_fixture_id,
        )
        if binding is None:
            outcomes.append(PollDispatchOutcome(candidate.provider_fixture_id, "unreviewed_or_revoked"))
            continue
        provenance = {}
        if candidate.discovery_snapshot_id is not None:
            provenance["discovery_snapshot_id"] = candidate.discovery_snapshot_id
        if candidate.fixture_observation_id is not None:
            provenance["fixture_observation_id"] = str(candidate.fixture_observation_id)
        if candidate.observation_fingerprint is not None:
            provenance["observation_fingerprint"] = candidate.observation_fingerprint
        result = poller.poll_fixture(
            candidate.provider_fixture_id,
            canonical_fixture_id=binding.canonical_fixture_id,
            provenance=provenance,
        )
        outcomes.append(PollDispatchOutcome(candidate.provider_fixture_id, "polled", result))
    return tuple(outcomes)
