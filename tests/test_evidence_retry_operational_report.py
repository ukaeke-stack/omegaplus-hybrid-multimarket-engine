from datetime import datetime, timezone

import pytest

from omegaplus_engine.markets.evidence_retry_alerts import EvidenceRetryAlertThresholds
from omegaplus_engine.markets.evidence_retry_operational_report import (
    build_evidence_retry_operational_report,
)


NOW = datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc)


class StubRegistry:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.calls = []

    def evidence_retry_queue_health(self, **kwargs):
        self.calls.append(kwargs)
        return self.snapshot


def test_operational_report_combines_snapshot_and_alerts_without_mutation():
    snapshot = {
        "generated_at_utc": NOW.isoformat(),
        "max_attempts": 5,
        "evidence_max_age_days": 30,
        "counts": {"scheduled_due": 1},
        "items": [{
            "provider_id": "provider-a",
            "evidence_kind": "terms",
            "retry_state": "blocked",
            "retry_reason_code": "policy_rejected",
            "lease_state": "none",
            "attempts_exhausted": False,
            "evidence_status": "fresh",
            "worker_error_count": 0,
        }],
    }
    registry = StubRegistry(snapshot)
    report = build_evidence_retry_operational_report(
        registry, now_utc=NOW,
        thresholds=EvidenceRetryAlertThresholds(),
    )
    assert report["status"] == "warning"
    assert report["queue_health"] is snapshot
    assert report["alerts"]["counts"]["warning"] == 1
    assert registry.calls == [{
        "now_utc": NOW, "max_attempts": 5, "evidence_max_age_days": 30,
    }]


def test_operational_report_escalates_critical_and_passes_policy():
    snapshot = {
        "generated_at_utc": NOW.isoformat(),
        "items": [{
            "provider_id": "provider-b",
            "evidence_kind": "api_documentation",
            "retry_state": "blocked",
            "lease_state": "expired",
            "attempts_exhausted": True,
            "evidence_status": "changed",
            "worker_error_count": 5,
        }],
    }
    registry = StubRegistry(snapshot)
    policy = EvidenceRetryAlertThresholds()
    report = build_evidence_retry_operational_report(
        registry, now_utc=NOW, max_attempts=3,
        evidence_max_age_days=14, thresholds=policy,
    )
    assert report["status"] == "critical"
    assert registry.calls[0]["max_attempts"] == 3
    assert registry.calls[0]["evidence_max_age_days"] == 14


def test_operational_report_rejects_objects_without_health_reader():
    with pytest.raises(TypeError, match="evidence_retry_queue_health"):
        build_evidence_retry_operational_report(object(), now_utc=NOW)
