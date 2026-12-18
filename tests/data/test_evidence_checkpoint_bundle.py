from datetime import datetime, timezone
import json

from omegaplus_engine.data.evidence_checkpoint_bundle import (
    export_evidence_checkpoint_bundle,
    validate_evidence_checkpoint_bundle,
)
from omegaplus_engine.data.forecast_evidence_report import build_forecast_evidence_report
from omegaplus_engine.data.forecast_traceability import SQLiteForecastAuditTraceStore
from omegaplus_engine.data.sqlite_evidence_checkpoints import SQLiteEvidenceCheckpointRegistry
from omegaplus_engine.data.sqlite_integrity_audit import SQLiteIntegrityAuditStore


def _report(tmp_path):
    # Both stores share the same SQLite database; trace rows reference audit rows.
    database_path = tmp_path / "engine.sqlite"
    audit = SQLiteIntegrityAuditStore(database_path)
    trace = SQLiteForecastAuditTraceStore(database_path)
    return build_forecast_evidence_report(audit, trace).to_json()


def test_empty_bundle_is_valid_and_deterministic(tmp_path):
    registry = SQLiteEvidenceCheckpointRegistry(tmp_path / "checkpoints.db")
    first = export_evidence_checkpoint_bundle(registry)
    assert first == export_evidence_checkpoint_bundle(registry)
    result = validate_evidence_checkpoint_bundle(first)
    assert result.valid
    assert result.checkpoint_count == 0


def test_bundle_round_trip_validation(tmp_path):
    registry = SQLiteEvidenceCheckpointRegistry(tmp_path / "checkpoints.db")
    registry.append("checkpoint-1", _report(tmp_path), recorded_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc))
    bundle = export_evidence_checkpoint_bundle(registry)
    result = validate_evidence_checkpoint_bundle(bundle)
    assert result.valid
    assert result.checkpoint_count == 1


def test_bundle_detects_report_and_chain_tampering(tmp_path):
    registry = SQLiteEvidenceCheckpointRegistry(tmp_path / "checkpoints.db")
    registry.append("checkpoint-1", _report(tmp_path))
    bundle = json.loads(export_evidence_checkpoint_bundle(registry))
    bundle["checkpoints"][0]["checkpoint_id"] = "altered"
    result = validate_evidence_checkpoint_bundle(json.dumps(bundle))
    assert not result.valid
    assert any("hash mismatch" in error or "digest mismatch" in error for error in result.errors)


def test_bundle_rejects_duplicate_json_keys():
    result = validate_evidence_checkpoint_bundle('{"schema_version":1,"schema_version":1,"checkpoints":[],"bundle_sha256":"sha256:' + "0" * 64 + '"}')
    assert not result.valid
    assert "invalid_json" in result.errors[0]


def test_bundle_rejects_noncanonical_or_invalid_entries(tmp_path):
    registry = SQLiteEvidenceCheckpointRegistry(tmp_path / "checkpoints.db")
    registry.append("checkpoint-1", _report(tmp_path))
    bundle = json.loads(export_evidence_checkpoint_bundle(registry))
    bundle["checkpoints"][0]["sequence"] = True
    result = validate_evidence_checkpoint_bundle(json.dumps(bundle))
    assert not result.valid
    assert any("invalid sequence" in error for error in result.errors)
