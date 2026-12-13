"""Immutable source-file fingerprint metadata for historical imports."""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True, slots=True)
class SourceFileManifest:
    provider: str
    file_name: str
    sha256: str
    byte_size: int
    retrieved_at_utc: datetime
    record_count: int

    def to_dict(self) -> dict:
        """Return a JSON-compatible representation with UTC timestamp."""
        value = asdict(self)
        value["retrieved_at_utc"] = self.retrieved_at_utc.astimezone(timezone.utc).isoformat()
        return value


def build_source_file_manifest(
    path: str | Path,
    *,
    provider: str,
    retrieved_at_utc: datetime,
    record_count: int,
    chunk_size: int = 1024 * 1024,
) -> SourceFileManifest:
    """Fingerprint an unchanged provider export without modifying its contents."""
    source_path = Path(path)
    if not source_path.is_file():
        raise ValueError("path must identify an existing regular file")
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider must be a non-empty string")
    if (
        not isinstance(retrieved_at_utc, datetime)
        or retrieved_at_utc.tzinfo is None
        or retrieved_at_utc.utcoffset() is None
    ):
        raise ValueError("retrieved_at_utc must be timezone-aware")
    if isinstance(record_count, bool) or not isinstance(record_count, int) or record_count < 0:
        raise ValueError("record_count must be a non-negative integer")
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer")

    digest = hashlib.sha256()
    byte_size = 0
    with source_path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
            byte_size += len(chunk)

    return SourceFileManifest(
        provider=provider.strip(),
        file_name=source_path.name,
        sha256=digest.hexdigest(),
        byte_size=byte_size,
        retrieved_at_utc=retrieved_at_utc.astimezone(timezone.utc),
        record_count=record_count,
    )
