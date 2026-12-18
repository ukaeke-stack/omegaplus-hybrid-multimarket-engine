"""Idempotent bridge from captured provider evidence to canonical market contracts.

The caller supplies the domain parser because provider payload schemas are
provider-specific. This module enforces provenance, payload integrity, and
durable registry-before-ack ordering around that parser.
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from datetime import datetime

from omegaplus_engine.markets.discovery import DiscoveredMarket
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry


class ObservationContractRejected(ValueError):
    """Captured evidence cannot be used to create a canonical contract."""


class ObservationContractProcessor:
    """Turn one exact captured observation into a durable discovery snapshot.

    The builder must be deterministic and side-effect-free. The processor
    verifies that the observation is intact and has complete, time-valid
    authorization provenance, then commits the discovered contract and its
    eligible training queue entry before returning the stable contract ID.
    The observation ledger can then acknowledge its lease. A crash between
    these separate SQLite commits is repaired by deterministic replay.
    """

    def __init__(
        self,
        registry: MarketDiscoveryRegistry,
        builder: Callable[[Mapping], DiscoveredMarket],
    ) -> None:
        if not isinstance(registry, MarketDiscoveryRegistry):
            raise TypeError("registry must be a MarketDiscoveryRegistry")
        if not callable(builder):
            raise TypeError("builder must be callable")
        self._registry = registry
        self._builder = builder

    def __call__(self, observation: Mapping) -> str:
        if not isinstance(observation, Mapping):
            raise TypeError("observation must be a mapping")

        required = (
            "source_name", "observed_at_utc", "payload_sha256", "raw_payload",
            "approval_reference", "rights_review_reference",
            "authorization_valid_from_utc", "authorization_valid_until_utc",
        )
        if any(observation.get(key) is None for key in required):
            raise ObservationContractRejected("observation authorization provenance is incomplete")

        raw_payload = observation["raw_payload"]
        if not isinstance(raw_payload, (bytes, bytearray, memoryview)):
            raise ObservationContractRejected("captured payload must be raw bytes")
        digest = hashlib.sha256(bytes(raw_payload)).hexdigest()
        if digest != observation["payload_sha256"]:
            raise ObservationContractRejected("captured payload digest mismatch")

        try:
            observed_at = datetime.fromisoformat(observation["observed_at_utc"])
            valid_from = datetime.fromisoformat(observation["authorization_valid_from_utc"])
            valid_until = datetime.fromisoformat(observation["authorization_valid_until_utc"])
        except (TypeError, ValueError) as exc:
            raise ObservationContractRejected("observation chronology is invalid") from exc

        for timestamp in (observed_at, valid_from, valid_until):
            if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                raise ObservationContractRejected("authorization timestamps must be timezone-aware")
        if not valid_from <= observed_at < valid_until:
            raise ObservationContractRejected("observation falls outside its authorization window")

        market = self._builder(observation)
        if not isinstance(market, DiscoveredMarket):
            raise TypeError("builder must return a DiscoveredMarket")
        matching_offers = tuple(
            offer for offer in market.offers
            if offer.provider == observation["source_name"] and offer.source_authorized
        )
        if not matching_offers:
            raise ObservationContractRejected(
                "canonical market has no authorized offer from the captured source"
            )

        # record() and enqueue_training() are independently durable. Replays
        # rewrite the same deterministic snapshot and INSERT OR IGNORE its job.
        self._registry.record((market,))
        if market.eligible:
            self._registry.enqueue_training((market.contract_id,))
        return market.contract_id
