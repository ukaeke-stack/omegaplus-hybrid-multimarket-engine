"""Scheduled market-discovery cycle with an injected training handoff."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from math import isfinite
from threading import Event, Thread
from typing import Callable, Protocol

from .discovery import (
    DiscoveryPolicy,
    DiscoveredMarket,
    ProviderMarketOffer,
    discover_markets,
)
from .registry import MarketDiscoveryRegistry
from .polling import ProviderPollingRegistry
from .provider_sources import FailureDisposition, classify_provider_failure
from .provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.data.provider_authorization import ProviderAuthorization
from .capture import (
    ProviderMarketSnapshot,
    capture_provider_observation_batch,
)


class MarketFeedAdapter(Protocol):
    """Adapter contract for an explicitly allowlisted provider feed."""

    provider_id: str

    def fetch_market_offers(self) -> Iterable[ProviderMarketOffer]: ...


class ScheduledMarketFeedAdapter(Protocol):
    """Scheduled adapter whose transport must honor the supplied finite timeout."""

    provider_id: str

    def fetch_market_offers(self, *, timeout_seconds: float) -> Iterable[ProviderMarketOffer]: ...

    def fetch_market_snapshot(self, *, timeout_seconds: float) -> ProviderMarketSnapshot: ...


def run_discovery_cycle(
    adapters: Iterable[MarketFeedAdapter],
    registry: MarketDiscoveryRegistry,
    *,
    policy: DiscoveryPolicy = DiscoveryPolicy(),
    training_dispatch: Callable[[DiscoveredMarket], None] | None = None,
    provider_authorizations: dict[str, ProviderAuthorization] | None = None,
) -> tuple[DiscoveredMarket, ...]:
    """Poll allowlisted adapters, persist ranked contracts, dispatch eligible ones.

    Provider identity is declared by the adapter and checked against the admin
    allowlist before any network/feed call. Each returned offer must retain that
    same identity; an adapter cannot claim another provider's authorization.
    Dispatch remains at-least-once and must be idempotent on contract_id.
    """
    offers: list[ProviderMarketOffer] = []
    training_authorized_offers: set[tuple[str, str]] = set()
    for adapter in adapters:
        provider_id = getattr(adapter, "provider_id", None)
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("market adapter must declare a non-empty provider_id")
        if provider_id not in policy.authorized_providers:
            continue
        authorization = (provider_authorizations or {}).get(provider_id)
        if not isinstance(authorization, ProviderAuthorization) or authorization.source_name != provider_id:
            continue
        request_at = datetime.now(timezone.utc)
        # This adapter exposes a mixed-competition feed; require explicit
        # provider-wide collection scope before any network request.
        authorization.authorize(
            source_name=provider_id, competition="*", purpose="collection",
            at_utc=request_at,
        )
        provider_offers = tuple(adapter.fetch_market_offers())
        if any(offer.provider != provider_id for offer in provider_offers):
            raise ValueError("market adapter returned an offer for a different provider")
        fetched_at = datetime.now(timezone.utc)
        for offer in provider_offers:
            if not isinstance(offer.competition, str) or not offer.competition.strip():
                raise PermissionError("market offer has no competition rights scope")
            authorization.authorize(
                source_name=provider_id, competition=offer.competition,
                purpose="collection", at_utc=fetched_at,
            )
            authorization.authorize(
                source_name=provider_id, competition=offer.competition,
                purpose="retention", at_utc=fetched_at,
            )
            try:
                authorization.authorize(
                    source_name=provider_id, competition=offer.competition,
                    purpose="model_training", at_utc=fetched_at,
                )
            except PermissionError:
                # Discovery and permitted evidence retention may proceed, but
                # model-training rights are not inferred from those permissions.
                continue
            training_authorized_offers.add((provider_id, offer.external_market_id))
        offers.extend(provider_offers)

    discoveries = discover_markets(offers, policy=policy)
    registry.record(discoveries)
    trainable = tuple(
        market for market in discoveries
        if market.eligible and market.offers
        and all(
            (offer.provider, offer.external_market_id) in training_authorized_offers
            for offer in market.offers
        )
    )
    registry.enqueue_training(tuple(market.contract_id for market in trainable))
    if training_dispatch is not None:
        by_id = {market.contract_id: market for market in trainable}
        for contract_id in registry.pending_training():
            market = by_id.get(contract_id)
            if market is None or not market.eligible:
                continue
            try:
                training_dispatch(market)
            except Exception as exc:
                registry.record_training_dispatch_failure(contract_id, type(exc).__name__)
                raise
            else:
                registry.mark_training_dispatched(contract_id)
    return discoveries


@dataclass(frozen=True, slots=True)
class ProviderPollFailure:
    provider_id: str
    error_code: str
    disposition: str = FailureDisposition.RETRY.value


@dataclass(frozen=True, slots=True)
class ScheduledDiscoveryResult:
    discoveries: tuple[DiscoveredMarket, ...]
    polled_providers: tuple[str, ...]
    skipped_providers: tuple[str, ...]
    failures: tuple[ProviderPollFailure, ...]
    quarantined_providers: tuple[str, ...] = ()




class LeaseHeartbeatError(RuntimeError):
    """Raised when a provider fetch outlives or loses its polling lease."""


def _fetch_with_lease_heartbeat(
    adapter: ScheduledMarketFeedAdapter,
    polling_registry: ProviderPollingRegistry,
    provider_id: str,
    lease_token: str,
    *,
    interval_seconds: float,
    clock: Callable[[], datetime],
    initial_now: datetime,
    require_snapshot: bool = False,
    request_timeout_seconds: float,
) -> tuple[tuple[ProviderMarketOffer, ...], datetime, bool, ProviderMarketSnapshot | None]:
    """Fetch offers while renewing the exact lease on a background heartbeat."""
    if interval_seconds <= 0:
        raise ValueError("lease heartbeat interval must be positive")
    stop = Event()
    heartbeat_count = 0
    heartbeat_errors: list[BaseException] = []

    def heartbeat() -> None:
        nonlocal heartbeat_count
        while not stop.wait(interval_seconds):
            try:
                polling_registry.renew(
                    provider_id, lease_token=lease_token, now=clock()
                )
                heartbeat_count += 1
            except BaseException as exc:
                heartbeat_errors.append(exc)
                stop.set()
                return

    worker = Thread(
        target=heartbeat,
        name=f"omegaplus-lease-heartbeat-{provider_id}",
        daemon=True,
    )
    worker.start()
    fetch_error: BaseException | None = None
    offers: tuple[ProviderMarketOffer, ...] = ()
    try:
        if require_snapshot:
            fetch_snapshot = getattr(adapter, "fetch_market_snapshot", None)
            if not callable(fetch_snapshot):
                raise TypeError("ledger-enabled adapters must implement fetch_market_snapshot")
            snapshot = fetch_snapshot(timeout_seconds=request_timeout_seconds)
            if not isinstance(snapshot, ProviderMarketSnapshot):
                raise TypeError("fetch_market_snapshot must return ProviderMarketSnapshot")
            offers = tuple(snapshot.offers)
        else:
            snapshot = None
            offers = tuple(adapter.fetch_market_offers(timeout_seconds=request_timeout_seconds))
    except BaseException as exc:
        fetch_error = exc
    finally:
        stop.set()
        worker.join()

    if heartbeat_errors:
        raise LeaseHeartbeatError("provider polling lease heartbeat failed") from heartbeat_errors[0]
    if fetch_error is not None:
        raise fetch_error
    completion_time = clock()
    return offers, completion_time, heartbeat_count > 0, snapshot

def run_scheduled_discovery_cycle(
    adapters: Iterable[ScheduledMarketFeedAdapter],
    registry: MarketDiscoveryRegistry,
    polling_registry: ProviderPollingRegistry,
    *,
    now: datetime,
    intervals_seconds: dict[str, int],
    policy: DiscoveryPolicy = DiscoveryPolicy(),
    training_dispatch: Callable[[DiscoveredMarket], None] | None = None,
    max_offer_age_seconds: int = 300,
    maximum_future_skew_seconds: int = 30,
    lease_heartbeat_interval_seconds: float = 30.0,
    provider_request_timeout_seconds: float = 20.0,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    observation_ledger: ObservationLedger | None = None,
    capture_authorizations: dict[str, ProviderAuthorization] | None = None,
    provider_candidate_registry: ProviderCandidateRegistry | None = None,
) -> ScheduledDiscoveryResult:
    """Poll due, allowlisted adapters; quarantine integrity failures.

    Retryable transport/rate-limit/server failures use bounded exponential
    backoff. Authentication, authorization, schema, identity and timestamp
    integrity failures quarantine the provider until an explicit reviewed
    recovery. Every failed response is excluded from discovery and training.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("scheduler clock must be timezone-aware")
    if not callable(clock):
        raise ValueError("clock must be callable")
    if (isinstance(provider_request_timeout_seconds, bool)
            or not isinstance(provider_request_timeout_seconds, (int, float))
            or not isfinite(provider_request_timeout_seconds)
            or provider_request_timeout_seconds <= 0):
        raise ValueError("provider_request_timeout_seconds must be finite and positive")
    if (isinstance(lease_heartbeat_interval_seconds, bool)
            or not isinstance(lease_heartbeat_interval_seconds, (int, float))
            or lease_heartbeat_interval_seconds <= 0
            or lease_heartbeat_interval_seconds >= polling_registry.lease_seconds):
        raise ValueError("lease heartbeat interval must be positive and shorter than the lease")
    if observation_ledger is not None and capture_authorizations is None:
        raise ValueError("capture_authorizations are required when observation ledger is enabled")
    if observation_ledger is None and capture_authorizations:
        raise ValueError("capture_authorizations require an observation ledger")
    clock_now = clock()
    if clock_now.tzinfo is None or clock_now.utcoffset() is None:
        raise ValueError("heartbeat clock must return timezone-aware timestamps")
    for name, value in (("max_offer_age_seconds", max_offer_age_seconds),
                        ("maximum_future_skew_seconds", maximum_future_skew_seconds)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    current = now.astimezone(timezone.utc)
    reviewed_live_providers = None
    if provider_candidate_registry is not None:
        reviewed_live_providers = set(provider_candidate_registry.eligible_providers(
            purpose="live_capture", now_utc=current
        ))
    offers: list[ProviderMarketOffer] = []
    training_authorized_offers: set[tuple[str, str]] = set()
    polled: list[str] = []
    skipped: list[str] = []
    failures: list[ProviderPollFailure] = []
    quarantined: list[str] = []
    seen: set[str] = set()

    for adapter in adapters:
        provider_id = getattr(adapter, "provider_id", None)
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("market adapter must declare a non-empty provider_id")
        if provider_id in seen:
            raise ValueError("duplicate provider adapter in scheduled cycle")
        seen.add(provider_id)
        if provider_id not in policy.authorized_providers:
            skipped.append(provider_id)
            continue
        if reviewed_live_providers is not None and provider_id not in reviewed_live_providers:
            skipped.append(provider_id)
            continue
        if observation_ledger is not None:
            authorization = (capture_authorizations or {}).get(provider_id)
            if authorization is None or authorization.source_name != provider_id:
                skipped.append(provider_id)
                continue
            authorization_now = clock().astimezone(timezone.utc)
            if not authorization.effective_from_utc <= authorization_now < authorization.effective_until_utc:
                skipped.append(provider_id)
                continue
        interval = intervals_seconds.get(provider_id)
        if interval is None:
            skipped.append(provider_id)
            continue
        polling_registry.register(
            provider_id, interval, authorized_providers=policy.authorized_providers,
            now=now,
        )
        lease_token = polling_registry.claim_due(
            provider_id, authorized_providers=policy.authorized_providers, now=now,
        )
        if lease_token is None:
            skipped.append(provider_id)
            continue
        fetch_completed_at = now
        try:
            provider_offers, fetch_completed_at, _, snapshot = _fetch_with_lease_heartbeat(
                adapter, polling_registry, provider_id, lease_token,
                interval_seconds=lease_heartbeat_interval_seconds,
                clock=clock, initial_now=now,
                require_snapshot=observation_ledger is not None,
                request_timeout_seconds=float(provider_request_timeout_seconds),
            )
            if observation_ledger is not None and snapshot is None:
                raise TypeError("ledger-enabled provider fetch returned no observation snapshot")
            if any(offer.provider != provider_id for offer in provider_offers):
                raise ValueError("market adapter returned an offer for a different provider")
            if any(not offer.source_authorized for offer in provider_offers):
                raise PermissionError("provider returned an offer not marked authorized")
            for offer in provider_offers:
                observed = offer.source_observed_at
                if observed is None:
                    raise ValueError("provider offer is missing source observation timestamp")
                if observed.tzinfo is None or observed.utcoffset() is None:
                    raise ValueError("provider offer timestamp must be timezone-aware")
                observed = observed.astimezone(timezone.utc)
                validation_now = fetch_completed_at.astimezone(timezone.utc)
                age = (validation_now - observed).total_seconds()
                if age > max_offer_age_seconds:
                    raise ValueError("provider offer is stale")
                if age < -maximum_future_skew_seconds:
                    raise ValueError("provider offer timestamp is in the future")
            # Commit evidence only after every offer in this response has passed
            # identity, authorization, and timestamp checks. Invalid batches must
            # not enter the observation ledger even when their raw payload exists.
            if observation_ledger is not None:
                authorization = capture_authorizations.get(provider_id)
                if authorization is None:
                    raise PermissionError("provider has no active capture authorization")
                if snapshot is None:
                    raise TypeError("ledger-enabled provider fetch returned no observation snapshot")
                capture_instant = fetch_completed_at.astimezone(timezone.utc)
                captured_observation = replace(
                    snapshot.observation, observed_at_utc=capture_instant
                )
                capture_provider_observation_batch(
                    captured_observation, observation_ledger,
                    authorization=authorization,
                    authorized_providers=policy.authorized_providers,
                    captured_at_utc=capture_instant,
                )
                # Collection/retention approval does not imply model-training
                # rights. Track only source records explicitly covered by that
                # separate purpose so downstream dispatch cannot inherit rights.
                for record in captured_observation.records:
                    try:
                        authorization.authorize(
                            source_name=provider_id,
                            competition=record.competition,
                            purpose="model_training",
                            at_utc=capture_instant,
                        )
                    except PermissionError:
                        continue
                    training_authorized_offers.add((provider_id, record.source_record_id))
        except Exception as exc:
            decision = classify_provider_failure(exc)
            lease_still_owned = polling_registry.owns_active_lease(
                provider_id, lease_token=lease_token, now=clock()
            )
            if not lease_still_owned:
                failures.append(ProviderPollFailure(
                    provider_id, "lease_lost", FailureDisposition.RETRY.value,
                ))
                continue
            if decision.disposition in (
                FailureDisposition.QUARANTINE,
                FailureDisposition.STOP_AND_REVIEW,
            ):
                polling_registry.quarantine(
                    provider_id, lease_token=lease_token,
                    reason_code=decision.error_code, actor="scheduled-discovery",
                    now=clock(),
                )
                quarantined.append(provider_id)
            else:
                polling_registry.finish(
                    provider_id, lease_token=lease_token, success=False, now=clock(),
                    error_code=decision.error_code,
                )
            failures.append(ProviderPollFailure(
                provider_id, decision.error_code, decision.disposition.value,
            ))
            continue
        polling_registry.finish(
            provider_id, lease_token=lease_token, success=True, now=fetch_completed_at,
        )
        polled.append(provider_id)
        offers.extend(provider_offers)

    discoveries = discover_markets(offers, policy=policy)
    registry.record(discoveries)
    trainable = tuple(
        market for market in discoveries
        if market.eligible and market.offers
        and all(
            (offer.provider, offer.external_market_id) in training_authorized_offers
            for offer in market.offers
        )
    )
    registry.enqueue_training(tuple(market.contract_id for market in trainable))
    if training_dispatch is not None:
        by_id = {market.contract_id: market for market in trainable}
        for contract_id in registry.pending_training():
            market = by_id.get(contract_id)
            if market is None or not market.eligible:
                continue
            try:
                training_dispatch(market)
            except Exception as exc:
                registry.record_training_dispatch_failure(contract_id, type(exc).__name__)
                raise
            else:
                registry.mark_training_dispatched(contract_id)
    return ScheduledDiscoveryResult(
        tuple(discoveries), tuple(polled), tuple(skipped), tuple(failures),
        tuple(quarantined),
    )
