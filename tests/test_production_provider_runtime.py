from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.markets.capture import CaptureAuthorization
from omegaplus_engine.markets.discovery import DiscoveryPolicy
from omegaplus_engine.markets.polling import ProviderPollingRegistry
from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.provider_sources import ProviderSourceCandidate
from omegaplus_engine.markets.production_runtime import ProductionProviderDiscoveryRuntime
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry


def make_runtime(tmp_path, *, duplicate_ledger_path=False):
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    candidate_registry = ProviderCandidateRegistry(tmp_path / "candidates.sqlite")
    market_registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    polling_registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    ledger_path = tmp_path / ("markets.sqlite" if duplicate_ledger_path else "observations.sqlite")
    ledger = ObservationLedger(ledger_path)
    auth = CaptureAuthorization(
        provider_id="licensed-feed", approval_reference="approval:1",
        rights_review_reference="rights:1",
        valid_from_utc=now, valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    return ProductionProviderDiscoveryRuntime(
        candidate_registry=candidate_registry,
        market_registry=market_registry,
        polling_registry=polling_registry,
        adapters=(),
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        observation_ledger=ledger,
        capture_authorizations={"licensed-feed": auth},
        clock=lambda: now,
    )


def test_production_runtime_requires_separate_durable_stores(tmp_path):
    with pytest.raises(ValueError, match="separate database files"):
        make_runtime(tmp_path, duplicate_ledger_path=True)


def test_production_runtime_is_constructed_with_mandatory_registry_and_capture(tmp_path):
    runtime = make_runtime(tmp_path)
    assert isinstance(runtime, ProductionProviderDiscoveryRuntime)


def test_production_runtime_rejects_empty_capture_authorizations(tmp_path):
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="capture authorizations"):
        ProductionProviderDiscoveryRuntime(
            candidate_registry=ProviderCandidateRegistry(tmp_path / "c.sqlite"),
            market_registry=MarketDiscoveryRegistry(tmp_path / "m.sqlite"),
            polling_registry=ProviderPollingRegistry(tmp_path / "p.sqlite"),
            adapters=(), intervals_seconds={},
            policy=DiscoveryPolicy(authorized_providers=frozenset()),
            observation_ledger=ObservationLedger(tmp_path / "o.sqlite"),
            capture_authorizations={}, clock=lambda: now,
        )



def test_production_runtime_blocks_unreviewed_provider_before_network_contact(tmp_path):
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    runtime_parts = {
        "candidate_registry": ProviderCandidateRegistry(tmp_path / "candidates.sqlite"),
        "market_registry": MarketDiscoveryRegistry(tmp_path / "markets.sqlite"),
        "polling_registry": ProviderPollingRegistry(tmp_path / "polling.sqlite"),
        "observation_ledger": ObservationLedger(tmp_path / "observations.sqlite"),
    }
    runtime_parts["candidate_registry"].record_discovery(
        ProviderSourceCandidate(
            provider_id="licensed-feed",
            display_name="Licensed feed",
            discovery_reference="https://directory.example/feed",
            official_api_documentation="https://feed.example/docs",
            terms_reference="https://feed.example/terms",
        ),
        discovered_at_utc=now,
    )

    class MustNotBeContacted:
        provider_id = "licensed-feed"

        def fetch_market_snapshot(self):
            raise AssertionError("unreviewed provider must be blocked before network contact")

    runtime = ProductionProviderDiscoveryRuntime(
        **runtime_parts,
        adapters=(MustNotBeContacted(),),
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        capture_authorizations={
            "licensed-feed": CaptureAuthorization(
                provider_id="licensed-feed", approval_reference="approval:1",
                rights_review_reference="rights:1", valid_from_utc=now,
                valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
            )
        },
        clock=lambda: now,
    )

    result = runtime.run_tick(now=now)
    assert result.discoveries == ()
    assert result.polled_providers == ()
    assert result.skipped_providers == ("licensed-feed",)


def test_production_runtime_rejects_non_callable_clock_before_startup(tmp_path):
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="clock must be callable"):
        ProductionProviderDiscoveryRuntime(
            candidate_registry=ProviderCandidateRegistry(tmp_path / "c.sqlite"),
            market_registry=MarketDiscoveryRegistry(tmp_path / "m.sqlite"),
            polling_registry=ProviderPollingRegistry(tmp_path / "p.sqlite"),
            adapters=(), intervals_seconds={},
            policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
            observation_ledger=ObservationLedger(tmp_path / "o.sqlite"),
            capture_authorizations={
                "licensed-feed": CaptureAuthorization(
                    provider_id="licensed-feed", approval_reference="approval:1",
                    rights_review_reference="rights:1", valid_from_utc=now,
                    valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
                )
            },
            clock=None,
        )


def test_production_runtime_rejects_naive_clock_before_startup(tmp_path):
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    naive = datetime(2026, 12, 18, 12)
    with pytest.raises(ValueError, match="timezone-aware"):
        ProductionProviderDiscoveryRuntime(
            candidate_registry=ProviderCandidateRegistry(tmp_path / "c.sqlite"),
            market_registry=MarketDiscoveryRegistry(tmp_path / "m.sqlite"),
            polling_registry=ProviderPollingRegistry(tmp_path / "p.sqlite"),
            adapters=(), intervals_seconds={},
            policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
            observation_ledger=ObservationLedger(tmp_path / "o.sqlite"),
            capture_authorizations={
                "licensed-feed": CaptureAuthorization(
                    provider_id="licensed-feed", approval_reference="approval:1",
                    rights_review_reference="rights:1", valid_from_utc=now,
                    valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
                )
            },
            clock=lambda: naive,
        )
