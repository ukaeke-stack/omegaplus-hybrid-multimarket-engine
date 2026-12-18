from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.markets.capture import (
    CaptureAuthorization,
    ProviderMarketSnapshot,
    ProviderObservationBatch,
    ProviderObservationRecord,
)
from omegaplus_engine.markets.discovery import ProviderMarketOffer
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


def test_approved_runtime_capture_and_authorization_survive_process_restart(tmp_path):
    # Use a real UTC instant: the capture boundary correctly rejects future timestamps.
    now = datetime.now(timezone.utc)
    paths = {
        "candidate": tmp_path / "candidates.sqlite",
        "market": tmp_path / "markets.sqlite",
        "polling": tmp_path / "polling.sqlite",
        "ledger": tmp_path / "observations.sqlite",
    }
    candidate_registry = ProviderCandidateRegistry(paths["candidate"])
    candidate_registry.record_discovery(
        ProviderSourceCandidate(
            provider_id="licensed-feed", display_name="Licensed feed",
            discovery_reference="https://directory.example/feed",
            official_api_documentation="https://feed.example/docs",
            terms_reference="https://feed.example/terms",
            api_access_verified=True, commercial_use_rights_confirmed=True,
            retention_rights_confirmed=True, stable_record_ids=True,
            timezone_aware_kickoff=True,
        ),
        discovered_at_utc=now,
    )
    candidate_registry.review(
        "licensed-feed", decision="approved", reviewer_id="reviewer-1",
        reason="API access and commercial-use terms verified",
        evidence_references=("https://feed.example/docs", "https://feed.example/terms"),
        reviewed_at_utc=now, valid_from_utc=now,
        valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    for evidence_kind, evidence_url in (
        ("api_documentation", "https://feed.example/docs"),
        ("terms", "https://feed.example/terms"),
    ):
        candidate_registry.record_evidence_check(
            "licensed-feed", evidence_kind=evidence_kind, evidence_url=evidence_url,
            outcome="verified_unchanged", reviewer_id="reviewer-1",
            notes="Manually reviewed registered evidence.", checked_at_utc=now,
        )
    authorization = CaptureAuthorization(
        "licensed-feed", "approval:1", "rights:1", now,
        datetime(2027, 1, 1, tzinfo=timezone.utc),
    )

    class SnapshotAdapter:
        provider_id = "licensed-feed"

        def fetch_market_snapshot(self):
            offer = ProviderMarketOffer(
                provider="licensed-feed", external_market_id="total-2.5",
                event_scope="match", family="goals_total",
                selection_schema=("over", "under"), line="2.5",
                period="regulation", settlement_rules="90 minutes only",
                source_authorized=True, data_coverage=.9,
                settlement_reliability=.99, sample_size=900,
                source_quality=.9, competition_coverage=.7,
                usefulness=.8, resource_cost=5, source_observed_at=now,
            )
            observation = ProviderObservationBatch(
                provider_id="licensed-feed",
                source_endpoint="https://feed.example/markets",
                observed_at_utc=now,
                raw_payload=b'{"market":"total-2.5"}',
                records=(ProviderObservationRecord("total-2.5"),),
                collector_version="runtime-test", response_status=200,
                response_headers={"content-type": "application/json"},
            )
            return ProviderMarketSnapshot((offer,), observation)

    runtime = ProductionProviderDiscoveryRuntime(
        candidate_registry=candidate_registry,
        market_registry=MarketDiscoveryRegistry(paths["market"]),
        polling_registry=ProviderPollingRegistry(paths["polling"]),
        adapters=(SnapshotAdapter(),), intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(
            minimum_data_coverage=.5, minimum_settlement_reliability=.9,
            minimum_sample_size=1, minimum_source_quality=.5,
            minimum_competition_coverage=.1, authorized_providers=frozenset({"licensed-feed"}),
        ),
        observation_ledger=ObservationLedger(paths["ledger"]),
        capture_authorizations={"licensed-feed": authorization},
        clock=lambda: now,
    )

    result = runtime.run_tick(now=now)
    assert result.polled_providers == ("licensed-feed",)
    assert len(result.discoveries) == 1

    restarted_candidates = ProviderCandidateRegistry(paths["candidate"])
    restarted_polling = ProviderPollingRegistry(paths["polling"])
    restarted_ledger = ObservationLedger(paths["ledger"])
    assert restarted_candidates.eligible_providers(
        purpose="live_capture", now_utc=now
    ) == ("licensed-feed",)
    assert restarted_polling.health("licensed-feed")["last_success_at"] == now.isoformat()
    rows = restarted_ledger.observations_as_of(now)
    assert len(rows) == 1
    assert rows[0]["raw_payload"] == b'{"market":"total-2.5"}'


def test_revoked_provider_remains_blocked_after_runtime_restart(tmp_path):
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    candidate_path = tmp_path / "candidates.sqlite"
    candidates = ProviderCandidateRegistry(candidate_path)
    candidates.record_discovery(
        ProviderSourceCandidate(
            provider_id="licensed-feed", display_name="Licensed feed",
            discovery_reference="https://directory.example/feed",
            official_api_documentation="https://feed.example/docs",
            terms_reference="https://feed.example/terms",
        ),
        discovered_at_utc=now,
    )
    candidates.review(
        "licensed-feed", decision="approved", reviewer_id="reviewer-1",
        reason="rights verified", evidence_references=("https://feed.example/terms",),
        reviewed_at_utc=now, valid_from_utc=now,
        valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    candidates.review(
        "licensed-feed", decision="revoked", reviewer_id="reviewer-2",
        reason="commercial rights withdrawn",
        evidence_references=("https://feed.example/updated-terms",),
        reviewed_at_utc=now,
    )

    class MustNotBeContacted:
        provider_id = "licensed-feed"

        def fetch_market_snapshot(self):
            raise AssertionError("revoked provider must not be polled after restart")

    runtime = ProductionProviderDiscoveryRuntime(
        candidate_registry=ProviderCandidateRegistry(candidate_path),
        market_registry=MarketDiscoveryRegistry(tmp_path / "markets.sqlite"),
        polling_registry=ProviderPollingRegistry(tmp_path / "polling.sqlite"),
        adapters=(MustNotBeContacted(),), intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        observation_ledger=ObservationLedger(tmp_path / "observations.sqlite"),
        capture_authorizations={
            "licensed-feed": CaptureAuthorization(
                "licensed-feed", "approval:1", "rights:1", now,
                datetime(2027, 1, 1, tzinfo=timezone.utc),
            )
        },
        clock=lambda: now,
    )
    result = runtime.run_tick(now=now)
    assert result.polled_providers == ()
    assert result.skipped_providers == ("licensed-feed",)
    assert ProviderCandidateRegistry(candidate_path).eligible_providers(
        purpose="live_capture", now_utc=now
    ) == ()


def _approved_live_candidate(registry, now):
    registry.record_discovery(
        ProviderSourceCandidate(
            provider_id="licensed-feed", display_name="Licensed feed",
            discovery_reference="https://directory.example/feed",
            official_api_documentation="https://feed.example/docs",
            terms_reference="https://feed.example/terms",
            api_access_verified=True, commercial_use_rights_confirmed=True,
            retention_rights_confirmed=True, stable_record_ids=True,
            timezone_aware_kickoff=True,
        ),
        discovered_at_utc=now,
    )
    registry.review(
        "licensed-feed", decision="approved", reviewer_id="reviewer-1",
        reason="rights verified",
        evidence_references=("https://feed.example/docs", "https://feed.example/terms"),
        reviewed_at_utc=now,
        valid_from_utc=now,
        valid_until_utc=now + timedelta(days=1),
    )
    for evidence_kind, evidence_url in (
        ("api_documentation", "https://feed.example/docs"),
        ("terms", "https://feed.example/terms"),
    ):
        registry.record_evidence_check(
            "licensed-feed", evidence_kind=evidence_kind, evidence_url=evidence_url,
            outcome="verified_unchanged", reviewer_id="reviewer-1",
            notes="Manually reviewed registered evidence.", checked_at_utc=now,
        )


@pytest.mark.parametrize("window", ["expired", "not_yet_valid"])
def test_runtime_rejects_inactive_capture_authorization_before_network_contact(tmp_path, window):
    now = datetime.now(timezone.utc)
    candidate_registry = ProviderCandidateRegistry(tmp_path / "candidates.sqlite")
    _approved_live_candidate(candidate_registry, now)

    if window == "expired":
        valid_from = now - timedelta(hours=2)
        valid_until = now - timedelta(hours=1)
    else:
        valid_from = now + timedelta(hours=1)
        valid_until = now + timedelta(hours=2)

    class MustNotBeContacted:
        provider_id = "licensed-feed"

        def __init__(self):
            self.calls = 0

        def fetch_market_snapshot(self):
            self.calls += 1
            raise RuntimeError("adapter should not be called")

    adapter = MustNotBeContacted()
    runtime = ProductionProviderDiscoveryRuntime(
        candidate_registry=candidate_registry,
        market_registry=MarketDiscoveryRegistry(tmp_path / "markets.sqlite"),
        polling_registry=ProviderPollingRegistry(tmp_path / "polling.sqlite"),
        adapters=(adapter,), intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        observation_ledger=ObservationLedger(tmp_path / "observations.sqlite"),
        capture_authorizations={
            "licensed-feed": CaptureAuthorization(
                "licensed-feed", "approval:1", "rights:1", valid_from, valid_until,
            )
        },
        clock=lambda: now,
    )

    result = runtime.run_tick(now=now)
    assert adapter.calls == 0
    assert result.polled_providers == ()
    assert result.skipped_providers == ("licensed-feed",)


def test_runtime_revalidates_clock_timezone_on_every_sample(tmp_path):
    now = datetime.now(timezone.utc)
    naive = datetime.now()
    samples = iter((now, naive))
    candidate_registry = ProviderCandidateRegistry(tmp_path / "candidates.sqlite")
    _approved_live_candidate(candidate_registry, now)

    class MustNotBeContacted:
        provider_id = "licensed-feed"

        def fetch_market_snapshot(self):
            raise AssertionError("invalid clock must fail before network contact")

    runtime = ProductionProviderDiscoveryRuntime(
        candidate_registry=candidate_registry,
        market_registry=MarketDiscoveryRegistry(tmp_path / "markets.sqlite"),
        polling_registry=ProviderPollingRegistry(tmp_path / "polling.sqlite"),
        adapters=(MustNotBeContacted(),), intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        observation_ledger=ObservationLedger(tmp_path / "observations.sqlite"),
        capture_authorizations={
            "licensed-feed": CaptureAuthorization(
                "licensed-feed", "approval:1", "rights:1",
                now - timedelta(hours=1), now + timedelta(days=1),
            )
        },
        clock=lambda: next(samples),
    )

    with pytest.raises(ValueError, match="timezone-aware"):
        runtime.run_tick(now=now)



def test_production_runtime_creates_supervisor_bound_to_gated_tick(tmp_path):
    from omegaplus_engine.markets.supervisor import ScheduledDiscoverySupervisor

    runtime = make_runtime(tmp_path)
    supervisor = runtime.create_supervisor(interval_seconds=30)
    assert isinstance(supervisor, ScheduledDiscoverySupervisor)
    result = supervisor.tick()
    assert result.discoveries == ()
    assert result.polled_providers == ()

def test_runtime_keeps_quarantined_provider_blocked_after_process_restart(tmp_path):
    now = datetime.now(timezone.utc)
    candidate_path = tmp_path / "candidates.sqlite"
    polling_path = tmp_path / "polling.sqlite"
    candidates = ProviderCandidateRegistry(candidate_path)
    _approved_live_candidate(candidates, now)

    first_process = ProviderPollingRegistry(polling_path)
    first_process.register(
        "licensed-feed", 60,
        authorized_providers=frozenset({"licensed-feed"}), now=now,
    )
    lease = first_process.claim_due(
        "licensed-feed", authorized_providers=frozenset({"licensed-feed"}), now=now,
    )
    assert lease
    first_process.quarantine(
        "licensed-feed", lease_token=lease,
        reason_code="timestamp_integrity_failure", actor="runtime", now=now,
    )

    class MustNotBeContacted:
        provider_id = "licensed-feed"

        def fetch_market_snapshot(self):
            raise AssertionError("quarantined provider must not be contacted after restart")

    restarted_polling = ProviderPollingRegistry(polling_path)

    runtime = ProductionProviderDiscoveryRuntime(
        candidate_registry=ProviderCandidateRegistry(candidate_path),
        market_registry=MarketDiscoveryRegistry(tmp_path / "markets.sqlite"),
        polling_registry=restarted_polling,
        adapters=(MustNotBeContacted(),),
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        observation_ledger=ObservationLedger(tmp_path / "observations.sqlite"),
        capture_authorizations={
            "licensed-feed": CaptureAuthorization(
                "licensed-feed", "approval:1", "rights:1",
                now - timedelta(minutes=1), now + timedelta(days=1),
            )
        },
        clock=lambda: now,
    )

    result = runtime.run_tick(now=now)
    assert result.polled_providers == ()
    assert result.skipped_providers == ("licensed-feed",)
    assert restarted_polling.health("licensed-feed")["quarantine_reason"] == (
        "timestamp_integrity_failure"
    )
    assert restarted_polling.events("licensed-feed")[0]["event_type"] == "quarantined"



def test_supervisor_tick_cannot_bypass_unreviewed_provider_gate(tmp_path):
    now = datetime.now(timezone.utc)
    candidate_registry = ProviderCandidateRegistry(tmp_path / "candidates.sqlite")
    candidate_registry.record_discovery(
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

        def __init__(self):
            self.calls = 0

        def fetch_market_snapshot(self):
            self.calls += 1
            raise AssertionError("supervisor must preserve the runtime approval gate")

    adapter = MustNotBeContacted()
    runtime = ProductionProviderDiscoveryRuntime(
        candidate_registry=candidate_registry,
        market_registry=MarketDiscoveryRegistry(tmp_path / "markets.sqlite"),
        polling_registry=ProviderPollingRegistry(tmp_path / "polling.sqlite"),
        adapters=(adapter,),
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=frozenset({"licensed-feed"})),
        observation_ledger=ObservationLedger(tmp_path / "observations.sqlite"),
        capture_authorizations={
            "licensed-feed": CaptureAuthorization(
                "licensed-feed", "approval:1", "rights:1",
                now - timedelta(minutes=1), now + timedelta(days=1),
            )
        },
        clock=lambda: now,
    )

    result = runtime.create_supervisor(interval_seconds=30).tick()

    assert adapter.calls == 0
    assert result.polled_providers == ()
    assert result.skipped_providers == ("licensed-feed",)
