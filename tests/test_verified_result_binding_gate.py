from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json

import pytest

from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier
from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
from omegaplus_engine.data.verified_result_binding_gate import (
    ProviderFixtureBindingRegistry, verify_prospective_result_binding,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
SECRET = b"test-only-secret-material-at-least-32-bytes"
BODY = b'{"fixture_id":"provider-fixture-1","status":"completed","score":{"home":2,"away":1}}'
PROVIDER = "provider-a"
FIXTURE = "provider-fixture-1"
CANONICAL = "canonical-match-9"


def signed_payload():
    timestamp = str(int(NOW.timestamp()))
    signature = hmac.new(SECRET, timestamp.encode() + b"." + BODY, hashlib.sha256).hexdigest()
    return HMACResultEvidenceVerifier({(PROVIDER, "key-1"): SECRET}).verify(
        source_id=PROVIDER, key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=BODY, now=NOW,
    )


def setup(tmp_path, *, binding_status="active", completed_at=NOW, provenance=None):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    ledger.append(
        provider_id=PROVIDER, provider_fixture_id=FIXTURE,
        canonical_fixture_id=CANONICAL,
        request_started_at_utc=completed_at - timedelta(seconds=2),
        response_received_at_utc=completed_at,
        ledger_append_started_at_utc=completed_at + timedelta(seconds=1),
        source_endpoint="https://provider.example/results", http_status=200,
        raw_payload=BODY, result_state="completed",
        provenance=provenance if provenance is not None else {
            "adapter": "fixture-test", "schema": "v1",
            "signature_key_id": signed_payload().key_id,
            "signature_timestamp": signed_payload().timestamp,
            "signature_sha256": signed_payload().signature_sha256,
        },
        collection_kind="prospective",
    )
    registry = ProviderFixtureBindingRegistry(tmp_path / "bindings.sqlite")
    registry.review(
        provider_id=PROVIDER, provider_fixture_id=FIXTURE,
        canonical_fixture_id=CANONICAL, status=binding_status,
        reviewed_by="reviewer-1", reviewed_at_utc=NOW,
    )
    return ledger, registry


def run(ledger, registry, **kwargs):
    return verify_prospective_result_binding(
        ledger=ledger, registry=registry, provider_id=PROVIDER,
        requested_provider_fixture_id=FIXTURE,
        returned_provider_fixture_id=kwargs.pop("returned_id", FIXTURE),
        verified_payload=kwargs.pop("payload", signed_payload()),
        cutoff_utc=kwargs.pop("cutoff", NOW + timedelta(minutes=1)),
    )


def test_verified_result_passes_binding_gate_but_never_claims_research_eligibility(tmp_path):
    ledger, registry = setup(tmp_path)
    decision = run(ledger, registry)
    assert decision.gate_passed
    assert decision.reason_code == "verified_result_bound_to_reviewed_fixture"
    assert decision.canonical_fixture_id == CANONICAL
    assert decision.research_eligible is False


def test_provider_fixture_identity_mismatch_fails_closed(tmp_path):
    ledger, registry = setup(tmp_path)
    assert run(ledger, registry, returned_id="other-fixture").reason_code == "provider_fixture_identity_mismatch"


def test_payload_embedded_fixture_identity_must_match_returned_identity(tmp_path):
    ledger, registry = setup(tmp_path)
    altered = b'{"fixture_id":"different-fixture","status":"completed","score":{"home":2,"away":1}}'
    timestamp = str(int(NOW.timestamp()))
    signature = hmac.new(SECRET, timestamp.encode() + b"." + altered, hashlib.sha256).hexdigest()
    payload = HMACResultEvidenceVerifier({(PROVIDER, "key-1"): SECRET}).verify(
        source_id=PROVIDER, key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=altered, now=NOW,
    )
    assert run(ledger, registry, payload=payload).reason_code == "payload_fixture_identity_mismatch"


def test_completed_poll_received_after_cutoff_fails_observation_gate(tmp_path):
    ledger, registry = setup(tmp_path)
    decision = run(ledger, registry, cutoff=NOW - timedelta(seconds=1))
    assert not decision.gate_passed
    assert decision.reason_code == "prospective_observation_cutoff_failed"


def test_missing_binding_fails_closed(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    registry = ProviderFixtureBindingRegistry(tmp_path / "bindings.sqlite")
    assert run(ledger, registry).reason_code == "canonical_binding_missing"


def test_inactive_binding_revision_fails_closed(tmp_path):
    ledger, registry = setup(tmp_path, binding_status="inactive")
    assert run(ledger, registry).reason_code == "canonical_binding_inactive"


def test_payload_not_verified_fails_closed(tmp_path):
    ledger, registry = setup(tmp_path)
    assert run(ledger, registry, payload=object()).reason_code == "result_signature_not_verified"


def test_ledger_payload_digest_and_bytes_must_match_verified_payload(tmp_path):
    ledger, registry = setup(tmp_path)
    altered = BODY + b" "
    timestamp = str(int(NOW.timestamp()))
    signature = hmac.new(SECRET, timestamp.encode() + b"." + altered, hashlib.sha256).hexdigest()
    payload = HMACResultEvidenceVerifier({(PROVIDER, "key-1"): SECRET}).verify(
        source_id=PROVIDER, key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=altered, now=NOW,
    )
    assert run(ledger, registry, payload=payload).reason_code == "prospective_payload_provenance_mismatch"


def test_binding_history_is_append_only_and_latest_revision_controls_activity(tmp_path):
    registry = ProviderFixtureBindingRegistry(tmp_path / "bindings.sqlite")
    first = registry.review(
        provider_id=PROVIDER, provider_fixture_id=FIXTURE,
        canonical_fixture_id=CANONICAL, status="active",
        reviewed_by="reviewer-1", reviewed_at_utc=NOW,
    )
    second = registry.review(
        provider_id=PROVIDER, provider_fixture_id=FIXTURE,
        canonical_fixture_id=CANONICAL, status="inactive",
        reviewed_by="reviewer-2", reviewed_at_utc=NOW + timedelta(seconds=1),
    )
    assert (first.revision, second.revision) == (1, 2)
    assert registry.get_current(PROVIDER, FIXTURE).status == "inactive"
    with registry._connect() as db:
        with pytest.raises(Exception):
            db.execute("UPDATE provider_fixture_bindings SET status='active' WHERE revision=1")



def test_binding_review_must_precede_or_equal_observed_result(tmp_path):
    ledger, registry = setup(tmp_path, completed_at=NOW)
    registry.review(
        provider_id=PROVIDER, provider_fixture_id=FIXTURE,
        canonical_fixture_id=CANONICAL, status="active",
        reviewed_by="reviewer-2", reviewed_at_utc=NOW + timedelta(seconds=1),
    )
    decision = run(ledger, registry, cutoff=NOW + timedelta(minutes=1))
    assert not decision.gate_passed
    assert decision.reason_code == "canonical_binding_review_postdates_observation"


def test_binding_review_at_observation_time_is_accepted(tmp_path):
    ledger, registry = setup(tmp_path, completed_at=NOW)
    decision = run(ledger, registry, cutoff=NOW + timedelta(minutes=1))
    assert decision.gate_passed
    assert decision.reason_code == "verified_result_bound_to_reviewed_fixture"


def test_binding_review_timestamp_must_be_timezone_aware(tmp_path):
    ledger, registry = setup(tmp_path)
    registry.review(
        provider_id=PROVIDER, provider_fixture_id=FIXTURE,
        canonical_fixture_id=CANONICAL, status="active",
        reviewed_by="reviewer-2",
        reviewed_at_utc=NOW + timedelta(seconds=2),
    )
    # Corrupt the append-only store through direct fixture setup to model legacy data.
    with registry._connect() as db:
        db.execute(
            "DROP TRIGGER provider_fixture_bindings_no_update"
        )
        db.execute(
            "UPDATE provider_fixture_bindings SET reviewed_at_utc=? WHERE revision=2",
            ("2026-12-25T12:00:02",),
        )
    decision = run(ledger, registry)
    assert not decision.gate_passed
    assert decision.reason_code == "canonical_binding_review_timestamp_invalid"


def test_provenance_must_belong_to_cutoff_eligible_observation(tmp_path):
    ledger, registry = setup(tmp_path)
    # Model a malformed legacy row: the append API itself correctly rejects
    # empty provenance, but persisted legacy/corrupt data must fail closed.
    with ledger._connect() as db:
        db.execute("DROP TRIGGER result_poll_no_update")
        db.execute(
            "UPDATE result_poll_attempts SET provenance_json='{}' "
            "WHERE provider_id=? AND provider_fixture_id=?",
            (PROVIDER, FIXTURE),
        )
    # A later observation of the same payload has provenance, but is outside
    # the decision cutoff and cannot repair the earlier record.
    ledger.append(
        provider_id=PROVIDER, provider_fixture_id=FIXTURE,
        canonical_fixture_id=CANONICAL,
        request_started_at_utc=NOW + timedelta(seconds=2),
        response_received_at_utc=NOW + timedelta(seconds=3),
        ledger_append_started_at_utc=NOW + timedelta(seconds=4),
        source_endpoint="https://provider.example/results", http_status=200,
        raw_payload=BODY, result_state="completed",
        provenance={"adapter": "fixture-test", "schema": "v1"},
        collection_kind="prospective",
    )
    decision = run(ledger, registry, cutoff=NOW + timedelta(seconds=1))
    assert not decision.gate_passed
    assert decision.reason_code == "verified_signature_provenance_mismatch"



def test_signed_result_state_must_match_successful_poll_state(tmp_path):
    ledger, registry = setup(tmp_path)
    altered = b'{"fixture_id":"provider-fixture-1","status":"corrected","score":{"home":2,"away":1}}'
    timestamp = str(int(NOW.timestamp()))
    signature = hmac.new(SECRET, timestamp.encode() + b"." + altered, hashlib.sha256).hexdigest()
    payload = HMACResultEvidenceVerifier({(PROVIDER, "key-1"): SECRET}).verify(
        source_id=PROVIDER, key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=altered, now=NOW,
    )
    with ledger._connect() as db:
        db.execute("DROP TRIGGER result_poll_no_update")
        db.execute(
            "UPDATE result_poll_attempts SET raw_payload=?, raw_payload_sha256=?, provenance_json=? "
            "WHERE provider_id=? AND provider_fixture_id=?",
            (
                altered, hashlib.sha256(altered).hexdigest(),
                json.dumps({
                    "adapter": "fixture-test", "schema": "v1",
                    "signature_key_id": payload.key_id,
                    "signature_timestamp": payload.timestamp,
                    "signature_sha256": payload.signature_sha256,
                }, sort_keys=True, separators=(",", ":")),
                PROVIDER, FIXTURE,
            ),
        )

    decision = run(ledger, registry, payload=payload)

    assert not decision.gate_passed
    assert decision.reason_code == "signed_payload_poll_state_mismatch"



def test_verified_payload_signature_must_be_bound_to_same_poll_provenance(tmp_path):
    ledger, registry = setup(tmp_path)
    altered = b'{"fixture_id":"provider-fixture-1","status":"completed","score":{"home":3,"away":1}}'
    timestamp = str(int(NOW.timestamp()))
    signature = hmac.new(SECRET, timestamp.encode() + b"." + altered, hashlib.sha256).hexdigest()
    payload = HMACResultEvidenceVerifier({(PROVIDER, "key-1"): SECRET}).verify(
        source_id=PROVIDER, key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=altered, now=NOW,
    )
    # The gate must reject a valid signature envelope that was not captured
    # alongside this exact poll response, even if provider identity matches.
    with ledger._connect() as db:
        db.execute("DROP TRIGGER result_poll_no_update")
        db.execute(
            "UPDATE result_poll_attempts SET raw_payload=?, raw_payload_sha256=? "
            "WHERE provider_id=? AND provider_fixture_id=?",
            (altered, hashlib.sha256(altered).hexdigest(), PROVIDER, FIXTURE),
        )

    decision = run(ledger, registry, payload=payload)

    assert not decision.gate_passed
    assert decision.reason_code == "verified_signature_provenance_mismatch"
