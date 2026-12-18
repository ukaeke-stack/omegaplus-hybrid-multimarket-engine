import base64
import json
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.provider_response_signature import canonical_provider_response
from omegaplus_engine.strategy.provider_response_trust import ProviderResponseEnvelope
from omegaplus_engine.strategy.provider_replay_protection import ReplayProtectionStore
from omegaplus_engine.strategy.provider_signing_roots import SigningRoot, SigningRootSnapshot
from omegaplus_engine.strategy.provider_trust_runtime import ManagedProviderTrustRuntime
from omegaplus_engine.strategy.provider_trust_service import ManagedProviderTrustService
from omegaplus_engine.strategy.provider_trust_store import parse_provider_trust_bundle


def _public(key):
    return key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def _service(tmp_path):
    provider_key = Ed25519PrivateKey.generate()
    root_key = Ed25519PrivateKey.generate()
    provider_raw = json.dumps({
        "schema_version": 1, "store_id": "provider-trust", "version": 1,
        "keys": [{
            "key_id": "provider-key", "provider_id": "provider-a",
            "public_key_b64": base64.b64encode(_public(provider_key)).decode(),
            "revoked": False,
        }],
    }, sort_keys=True).encode()
    runtime = ManagedProviderTrustRuntime(
        provider_bootstrap=parse_provider_trust_bundle(provider_raw),
        signing_root_bootstrap=SigningRootSnapshot(
            "root-authority", 1, (SigningRoot("root-1", _public(root_key)),)
        ),
        provider_database=str(tmp_path / "provider.sqlite"),
        signing_root_database=str(tmp_path / "roots.sqlite"),
        expected_provider_store_id="provider-trust",
        expected_signing_root_store_id="root-authority",
    )
    replay = ReplayProtectionStore(str(tmp_path / "replay.sqlite"))
    return ManagedProviderTrustService(runtime, replay), provider_key


def _signed_envelope(key, *, request_id="request-1", nonce="nonce-1",
                     market_id="over_2_5", provider_id="provider-a"):
    now = datetime.now(timezone.utc)
    unsigned = ProviderResponseEnvelope(
        response_body=b'{"status":"ok"}', signature=b"pending",
        key_id="provider-key", request_id=request_id, nonce=nonce,
        market_id=market_id, provider_id=provider_id,
        issued_at=now, expires_at=now + timedelta(minutes=2),
    )
    return ProviderResponseEnvelope(
        response_body=unsigned.response_body,
        signature=key.sign(canonical_provider_response(unsigned)),
        key_id=unsigned.key_id, request_id=unsigned.request_id,
        nonce=unsigned.nonce, market_id=unsigned.market_id,
        provider_id=unsigned.provider_id, issued_at=unsigned.issued_at,
        expires_at=unsigned.expires_at,
    )


def test_service_verifies_and_consumes_provider_response_once(tmp_path):
    service, key = _service(tmp_path)
    signed = _signed_envelope(key)
    context = {
        "expected_request_id": "request-1", "expected_nonce": "nonce-1",
        "expected_market_id": "over_2_5", "expected_provider_id": "provider-a",
    }

    assert service.verify_provider_response(signed, **context) is True
    assert service.verify_provider_response(signed, **context) is False
    assert service.audit_healthy() is True
    service.close()


def test_service_rejects_wrong_request_context_without_consuming(tmp_path):
    service, key = _service(tmp_path)
    signed = _signed_envelope(key)

    assert service.verify_provider_response(
        signed, expected_request_id="other-request", expected_nonce="nonce-1",
        expected_market_id="over_2_5", expected_provider_id="provider-a",
    ) is False
    assert service.verify_provider_response(
        signed, expected_request_id="request-1", expected_nonce="nonce-1",
        expected_market_id="over_2_5", expected_provider_id="provider-a",
    ) is True
    service.close()


def test_service_fails_closed_after_close(tmp_path):
    service, key = _service(tmp_path)
    signed = _signed_envelope(key)
    service.close()

    assert service.audit_healthy() is False
    assert service.verify_provider_response(
        signed, expected_request_id="request-1", expected_nonce="nonce-1",
        expected_market_id="over_2_5", expected_provider_id="provider-a",
    ) is False
