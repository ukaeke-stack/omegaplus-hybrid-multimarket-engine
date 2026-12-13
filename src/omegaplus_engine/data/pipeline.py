"""Controlled import orchestration for registered historical data sources."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path

from omegaplus_engine.data.adapters import AvailabilityCsvAdapter, HistoricalMatchAdapter
from omegaplus_engine.data.availability import write_availability_ledger
from omegaplus_engine.data.manifest import (
    build_import_manifest,
    sha256_file,
    verify_import_manifest,
    write_import_manifest,
)
from omegaplus_engine.data.quality import audit_dataset
from omegaplus_engine.data.report import write_json_report, write_markdown_report
from omegaplus_engine.data.snapshot import write_canonical_snapshot, verify_canonical_snapshot
from omegaplus_engine.data.source_registry import load_source_registry


@dataclass(frozen=True, slots=True)
class ImportArtifacts:
    row_count: int
    dataset_path: Path
    manifest_path: Path
    quality_json_path: Path
    quality_markdown_path: Path


def import_registered_source(
    adapter: HistoricalMatchAdapter,
    registry_path: str | Path,
    output_dir: str | Path,
) -> ImportArtifacts:
    """Import one enabled registered source and persist a verified snapshot."""
    registry = load_source_registry(registry_path)
    source = registry.get(adapter.source_id)
    if source is None:
        raise ValueError(f"source_id is not registered: {adapter.source_id}")
    if not source.enabled:
        raise ValueError(f"source is disabled: {adapter.source_id}")

    records = adapter.fetch_matches()
    if not records:
        raise ValueError("adapter returned no match records")
    if any(record.source != source.source_id for record in records):
        raise ValueError("adapter returned records with mismatched source provenance")

    report = audit_dataset(records)
    if report.duplicate_fixture_groups or report.conflicting_fixture_groups:
        raise ValueError(
            "dataset contains duplicate fixture groups; resolve them before import "
            f"(duplicates={report.duplicate_fixture_groups}, "
            f"conflicts={report.conflicting_fixture_groups})"
        )

    input_path = getattr(adapter, "path", None)
    if input_path is None or not Path(input_path).is_file():
        raise ValueError("adapter must expose an existing source file for provenance")

    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    dataset_path = write_canonical_snapshot(records, destination / "normalized-matches.csv")
    verify_canonical_snapshot(dataset_path, records)

    manifest = build_import_manifest(input_path, records, source_id=source.source_id)
    verify_import_manifest(manifest, input_path, records, expected_source_id=source.source_id)
    manifest_path = write_import_manifest(manifest, destination / "manifest.json")
    json_path = write_json_report(report, destination / "quality-report.json")
    markdown_path = write_markdown_report(report, destination / "quality-report.md")
    return ImportArtifacts(
        len(records), dataset_path, manifest_path, json_path, markdown_path
    )



@dataclass(frozen=True, slots=True)
class AvailabilityImportArtifacts:
    row_count: int
    ledger_path: Path
    manifest_path: Path


def import_registered_availability(
    adapter: AvailabilityCsvAdapter,
    registry_path: str | Path,
    output_dir: str | Path,
    *,
    ingested_at_utc: datetime | None = None,
) -> AvailabilityImportArtifacts:
    """Import a source-attributed availability sidecar with integrity metadata.

    Registry enablement authorizes ingestion only; it does not certify that
    referenced evidence is authentic. The manifest hashes both original input
    bytes and the normalized ledger for later audit.
    """
    registry = load_source_registry(registry_path)
    source = registry.get(adapter.source_id)
    if source is None:
        raise ValueError(f"source_id is not registered: {adapter.source_id}")
    if not source.enabled:
        raise ValueError(f"source is disabled: {adapter.source_id}")
    if not adapter.path.is_file():
        raise FileNotFoundError(adapter.path)

    records = adapter.fetch_availability()
    ingested = ingested_at_utc or datetime.now(timezone.utc)
    if ingested.tzinfo is None or ingested.utcoffset() is None:
        raise ValueError("ingested_at_utc must include a timezone")
    ingested = ingested.astimezone(timezone.utc)
    latest_retrieval = max(row.retrieved_at_utc.astimezone(timezone.utc) for row in records)
    if ingested < latest_retrieval:
        raise ValueError("ingested_at_utc cannot precede evidence retrieval timestamps")

    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    ledger_path = write_availability_ledger(
        records, destination / "result-availability.csv"
    )
    manifest = {
        "manifest_version": 1,
        "artifact_type": "result_availability_ledger",
        "source_id": source.source_id,
        "provider_name": source.provider_name,
        "source_file": adapter.path.name,
        "source_sha256": sha256_file(adapter.path),
        "normalized_ledger_file": ledger_path.name,
        "normalized_ledger_sha256": sha256_file(ledger_path),
        "row_count": len(records),
        "ingested_at_utc": ingested.isoformat().replace("+00:00", "Z"),
        "availability_method_counts": {
            method: sum(row.availability_method == method for row in records)
            for method in sorted({row.availability_method for row in records})
        },
        "evidence_refs": sorted({row.evidence_ref for row in records}),
    }
    manifest_path = destination / "availability-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + chr(10),
        encoding="utf-8",
    )
    return AvailabilityImportArtifacts(len(records), ledger_path, manifest_path)
