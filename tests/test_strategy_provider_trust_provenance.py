import base64
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.provider_trust_provenance import (
    SQLiteProviderTrustAudit, verify_signed_provider_trust_bundle,
)
from omegaplus_engine.strategy.provider_trust_store import (
    ProviderTrustStoreManager, parse_provider_trust_bundle,
)
from omegaplus_engine.strategy.provider_signing_roots import (
    ProviderSigningRootManager, SigningRootSnapshot, SigningRoot,
    encode_signing_root_bundle, signed_root_update,
)



def make_bundle():
    provider_private = Ed25519PrivateKey.generate()
    provider_public = provider_private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    payload = json.dumps({
        "schema_version": 1, "store_id": "roots", "version": 1,
        "keys": [{
            "key_id": "provider-key-1", "provider_id": "provider-a",
            "public_key_b64": base64.b64encode(provider_public).decode(),
            "revoked": False,
        }],
    }, sort_keys=True).encode()
    return payload


def signed_wrapper(payload, signer, key_id="root-1"):
    signature = signer.sign(b"OMEGAPLUS-PROVIDER-TRUST-BUNDLE-V1\\x00" + payload)
    return json.dumps({
        "schema_version": 1, "signing_key_id": key_id,
        "payload_b64": base64.b64encode(payload).decode(),
        "signature_b64": base64.b64encode(signature).decode(),
    }, sort_keys=True).encode()


def test_signed_trust_bundle_requires_known_ed25519_root():
    signer = Ed25519PrivateKey.generate()
    root_public = signer.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    payload = make_bundle()
    snapshot = verify_signed_provider_trust_bundle(
        signed_wrapper(payload, signer), trusted_signing_keys={"root-1": root_public})
    assert snapshot == parse_provider_trust_bundle(payload)
    with pytest.raises(ValueError, match="unknown"):
        verify_signed_provider_trust_bundle(
            signed_wrapper(payload, signer), trusted_signing_keys={})


def test_signed_trust_bundle_rejects_tampering_and_unknown_fields():
    signer = Ed25519PrivateKey.generate()
    root_public = signer.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    payload = make_bundle()
    wrapper = json.loads(signed_wrapper(payload, signer))
    wrapper["payload_b64"] = base64.b64encode(payload + b" ").decode()
    with pytest.raises(ValueError, match="signature"):
        verify_signed_provider_trust_bundle(
            json.dumps(wrapper).encode(), trusted_signing_keys={"root-1": root_public})
    malformed = json.loads(signed_wrapper(payload, signer))
    malformed["unexpected"] = True
    with pytest.raises(ValueError, match="fields"):
        verify_signed_provider_trust_bundle(
            json.dumps(malformed).encode(), trusted_signing_keys={"root-1": root_public})


def test_trust_audit_chain_is_append_only_and_verifiable(tmp_path):
    audit = SQLiteProviderTrustAudit(str(tmp_path / "trust-audit.sqlite"))
    first = audit.append(event_type="accepted", store_id="roots", version=1, payload=b"bundle-v1")
    second = audit.append(event_type="rejected", store_id="roots", version=2, payload=b"bad-bundle")
    assert first.sequence == 1
    assert second.previous_hash == first.event_hash
    assert audit.verify_chain()
    assert len(audit.events()) == 2
    with pytest.raises(Exception, match="append-only"):
        audit._db.execute("UPDATE provider_trust_audit SET version=99 WHERE sequence=1")
    with pytest.raises(Exception, match="append-only"):
        audit._db.execute("DELETE FROM provider_trust_audit WHERE sequence=1")
    audit.close()


def _manager_bundle(version, provider_public, revoked=False):
    return json.dumps({
        "schema_version": 1, "store_id": "roots", "version": version,
        "keys": [{
            "key_id": "provider-key-1", "provider_id": "provider-a",
            "public_key_b64": base64.b64encode(provider_public).decode(),
            "revoked": revoked,
        }],
    }, sort_keys=True).encode()


def test_signed_update_verifies_before_atomic_state_and_audit_commit(tmp_path):
    provider = Ed25519PrivateKey.generate()
    provider_public = provider.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    signer = Ed25519PrivateKey.generate()
    root_public = signer.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    initial = parse_provider_trust_bundle(_manager_bundle(1, provider_public))
    manager = ProviderTrustStoreManager(initial, database=str(tmp_path / "signed-update.sqlite"))

    payload = _manager_bundle(2, provider_public, revoked=True)
    raw = signed_wrapper(payload, signer)
    manager.replace_signed(
        raw, trusted_signing_keys={"root-1": root_public}, expected_store_id="roots")
    assert manager.snapshot().version == 2
    events = manager.audit_events()
    assert len(events) == 1 and events[0][1] == "accepted"
    assert events[0][4] == __import__("hashlib").sha256(raw).hexdigest()
    assert manager.audit_chain_valid()
    manager.close()


