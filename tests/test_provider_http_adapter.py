from __future__ import annotations

from types import SimpleNamespace

import pytest

from omegaplus_engine.markets.http_adapter import HTTPSJSONMarketFeedAdapter
from omegaplus_engine.markets.http_transport import ProviderJSONResponse


def test_adapter_routes_offers_through_bounded_transport_and_parser():
    calls = []

    def fetch(url, *, timeout_seconds, headers):
        calls.append((url, timeout_seconds, headers))
        return {"items": [{"id": "market-1"}]}

    parsed = (object(),)
    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="approved-feed",
        offers_url="https://provider.example.test/offers",
        headers={"Authorization": "Bearer test-token"},
        parse_offers=lambda payload: parsed if payload["items"] else (),
        json_fetcher=fetch,
    )
    assert adapter.fetch_market_offers(timeout_seconds=7.5) is parsed
    assert calls == [("https://provider.example.test/offers", 7.5,
                      {"Authorization": "Bearer test-token"})]


def test_snapshot_parser_receives_exact_raw_response_envelope():
    calls = []
    raw = b'{"snapshot":true}'
    response = ProviderJSONResponse(
        payload={"snapshot": True}, raw_body=raw, status_code=200,
        headers=(("Content-Type", "application/json"),),
    )
    expected = SimpleNamespace(observation=SimpleNamespace(
        raw_payload=raw, response_status=200,
    ))

    def fetch(url, *, timeout_seconds, headers, return_response=False):
        calls.append((url, timeout_seconds, return_response))
        return response if return_response else {"items": []}

    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="approved-feed",
        offers_url="https://provider.example.test/offers",
        parse_offers=lambda payload: (),
        snapshot_url="https://provider.example.test/snapshot",
        parse_snapshot=lambda envelope: expected if envelope.payload["snapshot"] else None,
        json_fetcher=fetch,
    )
    assert adapter.fetch_market_snapshot(timeout_seconds=3) is expected
    assert calls == [("https://provider.example.test/snapshot", 3, True)]


def test_snapshot_parser_cannot_substitute_or_modify_raw_response_bytes():
    response = ProviderJSONResponse({"snapshot": True}, b'{"snapshot":true}', 200, ())
    forged = SimpleNamespace(observation=SimpleNamespace(
        raw_payload=b'{"snapshot":false}', response_status=200,
    ))
    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="approved-feed",
        offers_url="https://provider.example.test/offers",
        parse_offers=lambda payload: (),
        snapshot_url="https://provider.example.test/snapshot",
        parse_snapshot=lambda envelope: forged,
        json_fetcher=lambda *args, **kwargs: response,
    )
    with pytest.raises(ValueError, match="exact provider response bytes"):
        adapter.fetch_market_snapshot(timeout_seconds=3)


def test_snapshot_parser_must_preserve_response_status():
    response = ProviderJSONResponse({"snapshot": True}, b'{"snapshot":true}', 200, ())
    mismatched = SimpleNamespace(observation=SimpleNamespace(
        raw_payload=b'{"snapshot":true}', response_status=201,
    ))
    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="approved-feed",
        offers_url="https://provider.example.test/offers",
        parse_offers=lambda payload: (),
        snapshot_url="https://provider.example.test/snapshot",
        parse_snapshot=lambda envelope: mismatched,
        json_fetcher=lambda *args, **kwargs: response,
    )
    with pytest.raises(ValueError, match="status must match"):
        adapter.fetch_market_snapshot(timeout_seconds=3)


def test_snapshot_requires_transport_response_envelope():
    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="approved-feed",
        offers_url="https://provider.example.test/offers",
        parse_offers=lambda payload: (),
        snapshot_url="https://provider.example.test/snapshot",
        parse_snapshot=lambda payload: payload,
        json_fetcher=lambda *args, **kwargs: {"snapshot": True},
    )
    with pytest.raises(TypeError, match="raw response evidence"):
        adapter.fetch_market_snapshot(timeout_seconds=3)


def test_snapshot_endpoint_and_parser_must_be_configured_together():
    with pytest.raises(ValueError, match="configured together"):
        HTTPSJSONMarketFeedAdapter(
            provider_id="approved-feed",
            offers_url="https://provider.example.test/offers",
            parse_offers=lambda payload: (),
            snapshot_url="https://provider.example.test/snapshot",
        )


def test_snapshot_fetch_fails_closed_when_not_configured():
    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="approved-feed",
        offers_url="https://provider.example.test/offers",
        parse_offers=lambda payload: (),
    )
    with pytest.raises(TypeError, match="no authorized snapshot"):
        adapter.fetch_market_snapshot(timeout_seconds=3)


@pytest.mark.parametrize("provider_id", ["", "   ", None])
def test_adapter_rejects_missing_provider_identity(provider_id):
    with pytest.raises(ValueError, match="provider_id"):
        HTTPSJSONMarketFeedAdapter(
            provider_id=provider_id,
            offers_url="https://provider.example.test/offers",
            parse_offers=lambda payload: (),
        )


def test_transport_errors_and_parser_errors_are_not_suppressed():
    def fetch(url, *, timeout_seconds, headers):
        raise TimeoutError("bounded transport timeout")

    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="approved-feed",
        offers_url="https://provider.example.test/offers",
        parse_offers=lambda payload: (),
        json_fetcher=fetch,
    )
    with pytest.raises(TimeoutError, match="bounded transport"):
        adapter.fetch_market_offers(timeout_seconds=2)

    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="approved-feed",
        offers_url="https://provider.example.test/offers",
        parse_offers=lambda payload: (_ for _ in ()).throw(ValueError("bad schema")),
        json_fetcher=lambda *args, **kwargs: {},
    )
    with pytest.raises(ValueError, match="bad schema"):
        adapter.fetch_market_offers(timeout_seconds=2)
