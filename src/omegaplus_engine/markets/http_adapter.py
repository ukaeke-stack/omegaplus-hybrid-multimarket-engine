"""Scheduled feed adapter preserving raw bytes for authorized snapshot capture."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .capture import ProviderMarketSnapshot
from .discovery import ProviderMarketOffer
from .http_transport import ProviderJSONResponse, fetch_https_json


JSONFetcher = Callable[..., Any]
OffersParser = Callable[[Any], Iterable[ProviderMarketOffer]]
SnapshotParser = Callable[[ProviderJSONResponse], ProviderMarketSnapshot]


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

    def _fetch(self, url: str, timeout_seconds: float, *, preserve_response: bool = False) -> Any:
        kwargs = {"timeout_seconds": timeout_seconds, "headers": dict(self.headers)}
        if preserve_response:
            kwargs["return_response"] = True
        return self.json_fetcher(url, **kwargs)

    def fetch_market_offers(self, *, timeout_seconds: float) -> Iterable[ProviderMarketOffer]:
        payload = self._fetch(self.offers_url, timeout_seconds)
        return self.parse_offers(payload)

    def fetch_market_snapshot(self, *, timeout_seconds: float) -> ProviderMarketSnapshot:
        if self.snapshot_url is None or self.parse_snapshot is None:
            raise TypeError("provider adapter has no authorized snapshot endpoint/parser")
        response = self._fetch(self.snapshot_url, timeout_seconds, preserve_response=True)
        if not isinstance(response, ProviderJSONResponse):
            raise TypeError("snapshot transport must return raw response evidence")
        snapshot = self.parse_snapshot(response)
        if snapshot.observation.raw_payload != response.raw_body:
            raise ValueError("snapshot parser must preserve exact provider response bytes")
        if snapshot.observation.response_status != response.status_code:
            raise ValueError("snapshot status must match exact provider response")
        return snapshot
