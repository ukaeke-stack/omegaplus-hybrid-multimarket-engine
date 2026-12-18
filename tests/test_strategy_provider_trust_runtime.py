import base64
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.provider_signing_roots import SigningRoot, SigningRootSnapshot
from omegaplus_engine.strategy.provider_trust_runtime import ManagedProviderTrustRuntime
from omegaplus_engine.strategy.provider_trust_store import parse_provider_trust_bundle
from omegaplus_engine.strategy.provider_trust_provenance import _SIGNATURE_DOMAIN


def _public(private):
    return private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def _provider_snapshot(version, provider_public):
    raw = json.dumps({
        "schema_version": 1,
        "store_id": "provider-trust",
        "version": version,
        "keys": [{
            "key_id": "provider-key",
            "provider_id": "provider-a",
            "public_key_b64": base64.b64encode(provider_public).decode("ascii"),
            "revoked": version > 1,
        }],
    }, sort_keys=True).encode()
    return parse_provider_trust_bundle(raw)


def _signed_update(payload, signer, key_id="root-1"):
    wrapper = {
        "schema_version": 1,
        "signing_key_id": key_id,
        "payload_b64": base64.b64encode(payload).decode("ascii"),
        "signature_b64": base64.b64encode(signer.sign(_SIGNATURE_DOMAIN + payload)).decode("ascii"),
    }
    return json.dumps(wrapper, sort_keys=True).encode()


def _payload(version, provider_public):
    return json.dumps({
        "schema_version": 1,
        "store_id": "provider-trust",
        "version": version,
        "keys": [{
            "key_id": "provider-key",
            "provider_id": "provider-a",
            "public_key_b64": base64.b64encode(provider_public).decode("ascii"),
            "revoked": True,
        }],
    }, sort_keys=True).encode()


def _runtime(tmp_path, provider_public, root_public):
    return ManagedProviderTrustRuntime(
        provider_bootstrap=_provider_snapshot(1, provider_public),
        signing_root_bootstrap=SigningRootSnapshot(
            "root-authority", 1, (SigningRoot("root-1", root_public),)
        ),
        provider_database=str(tmp_path / "provider.sqlite"),
        signing_root_database=str(tmp_path / "roots.sqlite"),
        expected_provider_store_id="provider-trust",
        expected_signing_root_store_id="root-authority",
    )


def test_runtime_accepts_signed_update_through_pinned_managed_root(tmp_path):
    provider = Ed25519PrivateKey.generate()
    signer = Ed25519PrivateKey.generate()
    runtime = _runtime(tmp_path, _public(provider), _public(signer))

    runtime.apply_signed_update(_signed_update(_payload(2, _public(provider)), signer))

    assert runtime.provider_snapshot().version == 2
    assert runtime.audit_healthy()
    runtime.close()


def test_runtime_rejects_bad_signature_without_advancing_state(tmp_path):
    provider = Ed25519PrivateKey.generate()
    signer = Ed25519PrivateKey.generate()
    wrong_signer = Ed25519PrivateKey.generate()
    runtime = _runtime(tmp_path, _public(provider), _public(signer))

    with pytest.raises(ValueError):
        runtime.apply_signed_update(
            _signed_update(_payload(2, _public(provider)), wrong_signer)
        )

    assert runtime.provider_snapshot().version == 1
    assert runtime.audit_healthy()
    runtime.close()


def test_runtime_rejects_unpinned_bootstrap_identity(tmp_path):
    provider = Ed25519PrivateKey.generate()
    signer = Ed25519PrivateKey.generate()
    with pytest.raises(ValueError, match="provider bootstrap identity"):
        ManagedProviderTrustRuntime(
            provider_bootstrap=parse_provider_trust_bundle(json.dumps({
                "schema_version": 1, "store_id": "wrong-store", "version": 1,
                "keys": [{
                    "key_id": "provider-key", "provider_id": "provider-a",
                    "public_key_b64": base64.b64encode(_public(provider)).decode(),
                    "revoked": False,
                }],
            }).encode()),
            signing_root_bootstrap=SigningRootSnapshot(
                "root-authority", 1, (SigningRoot("root-1", _public(signer)),)
            ),
            provider_database=str(tmp_path / "provider.sqlite"),
            signing_root_database=str(tmp_path / "roots.sqlite"),
            expected_provider_store_id="provider-trust",
            expected_signing_root_store_id="root-authority",
        )


def test_runtime_requires_separate_durable_database_files(tmp_path):
    provider = Ed25519PrivateKey.generate()
    signer = Ed25519PrivateKey.generate()
    snapshot = _provider_snapshot(1, _public(provider))
    with pytest.raises(ValueError, match="durable SQLite"):
        ManagedProviderTrustRuntime(
            provider_bootstrap=snapshot,
            signing_root_bootstrap=SigningRootSnapshot(
                "root-authority", 1, (SigningRoot("root-1", _public(signer)),)
            ),
            provider_database=":memory:",
            signing_root_database=str(tmp_path / "roots.sqlite"),
            expected_provider_store_id="provider-trust",
            expected_signing_root_store_id="root-authority",
        )
