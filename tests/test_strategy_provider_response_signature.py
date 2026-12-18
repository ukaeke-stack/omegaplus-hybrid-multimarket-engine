from dataclasses import replace
from datetime import datetime, timedelta, timezone
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from omegaplus_engine.strategy.provider_response_trust import ProviderResponseEnvelope
from omegaplus_engine.strategy.provider_response_signature import (
    Ed25519ProviderResponseAuthenticator, TrustedProviderKey, canonical_provider_response)

NOW = datetime(2026, 12, 17, 20, 0, tzinfo=timezone.utc)

def keypair():
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    return private, public

def signed(private, **changes):
    envelope = ProviderResponseEnvelope(
        response_body=b'{"release":"r1"}', signature=b"placeholder",
        key_id="key-a", request_id="req-1", nonce="nonce-1",
        market_id="over_2_5", provider_id="provider-a",
        issued_at=NOW-timedelta(seconds=1), expires_at=NOW+timedelta(seconds=30))
    envelope = replace(envelope, **changes)
    return replace(envelope, signature=private.sign(canonical_provider_response(envelope)))

def verifier(public, revoked=False, provider="provider-a"):
    return Ed25519ProviderResponseAuthenticator([
        TrustedProviderKey("key-a", provider, public, revoked)])

def test_valid_signature():
    private, public = keypair()
    assert verifier(public).verify(signed(private), expected_provider_id="provider-a")

@pytest.mark.parametrize("field,value", [
    ("response_body", b"tampered"), ("request_id", "other"), ("nonce", "other"),
    ("market_id", "draw"), ("provider_id", "provider-b"),
    ("key_id", "unknown"), ("expires_at", NOW+timedelta(minutes=1))])
def test_tampering_is_rejected(field, value):
    private, public = keypair()
    assert not verifier(public).verify(
        replace(signed(private), **{field:value}), expected_provider_id="provider-a")

def test_wrong_unknown_and_revoked_keys_rejected():
    private, public = keypair()
    _, other = keypair()
    envelope = signed(private)
    assert not verifier(other).verify(envelope, expected_provider_id="provider-a")
    assert not verifier(public, revoked=True).verify(envelope, expected_provider_id="provider-a")
    assert not Ed25519ProviderResponseAuthenticator([]).verify(
        envelope, expected_provider_id="provider-a")

def test_provider_identity_must_match_key_allowlist():
    private, public = keypair()
    assert not verifier(public, provider="provider-b").verify(
        signed(private), expected_provider_id="provider-a")

def test_invalid_key_configuration_and_naive_timestamp_rejected():
    private, public = keypair()
    envelope = signed(private)
    naive = replace(envelope, issued_at=datetime(2026, 12, 17, 19, 59))
    assert not verifier(public).verify(naive, expected_provider_id="provider-a")
    with pytest.raises(ValueError):
        Ed25519ProviderResponseAuthenticator([
            TrustedProviderKey("dup","provider-a",public),
            TrustedProviderKey("dup","provider-a",public)])
    with pytest.raises(ValueError):
        Ed25519ProviderResponseAuthenticator([TrustedProviderKey("bad","provider-a",b"x")])

def test_algorithm_is_pinned_in_canonical_signed_representation():
    private, public = keypair()
    assert b'"algorithm":"Ed25519"' in canonical_provider_response(signed(private))
    assert verifier(public).verify(signed(private), expected_provider_id="provider-a")


def test_real_verifier_integrates_with_trust_boundary_and_replay_store():
    from omegaplus_engine.strategy.provider_replay_protection import ReplayProtectionStore
    from omegaplus_engine.strategy.provider_response_trust import ProviderResponseTrustBoundary

    private, public = keypair()
    envelope = signed(private)
    boundary = ProviderResponseTrustBoundary(
        authenticator=verifier(public), replay_store=ReplayProtectionStore())
    expected = {
        "expected_request_id": "req-1", "expected_nonce": "nonce-1",
        "expected_market_id": "over_2_5", "expected_provider_id": "provider-a",
        "now": NOW,
    }
    assert boundary.accept(envelope, **expected) is True
    assert boundary.accept(envelope, **expected) is False
