"""Fail-closed gate for promoting reconciled canonical records to training.

This module produces an immutable, provenance-bearing in-memory snapshot.
It does not persist, fit, or deploy models. Any discrepancy blocks the entire
batch until an upstream reconciliation/adjudication integration is implemented.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, canonical_v2_sha256
from omegaplus_engine.data.source_reconciliation import ReconciliationReport
from omegaplus_engine.data.source_registry import (
    DataSource,
    require_source_permission,
)


@dataclass(frozen=True, slots=True)
class VerifiedDatasetSnapshot:
    schema_version: str
    created_at_utc: str
    records: tuple[CanonicalMatchV2, ...]
    record_count: int
    source_ids: tuple[str, ...]
    content_sha256: str
    reconciliation_reference_source: str
    reconciliation_sources: tuple[str, ...]


def build_verified_training_snapshot(
    records: Iterable[CanonicalMatchV2],
    *,
    source_registry: dict[str, DataSource],
    reconciliation: ReconciliationReport,
    created_at_utc: datetime | None = None,
) -> VerifiedDatasetSnapshot:
    """Validate all provenance/permissions and return a stable training snapshot.

    The gate is intentionally batch-fail-closed: a single discrepancy,
    duplicate, missing fixture or uncomparable issue blocks promotion.
    """
    materialized = tuple(records)
    if not materialized:
        raise ValueError("cannot promote an empty training dataset")
    if not reconciliation.is_clean:
        raise ValueError("reconciliation contains discrepancies; dataset promotion blocked")
    if reconciliation.uncomparable_date_only_groups:
        raise ValueError("reconciliation contains uncomparable date-only groups")
    if set(reconciliation.compared_sources) != {row.source for row in materialized}:
        raise ValueError("dataset source set does not match reconciled source set")

    identifiers = [row.match_id for row in materialized]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("dataset contains duplicate provider match IDs")
    for row in materialized:
        if row.date_precision != "timestamp" or row.kickoff_utc is None:
            raise ValueError("date-only records cannot enter kickoff-ordered training")
        source = source_registry.get(row.source)
        if source is None:
            raise PermissionError(f"source {row.source!r} is absent from approved registry")
        require_source_permission(source, "acquisition")
        require_source_permission(source, "model_training")

    timestamp = created_at_utc or datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("created_at_utc must be timezone-aware")
    ordered = tuple(sorted(materialized, key=lambda row: (row.kickoff_utc, row.source, row.match_id)))
    return VerifiedDatasetSnapshot(
        schema_version="verified-training-snapshot-v1",
        created_at_utc=timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        records=ordered,
        record_count=len(ordered),
        source_ids=tuple(sorted({row.source for row in ordered})),
        content_sha256=canonical_v2_sha256(ordered),
        reconciliation_reference_source=reconciliation.reference_source,
        reconciliation_sources=reconciliation.compared_sources,
    )
