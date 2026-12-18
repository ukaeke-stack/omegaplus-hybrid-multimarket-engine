from dataclasses import replace
from datetime import datetime, timezone

from omegaplus_engine.markets.discovery import DiscoveryPolicy, ProviderMarketOffer
from omegaplus_engine.markets.polling import ProviderPollingRegistry
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.provider_sources import ProviderSourceCandidate
from omegaplus_engine.markets.http_transport import ProviderHTTPError
from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.service import (
    run_scheduled_discovery_cycle as _run_scheduled_discovery_cycle,
)


def run_scheduled_discovery_cycle(*args, **kwargs):
    tick_now = kwargs["now"]
    kwargs.setdefault("clock", lambda: tick_now)
    return _run_scheduled_discovery_cycle(*args, **kwargs)


NOW = datetime(2026, 12, 18, 7, 0, tzinfo=timezone.utc)
ALLOWED = frozenset({"licensed-feed"})


def offer():
    return ProviderMarketOffer(
        provider="licensed-feed", external_market_id="total-2.5",
        event_scope="match", family="goals_total",
        selection_schema=("over", "under"), line="2.5", period="regulation",
        settlement_rules="90 minutes only", source_authorized=True,
        data_coverage=.9, settlement_reliability=.99, sample_size=900,
        source_quality=.9, competition_coverage=.7, usefulness=.8,
        resource_cost=5, source_observed_at=NOW,
    )


class Adapter:
    provider_id = "licensed-feed"

    def __init__(self, response=None, error=None):
        self.response = response if response is not None else [offer()]
        self.error = error
        self.calls = 0

    def fetch_market_offers(self, *, timeout_seconds):
        assert timeout_seconds == 20.0
        self.calls += 1
        if self.error:
            raise self.error
        return self.response


def setup(tmp_path):
    return (
        MarketDiscoveryRegistry(tmp_path / "markets.sqlite"),
        ProviderPollingRegistry(
            tmp_path / "polling.sqlite",
            reviewer_authorizer=lambda reviewer: reviewer == "admin-review",
        ),
    )


def test_scheduled_tick_polls_due_allowlisted_provider_and_dispatches(tmp_path):
    market_registry, poll_registry = setup(tmp_path)
    adapter = Adapter()
    dispatched = []
    result = run_scheduled_discovery_cycle(
        [adapter], market_registry, poll_registry, now=NOW,
        intervals_seconds={"licensed-feed": 300},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
        training_dispatch=dispatched.append,
    )
    assert adapter.calls == 1
    assert result.polled_providers == ("licensed-feed",)
    assert len(result.discoveries) == 1 and result.discoveries[0].eligible
    assert len(dispatched) == 1


def test_not_due_provider_is_not_contacted_again(tmp_path):
    market_registry, poll_registry = setup(tmp_path)
    adapter = Adapter()
    kwargs = dict(
        adapters=[adapter], registry=market_registry, polling_registry=poll_registry,
        intervals_seconds={"licensed-feed": 300},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
    )
    run_scheduled_discovery_cycle(now=NOW, **kwargs)
    result = run_scheduled_discovery_cycle(now=NOW, **kwargs)
    assert adapter.calls == 1
    assert result.polled_providers == ()
    assert result.skipped_providers == ("licensed-feed",)


def test_failed_provider_is_backed_off_and_excluded_from_evidence(tmp_path):
    market_registry, poll_registry = setup(tmp_path)
    adapter = Adapter(error=TimeoutError())
    result = run_scheduled_discovery_cycle(
        [adapter], market_registry, poll_registry, now=NOW,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
    )
    assert result.discoveries == ()
    assert result.failures[0].error_code == "TimeoutError"
    assert poll_registry.health("licensed-feed")["consecutive_failures"] == 1


def test_provider_returning_unauthorized_offer_is_excluded(tmp_path):
    market_registry, poll_registry = setup(tmp_path)
    adapter = Adapter(response=[replace(offer(), source_authorized=False)])
    result = run_scheduled_discovery_cycle(
        [adapter], market_registry, poll_registry, now=NOW,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
    )
    assert result.discoveries == ()
    assert result.failures[0].error_code == "PermissionError"
    assert market_registry.list_markets() == ()


