import base64
import json
from datetime import datetime, timezone
import hashlib

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.provider_signing_roots import (
    ProviderSigningRootManager, SigningRoot, SigningRootSnapshot,
)
from omegaplus_engine.strategy.trust_bootstrap import (
    encode_trust_bootstrap, open_bootstrapped_signing_roots,
    verify_trust_bootstrap,
)


def keypair():
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    return private, public


def snapshot(store_id="deployment-auth-roots-v1", version=1):
    _, root_public = keypair()
    return SigningRootSnapshot(
        store_id, version, (SigningRoot("deployment-policy-root-1", root_public),))


def bootstrap(private, public, roots, purpose="deployment_authorization"):
    return encode_trust_bootstrap(
        roots, purpose=purpose, signer=private, signer_public_key=public)


def pin(public):
    return hashlib.sha256(public).hexdigest()


def test_valid_offline_pinned_bootstrap_opens_expected_purpose_store(tmp_path):
    private, public = keypair()
    roots = snapshot()
    raw = bootstrap(private, public, roots)
    manager = open_bootstrapped_signing_roots(
        raw, expected_purpose="deployment_authorization",
        expected_store_id=roots.store_id, pinned_bootstrap_key_sha256=pin(public),
        database=str(tmp_path / "deployment-auth.sqlite"))
    assert manager.snapshot() == roots
    manager.close()


@pytest.mark.parametrize(
    ("purpose", "store_id", "fingerprint", "message"),
    [
        ("release_evidence", "deployment-auth-roots-v1", None, "purpose mismatch"),
        ("deployment_authorization", "other-store", None, "store identity mismatch"),
        ("deployment_authorization", "deployment-auth-roots-v1", "0" * 64,
         "fingerprint mismatch"),
    ],
)
def test_bootstrap_rejects_wrong_purpose_store_or_pinned_signer(
    tmp_path, purpose, store_id, fingerprint, message
):
    private, public = keypair()
    roots = snapshot()
    raw = bootstrap(private, public, roots)
    with pytest.raises(ValueError, match=message):
        verify_trust_bootstrap(
            raw, expected_purpose=purpose, expected_store_id=store_id,
            pinned_bootstrap_key_sha256=fingerprint or pin(public))


def test_bootstrap_rejects_tampering_and_noncanonical_envelope():
    private, public = keypair()
    roots = snapshot()
    raw = bootstrap(private, public, roots)
    doc = json.loads(raw)
    doc["purpose"] = "release_evidence"
    tampered = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(ValueError, match="purpose mismatch"):
        verify_trust_bootstrap(
            tampered, expected_purpose="deployment_authorization",
            expected_store_id=roots.store_id, pinned_bootstrap_key_sha256=pin(public))

    noncanonical = json.dumps(json.loads(raw), indent=2).encode()
    with pytest.raises(ValueError, match="not canonical"):
        verify_trust_bootstrap(
            noncanonical, expected_purpose="deployment_authorization",
            expected_store_id=roots.store_id, pinned_bootstrap_key_sha256=pin(public))


def test_bootstrap_signature_and_root_payload_are_verified():
    private, public = keypair()
    roots = snapshot()
    raw = bootstrap(private, public, roots)
    doc = json.loads(raw)
    signature = base64.b64decode(doc["signature_b64"])
    doc["signature_b64"] = base64.b64encode(bytes([signature[0] ^ 1]) + signature[1:]).decode()
    tampered = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(ValueError, match="signature rejected"):
        verify_trust_bootstrap(
            tampered, expected_purpose="deployment_authorization",
            expected_store_id=roots.store_id, pinned_bootstrap_key_sha256=pin(public))


def test_release_evidence_and_deployment_authorization_bootstrap_are_domain_separated():
    private, public = keypair()
    roots = snapshot()
    raw = bootstrap(private, public, roots, purpose="release_evidence")
    with pytest.raises(ValueError, match="purpose mismatch"):
        verify_trust_bootstrap(
            raw, expected_purpose="deployment_authorization",
            expected_store_id=roots.store_id, pinned_bootstrap_key_sha256=pin(public))


def test_bootstrap_requires_out_of_band_fingerprint_and_expected_store():
    private, public = keypair()
    roots = snapshot()
    raw = bootstrap(private, public, roots)
    with pytest.raises(ValueError, match="fingerprint"):
        verify_trust_bootstrap(
            raw, expected_purpose="deployment_authorization",
            expected_store_id=roots.store_id, pinned_bootstrap_key_sha256="not-a-fingerprint")


def test_bootstrapped_manager_persists_and_reopens_same_trust_store(tmp_path):
    private, public = keypair()
    roots = snapshot()
    raw = bootstrap(private, public, roots)
    db = str(tmp_path / "durable.sqlite")
    manager = open_bootstrapped_signing_roots(
        raw, expected_purpose="deployment_authorization",
        expected_store_id=roots.store_id, pinned_bootstrap_key_sha256=pin(public), database=db)
    manager.close()
    reopened = open_bootstrapped_signing_roots(
        raw, expected_purpose="deployment_authorization",
        expected_store_id=roots.store_id, pinned_bootstrap_key_sha256=pin(public), database=db)
    assert reopened.snapshot().store_id == roots.store_id
    reopened.close()
