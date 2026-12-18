import json
import sqlite3
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.forecast_evidence_report import build_forecast_evidence_report
from omegaplus_engine.data.forecast_evidence_report_validation import validate_forecast_evidence_report
from omegaplus_engine.data.forecast_evidence_report_reconciliation import reconcile_forecast_evidence_report
from omegaplus_engine.data.forecast_traceability import SQLiteForecastAuditTraceStore
from omegaplus_engine.data.sqlite_integrity_audit import SQLiteIntegrityAuditStore
from omegaplus_engine.data.sqlite_evidence_checkpoints import SQLiteEvidenceCheckpointRegistry

NOW = datetime(2026, 12, 18, 14, tzinfo=timezone.utc)


def make_report(tmp_path):
    path = tmp_path / "source.sqlite"
    audit = SQLiteIntegrityAuditStore(path)
    trace = SQLiteForecastAuditTraceStore(path)
    return build_forecast_evidence_report(audit, trace).to_json()


def test_append_and_reload_checkpoint_chain(tmp_path):
    registry = SQLiteEvidenceCheckpointRegistry(tmp_path / "independent.sqlite")
    report = make_report(tmp_path)
    first = registry.append("checkpoint-001", report, recorded_at_utc=NOW)
    second = registry.append(
        "checkpoint-002", report,
        recorded_at_utc=datetime(2026, 12, 18, 14, 1, tzinfo=timezone.utc),
    )

    loaded = registry.load()

    assert [item.sequence for item in loaded] == [1, 2]
    assert loaded[0] == first
    assert loaded[1] == second
    assert second.previous_hash == first.checkpoint_hash


def test_identical_checkpoint_retry_is_idempotent(tmp_path):
    registry = SQLiteEvidenceCheckpointRegistry(tmp_path / "idempotent.sqlite")
    report = make_report(tmp_path)
    first = registry.append("same-id", report, recorded_at_utc=NOW)
    retry = registry.append(
        "same-id", report,
        recorded_at_utc=datetime(2026, 12, 18, 15, tzinfo=timezone.utc),
    )

    assert retry == first
    assert len(registry.load()) == 1


def test_checkpoint_id_cannot_be_reused_for_different_report(tmp_path):
    registry = SQLiteEvidenceCheckpointRegistry(tmp_path / "conflict.sqlite")
    report = make_report(tmp_path)
    data = json.loads(report)
    data["verified"] = False
    data["unresolved_audit_event_ids"] = ["missing-audit-reference"]
    payload = {key: data[key] for key in sorted(data) if key != "report_sha256"}
    import hashlib
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    data["report_sha256"] = "sha256:" + hashlib.sha256(encoded).hexdigest()
    different_report = json.dumps(data)

    registry.append("fixed-id", report, recorded_at_utc=NOW)
    assert validate_forecast_evidence_report(different_report).valid
    with pytest.raises(ValueError, match="different report digest"):
        registry.append("fixed-id", different_report, recorded_at_utc=NOW)


def test_invalid_report_is_rejected(tmp_path):
    registry = SQLiteEvidenceCheckpointRegistry(tmp_path / "invalid.sqlite")
    with pytest.raises(ValueError, match="valid forecast-evidence report"):
        registry.append("bad", '{"verified":true}')


def test_registry_rejects_row_mutation_and_deletion(tmp_path):
    path = tmp_path / "immutable.sqlite"
    registry = SQLiteEvidenceCheckpointRegistry(path)
    registry.append("one", make_report(tmp_path), recorded_at_utc=NOW)

    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE evidence_checkpoints SET checkpoint_id='changed'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM evidence_checkpoints")


def test_corrupt_checkpoint_hash_fails_closed(tmp_path):
    path = tmp_path / "corrupt.sqlite"
    registry = SQLiteEvidenceCheckpointRegistry(path)
    registry.append("one", make_report(tmp_path), recorded_at_utc=NOW)

    with sqlite3.connect(path) as connection:
        connection.execute(
            "DROP TRIGGER evidence_checkpoints_no_update"
        )
        connection.execute(
            "UPDATE evidence_checkpoints SET checkpoint_hash = ?",
            ("sha256:" + "0" * 64,),
        )

    with pytest.raises(ValueError, match="checkpoint hash verification failed"):
        registry.load()


def test_independent_registry_checkpoint_can_be_reconciled(tmp_path):
    source_path = tmp_path / "source.sqlite"
    audit = SQLiteIntegrityAuditStore(source_path)
    trace = SQLiteForecastAuditTraceStore(source_path)
    report = build_forecast_evidence_report(audit, trace).to_json()
    registry = SQLiteEvidenceCheckpointRegistry(tmp_path / "checkpoint.sqlite")
    entry = registry.append("verified-export", report, recorded_at_utc=NOW)

    result = reconcile_forecast_evidence_report(entry.report_json, audit, trace)

    assert result.report_valid is True
    assert result.matches_current_state is True