def test_unallowlisted_adapter_is_never_contacted(tmp_path):
    market_registry, poll_registry = setup(tmp_path)

    class Unapproved(Adapter):
        provider_id = "unapproved"

    adapter = Unapproved()
    result = run_scheduled_discovery_cycle(
        [adapter], market_registry, poll_registry, now=NOW,
        intervals_seconds={"unapproved": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
    )
    assert adapter.calls == 0
    assert result.skipped_providers == ("unapproved",)


def test_stale_provider_offer_is_rejected_before_discovery(tmp_path):
    market_registry, poll_registry = setup(tmp_path)
    stale = replace(offer(), source_observed_at=NOW.replace(year=2025))
    adapter = Adapter(response=[stale])
    result = run_scheduled_discovery_cycle(
        [adapter], market_registry, poll_registry, now=NOW,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
    )
    assert result.discoveries == ()
    assert result.failures[0].error_code == "ValueError"
    assert market_registry.list_markets() == ()


def test_missing_provider_timestamp_is_rejected(tmp_path):
    market_registry, poll_registry = setup(tmp_path)
    missing = replace(offer(), source_observed_at=None)
    result = run_scheduled_discovery_cycle(
        [Adapter(response=[missing])], market_registry, poll_registry, now=NOW,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
    )
    assert result.discoveries == ()
    assert result.failures[0].error_code == "ValueError"


def test_future_provider_timestamp_beyond_skew_is_rejected(tmp_path):
    market_registry, poll_registry = setup(tmp_path)
    future = replace(offer(), source_observed_at=NOW.replace(hour=9))
    result = run_scheduled_discovery_cycle(
        [Adapter(response=[future])], market_registry, poll_registry, now=NOW,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
    )
    assert result.discoveries == ()
    assert result.failures[0].error_code == "ValueError"



def test_stale_timestamp_quarantines_provider_until_reviewed_recovery(tmp_path):
    market_registry, poll_registry = setup(tmp_path)
    stale = replace(offer(), source_observed_at=NOW.replace(year=2025))
    adapter = Adapter(response=[stale])
    result = run_scheduled_discovery_cycle(
        [adapter], market_registry, poll_registry, now=NOW,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
    )
    assert result.discoveries == ()
    assert result.quarantined_providers == ("licensed-feed",)
    assert result.failures[0].disposition == "quarantine"
    assert poll_registry.health("licensed-feed")["quarantine_reason"] == "ValueError"

    later = run_scheduled_discovery_cycle(
        [Adapter()], market_registry, poll_registry, now=NOW.replace(hour=9),
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
    )
    assert later.polled_providers == ()
    assert later.skipped_providers == ("licensed-feed",)

    poll_registry.clear_quarantine(
        "licensed-feed", reviewed_by="admin-review",
        reason="provider timestamp mapping corrected", now=NOW.replace(hour=9),
    )
    fresh_offer = replace(offer(), source_observed_at=NOW.replace(hour=9))
    recovered = run_scheduled_discovery_cycle(
        [Adapter(response=[fresh_offer])], market_registry, poll_registry,
        now=NOW.replace(hour=9),
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
    )
    assert recovered.polled_providers == ("licensed-feed",)
    assert recovered.discoveries[0].eligible



def test_long_provider_fetch_renews_lease_until_completion(tmp_path):
    import time

    now = datetime.now(timezone.utc)
    market_registry = MarketDiscoveryRegistry(tmp_path / "markets.sqlite")
    poll_registry = ProviderPollingRegistry(
        tmp_path / "polling.sqlite", lease_seconds=1
    )
    fresh = replace(offer(), source_observed_at=now)

    class SlowAdapter(Adapter):
        def fetch_market_offers(self, *, timeout_seconds):
            time.sleep(1.3)
            return [fresh]

    result = _run_scheduled_discovery_cycle(
        [SlowAdapter()], market_registry, poll_registry, now=now,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
        lease_heartbeat_interval_seconds=0.2,
        clock=lambda: datetime.now(timezone.utc),
    )
    assert result.polled_providers == ("licensed-feed",)
    assert result.failures == ()
    assert len(result.discoveries) == 1

def test_candidate_registry_blocks_unreviewed_provider_before_network_call(tmp_path):
    market_registry, poll_registry = setup(tmp_path)
    candidate_registry = ProviderCandidateRegistry(tmp_path / "candidates.sqlite")
    candidate_registry.record_discovery(
        ProviderSourceCandidate(
            provider_id="licensed-feed", display_name="Licensed Feed",
            discovery_reference="https://directory.example/feed",
            official_api_documentation="https://feed.example/docs",
            terms_reference="https://feed.example/terms",
            api_access_verified=True, commercial_use_rights_confirmed=True,
            retention_rights_confirmed=True, stable_record_ids=True,
            timezone_aware_kickoff=True,
        ),
        discovered_at_utc=NOW,
    )
    adapter = Adapter()
    result = run_scheduled_discovery_cycle(
        [adapter], market_registry, poll_registry, now=NOW,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
        provider_candidate_registry=candidate_registry,
    )
    assert adapter.calls == 0
    assert result.polled_providers == ()
    assert result.skipped_providers == ("licensed-feed",)


def test_candidate_registry_blocks_expired_provider_approval(tmp_path):
    from datetime import timedelta

    market_registry, poll_registry = setup(tmp_path)
    candidate_registry = ProviderCandidateRegistry(tmp_path / "candidates.sqlite")
    candidate_registry.record_discovery(
        ProviderSourceCandidate(
            provider_id="licensed-feed", display_name="Licensed Feed",
            discovery_reference="https://directory.example/feed",
            official_api_documentation="https://feed.example/docs",
            terms_reference="https://feed.example/terms",
            api_access_verified=True, commercial_use_rights_confirmed=True,
            retention_rights_confirmed=True, stable_record_ids=True,
            timezone_aware_kickoff=True,
        ),
        discovered_at_utc=NOW - timedelta(days=2),
    )
    candidate_registry.review(
        "licensed-feed", decision="approved", reviewer_id="reviewer",
        reason="verified for a short window",
        evidence_references=("https://feed.example/terms",),
        reviewed_at_utc=NOW - timedelta(days=2),
        valid_from_utc=NOW - timedelta(days=2),
        valid_until_utc=NOW - timedelta(days=1),
    )
    adapter = Adapter()
    result = run_scheduled_discovery_cycle(
        [adapter], market_registry, poll_registry, now=NOW,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
        provider_candidate_registry=candidate_registry,
    )
    assert adapter.calls == 0
    assert result.skipped_providers == ("licensed-feed",)


def test_invalid_provider_request_timeout_is_rejected_before_fetch(tmp_path):
    market_registry, poll_registry = setup(tmp_path)
    adapter = Adapter()
    import pytest
    with pytest.raises(ValueError, match="finite and positive"):
        run_scheduled_discovery_cycle(
            [adapter], market_registry, poll_registry, now=NOW,
            intervals_seconds={"licensed-feed": 60},
            policy=DiscoveryPolicy(authorized_providers=ALLOWED),
            provider_request_timeout_seconds=float("inf"),
        )
    assert adapter.calls == 0


import pytest


@pytest.mark.parametrize(
    ("status_code", "disposition", "quarantined"),
    [
        (408, "retry", False),
        (425, "retry", False),
        (429, "retry", False),
        (503, "retry", False),
        (401, "stop_and_review", True),
        (403, "stop_and_review", True),
        (404, "quarantine", True),
        (422, "quarantine", True),
    ],
)
def test_http_transport_failures_follow_poll_recovery_policy(
    tmp_path, status_code, disposition, quarantined
):
    market_registry, poll_registry = setup(tmp_path)
    adapter = Adapter(error=ProviderHTTPError(status_code))
    dispatched = []

    result = run_scheduled_discovery_cycle(
        [adapter], market_registry, poll_registry, now=NOW,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
        training_dispatch=dispatched.append,
    )

    assert adapter.calls == 1
    assert result.discoveries == ()
    assert result.failures[0].error_code == f"http_{status_code}"
    assert result.failures[0].disposition == disposition
    assert ("licensed-feed" in result.quarantined_providers) is quarantined
    assert market_registry.list_markets() == ()
    assert dispatched == []
    health = poll_registry.health("licensed-feed")
    if quarantined:
        assert health["quarantine_reason"] == f"http_{status_code}"
    else:
        assert health["consecutive_failures"] == 1
