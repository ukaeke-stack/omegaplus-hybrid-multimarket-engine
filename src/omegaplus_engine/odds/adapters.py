"""Provider-neutral contracts for normalizing odds payloads.

Implementations are intentionally transport-agnostic: this module performs no
network requests and does not imply provider permission or licence approval.
"""

from __future__ import annotations

from typing import Any, Protocol, Sequence, runtime_checkable

from omegaplus_engine.odds.quotes import OddsQuote


@runtime_checkable
class OddsSourceAdapter(Protocol):
    """A source-specific parser that returns validated quote observations."""

    @property
    def source_id(self) -> str: ...

    def parse_payload(self, payload: Any, *, retrieved_at_utc: Any) -> Sequence[OddsQuote]:
        """Normalize one provider payload without changing its source identity."""
        ...


def validate_adapter_batch(adapter: OddsSourceAdapter, quotes: Sequence[OddsQuote]) -> tuple[OddsQuote, ...]:
    """Reject empty identities, source spoofing and duplicate quote IDs."""
    source_id = adapter.source_id
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("adapter source_id must be a non-empty string")
    seen: set[str] = set()
    normalized = tuple(quotes)
    for quote in normalized:
        if not isinstance(quote, OddsQuote):
            raise ValueError("adapter output must contain only OddsQuote records")
        if quote.source_id != source_id:
            raise ValueError("adapter output source_id does not match adapter identity")
        if quote.quote_id in seen:
            raise ValueError("adapter batch contains duplicate quote_id")
        seen.add(quote.quote_id)
    return normalized
