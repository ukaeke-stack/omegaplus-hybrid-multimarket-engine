"""Controlled import orchestration for registered historical data sources."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from omegaplus_engine.data.adapters import HistoricalMatchAdapter
from omegaplus_engine.data.manifest import (
    build_import_manifest,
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
