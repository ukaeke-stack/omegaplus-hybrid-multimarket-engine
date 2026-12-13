"""Historical snapshot adapter for The Odds API v4.

Requires a paid plan for historical odds data. API keys are supplied through
environment/configuration and are never written to cache files or manifests.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from omegaplus_engine.data.market_odds import MarketQuote


BASE_URL = "https://api.the-odds-api.com/v4"
SOURCE_ID = "the-odds-api"
USER_AGENT = (
    "OMEGAPLUS-Hybrid-Engine/0.1 "
    "(https://github.com/ukaeke-stack/omegaplus-hybrid-multimarket-engine)"
)


def _http_get(url: str, api_key: str, timeout: float) -> bytes:
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            "x-api-key": api_key,
        },
    )
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def _utc(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be valid ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


class OddsApiHistoricalSnapshotAdapter:
    """Fetch one historical snapshot and normalize its bookmaker outcomes."""

    source_id = SOURCE_ID

    def __init__(
        self,
        sport: str,
        regions: str,
        markets: str,
        snapshot_at_utc: datetime,
        cache_path: str | Path,
        *,
        api_key: str | None = None,
        timeout: float = 30.0,
        transport: Callable[[str, str, float], bytes] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        for value, field in (
            (sport, "sport"), (regions, "regions"), (markets, "markets")
        ):
            _text(value, field)
        if snapshot_at_utc.tzinfo is None or snapshot_at_utc.utcoffset() is None:
            raise ValueError("snapshot_at_utc must be timezone-aware")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.sport = sport.strip()
        self.regions = regions.strip()
        self.markets = markets.strip()
        self.requested_at = snapshot_at_utc.astimezone(timezone.utc)
        self.path = Path(cache_path)
        self.api_key = api_key or os.environ.get("THE_ODDS_API_KEY")
        self.timeout = timeout
        self._transport = transport or _http_get
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    @property
    def request_url(self) -> str:
        query = urlencode({
            "regions": self.regions,
            "markets": self.markets,
            "oddsFormat": "decimal",
            "dateFormat": "iso",
            "date": self.requested_at.isoformat().replace("+00:00", "Z"),
        })
        return (
            f"{BASE_URL}/historical/sports/{self.sport}/odds?{query}"
        )

    def _payload(self) -> tuple[Mapping[str, object], datetime]:
        if self.path.exists():
            try:
                envelope = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError("cached historical odds response is unreadable") from exc
            if (
                not isinstance(envelope, dict)
                or envelope.get("provider") != SOURCE_ID
                or envelope.get("request_url") != self.request_url
            ):
                raise ValueError("cached odds response does not match provider and request")
            retrieved = _utc(envelope.get("retrieved_at_utc"), "retrieved_at_utc")
            payload = envelope.get("payload")
        else:
            if not self.api_key:
                raise ValueError("THE_ODDS_API_KEY is required for historical odds access")
            try:
                raw = self._transport(self.request_url, self.api_key, self.timeout)
            except (HTTPError, URLError, TimeoutError) as exc:
                raise RuntimeError(f"The Odds API request failed: {exc}") from exc
            retrieved = self._clock()
            if retrieved.tzinfo is None or retrieved.utcoffset() is None:
                raise ValueError("adapter clock must return a timezone-aware datetime")
            retrieved = retrieved.astimezone(timezone.utc)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("The Odds API returned invalid UTF-8 JSON") from exc
            if not isinstance(payload, dict):
                raise ValueError("historical odds response must be a JSON object")
            envelope = {
                "provider": SOURCE_ID,
                "request_url": self.request_url,
                "retrieved_at_utc": retrieved.isoformat().replace("+00:00", "Z"),
                "payload": payload,
            }
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(envelope, ensure_ascii=False, indent=2) + chr(10),
                encoding="utf-8",
            )
        if not isinstance(payload, Mapping):
            raise ValueError("historical odds payload must be an object")
        return payload, retrieved

    def fetch_events(self):
        """Return pre-match event identities for explicit canonical crosswalking."""
        from omegaplus_engine.data.event_crosswalk import ProviderEvent

        payload, _ = self._payload()
        snapshot_at = _utc(payload.get("timestamp"), "timestamp")
        if snapshot_at > self.requested_at:
            raise ValueError("provider returned a snapshot later than requested cutoff")
        events = payload.get("data")
        if not isinstance(events, list):
            raise ValueError("historical odds response data must be an event array")
        result = []
        for index, event in enumerate(events):
            if not isinstance(event, Mapping):
                raise ValueError(f"event {index} must be an object")
            kickoff = _utc(event.get("commence_time"), "event.commence_time")
            if kickoff <= snapshot_at:
                continue
            result.append(ProviderEvent(
                provider_event_id=_text(event.get("id"), "event.id"),
                kickoff_utc=kickoff,
                home_team=_text(event.get("home_team"), "event.home_team"),
                away_team=_text(event.get("away_team"), "event.away_team"),
                source=SOURCE_ID,
            ))
        return tuple(result)

    def fetch_quotes(self) -> tuple[MarketQuote, ...]:
        payload, retrieved = self._payload()
        snapshot_at = _utc(payload.get("timestamp"), "timestamp")
        if snapshot_at > self.requested_at:
            raise ValueError("provider returned a snapshot later than requested cutoff")
        events = payload.get("data")
        if not isinstance(events, list):
            raise ValueError("historical odds response data must be an event array")
        quotes: list[MarketQuote] = []
        for event_index, event in enumerate(events):
            if not isinstance(event, Mapping):
                raise ValueError(f"event {event_index} must be an object")
            event_id = _text(event.get("id"), "event.id")
            kickoff = _utc(event.get("commence_time"), "event.commence_time")
            if kickoff <= snapshot_at:
                # In-play and already-started event prices are not pre-match quotes.
                continue
            bookmakers = event.get("bookmakers")
            if not isinstance(bookmakers, list):
                raise ValueError(f"event {event_id} bookmakers must be an array")
            for bookmaker in bookmakers:
                if not isinstance(bookmaker, Mapping):
                    raise ValueError(f"event {event_id} bookmaker entry must be an object")
                bookmaker_key = _text(bookmaker.get("key"), "bookmaker.key")
                bookmaker_title = _text(bookmaker.get("title"), "bookmaker.title")
                markets = bookmaker.get("markets")
                if not isinstance(markets, list):
                    raise ValueError(f"bookmaker {bookmaker_key} markets must be an array")
                for market in markets:
                    if not isinstance(market, Mapping):
                        raise ValueError(f"bookmaker {bookmaker_key} market must be an object")
                    market_key = _text(market.get("key"), "market.key")
                    outcomes = market.get("outcomes")
                    if not isinstance(outcomes, list):
                        raise ValueError(f"market {market_key} outcomes must be an array")
                    for outcome in outcomes:
                        if not isinstance(outcome, Mapping):
                            raise ValueError(f"market {market_key} outcome must be an object")
                        selection = _text(outcome.get("name"), "outcome.name")
                        try:
                            odds = Decimal(str(outcome.get("price")))
                        except InvalidOperation as exc:
                            raise ValueError("outcome.price must be a decimal number") from exc
                        point_value = outcome.get("point")
                        try:
                            line = Decimal(str(point_value)) if point_value is not None else None
                        except InvalidOperation as exc:
                            raise ValueError("outcome.point must be a decimal number") from exc
                        quotes.append(MarketQuote(
                            match_id=event_id,
                            source=SOURCE_ID,
                            bookmaker=f"{bookmaker_key}:{bookmaker_title}",
                            market=market_key,
                            selection=selection,
                            period="provider_defined",
                            line=line,
                            decimal_odds=odds,
                            quote_phase="snapshot",
                            quoted_at_utc=snapshot_at,
                            retrieved_at_utc=retrieved,
                        ))
        if not quotes:
            raise ValueError("historical odds snapshot contains no eligible pre-match quotes")
        return tuple(quotes)
