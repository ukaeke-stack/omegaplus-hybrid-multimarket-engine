"""Permission-gated coordinator for provider adapters and canonical v2 snapshots.

Provider-specific acquisition/parsing stays in adapters. This module enforces
source identity and purpose approval at the shared ingestion boundary, validates
the complete batch before publishing, and refuses to overwrite prior snapshots.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from omegaplus_engine.data.schema_v2 import (
    CanonicalMatchV2,
    canonical_v2_sha256,
    write_v2_snapshot,
)
from omegaplus_engine.data.source_registry import (
    DataSource,
    SourcePurpose,
    require_source_permission,
)


Adapter = Callable[[DataSource], Iterable[CanonicalMatchV2]]


def ingest_registered_source(
    source: DataSource,
    adapter: Adapter,
    output_path: str | Path,
    *,
    purpose: SourcePurpose = "research",
    ingested_at_utc: datetime | None = None,
) -> dict[str, object]:
    """Run one registered adapter and publish a provenance-auditable v2 batch.

    The adapter is not invoked until the permission check succeeds. Every row
    must identify the same source_id as the registry entry. A failed adapter,
    invalid row, empty batch, or duplicate ID leaves no published output.
    Existing snapshots are immutable and never overwritten.
    """
    require_source_permission(source, purpose)
    destination = Path(output_path)
    report_path = destination.with_suffix(destination.suffix + ".report.json")
    if destination.exists() or report_path.exists():
        raise FileExistsError("refusing to overwrite canonical snapshot or report")
    timestamp = ingested_at_utc or datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("ingested_at_utc must be timezone-aware")
    timestamp = timestamp.astimezone(timezone.utc)

    # Materialize and validate the full batch before creating published files.
    records = list(adapter(source))
    if not records:
        raise ValueError("provider adapter returned no canonical records")
    if any(not isinstance(record, CanonicalMatchV2) for record in records):
        raise TypeError("provider adapter must return CanonicalMatchV2 records")
    wrong_source = sorted({record.source for record in records if record.source != source.source_id})
    if wrong_source:
        raise ValueError(
            f"adapter source identity mismatch: expected {source.source_id!r}, got {wrong_source!r}"
        )
    identifiers = [record.match_id for record in records]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("provider adapter returned duplicate match_id values")

    destination.parent.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {
        "report_version": 1,
        "source_id": source.source_id,
        "provider_name": source.provider_name,
        "purpose": purpose,
        "ingested_at_utc": timestamp.isoformat().replace("+00:00", "Z"),
        "schema_version": "canonical-match-v2",
        "row_count": len(records),
        "canonical_sha256": canonical_v2_sha256(records),
        "match_ids": sorted(identifiers),
        "training_approved": source.training_approved,
        "commercial_approved": source.commercial_approved,
        "publication_status": "complete",
    }

    staged: list[tuple[Path, Path]] = []
    try:
        for target, writer in (
            (destination, lambda path: write_v2_snapshot(records, path)),
            (report_path, lambda path: path.write_text(
                json.dumps(report, indent=2, sort_keys=True) + "\\n", encoding="utf-8"
            )),
        ):
            fd, temporary_name = tempfile.mkstemp(
                prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
            )
            os.close(fd)
            temporary = Path(temporary_name)
            staged.append((temporary, target))
            writer(temporary)

        # Recheck immediately before publication; never replace an existing run.
        if destination.exists() or report_path.exists():
            raise FileExistsError("refusing to overwrite canonical snapshot or report")
        for temporary, target in staged:
            os.link(temporary, target)
            temporary.unlink()
    except Exception:
        for temporary, target in staged:
            temporary.unlink(missing_ok=True)
        # Roll back a partial pair if the second publication failed.
        if destination.exists() and not report_path.exists():
            destination.unlink()
        if report_path.exists() and not destination.exists():
            report_path.unlink()
        raise
    return report