def test_invalid_signed_update_is_audited_without_changing_trust_state(tmp_path):
    provider = Ed25519PrivateKey.generate()
    provider_public = provider.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    signer = Ed25519PrivateKey.generate()
    root_public = signer.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    initial = parse_provider_trust_bundle(_manager_bundle(1, provider_public))
    manager = ProviderTrustStoreManager(initial, database=str(tmp_path / "rejected-update.sqlite"))
    payload = _manager_bundle(2, provider_public, revoked=True)
    wrapper = json.loads(signed_wrapper(payload, signer))
    wrapper["payload_b64"] = base64.b64encode(payload + b" ").decode()
    raw = json.dumps(wrapper).encode()

    with pytest.raises(ValueError, match="signature"):
        manager.replace_signed(
            raw, trusted_signing_keys={"root-1": root_public}, expected_store_id="roots")
    assert manager.snapshot().version == 1
    events = manager.audit_events()
    assert len(events) == 1 and events[0][1] == "rejected"
    assert events[0][3] == 1
    assert events[0][4] == __import__("hashlib").sha256(raw).hexdigest()
    assert manager.audit_chain_valid()
    manager.close()


def test_signed_update_rolls_back_state_when_audit_insert_fails(tmp_path):
    provider = Ed25519PrivateKey.generate()
    provider_public = provider.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    signer = Ed25519PrivateKey.generate()
    root_public = signer.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    initial = parse_provider_trust_bundle(_manager_bundle(1, provider_public))
    manager = ProviderTrustStoreManager(initial, database=str(tmp_path / "audit-failure.sqlite"))
    manager._db.execute("""
        CREATE TRIGGER fail_trust_audit_insert BEFORE INSERT ON provider_trust_audit
        BEGIN SELECT RAISE(ABORT, 'simulated audit outage'); END
    """)
    manager._db.commit()
    raw = signed_wrapper(_manager_bundle(2, provider_public, revoked=True), signer, key_id="root-current")

    with pytest.raises(Exception, match="simulated audit outage"):
        manager.replace_signed(
            raw, trusted_signing_keys={"root-1": root_public}, expected_store_id="roots")
    assert manager.snapshot().version == 1
    assert manager.audit_events() == ()
    manager.close()



def test_managed_signing_root_resolves_provider_trust_update_and_audits(tmp_path):
    provider = Ed25519PrivateKey.generate()
    provider_public = provider.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    signer = Ed25519PrivateKey.generate()
    root_public = signer.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    initial = parse_provider_trust_bundle(_manager_bundle(1, provider_public))
    trust = ProviderTrustStoreManager(initial, database=str(tmp_path / "trust.sqlite"))
    roots = ProviderSigningRootManager(
        SigningRootSnapshot("root-authority", 1, (
            SigningRoot("root-current", root_public, False, None, None),
        )), database=str(tmp_path / "signing-roots.sqlite"))

    raw = signed_wrapper(_manager_bundle(2, provider_public, revoked=True), signer, key_id="root-current")
    trust.replace_signed_managed(
        raw, signing_root_manager=roots, expected_store_id="roots",
        expected_signing_root_store_id="root-authority")
    assert trust.snapshot().version == 2
    assert trust.audit_events()[0][1] == "accepted"

    replacement = Ed25519PrivateKey.generate()
    replacement_public = replacement.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    next_roots = SigningRootSnapshot("root-authority", 2, (
        SigningRoot("root-current", root_public, True, None, None),
        SigningRoot("root-next", replacement_public, False, None, None),
    ))
    roots.replace_signed(signed_root_update(
        encode_signing_root_bundle(next_roots), signer, "root-current"))
    rejected = signed_wrapper(_manager_bundle(3, provider_public), signer, key_id="root-current")
    with pytest.raises(ValueError, match="unknown or revoked"):
        trust.replace_signed_managed(
            rejected, signing_root_manager=roots, expected_store_id="roots",
            expected_signing_root_store_id="root-authority")
    assert trust.snapshot().version == 2
    assert [event[1] for event in trust.audit_events()] == ["accepted", "rejected"]
    assert trust.audit_chain_valid()
    trust.close()
    roots.close()


def test_managed_signing_root_store_identity_is_pinned_and_rejection_audited(tmp_path):
    provider = Ed25519PrivateKey.generate()
    provider_public = provider.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    signer = Ed25519PrivateKey.generate()
    root_public = signer.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    initial = parse_provider_trust_bundle(_manager_bundle(1, provider_public))
    trust = ProviderTrustStoreManager(initial, database=str(tmp_path / "identity-trust.sqlite"))
    roots = ProviderSigningRootManager(
        SigningRootSnapshot("unexpected-root-authority", 1, (
            SigningRoot("root-current", root_public, False, None, None),
        )), database=str(tmp_path / "identity-roots.sqlite"))
    raw = signed_wrapper(_manager_bundle(2, provider_public), signer, key_id="root-current")

    with pytest.raises(ValueError, match="signing-root store identity mismatch"):
        trust.replace_signed_managed(
            raw, signing_root_manager=roots, expected_store_id="roots",
            expected_signing_root_store_id="root-authority")
    assert trust.snapshot().version == 1
    assert [event[1] for event in trust.audit_events()] == ["rejected"]
    trust.close()
    roots.close()
