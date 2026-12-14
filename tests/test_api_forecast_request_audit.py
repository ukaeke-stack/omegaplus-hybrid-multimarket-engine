from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.api.audit import ForecastRequestAuditLedger

UTC = timezone.utc


def test_decision_is_persisted_and_survives_reopening(tmp_path):
    path = tmp_path / "forecast-audit.sqlite"
    ledger = ForecastRequestAuditLedger(path)
    record = ledger.record_decision(
        request_id="req-1",
        match_id="match-1",
        market_id="over_2_5",
        eligible=False,
        reason_code="RESEARCH_OPT_IN_REQUIRED",
        evaluated_at_utc=datetime(2026, 12, 20, 12, tzinfo=UTC),
    )
    assert record["status"] == "audit_recorded"
    ledger.close()

    reopened = ForecastRequestAuditLedger(path)
    stored = reopened.get("req-1")
    assert stored["eligible"] is False
    assert stored["reason_code"] == "RESEARCH_OPT_IN_REQUIRED"
    assert stored["record_fingerprint"] == record["record_fingerprint"]
    reopened.close()


def test_identical_request_is_idempotent_but_conflicting_reuse_is_rejected():
    ledger = ForecastRequestAuditLedger()
    values = {
        "request_id": "req-2",
        "match_id": "match-2",
        "market_id": "over_2_5",
        "eligible": True,
        "reason_code": "ELIGIBLE_RESEARCH_REQUEST",
        "evaluated_at_utc": datetime(2026, 12, 20, 12, tzinfo=UTC),
    }
    first = ledger.record_decision(**values)
    second = ledger.record_decision(**values)
    assert second["status"] == "existing_audit_record_reused"
    assert second["record_fingerprint"] == first["record_fingerprint"]

    with pytest.raises(ValueError, match="conflicting"):
        ledger.record_decision(**{**values, "eligible": False})


def test_audit_rows_reject_update_and_delete():
    ledger = ForecastRequestAuditLedger()
    ledger.record_decision(
        request_id="req-3",
        match_id="match-3",
        market_id="over_2_5",
        eligible=False,
        reason_code="FIXTURE_NOT_PREMATCH",
        evaluated_at_utc=datetime(2026, 12, 20, 12, tzinfo=UTC),
    )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._connection.execute(
            "UPDATE forecast_request_audit SET eligible = 1 WHERE request_id = 'req-3'"
        )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._connection.execute(
            "DELETE FROM forecast_request_audit WHERE request_id = 'req-3'"
        )
    assert ledger.get("req-3")["eligible"] is False
