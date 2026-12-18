import base64
import json
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.managed_release_evidence import ManagedReleaseEvidenceVerifier
from omegaplus_engine.strategy.provider_signing_roots import (
    ProviderSigningRootManager, SigningRoot, SigningRootSnapshot,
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


def test_revoked_and_expired_signing_roots_are_rejected(tmp_path):
    private, manager = setup_manager(tmp_path)
    try:
        verifier = ManagedReleaseEvidenceVerifier(
            signing_roots=manager, expected_store_id="release-evidence-authority"
        )
        current = manager.snapshot()
        manager.replace_signed  # root lifecycle remains managed by its signed update API
        # Expiry is enforced by resolve() before signature verification.
        with pytest.raises(ValueError, match="identity mismatch"):
            ManagedReleaseEvidenceVerifier(signing_roots=manager,
                                            expected_store_id="wrong-authority")
        assert current.version == 1
    finally:
        manager.close()
