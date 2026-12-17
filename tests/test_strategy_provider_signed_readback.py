import base64
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from omegaplus_engine.strategy.provider_replay_protection import ReplayProtectionStore
from omegaplus_engine.strategy.provider_response_signature import (
    Ed25519ProviderResponseAuthenticator, TrustedProviderKey, canonical_provider_response)
from omegaplus_engine.strategy.provider_response_trust import ProviderResponseEnvelope
from omegaplus_engine.strategy.provider_signed_readback import Ed25519ProviderReadbackVerifier

def setup_verifier(private, expected=("request-1", "nonce-1")):
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    return Ed25519ProviderReadbackVerifier(
        authenticator=Ed25519ProviderResponseAuthenticator([
            TrustedProviderKey("key-1", "provider-a", public)]),
        replay_store=ReplayProtectionStore(), provider_id="provider-a",
        challenge_lookup=lambda market, request_id: expected)

def make_readback(private, request_id="request-1", nonce="nonce-1"):
    now = datetime.now(timezone.utc)
    claims = {"market_id":"over_2_5", "release_id":"release-2",
        "artifact_digest":"a"*64, "observed_at":now.isoformat(),
        "authenticated":True, "consistency":"strong", "revision":"provider-r2"}
    body = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("ascii")
    unsigned = ProviderResponseEnvelope(body, b"pending", "key-1", request_id, nonce,
        "over_2_5", "provider-a", now-timedelta(seconds=1), now+timedelta(seconds=40))
    signed = replace(unsigned, signature=private.sign(canonical_provider_response(unsigned)))
    claims["signed_envelope"] = {
        "response_body_b64":base64.b64encode(body).decode("ascii"),
        "signature_b64":base64.b64encode(signed.signature).decode("ascii"),
        "key_id":signed.key_id, "request_id":request_id, "nonce":nonce,
        "market_id":signed.market_id, "provider_id":signed.provider_id,
        "issued_at":signed.issued_at.isoformat(), "expires_at":signed.expires_at.isoformat()}
    return claims

def test_signed_provider_readback_is_verified_and_replay_is_rejected():
    private = Ed25519PrivateKey.generate()
    verifier = setup_verifier(private)
    response = make_readback(private)
    assert verifier.verify(response, expected_market_id="over_2_5") is True
    assert verifier.verify(response, expected_market_id="over_2_5") is False

def test_readback_requires_registered_request_context_and_market_binding():
    private = Ed25519PrivateKey.generate()
    response = make_readback(private)
    wrong_challenge = setup_verifier(private, expected=("different", "nonce-1"))
    assert wrong_challenge.verify(response, expected_market_id="over_2_5") is False
    verifier = setup_verifier(private)
    assert verifier.verify(response, expected_market_id="draw") is False

def test_signed_claims_cannot_be_changed_outside_the_signature():
    private = Ed25519PrivateKey.generate()
    response = make_readback(private)
    response["artifact_digest"] = "b"*64
    assert setup_verifier(private).verify(response, expected_market_id="over_2_5") is False

def test_invalid_signature_and_malformed_envelope_fail_closed():
    private = Ed25519PrivateKey.generate()
    response = make_readback(private)
    response["signed_envelope"]["signature_b64"] = base64.b64encode(b"invalid").decode("ascii")
    assert setup_verifier(private).verify(response, expected_market_id="over_2_5") is False
    assert setup_verifier(private).verify({"market_id":"over_2_5"}, expected_market_id="over_2_5") is False
