import json
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.adapters import CanonicalCsvAdapter
from omegaplus_engine.data.conflict_resolution import FixtureIdentity, ResolutionDecision
from omegaplus_engine.data.conflict_resolution_registry import ConflictDecisionRegistry
from omegaplus_engine.data.pipeline import (
    DatasetReconciliationApproval,
    import_reconciled_registered_source,
    import_registered_source,
)
from omegaplus_engine.data.manifest import verify_reconciliation_manifest
from omegaplus_engine.data.snapshot import verify_canonical_snapshot, write_canonical_snapshot


HEADER = (
    "match_id,kickoff_utc,competition,home_team,away_team,home_goals,"
    "away_goals,source,retrieved_at_utc\n"
)
ROW = (
    "m1,2025-08-01T15:00:00Z,League,Home,Away,2,1,demo,"
    "2025-08-02T00:00:00Z\n"
)
CONFLICT_ROWS = (
    "m1,2025-08-01T15:00:00Z,League,Home,Away,2,1,demo,"
    "2025-08-02T00:00:00Z\n"
    "m2,2025-08-01T15:00:00Z,League,Home,Away,1,0,demo,"
    "2025-08-02T00:00:00Z\n"
)
APPROVAL = DatasetReconciliationApproval(
    "approval-1", "issuer|reviewer-1",
    datetime(2025, 8, 4, tzinfo=timezone.utc),
    "Reviewed source evidence and accepted the selected result.",
)


def _registry(path, enabled=True):
    path.write_text(json.dumps([{
        "source_id": "demo",
        "provider_name": "Demo CSV",
        "source_type": "public_dataset",
        "enabled": enabled,
    }]), encoding="utf-8")


def _decision_registry(rows, selected="m1"):
    fixture = FixtureIdentity.from_record(rows[0])
    registry = ConflictDecisionRegistry()
    registry.record(ResolutionDecision(
        "decision-1", fixture, selected, "issuer|reviewer-1",
        datetime(2025, 8, 3, tzinfo=timezone.utc),
        "Selected after checking the source evidence.",
    ))
    return registry


