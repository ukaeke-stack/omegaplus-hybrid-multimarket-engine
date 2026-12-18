import base64
import json
from datetime import timedelta, timezone, datetime

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.provider_challenge_registry import SQLiteProviderChallengeRegistry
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


def _service(tmp_path, challenge_registry=None):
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
    registry = challenge_registry or SQLiteProviderChallengeRegistry(str(tmp_path / "challenges.sqlite"))
    service = ManagedProviderTrustService(runtime, replay, registry)
    return service, provider_key, registry


def _signed_envelope(key, challenge):
    unsigned = ProviderResponseEnvelope(
        response_body=b'{"status":"ok"}', signature=b"pending",
        key_id="provider-key", request_id=challenge.request_id,
        nonce=challenge.nonce, market_id=challenge.market_id,
        provider_id=challenge.provider_id,
        issued_at=challenge.issued_at, expires_at=challenge.expires_at,
    )
    return ProviderResponseEnvelope(
        response_body=unsigned.response_body,
        signature=key.sign(canonical_provider_response(unsigned)),
        key_id=unsigned.key_id, request_id=unsigned.request_id,
        nonce=unsigned.nonce, market_id=unsigned.market_id,
        provider_id=unsigned.provider_id, issued_at=unsigned.issued_at,
        expires_at=unsigned.expires_at,
    )


def test_service_verifies_and_consumes_persisted_provider_challenge_once(tmp_path):
    service, key, registry = _service(tmp_path)
    challenge = registry.issue(market_id="over_2_5", provider_id="provider-a")
    signed = _signed_envelope(key, challenge)
    context = {
        "expected_request_id": challenge.request_id, "expected_nonce": challenge.nonce,
        "expected_market_id": challenge.market_id, "expected_provider_id": challenge.provider_id,
    }

    assert service.verify_provider_response(signed, **context) is True
    assert service.verify_provider_response(signed, **context) is False
    assert service.audit_healthy() is True
    service.close()


def test_service_rejects_fabricated_context_without_consuming_real_challenge(tmp_path):
    service, key, registry = _service(tmp_path)
    challenge = registry.issue(market_id="over_2_5", provider_id="provider-a")
    signed = _signed_envelope(key, challenge)

    assert service.verify_provider_response(
        signed, expected_request_id="fabricated-request", expected_nonce=challenge.nonce,
        expected_market_id="over_2_5", expected_provider_id="provider-a",
    ) is False
    context = {
        "expected_request_id": challenge.request_id, "expected_nonce": challenge.nonce,
        "expected_market_id": challenge.market_id, "expected_provider_id": challenge.provider_id,
    }
    assert service.verify_provider_response(signed, **context) is True
    service.close()


def test_service_rejects_response_with_provider_selected_lifetime(tmp_path):
    service, key, registry = _service(tmp_path)
    challenge = registry.issue(market_id="over_2_5", provider_id="provider-a")
    unsigned = ProviderResponseEnvelope(
        response_body=b'{"status":"ok"}', signature=b"pending",
        key_id="provider-key", request_id=challenge.request_id, nonce=challenge.nonce,
        market_id=challenge.market_id, provider_id=challenge.provider_id,
        issued_at=challenge.issued_at, expires_at=challenge.expires_at + timedelta(seconds=20),
    )
    signed = ProviderResponseEnvelope(
        response_body=unsigned.response_body,
        signature=key.sign(canonical_provider_response(unsigned)),
        key_id=unsigned.key_id, request_id=unsigned.request_id, nonce=unsigned.nonce,
        market_id=unsigned.market_id, provider_id=unsigned.provider_id,
        issued_at=unsigned.issued_at, expires_at=unsigned.expires_at,
    )
    assert service.verify_provider_response(
        signed, expected_request_id=challenge.request_id, expected_nonce=challenge.nonce,
        expected_market_id=challenge.market_id, expected_provider_id=challenge.provider_id,
    ) is False
    service.close()


def test_service_requires_durable_challenge_registry(tmp_path):
    provider_key = Ed25519PrivateKey.generate()
    root_key = Ed25519PrivateKey.generate()
    provider_raw = json.dumps({
        "schema_version": 1, "store_id": "provider-trust", "version": 1, "keys": [{
            "key_id": "provider-key", "provider_id": "provider-a",
            "public_key_b64": base64.b64encode(_public(provider_key)).decode(), "revoked": False,
        }],
    }, sort_keys=True).encode()
    runtime = ManagedProviderTrustRuntime(
        provider_bootstrap=parse_provider_trust_bundle(provider_raw),
        signing_root_bootstrap=SigningRootSnapshot("root-authority", 1, (SigningRoot("root-1", _public(root_key)),)),
        provider_database=str(tmp_path / "provider.sqlite"),
        signing_root_database=str(tmp_path / "roots.sqlite"),
        expected_provider_store_id="provider-trust",
        expected_signing_root_store_id="root-authority",
    )
    replay = ReplayProtectionStore(str(tmp_path / "replay.sqlite"))
    registry = SQLiteProviderChallengeRegistry()
    try:
        try:
            ManagedProviderTrustService(runtime, replay, registry)
        except ValueError as exc:
            assert "durable" in str(exc)
        else:
            raise AssertionError("in-memory challenge registry must be rejected")
    finally:
        registry.close()
        replay.close()
        runtime.close()


def test_service_fails_closed_after_close(tmp_path):
    service, key, registry = _service(tmp_path)
    challenge = registry.issue(market_id="over_2_5", provider_id="provider-a")
    signed = _signed_envelope(key, challenge)
    service.close()

    assert service.audit_healthy() is False
    assert service.verify_provider_response(
        signed, expected_request_id=challenge.request_id, expected_nonce=challenge.nonce,
        expected_market_id=challenge.market_id, expected_provider_id=challenge.provider_id,
    ) is False


def test_authenticated_challenge_consumption_survives_service_restart(tmp_path):
    service, key, registry = _service(tmp_path)
    challenge = registry.issue(market_id="draw", provider_id="provider-a")
    signed = _signed_envelope(key, challenge)
    context = {
        "expected_request_id": challenge.request_id, "expected_nonce": challenge.nonce,
        "expected_market_id": challenge.market_id, "expected_provider_id": challenge.provider_id,
    }
    assert service.verify_provider_response(signed, **context) is True
    service.close()

    reopened_registry = SQLiteProviderChallengeRegistry(str(tmp_path / "challenges.sqlite"))
    restarted, _, _ = _service(tmp_path, challenge_registry=reopened_registry)
    assert restarted.verify_provider_response(signed, **context) is False
    restarted.close()
