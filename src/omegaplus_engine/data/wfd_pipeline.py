"""Registry-gated WFD release import into canonical match schema v2."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseCsvAdapter
from omegaplus_engine.data.schema_v2 import (
    canonical_v2_sha256,
    from_wfd_record,
    read_v2_snapshot,
    write_v2_snapshot,
)
from omegaplus_engine.data.source_registry import load_source_registry
from omegaplus_engine.data.wfd_release import (
    build_wfd_release_manifest,
    write_wfd_release_manifest,
)


def import_registered_wfd_release(
    source_path: str | Path,
    expected_sha256: str,
    registry_path: str | Path,
    output_dir: str | Path,
    *,
    retrieved_at_utc: datetime | None = None,
    approved_training_licences: tuple[str, ...] = (),
) -> tuple[int, Path, Path]:
    """Import WFD without inventing kickoff times or dropping row-level rights."""
    registry = load_source_registry(registry_path)
    source_id = "world_football_database_v1"
    source = registry.get(source_id)
    if source is None:
        raise ValueError(f"source_id is not registered: {source_id}")
    if not source.enabled:
        raise ValueError(f"source is disabled: {source_id}")

    adapter = WorldFootballDatabaseCsvAdapter(
        source_path, expected_sha256=expected_sha256
    )
    source_records = adapter.fetch_matches()
    retrieved = retrieved_at_utc or datetime.now(timezone.utc)
    if retrieved.tzinfo is None or retrieved.utcoffset() is None:
        raise ValueError("retrieved_at_utc must be timezone-aware")
    canonical = [
        from_wfd_record(record, retrieved_at_utc=retrieved)
        for record in source_records
    ]

    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    snapshot_path = write_v2_snapshot(
        canonical, destination / "canonical-match-v2.csv"
    )
    round_trip = read_v2_snapshot(snapshot_path)
    if len(round_trip) != len(canonical):
        raise ValueError("canonical v2 round-trip row count mismatch")
    if canonical_v2_sha256(round_trip) != canonical_v2_sha256(canonical):
        raise ValueError("canonical v2 round-trip content hash mismatch")

    manifest = build_wfd_release_manifest(
        source_path,
        round_trip,
        retrieved_at_utc=retrieved,
        approved_training_licences=approved_training_licences,
    )
    manifest["source_id"] = source_id
    manifest["provider_name"] = source.provider_name
    manifest["canonical_snapshot_file"] = snapshot_path.name
    manifest_path = write_wfd_release_manifest(
        manifest, destination / "wfd-release-manifest.json"
    )
    return len(round_trip), snapshot_path, manifest_path
