from datetime import datetime, timedelta, timezone

import pytest
from dataclasses import replace

from omegaplus_engine.markets.discovery import DiscoveryPolicy, ProviderMarketOffer
from omegaplus_engine.markets.polling import ProviderPollingRegistry
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.service import run_scheduled_discovery_cycle as _run_scheduled_discovery_cycle

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.markets.capture import (
    CaptureAuthorization,
    ProviderMarketSnapshot,
    ProviderObservationBatch,
    ProviderObservationRecord,
    capture_provider_observation_batch,
)


NOW = datetime.now(timezone.utc).replace(microsecond=0)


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

    def __init__(self):
        self.calls = 0

    def fetch_market_offers(self, *, timeout_seconds):
        assert timeout_seconds == 20.0
        self.calls += 1
        return [offer()]


def setup(tmp_path):
    return (
        MarketDiscoveryRegistry(tmp_path / "markets.sqlite"),
        ProviderPollingRegistry(tmp_path / "polling.sqlite"),
    )
AUTH = CaptureAuthorization(
    provider_id="approved-feed",
    approval_reference="approval:2026-01",
    rights_review_reference="rights:2026-01",
    valid_from_utc=NOW - timedelta(days=1),
    valid_until_utc=NOW + timedelta(days=1),
)


def batch(**changes):
    values = dict(
        provider_id="approved-feed",
        source_endpoint="https://api.example.test/v1/matches",
        observed_at_utc=NOW,
        raw_payload=b'{"matches":[{"id":"m-1","status":"FT"}]}',
        records=(ProviderObservationRecord("m-1", "FT"),),
        collector_version="collector-1",
        response_status=200,
        response_headers={"content-type": "application/json", "authorization": "must-not-persist"},
        provider_revision="rev-42",
    )
    values.update(changes)
    return ProviderObservationBatch(**values)


