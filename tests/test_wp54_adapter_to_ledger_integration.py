from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.markets.capture import (
    CaptureAuthorization,
    ProviderMarketSnapshot,
    ProviderObservationBatch,
    ProviderObservationRecord,
    capture_provider_observation_batch,
)
from omegaplus_engine.markets.discovery import ProviderMarketOffer
from omegaplus_engine.markets.http_adapter import HTTPSJSONMarketFeedAdapter
from omegaplus_engine.markets.http_transport import ProviderHTTPError, ProviderJSONResponse


def _offer(record_id: str, observed_at: datetime) -> ProviderMarketOffer:
    return ProviderMarketOffer(
        provider="licensed-feed",
        external_market_id=record_id,
        event_scope="match-123",
        family="goals_total",
        selection_schema=("over", "under"),
        line="2.5",
        period="regulation",
        settlement_rules="90 minutes only",
        source_authorized=True,
        data_coverage=0.9,
        settlement_reliability=0.99,
        sample_size=900,
        source_quality=0.9,
        competition_coverage=0.7,
        usefulness=0.8,
        resource_cost=5,
        source_observed_at=observed_at,
    )


def test_https_adapter_to_authorized_ledger_preserves_exact_response(tmp_path):
    captured_at = datetime.now(timezone.utc).replace(microsecond=0)
    raw = b'{ "markets" : [{"id":"market-123","state":"active"}] }'
    payload = json.loads(raw.decode("utf-8"))
    envelope = ProviderJSONResponse(
        payload=payload,
        raw_body=raw,
        status_code=200,
        headers=(
            ("Content-Type", "application/json"),
            ("ETag", '"rev-7"'),
            ("Set-Cookie", "session=must-not-be-stored"),
        ),
    )

    def parse_snapshot(response: ProviderJSONResponse) -> ProviderMarketSnapshot:
        records = tuple(
            ProviderObservationRecord(item["id"], item["state"])
            for item in response.payload["markets"]
        )
        observation = ProviderObservationBatch(
            provider_id="licensed-feed",
            source_endpoint="https://feed.example.test/v1/markets",
            observed_at_utc=captured_at,
            raw_payload=response.raw_body,
            records=records,
            collector_version="wp54-test",
            response_status=response.status_code,
            response_headers=dict(response.headers),
            provider_revision='"rev-7"',
        )
        offers = tuple(_offer(record.source_record_id, captured_at) for record in records)
        return ProviderMarketSnapshot(offers, observation)

    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="licensed-feed",
        offers_url="https://feed.example.test/v1/offers",
        parse_offers=lambda _: (),
        snapshot_url="https://feed.example.test/v1/markets",
        parse_snapshot=parse_snapshot,
        json_fetcher=lambda url, **kwargs: envelope,
    )

    snapshot = adapter.fetch_market_snapshot(timeout_seconds=4.0)
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    authorization = CaptureAuthorization(
        provider_id="licensed-feed",
        approval_reference="approval:test",
        rights_review_reference="rights:test",
        valid_from_utc=captured_at - timedelta(minutes=1),
        valid_until_utc=captured_at + timedelta(minutes=1),
    )
    ids = capture_provider_observation_batch(
        snapshot.observation,
        ledger,
        authorization=authorization,
        authorized_providers=frozenset({"licensed-feed"}),
        captured_at_utc=captured_at,
    )

    rows = ledger.observations_as_of(captured_at)
    assert len(ids) == len(rows) == 1
    row = rows[0]
    assert row["raw_payload"] == raw
    assert row["payload_sha256"] == hashlib.sha256(raw).hexdigest()
    assert row["response_status"] == 200
    assert row["source_record_id"] == "market-123"
    assert row["source_name"] == "licensed-feed"
    assert row["result_state"] == "active"
    assert row["approval_reference"] == "approval:test"
    assert "set-cookie" not in row["response_headers_json"].lower()
    assert "must-not-be-stored" not in row["response_headers_json"]


def test_adapter_rejects_snapshot_that_rewrites_raw_bytes_before_capture(tmp_path):
    captured_at = datetime.now(timezone.utc).replace(microsecond=0)
    response = ProviderJSONResponse(
        payload={"markets": [{"id": "market-123"}]},
        raw_body=b'{"markets":[{"id":"market-123"}]}',
        status_code=200,
        headers=(),
    )
    observation = ProviderObservationBatch(
        provider_id="licensed-feed",
        source_endpoint="https://feed.example.test/v1/markets",
        observed_at_utc=captured_at,
        raw_payload=b'{"markets":[]}',
        records=(ProviderObservationRecord("market-123"),),
        collector_version="wp54-test",
        response_status=200,
        response_headers={},
    )
    snapshot = ProviderMarketSnapshot(
        (_offer("market-123", captured_at),), observation
    )
    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="licensed-feed",
        offers_url="https://feed.example.test/v1/offers",
        parse_offers=lambda _: (),
        snapshot_url="https://feed.example.test/v1/markets",
        parse_snapshot=lambda _: snapshot,
        json_fetcher=lambda *_args, **_kwargs: response,
    )
    with pytest.raises(ValueError, match="exact provider response bytes"):
        adapter.fetch_market_snapshot(timeout_seconds=4.0)

    assert ledger_rows(tmp_path) == []


def ledger_rows(tmp_path):
    ledger = ObservationLedger(tmp_path / "empty.sqlite")
    return ledger.observations_as_of(datetime.now(timezone.utc))


def test_transport_failure_never_produces_a_capturable_response(tmp_path):
    def failed_fetch(*_args, **_kwargs):
        raise ProviderHTTPError(503)

    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="licensed-feed",
        offers_url="https://feed.example.test/v1/offers",
        parse_offers=lambda _: (),
        snapshot_url="https://feed.example.test/v1/markets",
        parse_snapshot=lambda _: pytest.fail("parser must not run on HTTP failure"),
        json_fetcher=failed_fetch,
    )
    with pytest.raises(ProviderHTTPError) as error:
        adapter.fetch_market_snapshot(timeout_seconds=2.0)
    assert error.value.status_code == 503
    assert ledger_rows(tmp_path) == []
