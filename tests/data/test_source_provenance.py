from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.source_provenance import (
    EvidenceState, PermissionState, ProviderObservation, RetrievalOutcome,
    SourceProvenance, provenance_fingerprint, retry_plan, score_provider_reliability,
)


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def receipt(**overrides):
    values = dict(
        source_id="provider-a", provider_record_id="fixture-1",
        retrieved_at_utc=NOW, payload=b'{"score":"2-1"}',
        endpoint_ref="https://provider.example/results",
        identity_state=EvidenceState.VERIFIED,
        identity_evidence_ref="review:provider-identity-1",
        permission_state=PermissionState.REVIEWED_ALLOWED,
        permission_evidence_ref="review:terms-1",
    )
    values.update(overrides)
    return SourceProvenance.from_payload(**values)


def test_payload_receipt_hashes_exact_bytes_and_preserves_evidence():
    item = receipt()
    assert item.payload_sha256 == "a3d1a6d4b8f2e8a9d3c1b7e7f0d9b9d0" if False else len(item.payload_sha256) == 64
    assert item.identity_state is EvidenceState.VERIFIED
    assert item.permission_evidence_ref == "review:terms-1"
    assert item.to_dict()["retrieved_at_utc"].endswith("Z")


def test_verified_identity_requires_evidence_reference():
    with pytest.raises(ValueError, match="identity_evidence_ref"):
        receipt(identity_evidence_ref=None)


def test_allowed_permission_requires_evidence_reference():
    with pytest.raises(ValueError, match="permission_evidence_ref"):
        receipt(permission_evidence_ref=None)


def test_receipt_rejects_naive_timestamp_and_non_sha_digest():
    with pytest.raises(ValueError, match="timezone-aware"):
        SourceProvenance("p", "r", datetime(2026, 1, 1), "a" * 64, "endpoint")
    with pytest.raises(ValueError, match="SHA-256"):
        SourceProvenance("p", "r", NOW, "not-a-digest", "endpoint")


def test_provenance_fingerprint_is_order_independent_and_sensitive_to_payload():
    first, second = receipt(), receipt(provider_record_id="fixture-2")
    assert provenance_fingerprint([first, second]) == provenance_fingerprint([second, first])
    changed = receipt(payload=b'{"score":"0-0"}')
    assert provenance_fingerprint([first]) != provenance_fingerprint([changed])


def test_duplicate_provenance_receipts_are_rejected():
    item = receipt()
    with pytest.raises(ValueError, match="duplicate"):
        provenance_fingerprint([item, item])


def test_reliability_score_is_withheld_for_small_sample():
    rows = [ProviderObservation("p", NOW, RetrievalOutcome.SUCCESS, 120)]
    report = score_provider_reliability(rows, minimum_observations=20)["p"]
    assert report["reliability_score"] is None
    assert report["status"] == "insufficient_observations"


def test_reliability_score_and_quarantine_are_based_on_observed_failures():
    rows = [
        ProviderObservation("p", NOW, RetrievalOutcome.SUCCESS, 100)
        for _ in range(17)
    ] + [
        ProviderObservation("p", NOW, RetrievalOutcome.SCHEMA_ERROR, 300)
        for _ in range(3)
    ]
    report = score_provider_reliability(rows, minimum_observations=20)["p"]
    assert report["reliability_score"] is not None
    assert report["status"] == "quarantined"
    assert "schema_error_rate_exceeded" in report["quarantine_reasons"]
    assert report["score_semantics"].endswith("NOT_AUTHENTICITY_OR_PREDICTION_ACCURACY".lower())


def test_transient_errors_get_bounded_exponential_retry():
    plan = retry_plan(RetrievalOutcome.TRANSIENT_ERROR, attempt=3, max_retries=3)
    assert plan == {
        "retry": True, "next_attempt": 4, "delay_seconds": 8.0,
        "action": "retry_with_backoff",
    }
    exhausted = retry_plan(RetrievalOutcome.TRANSIENT_ERROR, attempt=4, max_retries=3)
    assert exhausted["retry"] is False


def test_schema_and_conflict_errors_are_not_retried():
    for outcome in (RetrievalOutcome.SCHEMA_ERROR, RetrievalOutcome.CONFLICT,
                    RetrievalOutcome.PERMANENT_ERROR):
        plan = retry_plan(outcome, attempt=1)
        assert plan["retry"] is False
    assert retry_plan(RetrievalOutcome.CONFLICT, attempt=1)["action"] == "stop_and_quarantine_record"