def test_registered_csv_import_writes_verified_snapshot_and_reports(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text(HEADER + ROW, encoding="utf-8")
    registry = tmp_path / "sources.json"
    _registry(registry)

    result = import_registered_source(
        CanonicalCsvAdapter("demo", source), registry, tmp_path / "artifacts"
    )

    assert result.row_count == 1
    assert result.dataset_path.is_file()
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["source_id"] == "demo"
    assert manifest["row_count"] == 1
    assert len(manifest["source_sha256"]) == 64
    assert len(manifest["canonical_records_sha256"]) == 64
    assert result.quality_json_path.is_file()
    assert "League" in result.quality_markdown_path.read_text(encoding="utf-8")


def test_import_fails_closed_for_disabled_source(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text(HEADER + ROW, encoding="utf-8")
    registry = tmp_path / "sources.json"
    _registry(registry, enabled=False)

    with pytest.raises(ValueError, match="source is disabled"):
        import_registered_source(CanonicalCsvAdapter("demo", source), registry, tmp_path / "out")


def test_adapter_rejects_mismatched_source_provenance(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text(HEADER + ROW.replace(",demo,", ",other,"), encoding="utf-8")
    with pytest.raises(ValueError, match="source field must match"):
        CanonicalCsvAdapter("demo", source).fetch_matches()


def test_snapshot_round_trip_and_tamper_detection(tmp_path):
    from omegaplus_engine.data.ingest import load_matches_csv

    source = tmp_path / "input.csv"
    source.write_text(HEADER + ROW, encoding="utf-8")
    records = load_matches_csv(source)
    snapshot = write_canonical_snapshot(records, tmp_path / "snapshot.csv")
    verify_canonical_snapshot(snapshot, records)
    snapshot.write_text(snapshot.read_text(encoding="utf-8").replace(",2,1,", ",0,0,"), encoding="utf-8")
    with pytest.raises(ValueError, match="snapshot verification"):
        verify_canonical_snapshot(snapshot, records)


def test_strict_import_still_rejects_conflicting_fixture_rows(tmp_path):
    source = tmp_path / "conflicts.csv"
    source.write_text(HEADER + CONFLICT_ROWS, encoding="utf-8")
    registry = tmp_path / "sources.json"
    _registry(registry)
    output = tmp_path / "strict-output"

    with pytest.raises(ValueError, match="duplicate fixture groups"):
        import_registered_source(CanonicalCsvAdapter("demo", source), registry, output)
    assert not output.exists()


def test_reconciled_import_blocks_unresolved_conflicts_before_writing(tmp_path):
    source = tmp_path / "conflicts.csv"
    source.write_text(HEADER + CONFLICT_ROWS, encoding="utf-8")
    registry = tmp_path / "sources.json"
    _registry(registry)
    output = tmp_path / "blocked-output"
    decisions = ConflictDecisionRegistry()

    with pytest.raises(ValueError, match="unresolved fixture conflicts"):
        import_reconciled_registered_source(
            CanonicalCsvAdapter("demo", source), registry, output, decisions, APPROVAL
        )
    assert not output.exists()
    decisions.close()


def test_reconciled_import_requires_explicit_approval_metadata(tmp_path):
    source = tmp_path / "conflicts.csv"
    source.write_text(HEADER + CONFLICT_ROWS, encoding="utf-8")
    registry_path = tmp_path / "sources.json"
    _registry(registry_path)
    from omegaplus_engine.data.ingest import load_matches_csv
    rows = load_matches_csv(source)
    decisions = _decision_registry(rows)

    with pytest.raises(ValueError, match="DatasetReconciliationApproval"):
        import_reconciled_registered_source(
            CanonicalCsvAdapter("demo", source), registry_path,
            tmp_path / "no-approval", decisions, None,
        )
    decisions.close()


def test_reconciled_import_writes_decision_and_approval_provenance(tmp_path):
    source = tmp_path / "conflicts.csv"
    source.write_text(HEADER + CONFLICT_ROWS, encoding="utf-8")
    registry_path = tmp_path / "sources.json"
    _registry(registry_path)
    from omegaplus_engine.data.ingest import load_matches_csv
    rows = load_matches_csv(source)
    decisions = _decision_registry(rows, selected="m2")

    result = import_reconciled_registered_source(
        CanonicalCsvAdapter("demo", source), registry_path,
        tmp_path / "approved-output", decisions, APPROVAL,
    )

    assert result.row_count == 1
    snapshot = result.dataset_path.read_text(encoding="utf-8")
    assert "m2," in snapshot
    assert "m1," not in snapshot
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    reconciliation = manifest["reconciliation"]
    assert reconciliation["status"] == "explicitly_approved_research_snapshot"
    assert reconciliation["approval"]["approval_id"] == "approval-1"
    assert reconciliation["input_row_count"] == 2
    assert reconciliation["output_row_count"] == 1
    assert reconciliation["conflicting_fixture_groups_resolved"] == 1
    assert reconciliation["applied_decision_ids"] == ["decision-1"]
    assert len(reconciliation["input_canonical_records_sha256"]) == 64
    decision_provenance = reconciliation["applied_decisions"][0]
    assert decision_provenance["selected_match_id"] == "m2"
    assert decision_provenance["reviewer_subject"] == "issuer|reviewer-1"
    assert decision_provenance["decision_id"] == "decision-1"
    from omegaplus_engine.data.ingest import load_matches_csv
    output_records = load_matches_csv(result.dataset_path)
    verify_reconciliation_manifest(manifest, output_records)
    decisions.close()


@pytest.mark.parametrize("tamper", [
    lambda data: data["reconciliation"].update(output_row_count=99),
    lambda data: data["reconciliation"].update(applied_decision_ids=["forged-id"]),
    lambda data: data["reconciliation"]["approval"].update(approval_id=""),
    lambda data: data["reconciliation"]["applied_decisions"][0].update(
        selected_match_id="missing-match"
    ),
    lambda data: data["reconciliation"]["applied_decisions"][0].update(
        decided_at_utc="2025-08-05T00:00:00Z"
    ),
    lambda data: data["reconciliation"].update(input_canonical_records_sha256="not-a-digest"),
])
def test_reconciliation_manifest_verifier_rejects_tampering(tmp_path, tamper):
    source = tmp_path / "conflicts.csv"
    source.write_text(HEADER + CONFLICT_ROWS, encoding="utf-8")
    registry_path = tmp_path / "sources.json"
    _registry(registry_path)
    from omegaplus_engine.data.ingest import load_matches_csv
    rows = load_matches_csv(source)
    decisions = _decision_registry(rows)
    result = import_reconciled_registered_source(
        CanonicalCsvAdapter("demo", source), registry_path,
        tmp_path / "verified-output", decisions, APPROVAL,
    )
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    tamper(manifest)
    output_records = load_matches_csv(result.dataset_path)

    with pytest.raises(ValueError, match="reconciliation"):
        verify_reconciliation_manifest(manifest, output_records)
    decisions.close()


def test_reconciled_import_rejects_approval_predating_resolution(tmp_path):
    source = tmp_path / "conflicts.csv"
    source.write_text(HEADER + CONFLICT_ROWS, encoding="utf-8")
    registry_path = tmp_path / "sources.json"
    _registry(registry_path)
    from omegaplus_engine.data.ingest import load_matches_csv
    rows = load_matches_csv(source)
    decisions = _decision_registry(rows)
    early_approval = DatasetReconciliationApproval(
        "approval-early", "issuer|reviewer-2",
        datetime(2025, 8, 2, tzinfo=timezone.utc),
        "This timestamp predates the recorded decision.",
    )

    with pytest.raises(ValueError, match="must occur after"):
        import_reconciled_registered_source(
            CanonicalCsvAdapter("demo", source), registry_path,
            tmp_path / "early-approval", decisions, early_approval,
        )
    assert not (tmp_path / "early-approval").exists()
    decisions.close()


def test_reconciled_import_collapses_agreeing_duplicates_with_provenance(tmp_path):
    agreeing_rows = (
        "m1,2025-08-01T15:00:00Z,League,Home,Away,2,1,demo,"
        "2025-08-02T00:00:00Z\n"
        "m2,2025-08-01T15:00:00Z,League,Home,Away,2,1,demo,"
        "2025-08-02T00:00:00Z\n"
    )
    source = tmp_path / "agreeing.csv"
    source.write_text(HEADER + agreeing_rows, encoding="utf-8")
    registry_path = tmp_path / "sources.json"
    _registry(registry_path)
    decisions = ConflictDecisionRegistry()

    result = import_reconciled_registered_source(
        CanonicalCsvAdapter("demo", source), registry_path,
        tmp_path / "collapsed-output", decisions, APPROVAL,
    )

    assert result.row_count == 1
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["reconciliation"]["agreeing_duplicate_groups_collapsed"] == 1
    assert manifest["reconciliation"]["conflicting_fixture_groups_resolved"] == 0
    assert manifest["reconciliation"]["applied_decision_ids"] == []
    decisions.close()


def test_reconciliation_approval_requires_timezone_aware_utc():
    with pytest.raises(ValueError, match="timezone"):
        DatasetReconciliationApproval(
            "a", "subject", datetime(2025, 8, 4), "reviewed"
        )


def test_reconciliation_approval_rejects_non_utc_offset():
    from datetime import timedelta

    with pytest.raises(ValueError, match="UTC"):
        DatasetReconciliationApproval(
            "a", "subject",
            datetime(2025, 8, 4, tzinfo=timezone(timedelta(hours=1))),
            "reviewed",
        )
