from datetime import datetime, timedelta, timezone
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.deployment_authorization import (
    ManagedDeploymentAuthorizationVerifier,
    encode_signed_deployment_authorization,
)
from omegaplus_engine.strategy.provider_signing_roots import (
    ProviderSigningRootManager, SigningRoot, SigningRootSnapshot,
)


NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def setup(tmp_path):
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    roots = ProviderSigningRootManager(
        SigningRootSnapshot("deployment-auth-store-v1", 1,
                            (SigningRoot("deployment-authority-1", public),)),
        database=str(tmp_path / "roots.sqlite"))
    verifier = ManagedDeploymentAuthorizationVerifier(
        signing_roots=roots, expected_store_id="deployment-auth-store-v1",
        replay_database=str(tmp_path / "replay.sqlite"))
    return private, roots, verifier


def payload(**changes):
    value = {
        "schema_version": 1, "authorization_id": "authorization-001",
        "market_id": "over_2_5", "artifact_digest": "a" * 64,
        "release_id": "release-203", "issued_at": NOW.isoformat(),
        "expires_at": (NOW + timedelta(minutes=5)).isoformat(),
        "nonce": "unique-nonce-001",
    }
    value.update(changes)
    return value


def sign(private, value):
    return encode_signed_deployment_authorization(
        value, key_id="deployment-authority-1", signer=private)


def verify(verifier, envelope, **changes):
    args = {
        "expected_market_id": "over_2_5",
        "expected_artifact_digest": "a" * 64,
        "expected_release_id": "release-203",
        "now": NOW,
    }
    args.update(changes)
    return verifier.verify_and_consume(envelope, **args)


def test_valid_authorization_is_exact_scope_bound_and_consumed_once(tmp_path):
    private, roots, verifier = setup(tmp_path)
    envelope = sign(private, payload())
    result = verify(verifier, envelope)
    assert result == {
        "authorization_id": "authorization-001",
        "market_id": "over_2_5",
        "artifact_digest": "a" * 64,
        "release_id": "release-203",
    }
    with pytest.raises(ValueError, match="replay"):
        verify(verifier, envelope)
    verifier.close()
    roots.close()


@pytest.mark.parametrize(
    ("binding", "value", "message"),
    [
        ("expected_market_id", "draw", "scope mismatch"),
        ("expected_artifact_digest", "b" * 64, "scope mismatch"),
        ("expected_release_id", "release-other", "scope mismatch"),
    ],
)
def test_authorization_cannot_be_reused_for_another_scope(tmp_path, binding, value, message):
    private, roots, verifier = setup(tmp_path)
    with pytest.raises(ValueError, match=message):
        verify(verifier, sign(private, payload()), **{binding: value})
    verifier.close()
    roots.close()


def test_expired_and_future_authorizations_are_rejected(tmp_path):
    private, roots, verifier = setup(tmp_path)
    expired = payload(
        issued_at=(NOW - timedelta(minutes=5)).isoformat(),
        expires_at=(NOW - timedelta(seconds=1)).isoformat())
    with pytest.raises(ValueError, match="expired or future"):
        verify(verifier, sign(private, expired))
    future = payload(issued_at=(NOW + timedelta(seconds=1)).isoformat(),
                     expires_at=(NOW + timedelta(minutes=2)).isoformat())
    with pytest.raises(ValueError, match="expired or future"):
        verify(verifier, sign(private, future))
    verifier.close()
    roots.close()


def test_authorization_validity_window_is_bounded(tmp_path):
    private, roots, verifier = setup(tmp_path)
    long_lived = payload(expires_at=(NOW + timedelta(minutes=16)).isoformat())
    with pytest.raises(ValueError, match="exceeds 15 minutes"):
        verify(verifier, sign(private, long_lived))
    verifier.close()
    roots.close()


def test_tampering_and_wrong_purpose_are_rejected(tmp_path):
    private, roots, verifier = setup(tmp_path)
    envelope = sign(private, payload())
    doc = json.loads(envelope)
    doc["purpose"] = "release_evidence"
    with pytest.raises(ValueError, match="purpose mismatch"):
        verify(verifier, json.dumps(doc).encode())
    doc = json.loads(envelope)
    doc["key_id"] = "unknown-key"
    with pytest.raises(ValueError, match="unknown or revoked"):
        verify(verifier, json.dumps(doc, sort_keys=True, separators=(",", ":")).encode())
    verifier.close()
    roots.close()


def test_replay_ledger_survives_verifier_restart(tmp_path):
    private, roots, verifier = setup(tmp_path)
    envelope = sign(private, payload())
    verify(verifier, envelope)
    verifier.close()
    reopened = ManagedDeploymentAuthorizationVerifier(
        signing_roots=roots, expected_store_id="deployment-auth-store-v1",
        replay_database=str(tmp_path / "replay.sqlite"))
    with pytest.raises(ValueError, match="replay"):
        verify(reopened, envelope)
    reopened.close()
    roots.close()


def test_authorization_trust_store_identity_is_pinned(tmp_path):
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    roots = ProviderSigningRootManager(
        SigningRootSnapshot("not-the-authorization-store", 1,
                            (SigningRoot("key", public),)),
        database=str(tmp_path / "other.sqlite"))
    with pytest.raises(ValueError, match="identity mismatch"):
        ManagedDeploymentAuthorizationVerifier(
            signing_roots=roots, expected_store_id="deployment-auth-store-v1",
            replay_database=str(tmp_path / "replay.sqlite"))
    roots.close()
