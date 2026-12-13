"""Provenance-bound import batches for canonical historical match CSVs."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from omegaplus_engine.data.ingest import MatchRecord, load_matches_csv
from omegaplus_engine.data.source_manifest import (
    SourceFileManifest,
    build_source_file_manifest,
)


@dataclass(frozen=True, slots=True)
class MatchImportBatch:
    """Parsed match records bound to the fingerprint of their original export."""

    manifest: SourceFileManifest
    records: tuple[MatchRecord, ...]

    def __post_init__(self) -> None:
        if self.manifest.record_count != len(self.records):
            raise ValueError("manifest record_count must equal imported record count")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def load_match_import_batch(
    path: str | Path,
    *,
    provider: str,
    retrieved_at_utc: datetime,
) -> MatchImportBatch:
    """Parse a CSV and bind its rows to an immutable source-file manifest.

    The source is fingerprinted both before and after parsing. If its bytes
    change during the operation, the import fails rather than binding records
    to a potentially different export.
    """
    source_path = Path(path)
    if not source_path.is_file():
        raise ValueError("path must identify an existing regular file")

    before = _sha256_file(source_path)
    records = tuple(load_matches_csv(source_path))
    manifest = build_source_file_manifest(
        source_path,
        provider=provider,
        retrieved_at_utc=retrieved_at_utc,
        record_count=len(records),
    )
    if before != manifest.sha256:
        raise ValueError("source file changed while the import batch was being created")

    return MatchImportBatch(manifest=manifest, records=records)
