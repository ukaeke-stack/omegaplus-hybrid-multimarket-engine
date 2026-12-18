"""Scheduled market-feed adapter backed by the bounded HTTPS JSON transport.

Endpoint selection, credentials, rights review, and provider-specific parsing remain
the responsibility of the explicitly approved deployment configuration.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .capture import ProviderMarketSnapshot
from .discovery import ProviderMarketOffer
from .http_transport import fetch_https_json


JSONFetcher = Callable[..., Any]
OffersParser = Callable[[Any], Iterable[ProviderMarketOffer]]
SnapshotParser = Callable[[Any], ProviderMarketSnapshot]


@dataclass(frozen=True, slots=True)
class HTTPSJSONMarketFeedAdapter:
    """Adapt approved HTTPS JSON endpoints to the scheduled feed protocol."""

    provider_id: str
    offers_url: str
    parse_offers: OffersParser
    headers: Mapping[str, str] = field(default_factory=dict)
    snapshot_url: str | None = None
    parse_snapshot: SnapshotParser | None = None
    json_fetcher: JSONFetcher = fetch_https_json

    def __post_init__(self) -> None:
        if not isinstance(self.provider_id, str) or not self.provider_id.strip():
            raise ValueError("provider_id must be non-empty")
        if not isinstance(self.offers_url, str) or not self.offers_url.strip():
            raise ValueError("offers_url must be non-empty")
        if not callable(self.parse_offers):
            raise TypeError("parse_offers must be callable")
        if not callable(self.json_fetcher):
            raise TypeError("json_fetcher must be callable")
        if (self.snapshot_url is None) != (self.parse_snapshot is None):
            raise ValueError("snapshot_url and parse_snapshot must be configured together")
        if self.parse_snapshot is not None and not callable(self.parse_snapshot):
            raise TypeError("parse_snapshot must be callable")
        if not isinstance(self.headers, Mapping):
            raise TypeError("headers must be a mapping")

    def _fetch(self, url: str, timeout_seconds: float) -> Any:
        return self.json_fetcher(
            url,
            timeout_seconds=timeout_seconds,
            headers=dict(self.headers),
        )

    def fetch_market_offers(
        self, *, timeout_seconds: float
    ) -> Iterable[ProviderMarketOffer]:
        payload = self._fetch(self.offers_url, timeout_seconds)
        return self.parse_offers(payload)

    def fetch_market_snapshot(
        self, *, timeout_seconds: float
    ) -> ProviderMarketSnapshot:
        if self.snapshot_url is None or self.parse_snapshot is None:
            raise TypeError("provider adapter has no authorized snapshot endpoint/parser")
        payload = self._fetch(self.snapshot_url, timeout_seconds)
        return self.parse_snapshot(payload)
