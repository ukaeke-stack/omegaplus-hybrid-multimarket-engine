import base64
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.provider_trust_provenance import (
    SQLiteProviderTrustAudit, verify_signed_provider_trust_bundle,
)
from omegaplus_engine.strategy.provider_trust_store import parse_provider_trust_bundle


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