def test_capture_persists_exact_payload_and_local_observation_time(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    ids = capture_provider_observation_batch(
        batch(), ledger, authorization=AUTH,
        authorized_providers=frozenset({"approved-feed"}), captured_at_utc=NOW,
    )
    row = ledger.observations_as_of(NOW)[0]
    assert ids == (row["observation_id"],)
    assert row["raw_payload"] == b'{"matches":[{"id":"m-1","status":"FT"}]}'
    assert row["provider_revision"] == "rev-42"
    assert row["observed_at_utc"] == NOW.isoformat()
    assert "authorization" not in row["response_headers_json"]
    assert row["approval_reference"] == AUTH.approval_reference


def test_capture_rejects_provider_not_allowlisted(tmp_path):
    with pytest.raises(PermissionError):
        capture_provider_observation_batch(
            batch(), ObservationLedger(tmp_path / "o.sqlite"),
            authorization=AUTH, authorized_providers=frozenset(),
            captured_at_utc=NOW,
        )


def test_capture_rejects_wrong_provider_identity(tmp_path):
    with pytest.raises(PermissionError):
        capture_provider_observation_batch(
            batch(provider_id="other-feed"), ObservationLedger(tmp_path / "o.sqlite"),
            authorization=AUTH, authorized_providers=frozenset({"other-feed"}),
            captured_at_utc=NOW,
        )


def test_capture_rejects_expired_rights(tmp_path):
    expired = CaptureAuthorization(
        "approved-feed", "approval:x", "rights:x",
        NOW - timedelta(days=2), NOW - timedelta(days=1),
    )
    with pytest.raises(PermissionError):
        capture_provider_observation_batch(
            batch(), ObservationLedger(tmp_path / "o.sqlite"),
            authorization=expired, authorized_providers=frozenset({"approved-feed"}),
            captured_at_utc=NOW,
        )


def test_capture_requires_exact_local_observation_instant(tmp_path):
    with pytest.raises(ValueError):
        capture_provider_observation_batch(
            batch(observed_at_utc=NOW - timedelta(seconds=2)),
            ObservationLedger(tmp_path / "o.sqlite"), authorization=AUTH,
            authorized_providers=frozenset({"approved-feed"}), captured_at_utc=NOW,
        )


def test_capture_rejects_failed_http_response(tmp_path):
    with pytest.raises(ValueError):
        batch(response_status=503)


def test_capture_rejects_duplicate_record_ids(tmp_path):
    with pytest.raises(ValueError):
        batch(records=(ProviderObservationRecord("m-1"), ProviderObservationRecord("m-1")))


def test_capture_keeps_multiple_record_ids_tied_to_same_response(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    rows = batch(records=(
        ProviderObservationRecord("m-1", "FT"),
        ProviderObservationRecord("m-2", "NS"),
    ))
    capture_provider_observation_batch(
        rows, ledger, authorization=AUTH,
        authorized_providers=frozenset({"approved-feed"}), captured_at_utc=NOW,
    )
    observed = ledger.observations_as_of(NOW)
    assert [row["source_record_id"] for row in observed] == ["m-1", "m-2"]
    assert len({row["payload_sha256"] for row in observed}) == 1



def test_capture_batch_rolls_back_all_rows_if_later_append_fails(tmp_path, monkeypatch):
    ledger = ObservationLedger(tmp_path / "atomic.sqlite")
    records = batch(records=(
        ProviderObservationRecord("m-1", "FT"),
        ProviderObservationRecord("m-2", "NS"),
    ))
    original = ledger.append_observation
    calls = 0

    def fail_on_second(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("simulated second-row failure")
        return original(**kwargs)

    monkeypatch.setattr(ledger, "append_observation", fail_on_second)
    with pytest.raises(RuntimeError, match="simulated second-row failure"):
        capture_provider_observation_batch(
            records, ledger, authorization=AUTH,
            authorized_providers=frozenset({"approved-feed"}), captured_at_utc=NOW,
        )
    assert ledger.observations_as_of(NOW) == []


def test_provider_snapshot_rejects_untyped_market_offers():
    with pytest.raises(TypeError, match="ProviderMarketOffer"):
        ProviderMarketSnapshot((object(),), batch())

def test_provider_snapshot_rejects_missing_source_observation_timestamp():
    mapped = replace(offer(), external_market_id="m-1", source_observed_at=None)
    with pytest.raises(ValueError, match="source observation timestamp"):
        ProviderMarketSnapshot((mapped,), batch(provider_id="licensed-feed"))


def test_provider_snapshot_rejects_duplicate_external_market_ids():
    mapped = replace(offer(), external_market_id="m-1")
    with pytest.raises(ValueError, match="unique external market IDs"):
        ProviderMarketSnapshot((mapped, mapped), batch(provider_id="licensed-feed"))


def test_provider_snapshot_rejects_offer_not_in_exact_response():
    mapped = replace(offer(), external_market_id="not-in-response")
    with pytest.raises(ValueError, match="map to a source record"):
        ProviderMarketSnapshot((mapped,), batch(provider_id="licensed-feed"))


def test_scheduled_cycle_captures_same_response_snapshot_before_discovery(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    authorization = CaptureAuthorization(
        "licensed-feed", "approval:feed", "rights:feed",
        NOW.replace(year=2026, month=1), NOW.replace(year=2027, month=1),
    )
    response = b'{"id":"total-2.5","status":"active"}'
    captured_at = NOW

    class SnapshotAdapter(Adapter):
        def fetch_market_snapshot(self, *, timeout_seconds):
            assert timeout_seconds == 20.0
            observed_offer = replace(offer(), external_market_id="total-2.5")
            observation = ProviderObservationBatch(
                provider_id="licensed-feed",
                source_endpoint="https://feed.example.test/markets",
                observed_at_utc=captured_at,
                raw_payload=response,
                records=(ProviderObservationRecord("total-2.5"),),
                collector_version="test-collector",
                response_status=200,
                response_headers={"content-type": "application/json"},
            )
            return ProviderMarketSnapshot((observed_offer,), observation)

        def fetch_market_offers(self, *, timeout_seconds):
            raise AssertionError("must not make a second provider request")

    result = _run_scheduled_discovery_cycle(
        [SnapshotAdapter()], *setup(tmp_path),
        now=NOW, intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
        observation_ledger=ledger,
        capture_authorizations={"licensed-feed": authorization},
        clock=lambda: NOW,
    )
    assert len(result.discoveries) == 1
    rows = ledger.observations_as_of(NOW)
    assert len(rows) == 1
    assert rows[0]["raw_payload"] == response
    assert rows[0]["source_record_id"] == "total-2.5"


def test_ledger_enabled_cycle_rejects_adapter_without_snapshot_contract(tmp_path):
    authorization = CaptureAuthorization(
        "licensed-feed", "approval:feed", "rights:feed",
        NOW.replace(year=2026, month=1), NOW.replace(year=2027, month=1),
    )
    result = _run_scheduled_discovery_cycle(
        [Adapter()], *setup(tmp_path), now=NOW,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
        observation_ledger=ObservationLedger(tmp_path / "observations.sqlite"),
        capture_authorizations={"licensed-feed": authorization},
        clock=lambda: NOW,
    )
    assert result.discoveries == ()
    assert result.failures[0].error_code == "TypeError"



def test_authorization_expiring_during_fetch_blocks_capture(tmp_path):
    import time

    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    markets, polling = setup(tmp_path)
    start = datetime.now(timezone.utc)
    authorization = CaptureAuthorization(
        "licensed-feed", "approval:short", "rights:short",
        start - timedelta(seconds=1), start + timedelta(milliseconds=500),
    )

    class SlowSnapshotAdapter:
        provider_id = "licensed-feed"

        def fetch_market_snapshot(self, *, timeout_seconds):
            time.sleep(0.6)
            observed_offer = replace(offer(), external_market_id="total-2.5")
            observation = ProviderObservationBatch(
                provider_id="licensed-feed",
                source_endpoint="https://feed.example.test/markets",
                observed_at_utc=start,
                raw_payload=b'{"id":"total-2.5","status":"active"}',
                records=(ProviderObservationRecord("total-2.5"),),
                collector_version="test-collector",
                response_status=200,
                response_headers={"content-type": "application/json"},
            )
            return ProviderMarketSnapshot((observed_offer,), observation)

    adapter = SlowSnapshotAdapter()
    result = _run_scheduled_discovery_cycle(
        [adapter], markets, polling, now=start,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
        observation_ledger=ledger,
        capture_authorizations={"licensed-feed": authorization},
        clock=lambda: datetime.now(timezone.utc),
    )
    assert result.discoveries == ()
    assert result.quarantined_providers == ("licensed-feed",)
    assert ledger.observations_as_of(datetime.now(timezone.utc)) == []


@pytest.mark.parametrize("valid_from,valid_until", [
    (NOW - timedelta(days=2), NOW - timedelta(seconds=1)),
    (NOW + timedelta(seconds=1), NOW + timedelta(days=2)),
])
def test_capture_authorization_window_blocks_network_poll_before_fetch(
    tmp_path, valid_from, valid_until
):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    authorization = CaptureAuthorization(
        "licensed-feed", "approval:window", "rights:window",
        valid_from, valid_until,
    )
    adapter = Adapter()
    markets, polling = setup(tmp_path)
    result = _run_scheduled_discovery_cycle(
        [adapter], markets, polling, now=NOW,
        intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
        observation_ledger=ledger,
        capture_authorizations={"licensed-feed": authorization},
        clock=lambda: NOW,
    )
    assert adapter.calls == 0
    assert result.polled_providers == ()
    assert result.skipped_providers == ("licensed-feed",)
    assert ledger.observations_as_of(NOW) == []



def test_invalid_offer_batch_is_not_committed_to_observation_ledger(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    authorization = CaptureAuthorization(
        "licensed-feed", "approval:feed", "rights:feed",
        NOW.replace(year=2026, month=1), NOW.replace(year=2027, month=1),
    )

    class StaleSnapshotAdapter(Adapter):
        def fetch_market_snapshot(self, *, timeout_seconds):
            stale_offer = replace(
                offer(), external_market_id="total-2.5",
                source_observed_at=NOW - timedelta(minutes=10),
            )
            observation = ProviderObservationBatch(
                provider_id="licensed-feed",
                source_endpoint="https://feed.example.test/markets",
                observed_at_utc=NOW,
                raw_payload=b'{"id":"total-2.5","status":"active"}',
                records=(ProviderObservationRecord("total-2.5"),),
                collector_version="test-collector",
                response_status=200,
                response_headers={"content-type": "application/json"},
            )
            return ProviderMarketSnapshot((stale_offer,), observation)

    result = _run_scheduled_discovery_cycle(
        [StaleSnapshotAdapter()], *setup(tmp_path),
        now=NOW, intervals_seconds={"licensed-feed": 60},
        policy=DiscoveryPolicy(authorized_providers=ALLOWED),
        observation_ledger=ledger,
        capture_authorizations={"licensed-feed": authorization},
        clock=lambda: NOW,
    )

    assert result.discoveries == ()
    assert result.failures[0].error_code == "ValueError"
    assert ledger.observations_as_of(NOW) == []
