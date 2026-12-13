"""Provider adapter contracts and the first local CSV adapter.

Network providers are intentionally not guessed or enabled here. Each future
adapter must normalize provider data into the canonical record contract and
retain source IDs and retrieval timestamps.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable
from urllib.parse import urlparse

from omegaplus_engine.data.availability import ResultAvailability, read_availability_ledger
from omegaplus_engine.data.ingest import MatchRecord, load_matches_csv


@runtime_checkable
class HistoricalMatchAdapter(Protocol):
    """Contract implemented by a historical match-data provider adapter."""

    source_id: str

    def fetch_matches(self) -> list[MatchRecord]:
        """Return validated canonical records with provider provenance."""


class CanonicalCsvAdapter:
    """Read an already-normalized canonical CSV export."""

    def __init__(self, source_id: str, path: str | Path) -> None:
        if not source_id or not source_id.strip():
            raise ValueError("source_id must be non-empty")
        self.source_id = source_id.strip()
        self.path = Path(path)

    def fetch_matches(self) -> list[MatchRecord]:
        records = load_matches_csv(self.path)
        mismatched = [r.match_id for r in records if r.source != self.source_id]
        if mismatched:
            preview = ", ".join(mismatched[:5])
            raise ValueError(
                f"CSV source field must match registered source_id "
                f"{self.source_id!r}; mismatched match IDs: {preview}"
            )
        return records



class AvailabilityCsvAdapter:
    """Load a source-attributed result-availability evidence sidecar.

    This adapter validates the evidence ledger's structure and declared
    provider identity. It deliberately does not infer publication times,
    verify remote archive contents, or convert ingestion times into evidence.
    """

    def __init__(self, source_id: str, path: str | Path) -> None:
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("source_id must be a non-empty string")
        self.source_id = source_id.strip()
        self.path = Path(path)

    def fetch_availability(self) -> tuple[ResultAvailability, ...]:
        if not self.path.is_file():
            raise FileNotFoundError(self.path)
        records = read_availability_ledger(self.path)
        if not records:
            raise ValueError("availability ledger contains no evidence records")
        for row in records:
            if row.provider != self.source_id:
                raise ValueError(
                    f"availability provider must match registered source_id "
                    f"{self.source_id!r}; got {row.provider!r}"
                )
            parsed = urlparse(row.evidence_ref)
            if parsed.scheme != "https" or not parsed.netloc:
                raise ValueError(
                    f"evidence_ref must be an absolute HTTPS URL for "
                    f"{row.match_id!r}/{row.version_id!r}"
                )
        return records
