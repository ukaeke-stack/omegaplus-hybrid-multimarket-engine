from datetime import datetime, timezone
import hashlib
import json

import pytest

from omegaplus_engine.data.verified_result_settlement import VerifiedSettlementAuditStore
from omegaplus_engine.strategy.verified_performance_report import VerifiedPerformanceReportService


class ReportStub:
    def __init__(self, evidence):
        self.evidence = evidence

    def build(self, market_id, candidate_id, **kwargs):
        return {
            "status": "ready",
            "market_id": market_id,
            "candidate_id": candidate_id,
            "settlement_evidence": list(self.evidence),
        }


def append_verified_audit(store, *, match_id="fixture-1", fingerprint="sha256:settlement-1",
                          goals=(2, 1), event_key="event-1"):
    payload = {
        "market_id": "over_2_5",
        "candidate_id": "candidate-1",
        "fixture": {
            "match_id": match_id,
            "home_goals": goals[0],
            "away_goals": goals[1],
        },
        "consensus_fingerprint": "sha256:consensus-1",
        "policy_version": "trust-policy-v1",
        "source_ids": ["source-a", "source-b"],
        "independence_group_ids": ["group-a", "group-b"],
        "evidence": [{"source_id": "source-a", "evidence_id": 11}],
        "settlement_fingerprint": fingerprint,
        "settlement_status": "settlement_recorded",
    }
    store.append(event_key, "settlement_authorized", {k: v for k, v in payload.items()
                                                       if k not in ("settlement_fingerprint", "settlement_status")})
    store.append(event_key, "settlement_recorded", payload)


def test_verified_report_requires_unique_audit_match_and_enriches_provenance():
    audit = VerifiedSettlementAuditStore()
    append_verified_audit(audit)
    service = VerifiedPerformanceReportService(
        ReportStub([{
            "match_id": "fixture-1",
            "outcome": 1,
            "source_provenance": "legacy-ledger-string",
            "settlement_fingerprint": "sha256:settlement-1",
        }]),
        audit,
    )
    report = service.build("over_2_5", "candidate-1")
    assert report["settlement_verification"] == "verified_audit_backed"
    row = report["settlement_evidence"][0]
    assert row["verification"] == "verified_audit_match"
    assert row["verified_source_ids"] == ["source-a", "source-b"]
    assert row["consensus_fingerprint"] == "sha256:consensus-1"
    assert report["report_id"] == report["report_fingerprint"]
    audit.close()


def test_unverified_or_mismatched_settlement_is_rejected():
    audit = VerifiedSettlementAuditStore()
    service = VerifiedPerformanceReportService(
        ReportStub([{
            "match_id": "fixture-1", "outcome": 1,
            "source_provenance": "not-proof",
            "settlement_fingerprint": "sha256:not-recorded",
        }]),
        audit,
    )
    with pytest.raises(ValueError, match="unique verified audit"):
        service.build("over_2_5", "candidate-1")
    audit.close()


def test_verified_audit_rejects_outcome_mismatch():
    audit = VerifiedSettlementAuditStore()
    append_verified_audit(audit, goals=(0, 1))
    service = VerifiedPerformanceReportService(
        ReportStub([{
            "match_id": "fixture-1", "outcome": 1,
            "source_provenance": "not-proof",
            "settlement_fingerprint": "sha256:settlement-1",
        }]),
        audit,
    )
    with pytest.raises(ValueError, match="outcome"):
        service.build("over_2_5", "candidate-1")
    audit.close()


def test_tampered_audit_payload_is_rejected():
    audit = VerifiedSettlementAuditStore()
    append_verified_audit(audit)
    with audit._lock:
        audit._db.execute(
            "UPDATE verified_settlement_events SET payload_json=? WHERE event_type='settlement_recorded'",
            (json.dumps({"settlement_status": "settlement_recorded"}),),
        )
    service = VerifiedPerformanceReportService(ReportStub([]), audit)
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        service.build("over_2_5", "candidate-1")
    audit.close()
