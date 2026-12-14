"""Controlled import orchestration for registered historical data sources."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from omegaplus_engine.data.adapters import HistoricalMatchAdapter
from omegaplus_engine.data.conflict_resolution import FixtureIdentity
from omegaplus_engine.data.conflict_resolution_registry import ConflictDecisionRegistry
from omegaplus_engine.data.manifest import (
    build_import_manifest,
    canonical_records_sha256,
    verify_import_manifest,
    verify_reconciliation_manifest,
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


@dataclass(frozen=True, slots=True)
class DatasetReconciliationApproval:
    """Explicit approval metadata for a reconciled research snapshot.

    approver_subject is audit metadata, not proof of identity. A trusted API
    boundary must authenticate/authorize the approver before constructing and
    passing this value. This object does not implement reviewer authentication.
    """

    approval_id: str
    approver_subject: str
    approved_at_utc: datetime
    rationale: str

    def __post_init__(self) -> None:
        for name in ("approval_id", "approver_subject", "rationale"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        timestamp = self.approved_at_utc
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("approved_at_utc must include a timezone")
        if timestamp.utcoffset().total_seconds() != 0:
            raise ValueError("approved_at_utc must be expressed in UTC")


def _registered_source_records(adapter: HistoricalMatchAdapter, registry_path: str | Path):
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
    input_path = getattr(adapter, "path", None)
    if input_path is None or not Path(input_path).is_file():
        raise ValueError("adapter must expose an existing source file for provenance")
    if len({record.match_id for record in records}) != len(records):
        raise ValueError("adapter returned duplicate match_id values")
    return source, records, Path(input_path)


def import_registered_source(
    adapter: HistoricalMatchAdapter,
    registry_path: str | Path,
    output_dir: str | Path,
) -> ImportArtifacts:
    """Import one enabled registered source; reject every duplicate fixture group."""
    source, records, input_path = _registered_source_records(adapter, registry_path)
    report = audit_dataset(records)
    if report.duplicate_fixture_groups or report.conflicting_fixture_groups:
        raise ValueError(
            "dataset contains duplicate fixture groups; resolve them before import "
            f"(duplicates={report.duplicate_fixture_groups}, "
            f"conflicts={report.conflicting_fixture_groups})"
        )
    return _write_import_artifacts(source.source_id, records, input_path, output_dir, report)


def import_reconciled_registered_source(
    adapter: HistoricalMatchAdapter,
    registry_path: str | Path,
    output_dir: str | Path,
    decision_registry: ConflictDecisionRegistry,
    approval: DatasetReconciliationApproval,
) -> ImportArtifacts:
    """Write an explicitly approved research snapshot after audited reconciliation.

    The strict import path remains unchanged. This opt-in path collapses agreeing
    duplicate fixture rows and accepts disputed fixtures only when every conflict
    has a persisted decision. The manifest binds the output to the complete input
    record fingerprint, decision IDs, and explicit approval metadata.
    """
    if not isinstance(decision_registry, ConflictDecisionRegistry):
        raise ValueError("decision_registry must be a ConflictDecisionRegistry")
    if not isinstance(approval, DatasetReconciliationApproval):
        raise ValueError("an explicit DatasetReconciliationApproval is required")

    source, records, input_path = _registered_source_records(adapter, registry_path)
    original_report = audit_dataset(records)
    result = decision_registry.reconcile(records)

    if result.unresolved_fixtures:
        raise ValueError(
            "reconciliation has unresolved fixture conflicts; canonical snapshot blocked "
            f"(unresolved={len(result.unresolved_fixtures)})"
        )
    if len(result.applied_decision_ids) != original_report.conflicting_fixture_groups:
        raise ValueError(
            "every conflicting fixture must have exactly one persisted resolution decision"
        )
    reconciled_records = list(result.records)
    if not reconciled_records:
        raise ValueError("reconciliation produced no canonical records")

    applied_ids = set(result.applied_decision_ids)
    applied_decisions = {
        decision.decision_id: decision
        for fixture in {
            FixtureIdentity.from_record(record) for record in records
        }
        for decision in decision_registry.list_for_fixture(fixture)
        if decision.decision_id in applied_ids
    }
    if set(applied_decisions) != applied_ids:
        raise ValueError("could not reconstruct complete persisted decision provenance")
    approval_time = approval.approved_at_utc.astimezone(timezone.utc)
    if any(decision.decided_at_utc > approval_time for decision in applied_decisions.values()):
        raise ValueError("dataset approval must occur after every applied conflict decision")

    reconciled_report = audit_dataset(reconciled_records)
    if reconciled_report.duplicate_fixture_groups or reconciled_report.conflicting_fixture_groups:
        raise ValueError("reconciled dataset still contains duplicate or conflicting fixtures")

    manifest = build_import_manifest(
        input_path, reconciled_records, source_id=source.source_id
    )
    manifest["reconciliation"] = {
        "status": "explicitly_approved_research_snapshot",
        "approval": {
            "approval_id": approval.approval_id,
            "approver_subject": approval.approver_subject,
            "approved_at_utc": approval.approved_at_utc.astimezone(timezone.utc)
            .isoformat().replace("+00:00", "Z"),
            "rationale": approval.rationale,
        },
        "input_row_count": len(records),
        "input_canonical_records_sha256": canonical_records_sha256(records),
        "output_row_count": len(reconciled_records),
        "agreeing_duplicate_groups_collapsed": (
            original_report.duplicate_fixture_groups
            - original_report.conflicting_fixture_groups
        ),
        "conflicting_fixture_groups_resolved": len(result.applied_decision_ids),
        "applied_decision_ids": list(result.applied_decision_ids),
        "applied_decisions": [
            {
                "decision_id": decision.decision_id,
                "kickoff_utc": decision.fixture.kickoff_utc.isoformat().replace("+00:00", "Z"),
                "competition": decision.fixture.competition,
                "home_team": decision.fixture.home_team,
                "away_team": decision.fixture.away_team,
                "selected_match_id": decision.selected_match_id,
                "reviewer_subject": decision.reviewer_subject,
                "decided_at_utc": decision.decided_at_utc.isoformat().replace("+00:00", "Z"),
                "rationale": decision.rationale,
            }
            for decision in sorted(applied_decisions.values(), key=lambda item: item.decision_id)
        ],
    }
    return _write_import_artifacts(
        source.source_id, reconciled_records, input_path, output_dir,
        reconciled_report, manifest=manifest,
    )


def _write_import_artifacts(
    source_id: str,
    records,
    input_path: Path,
    output_dir: str | Path,
    report,
    *,
    manifest: dict | None = None,
) -> ImportArtifacts:
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    dataset_path = write_canonical_snapshot(records, destination / "normalized-matches.csv")
    verify_canonical_snapshot(dataset_path, records)

    if manifest is None:
        manifest = build_import_manifest(input_path, records, source_id=source_id)
    verify_import_manifest(manifest, input_path, records, expected_source_id=source_id)
    if "reconciliation" in manifest:
        verify_reconciliation_manifest(manifest, records)
    manifest_path = write_import_manifest(manifest, destination / "manifest.json")
    json_path = write_json_report(report, destination / "quality-report.json")
    markdown_path = write_markdown_report(report, destination / "quality-report.md")
    return ImportArtifacts(
        len(records), dataset_path, manifest_path, json_path, markdown_path
    )
