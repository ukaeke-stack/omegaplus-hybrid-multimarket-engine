import base64
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.data.provider_signatures import (
    TrustedSourceKey,
    manifest_signing_message,
    verify_provider_manifest_signature,
)


SIGNED_AT = "2026-12-14T08:00:00Z"


def _fixture():
    private_key = Ed25519PrivateKey.generate()
    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    manifest = {
        "manifest_version": 1,
        "source_id": "provider-a",
        "source_sha256": "a" * 64,
        "canonical_records_sha256": "b" * 64,
        "row_count": 15,
    }
    key = TrustedSourceKey(
        key_id="provider-a-2026",
        source_id="provider-a",
        public_key_base64=base64.b64encode(public_bytes).decode("ascii"),
        valid_from_utc="2026-01-01T00:00:00Z",
        valid_until_utc="2027-01-01T00:00:00Z",
    )
    message = manifest_signing_message(
        manifest, key_id=key.key_id, signed_at_utc=SIGNED_AT
    )
    envelope = {
        "algorithm": "Ed25519",
        "key_id": key.key_id,
        "signed_at_utc": SIGNED_AT,
        "signature_base64": base64.b64encode(private_key.sign(message)).decode("ascii"),
    }
    return manifest, key, envelope


def test_verifies_valid_provider_signature():
    manifest, key, envelope = _fixture()
    verify_provider_manifest_signature(manifest, envelope, {key.key_id: key})


def test_rejects_modified_manifest():
    manifest, key, envelope = _fixture()
    manifest["row_count"] = 16
    with pytest.raises(ValueError, match="signature verification failed"):
        verify_provider_manifest_signature(manifest, envelope, {key.key_id: key})


def test_rejects_unknown_and_revoked_keys():
    manifest, key, envelope = _fixture()
    with pytest.raises(ValueError, match="not trusted"):
        verify_provider_manifest_signature(manifest, envelope, {})
    revoked = TrustedSourceKey(
        key_id=key.key_id, source_id=key.source_id,
        public_key_base64=key.public_key_base64,
        valid_from_utc=key.valid_from_utc, valid_until_utc=key.valid_until_utc,
        revoked=True,
    )
    with pytest.raises(ValueError, match="revoked"):
        verify_provider_manifest_signature(manifest, envelope, {key.key_id: revoked})


def test_rejects_signature_from_wrong_source_key():
    manifest, key, envelope = _fixture()
    wrong_source = TrustedSourceKey(
        key_id=key.key_id, source_id="another-provider",
        public_key_base64=key.public_key_base64,
        valid_from_utc=key.valid_from_utc, valid_until_utc=key.valid_until_utc,
    )
    with pytest.raises(ValueError, match="source_id"):
        verify_provider_manifest_signature(manifest, envelope, {key.key_id: wrong_source})


def test_rejects_expired_or_not_yet_valid_key():
    manifest, key, envelope = _fixture()
    expired = TrustedSourceKey(
        key_id=key.key_id, source_id=key.source_id,
        public_key_base64=key.public_key_base64,
        valid_from_utc="2025-01-01T00:00:00Z",
        valid_until_utc="2026-01-01T00:00:00Z",
    )
    with pytest.raises(ValueError, match="validity window"):
        verify_provider_manifest_signature(manifest, envelope, {key.key_id: expired})
    future = TrustedSourceKey(
        key_id=key.key_id, source_id=key.source_id,
        public_key_base64=key.public_key_base64,
        valid_from_utc="2027-01-01T00:00:00Z",
    )
    with pytest.raises(ValueError, match="validity window"):
        verify_provider_manifest_signature(manifest, envelope, {key.key_id: future})


def test_rejects_bad_algorithm_and_malformed_signature():
    manifest, key, envelope = _fixture()
    wrong_algorithm = dict(envelope, algorithm="RSA")
    with pytest.raises(ValueError, match="unsupported"):
        verify_provider_manifest_signature(manifest, wrong_algorithm, {key.key_id: key})
    malformed = dict(envelope, signature_base64="not base64!")
    with pytest.raises(ValueError, match="base64"):
        verify_provider_manifest_signature(manifest, malformed, {key.key_id: key})


def test_rejects_naive_signature_timestamp():
    manifest, key, envelope = _fixture()
    envelope["signed_at_utc"] = "2026-12-14T08:00:00"
    with pytest.raises(ValueError, match="timezone"):
        verify_provider_manifest_signature(manifest, envelope, {key.key_id: key})


def test_supports_key_rotation_with_distinct_key_ids():
    manifest, key, envelope = _fixture()
    second_private = Ed25519PrivateKey.generate()
    second_public = second_private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    second = TrustedSourceKey(
        key_id="provider-a-2027", source_id="provider-a",
        public_key_base64=base64.b64encode(second_public).decode("ascii"),
        valid_from_utc="2027-01-01T00:00:00Z",
    )
    # Both keys can coexist in the trusted set during a planned rotation.
    verify_provider_manifest_signature(
        manifest, envelope, {key.key_id: key, second.key_id: second}
    )
