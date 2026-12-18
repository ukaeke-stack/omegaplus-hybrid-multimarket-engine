from __future__ import annotations

import pytest

from omegaplus_engine.data.results_ingestion_ledger import ResultsIngestionRunLedger


def sample_run(**changes):
    run = {
        "run_id": "results-run-001",
        "requested_date": "2026-12-18",
        "timezone_name": "Africa/Lagos",
        "started_at_utc": "2026-12-18T10:00:00Z",
        "completed_at_utc": "2026-12-18T10:00:02Z",
        "provider_fixtures_received": 12,
        "completed_results_new": 8,
        "completed_results_reused": 1,
        "non_final_or_unsettled_skipped": 3,
        "quality_findings": 0,
        "quota": {"x-ratelimit-requests-remaining": "90"},
        "report": {"quality_status": "clean"},
    }
    run.update(changes)
    return run


def test_records_and_reads_immutable_results_ingestion_run():
    ledger = ResultsIngestionRunLedger()
    try:
        result = ledger.record(sample_run())
        assert result == {"run_id": "results-run-001", "status": "recorded"}
        rows = ledger.recent()
        assert len(rows) == 1
        assert rows[0]["completed_results_new"] == 8
        assert rows[0]["completed_results_reused"] == 1
        assert rows[0]["quota"] == {"x-ratelimit-requests-remaining": "90"}
        assert rows[0]["report"] == {"quality_status": "clean"}
    finally:
        ledger.close()


def test_rejects_negative_or_boolean_counts():
    ledger = ResultsIngestionRunLedger()
    try:
        with pytest.raises(ValueError, match="non-negative integer"):
            ledger.record(sample_run(completed_results_new=-1))
        with pytest.raises(ValueError, match="non-negative integer"):
            ledger.record(sample_run(completed_results_new=True))
    finally:
        ledger.close()


def test_rejects_naive_or_reversed_timestamps():
    ledger = ResultsIngestionRunLedger()
    try:
        with pytest.raises(ValueError, match="timezone-aware"):
            ledger.record(sample_run(started_at_utc="2026-12-18T10:00:00"))
        with pytest.raises(ValueError, match="cannot precede"):
            ledger.record(sample_run(
                started_at_utc="2026-12-18T10:00:03Z",
                completed_at_utc="2026-12-18T10:00:02Z",
            ))
    finally:
        ledger.close()


def test_update_and_delete_are_rejected():
    ledger = ResultsIngestionRunLedger()
    try:
        ledger.record(sample_run())
        with pytest.raises(Exception, match="append-only"):
            ledger._db.execute(
                "UPDATE results_ingestion_runs SET quality_findings=1 WHERE run_id=?",
                ("results-run-001",),
            )
        with pytest.raises(Exception, match="append-only"):
            ledger._db.execute(
                "DELETE FROM results_ingestion_runs WHERE run_id=?",
                ("results-run-001",),
            )
    finally:
        ledger.close()


def test_limit_must_be_positive_integer():
    ledger = ResultsIngestionRunLedger()
    try:
        with pytest.raises(ValueError):
            ledger.recent(limit=0)
        with pytest.raises(ValueError):
            ledger.recent(limit=True)
    finally:
        ledger.close()
