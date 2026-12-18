"""Idempotent bridge from captured observations into canonical market discovery.

Provider payload parsing is deliberately injected: this module does not guess
provider schemas or infer fixture/market identity from similarly named fields.
The caller must supply a reviewed decoder and an identity verifier.
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from typing import Any

from .discovery import DiscoveryPolicy, ProviderMarketOffer, discover_markets
from .registry import MarketDiscoveryRegistry


OfferDecoder = Callable[[bytes, Mapping[str, Any]], ProviderMarketOffer]
IdentityVerifier = Callable[[Mapping[str, Any], ProviderMarketOffer], bool]


class ObservationOfferProcessor:
    """Validate one ledger observation and persist its canonical contract.

    The decoder must be specific to the approved provider schema. The identity
    verifier must compare the provider's stable record/fixture identity against
    the decoded offer using documented source fields. No fallback field guessing
    is performed. Registry recording and training enqueue are idempotent by the
    deterministic canonical contract ID.
    """

    def __init__(
        self,
        registry: MarketDiscoveryRegistry,
        *,
        decoder: OfferDecoder,
        identity_verifier: IdentityVerifier,
        policy: DiscoveryPolicy,
        approved_provider_ids: frozenset[str],
    ) -> None:
        if not callable(decoder) or not callable(identity_verifier):
            raise ValueError("decoder and identity_verifier must be callable")
        if not approved_provider_ids:
            raise ValueError("at least one reviewed provider ID is required")
        if not approved_provider_ids.issubset(policy.authorized_providers):
            raise ValueError("approved providers must also be in the discovery allowlist")
        self._registry = registry
        self._decoder = decoder
        self._identity_verifier = identity_verifier
        self._policy = policy
        self._approved_provider_ids = approved_provider_ids

    def __call__(self, row: dict[str, Any]) -> str:
        required = (
            "source_name", "source_record_id", "raw_payload", "payload_sha256",
            "approval_reference", "rights_review_reference",
            "authorization_valid_from_utc", "authorization_valid_until_utc",
        )
        missing = [name for name in required if row.get(name) is None]
        if missing:
            raise ValueError("observation_missing_required_provenance")
        provider_id = row["source_name"]
        if provider_id not in self._approved_provider_ids:
            raise PermissionError("observation_provider_not_approved")

        payload = bytes(row["raw_payload"])
        digest = hashlib.sha256(payload).hexdigest()
        if digest != row["payload_sha256"]:
            raise ValueError("observation_payload_digest_mismatch")

        offer = self._decoder(payload, row)
        if not isinstance(offer, ProviderMarketOffer):
            raise TypeError("provider_decoder_must_return_provider_market_offer")
        if offer.provider != provider_id:
            raise ValueError("decoded_offer_provider_identity_mismatch")
        if not self._identity_verifier(row, offer):
            raise ValueError("provider_record_identity_mismatch")
        if not offer.source_authorized:
            raise PermissionError("decoded_offer_not_authorized")
        if offer.provider not in self._policy.authorized_providers:
            raise PermissionError("decoded_offer_provider_not_in_discovery_allowlist")

        discoveries = discover_markets((offer,), policy=self._policy)
        if len(discoveries) != 1:
            raise RuntimeError("canonical_discovery_did_not_produce_one_contract")
        discovery = discoveries[0]
        # Both writes are independently idempotent. If the process dies before
        # the observation ledger ack, replay updates the same contract and
        # INSERT OR IGNORE prevents a duplicate training queue entry.
        self._registry.record(discoveries)
        self._registry.enqueue_training(
            (discovery.contract_id,) if discovery.eligible else ()
        )
        return discovery.contract_id
