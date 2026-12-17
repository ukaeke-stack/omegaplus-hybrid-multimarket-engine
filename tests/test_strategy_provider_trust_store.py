import base64
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.provider_managed_authenticator import ManagedProviderResponseAuthenticator
from omegaplus_engine.strategy.provider_response_signature import canonical_provider_response
from omegaplus_engine.strategy.provider_response_trust import ProviderResponseEnvelope
from omegaplus_engine.strategy.provider_trust_store import (
    ProviderTrustStoreManager, load_provider_trust_bundle, parse_provider_trust_bundle,
)

NOW = datetime(2026, 12, 17, 20, 0, tzinfo=timezone.utc)


def keypair():
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    return private, public


def bundle(version, entries):
    return json.dumps({
        "schema_version": 1, "store_id": "omegaplus-provider-roots",
        "version": version, "keys": [
            {"key_id": key_id, "provider_id": provider, "public_key_b64": base64.b64encode(public).decode(),
             "revoked": revoked}
            for key_id, provider, public, revoked in entries
        ],
    }, sort_keys=True).encode()


def signed(private, key_id="key-a"):
    unsigned = ProviderResponseEnvelope(
        b'{"revision":"r1"}', b"placeholder", key_id, "req-1", "nonce-1",
        "over_2_5", "provider-a", NOW-timedelta(seconds=1), NOW+timedelta(seconds=30))
    return replace(unsigned, signature=private.sign(canonical_provider_response(unsigned)))


def test_strict_bundle_loads_public_key_only_and_source_adapter():
    _, public = keypair()
    raw = bundle(1, [("key-a", "provider-a", public, False)])

    class Source:
        def read_trust_bundle(self):
            return raw

    snapshot = load_provider_trust_bundle(Source())
    assert snapshot.store_id == "omegaplus-provider-roots"
    assert snapshot.version == 1
    assert snapshot.keys[0].public_key == public


@pytest.mark.parametrize("raw", [
    b"", b"not-json", b'{"schema_version":1}',
    json.dumps({"schema_version": 2, "store_id": "s", "version": 1, "keys": []}).encode(),
    json.dumps({"schema_version": 1, "store_id": "s", "version": True, "keys": []}).encode(),
])
def test_malformed_or_unsupported_bundles_fail_closed(raw):
    with pytest.raises(ValueError):
        parse_provider_trust_bundle(raw)


def test_rejects_duplicate_ids_bad_base64_and_wrong_key_length():
    _, public = keypair()
    with pytest.raises(ValueError, match="duplicate"):
        parse_provider_trust_bundle(bundle(1, [
            ("same", "provider-a", public, False), ("same", "provider-a", public, False)]))
    with pytest.raises(ValueError):
        parse_provider_trust_bundle(bundle(1, [("bad", "provider-a", b"short", False)]))


def test_managed_authenticator_observes_atomic_rotation_and_revocation():
    private_a, public_a = keypair()
    private_b, public_b = keypair()
    initial = parse_provider_trust_bundle(bundle(1, [
        ("key-a", "provider-a", public_a, False)]))
    manager = ProviderTrustStoreManager(initial)
    authenticator = ManagedProviderResponseAuthenticator(manager)
    envelope_a = signed(private_a)
    assert authenticator.verify(envelope_a, expected_provider_id="provider-a")

    rotated = parse_provider_trust_bundle(bundle(2, [
        ("key-a", "provider-a", public_a, True),
        ("key-b", "provider-a", public_b, False)]))
    manager.replace(rotated)
    assert not authenticator.verify(envelope_a, expected_provider_id="provider-a")
    assert authenticator.verify(signed(private_b, key_id="key-b"),
                                expected_provider_id="provider-a")


def test_rotation_rejects_version_rollback_store_rebinding_and_revocation_undo():
    _, public = keypair()
    first = parse_provider_trust_bundle(bundle(1, [("key-a", "provider-a", public, False)]))
    manager = ProviderTrustStoreManager(first)
    with pytest.raises(ValueError, match="increase"):
        manager.replace(first)
    revoked = parse_provider_trust_bundle(bundle(2, [("key-a", "provider-a", public, True)]))
    manager.replace(revoked)
    unrevoked = parse_provider_trust_bundle(bundle(3, [("key-a", "provider-a", public, False)]))
    with pytest.raises(ValueError, match="re-enabled"):
        manager.replace(unrevoked)
    wrong_store = replace(unrevoked, store_id="other")
    with pytest.raises(ValueError, match="identity"):
        manager.replace(wrong_store)


def test_key_cannot_be_rebound_to_another_provider():
    _, public = keypair()
    first = parse_provider_trust_bundle(bundle(1, [("key-a", "provider-a", public, False)]))
    manager = ProviderTrustStoreManager(first)
    rebound = parse_provider_trust_bundle(bundle(2, [("key-a", "provider-b", public, False)]))
    with pytest.raises(ValueError, match="rebound"):
        manager.replace(rebound)
