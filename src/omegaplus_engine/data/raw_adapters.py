"""Provider adapter bridge that archives exact bytes before normalization."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Protocol, runtime_checkable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.raw_archive import RawResponseArchive, RawResponseCapture


@dataclass(frozen=True, slots=True)
class RawProviderResponse:
    """One response body plus non-secret provenance supplied by the transport."""
    capture_id: str
    body: bytes
    content_type: str
    retrieved_at_utc: datetime
    metadata: dict[str, Any] | None = None


@runtime_checkable
class RawResponseProvider(Protocol):
    """Transport contract; implementations must return the unmodified body."""
    source_id: str

    def fetch_response(self) -> RawProviderResponse:
        """Fetch one response without parsing, decoding, or rewriting its body."""


class ArchivedResponseAdapter:
    """Adapt raw provider responses to canonical records with archive-first order."""

    def __init__(
        self,
        provider: RawResponseProvider,
        archive: RawResponseArchive,
        parser: Callable[[bytes, str], list[MatchRecord]],
    ) -> None:
        if not provider.source_id or not provider.source_id.strip():
            raise ValueError("provider source_id must be non-empty")
        if not callable(parser):
            raise ValueError("parser must be callable")
        self.provider = provider
        self.archive = archive
        self.parser = parser
        self.source_id = provider.source_id.strip()
        self.capture: RawResponseCapture | None = None

    @property
    def path(self) -> Path:
        if self.capture is None:
            raise RuntimeError("raw response has not been fetched and archived")
        return self.capture.body_path

    def fetch_matches(self) -> list[MatchRecord]:
        response = self.provider.fetch_response()
        if not isinstance(response, RawProviderResponse):
            raise TypeError("provider.fetch_response() must return RawProviderResponse")
        capture = self.archive.store(
            self.source_id,
            response.capture_id,
            response.body,
            content_type=response.content_type,
            retrieved_at_utc=response.retrieved_at_utc,
            metadata=response.metadata,
        )
        self.archive.verify(capture)
        self.capture = capture
        records = self.parser(response.body, response.content_type)
        if not isinstance(records, list):
            raise TypeError("parser must return a list of canonical MatchRecord values")
        mismatched = [record.match_id for record in records if record.source != self.source_id]
        if mismatched:
            raise ValueError(
                "parsed records must retain the registered source_id; "
                f"mismatched match IDs: {', '.join(mismatched[:5])}"
            )
        return records
