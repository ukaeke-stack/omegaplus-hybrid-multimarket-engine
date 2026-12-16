from datetime import datetime, timezone, timedelta
import hashlib

import pytest

from omegaplus_engine.odds.settlement_evidence import (
    SettlementClaims, SettlementEvidence, verify_settlement_evidence,
)

NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)


class AcceptingVerifier:
    def verify(self, evidence, payload):
        return evidence.signature == "valid-signature" and bool(payload)


class RejectingVerifier:
    def verify(self, evidence, payload):
        return False


def claims():
    return SettlementClaims(
        order_id="paper-123", settlement_id="settle-1",
        settlement_status="won", observed_outcome="over",
        scoreline="3-1", settled_at_utc=NOW,
    )


def evidence(claim=None, **changes):
    claim = claim or claims()
    values = dict(
        order_id=claim.order_id, settlement_id=claim.settlement_id,
        source_id="official-results", source_record_id="match-456",
        source_reference="https://results.example/match-456",
        payload_sha256=claim.digest(), key_id="results-key-2026",
        signature="valid-signature", signed_at_utc=NOW - timedelta(minutes=1),
    )
    values.update(changes)
    return SettlementEvidence(**values)


def test_missing_verifier_fails_closed():
    result = verify_settlement_evidence(
        claims(), evidence(), None, expected_source_id="official-results",
        verified_at_utc=NOW,
    )
    assert result["verified"] is False
    assert "trusted_settlement_verifier_unavailable" in result["blockers"]


def test_valid_injected_verifier_accepts_matching_signed_claims():
    result = verify_settlement_evidence(
        claims(), evidence(), AcceptingVerifier(),
        expected_source_id="official-results", verified_at_utc=NOW,
    )
    assert result["verified"] is True
    assert result["blockers"] == []


@pytest.mark.parametrize("verifier", [RejectingVerifier(), None])
def test_invalid_or_missing_verifier_never_accepts(verifier):
    result = verify_settlement_evidence(
        claims(), evidence(), verifier, expected_source_id="official-results",
        verified_at_utc=NOW,
    )
    assert result["verified"] is False


def test_source_identity_mismatch_fails_before_verification():
    result = verify_settlement_evidence(
        claims(), evidence(source_id="untrusted-feed"), AcceptingVerifier(),
        expected_source_id="official-results", verified_at_utc=NOW,
    )
    assert "settlement_source_identity_mismatch" in result["blockers"]


def test_payload_digest_mismatch_fails_closed():
    result = verify_settlement_evidence(
        claims(), evidence(payload_sha256="0" * 64), AcceptingVerifier(),
        expected_source_id="official-results", verified_at_utc=NOW,
    )
    assert "settlement_payload_digest_mismatch" in result["blockers"]


def test_order_or_settlement_identity_mismatch_fails_closed():
    result = verify_settlement_evidence(
        claims(), evidence(order_id="different-order"), AcceptingVerifier(),
        expected_source_id="official-results", verified_at_utc=NOW,
    )
    assert "settlement_evidence_identity_mismatch" in result["blockers"]


def test_future_signature_timestamp_fails_closed():
    result = verify_settlement_evidence(
        claims(), evidence(signed_at_utc=NOW + timedelta(seconds=1)),
        AcceptingVerifier(), expected_source_id="official-results",
        verified_at_utc=NOW,
    )
    assert "evidence_signed_in_future" in result["blockers"]


def test_evidence_digest_format_is_validated():
    with pytest.raises(ValueError, match="SHA-256"):
        evidence(payload_sha256="not-a-digest")
