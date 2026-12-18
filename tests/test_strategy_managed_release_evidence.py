import base64
import json
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.managed_release_evidence import ManagedReleaseEvidenceVerifier
from omegaplus_engine.strategy.provider_signing_roots import (
    ProviderSigningRootManager, SigningRoot, SigningRootSnapshot,
    encode_signing_root_bundle, signed_root_update,
)
from omegaplus_engine.strategy.release_evidence import _DOMAIN

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def setup_manager(tmp_path):
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    manager = ProviderSigningRootManager(
        SigningRootSnapshot("release-evidence-authority", 1,
                            (SigningRoot("release-key", public),)),
        database=str(tmp_path / "release-roots.sqlite3"),
    )
    return private, manager


def envelope(private, **changes):
    payload = {
        "schema_version": 1, "market_id": "over_2_5",
        "artifact_digest": "a" * 64, "generated_at": "2026-12-18T11:59:00Z",
        "evidence": {"chronological_holdout": True},
        "holdout_samples": 600, "brier_score": 0.18,
        "calibration_error": 0.03, "live_error_rate": 0.01,
    }
    payload.update(changes)
    raw_payload = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    wrapper = {
        "schema_version": 1, "key_id": "release-key",
        "payload_b64": base64.b64encode(raw_payload).decode(),
        "signature_b64": base64.b64encode(private.sign(_DOMAIN + raw_payload)).decode(),
    }
    return json.dumps(wrapper, sort_keys=True).encode()


def test_managed_verifier_resolves_active_root_and_binds_market_artifact(tmp_path):
    private, manager = setup_manager(tmp_path)
    try:
        verifier = ManagedReleaseEvidenceVerifier(
            signing_roots=manager, expected_store_id="release-evidence-authority"
        )
        result = verifier.verify(
            envelope(private), expected_market_id="over_2_5",
            expected_artifact_digest="a" * 64, now=NOW,
        )
        assert result.market_id == "over_2_5"
    finally:
        manager.close()


def test_store_identity_and_purpose_are_mandatory(tmp_path):
    _, manager = setup_manager(tmp_path)
    try:
        with pytest.raises(ValueError, match="identity mismatch"):
            ManagedReleaseEvidenceVerifier(signing_roots=manager, expected_store_id="provider-roots")
        verifier = ManagedReleaseEvidenceVerifier(
            signing_roots=manager, expected_store_id="release-evidence-authority"
        )
        with pytest.raises(ValueError, match="purpose mismatch"):
            verifier.verify(b"{}", expected_market_id="over_2_5",
                            expected_artifact_digest="a" * 64, purpose="provider_response")
    finally:
        manager.close()


def test_expired_signing_root_is_rejected_before_signature_acceptance(tmp_path):
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    manager = ProviderSigningRootManager(
        SigningRootSnapshot("release-evidence-authority", 1,
                            (SigningRoot("release-key", public, not_after="2026-12-18T11:00:00Z"),)),
        database=str(tmp_path / "expired-roots.sqlite3"),
    )
    try:
        verifier = ManagedReleaseEvidenceVerifier(
            signing_roots=manager, expected_store_id="release-evidence-authority"
        )
        with pytest.raises(ValueError, match="expired"):
            verifier.verify(envelope(private), expected_market_id="over_2_5",
                            expected_artifact_digest="a" * 64, now=NOW)
    finally:
        manager.close()



def test_revoked_release_signing_root_is_rejected_after_managed_rotation(tmp_path):
    release_private = Ed25519PrivateKey.generate()
    release_public = release_private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    admin_private = Ed25519PrivateKey.generate()
    admin_public = admin_private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    manager = ProviderSigningRootManager(
        SigningRootSnapshot(
            "release-evidence-authority", 1,
            (SigningRoot("release-key", release_public),
             SigningRoot("admin-key", admin_public)),
        ),
        database=str(tmp_path / "revoked-release-roots.sqlite3"),
    )
    try:
        verifier = ManagedReleaseEvidenceVerifier(
            signing_roots=manager, expected_store_id="release-evidence-authority"
        )
        rotated = SigningRootSnapshot(
            "release-evidence-authority", 2,
            (SigningRoot("release-key", release_public, revoked=True),
             SigningRoot("admin-key", admin_public)),
        )
        manager.replace_signed(signed_root_update(
            encode_signing_root_bundle(rotated), admin_private, "admin-key"
        ))
        with pytest.raises(ValueError, match="revoked"):
            verifier.verify(
                envelope(release_private),
                expected_market_id="over_2_5",
                expected_artifact_digest="a" * 64,
                now=NOW,
            )
    finally:
        manager.close()
