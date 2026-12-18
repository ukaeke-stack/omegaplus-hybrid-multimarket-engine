"""Idempotent bridge from captured observations into canonical market discovery.

Provider payload parsing is deliberately injected: this module does not guess
provider schemas or infer fixture/market identity from similarly named fields.
The caller must supply a reviewed decoder and an identity verifier.
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from .discovery import DiscoveryPolicy, ProviderMarketOffer, discover_markets
from .registry import MarketDiscoveryRegistry


OfferDecoder = Callable[[bytes, Mapping[str, Any]], ProviderMarketOffer]
IdentityVerifier = Callable[[Mapping[str, Any], ProviderMarketOffer], bool]
CurrentAuthorizationVerifier = Callable[[Mapping[str, Any]], bool]


def _aware_utc(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"observation_{field}_missing")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"observation_{field}_invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"observation_{field}_must_be_timezone_aware")
    return parsed.astimezone(timezone.utc)


def candidate_registry_authorization_verifier(registry: Any) -> CurrentAuthorizationVerifier:
    """Build a recovery-time gate backed by the durable candidate review registry.

    The latest review must still authorize live capture now, its bounded validity
    window must match the captured provenance, and both cited approval/rights
    references must appear in that review's evidence references.
    """
    if not callable(getattr(registry, "eligible_providers", None)) or not callable(
        getattr(registry, "review_history", None)
    ):
        raise ValueError("registry must expose eligible_providers and review_history")

    def verify(row: Mapping[str, Any]) -> bool:
        provider_id = row.get("source_name")
        now = datetime.now(timezone.utc)
        if provider_id not in registry.eligible_providers(
            purpose="live_capture", now_utc=now
        ):
            return False
        history = registry.review_history(provider_id)
        if not history:
            return False
        latest = history[-1]
        if latest.get("decision") != "approved":
            return False
        references = set(latest.get("evidence_references", ()))
        if row.get("approval_reference") not in references:
            return False
        if row.get("rights_review_reference") not in references:
            return False
        try:
            return (
                _aware_utc(latest.get("valid_from_utc"), "review_valid_from")
                == _aware_utc(row.get("authorization_valid_from_utc"), "authorization_valid_from_utc")
                and _aware_utc(latest.get("valid_until_utc"), "review_valid_until")
                == _aware_utc(row.get("authorization_valid_until_utc"), "authorization_valid_until_utc")
            )
        except ValueError:
            return False

    return verify


class ObservationOfferProcessor:
    """Validate one ledger observation and persist its canonical contract.

    The decoder must be specific to the reviewed provider schema. The identity
    verifier must compare the provider's stable record/fixture identity against
    the decoded offer using documented source fields. No fallback field guessing
    is performed. Registry recording and training enqueue are idempotent.
    """

    def __init__(
        self,
        registry: MarketDiscoveryRegistry,
        *,
        decoder: OfferDecoder,
        identity_verifier: IdentityVerifier,
        current_authorization_verifier: CurrentAuthorizationVerifier,
        policy: DiscoveryPolicy,
        approved_provider_ids: frozenset[str],
    ) -> None:
        if (
            not callable(decoder)
            or not callable(identity_verifier)
            or not callable(current_authorization_verifier)
        ):
            raise ValueError("decoder and both authorization/identity verifiers must be callable")
        if not approved_provider_ids:
            raise ValueError("at least one reviewed provider ID is required")
        if not approved_provider_ids.issubset(policy.authorized_providers):
            raise ValueError("approved providers must also be in the discovery allowlist")
        self._registry = registry
        self._decoder = decoder
        self._identity_verifier = identity_verifier
        self._current_authorization_verifier = current_authorization_verifier
        self._policy = policy
        self._approved_provider_ids = approved_provider_ids

    def __call__(self, row: dict[str, Any]) -> str:
        required = (
            "source_name", "source_record_id", "raw_payload", "payload_sha256",
            "observed_at_utc", "source_endpoint", "collector_version",
            "response_status", "approval_reference", "rights_review_reference",
            "authorization_valid_from_utc", "authorization_valid_until_utc",
        )
        missing = [name for name in required if row.get(name) is None]
        if missing:
            raise ValueError("observation_missing_required_provenance")

        provider_id = row["source_name"]
        record_id = row["source_record_id"]
        if not isinstance(provider_id, str) or provider_id not in self._approved_provider_ids:
            raise PermissionError("observation_provider_not_approved")
        if not isinstance(record_id, str) or not record_id.strip():
            raise ValueError("observation_source_record_id_invalid")
        if not isinstance(row["collector_version"], str) or not row["collector_version"].strip():
            raise ValueError("observation_collector_version_invalid")

        endpoint = urlparse(row["source_endpoint"])
        if endpoint.scheme != "https" or not endpoint.netloc or endpoint.username or endpoint.password:
            raise ValueError("observation_source_endpoint_must_be_https")

        status = row["response_status"]
        if isinstance(status, bool) or not isinstance(status, int) or not 200 <= status <= 299:
            raise ValueError("observation_response_status_not_successful")

        observed_at = _aware_utc(row["observed_at_utc"], "observed_at_utc")
        valid_from = _aware_utc(
            row["authorization_valid_from_utc"], "authorization_valid_from_utc"
        )
        valid_until = _aware_utc(
            row["authorization_valid_until_utc"], "authorization_valid_until_utc"
        )
        if valid_until <= valid_from:
            raise ValueError("observation_authorization_window_invalid")
        if not valid_from <= observed_at < valid_until:
            raise PermissionError("observation_outside_authorization_window")
        if observed_at > datetime.now(timezone.utc):
            raise ValueError("observation_timestamp_in_future")
        if not self._current_authorization_verifier(row):
            raise PermissionError("provider_authorization_not_currently_valid")

        payload = row["raw_payload"]
        if not isinstance(payload, (bytes, bytearray, memoryview)) or not payload:
            raise ValueError("observation_raw_payload_invalid")
        payload = bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        if row["payload_sha256"] != digest:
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
        if offer.source_observed_at is not None:
            if (
                offer.source_observed_at.tzinfo is None
                or offer.source_observed_at.utcoffset() is None
            ):
                raise ValueError("provider_source_timestamp_must_be_timezone_aware")
            source_observed = offer.source_observed_at.astimezone(timezone.utc)
            if source_observed > observed_at:
                raise ValueError("provider_source_timestamp_after_capture")

        discoveries = discover_markets((offer,), policy=self._policy)
        if len(discoveries) != 1:
            raise RuntimeError("canonical_discovery_did_not_produce_one_contract")
        discovery = discoveries[0]
        # The ledger and registry are separate SQLite databases. If the process
        # dies before ledger acknowledgement, replay upserts this same contract
        # and INSERT OR IGNORE prevents a duplicate training queue entry.
        self._registry.record(discoveries)
        self._registry.enqueue_training(
            (discovery.contract_id,) if discovery.eligible else ()
        )
        return discovery.contract_id
