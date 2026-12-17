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


def test_durable_trust_store_version_and_revocation_survive_restart(tmp_path):
    _, public = keypair()
    path = str(tmp_path / "trust-state.sqlite")
    first_snapshot = parse_provider_trust_bundle(
        bundle(1, [("key-a", "provider-a", public, False)]))
    manager = ProviderTrustStoreManager(first_snapshot, database=path)
    revoked = parse_provider_trust_bundle(
        bundle(2, [("key-a", "provider-a", public, True)]))
    manager.replace(revoked)
    manager.close()

    with pytest.raises(ValueError, match="older than durable"):
        ProviderTrustStoreManager(first_snapshot, database=path)
    restarted = ProviderTrustStoreManager(revoked, database=path)
    assert restarted.snapshot().version == 2
    assert restarted.snapshot().keys[0].revoked is True
    restarted.close()


def test_two_managers_cannot_overwrite_newer_durable_trust_snapshot(tmp_path):
    _, public_a = keypair()
    _, public_b = keypair()
    path = str(tmp_path / "shared-trust.sqlite")
    initial = parse_provider_trust_bundle(
        bundle(1, [("key-a", "provider-a", public_a, False)]))
    manager_a = ProviderTrustStoreManager(initial, database=path)
    manager_b = ProviderTrustStoreManager(initial, database=path)

    update_a = parse_provider_trust_bundle(bundle(2, [
        ("key-a", "provider-a", public_a, True),
        ("key-b", "provider-a", public_b, False)]))
    update_b = parse_provider_trust_bundle(bundle(2, [
        ("key-a", "provider-a", public_a, False),
        ("key-c", "provider-a", public_b, False)]))
    manager_a.replace(update_a)
    with pytest.raises(ValueError, match="increase"):
        manager_b.replace(update_b)
    assert manager_b.snapshot().version == 2
    assert manager_b.snapshot().keys[0].revoked is True
    manager_a.close()
    manager_b.close()


def test_durable_trust_state_rejects_revocation_undo_after_new_manager(tmp_path):
    _, public = keypair()
    path = str(tmp_path / "trust-state.sqlite")
    initial = parse_provider_trust_bundle(
        bundle(1, [("key-a", "provider-a", public, False)]))
    first = ProviderTrustStoreManager(initial, database=path)
    revoked = parse_provider_trust_bundle(
        bundle(2, [("key-a", "provider-a", public, True)]))
    first.replace(revoked)
    first.close()

    restarted = ProviderTrustStoreManager(revoked, database=path)
    attempted_undo = parse_provider_trust_bundle(
        bundle(3, [("key-a", "provider-a", public, False)]))
    with pytest.raises(ValueError, match="re-enabled"):
        restarted.replace(attempted_undo)
    restarted.close()


def test_durable_trust_update_and_audit_commit_atomically(tmp_path):
    _, public = keypair()
    path = str(tmp_path / "atomic-trust-audit.sqlite")
    initial = parse_provider_trust_bundle(
        bundle(1, [("key-a", "provider-a", public, False)]))
    manager = ProviderTrustStoreManager(initial, database=path)

    accepted = parse_provider_trust_bundle(
        bundle(2, [("key-a", "provider-a", public, True)]))
    manager.replace(accepted)
    assert manager.snapshot().version == 2
    assert manager.audit_chain_valid()
    accepted_events = manager.audit_events()
    assert len(accepted_events) == 1
    assert accepted_events[0][1] == "accepted"
    assert accepted_events[0][3] == 2

    rejected = parse_provider_trust_bundle(
        bundle(3, [("key-a", "provider-a", public, False)]))
    with pytest.raises(ValueError, match="re-enabled"):
        manager.replace(rejected)
    assert manager.snapshot().version == 2
    assert manager.audit_chain_valid()
    events = manager.audit_events()
    assert len(events) == 2
    assert events[-1][1] == "rejected"
    assert events[-1][3] == 3
    manager.close()


def test_durable_trust_audit_chain_detects_tampered_row(tmp_path):
    _, public = keypair()
    path = str(tmp_path / "tamper-trust-audit.sqlite")
    initial = parse_provider_trust_bundle(
        bundle(1, [("key-a", "provider-a", public, False)]))
    manager = ProviderTrustStoreManager(initial, database=path)
    update = parse_provider_trust_bundle(
        bundle(2, [("key-a", "provider-a", public, True)]))
    manager.replace(update)
    assert manager.audit_chain_valid()
    manager._db.execute("DROP TRIGGER provider_trust_audit_no_update")
    manager._db.execute(
        "UPDATE provider_trust_audit SET payload_digest=? WHERE sequence=1",
        ("0" * 64,))
    manager._db.commit()
    assert manager.audit_chain_valid() is False
    manager.close()
