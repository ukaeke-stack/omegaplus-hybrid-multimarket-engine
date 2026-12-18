from __future__ import annotations

import pytest

from omegaplus_engine.markets.http_adapter import HTTPSJSONMarketFeedAdapter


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
    assert calls == [(
        "https://provider.example.test/offers",
        7.5,
        {"Authorization": "Bearer test-token"},
    )]


def test_adapter_uses_separate_snapshot_endpoint_and_parser():
    calls = []
    expected = object()

    def fetch(url, *, timeout_seconds, headers):
        calls.append((url, timeout_seconds))
        return {"snapshot": True}

    adapter = HTTPSJSONMarketFeedAdapter(
        provider_id="approved-feed",
        offers_url="https://provider.example.test/offers",
        parse_offers=lambda payload: (),
        snapshot_url="https://provider.example.test/snapshot",
        parse_snapshot=lambda payload: expected if payload["snapshot"] else None,
        json_fetcher=fetch,
    )

    assert adapter.fetch_market_snapshot(timeout_seconds=3) is expected
    assert calls == [("https://provider.example.test/snapshot", 3)]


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
