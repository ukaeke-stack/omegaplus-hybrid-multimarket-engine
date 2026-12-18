import base64
import copy
import hashlib

from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.provider_audit_integrity import create_provider_audit_integrity_checkpoint
from omegaplus_engine.markets.provider_audit_checkpoint_export import export_provider_audit_checkpoint
from omegaplus_engine.markets.provider_audit_checkpoint_signing import (
    sign_exported_provider_audit_checkpoint,
    verify_signed_provider_audit_checkpoint,
)


class FakeSigner:
    def sign(self, message):
        return hashlib.sha256(b"test-only-key" + message).digest()


class FakeVerifier:
    def __init__(self, *, revoked=False):
        self.revoked = revoked

    def verify(self, message, signature, *, key_id, algorithm):
        if self.revoked or key_id != "test-key-1" or algorithm != "Ed25519":
            return False
        return signature == hashlib.sha256(b"test-only-key" + message).digest()


def _signed(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "audit.sqlite")
    create_provider_audit_integrity_checkpoint(
        registry, reviewer_id="human-reviewer", reason="signing boundary test",
        created_at_utc=__import__("datetime").datetime(2026, 12, 18, tzinfo=__import__("datetime").timezone.utc),
    )
    exported = export_provider_audit_checkpoint(registry)
    return sign_exported_provider_audit_checkpoint(
        exported, signer=FakeSigner(), key_id="test-key-1",
    )


def test_signed_checkpoint_verifies_with_trusted_adapter(tmp_path):
    result = verify_signed_provider_audit_checkpoint(_signed(tmp_path), verifier=FakeVerifier())
    assert result["valid"] is True
    assert result["key_id"] == "test-key-1"


def test_modified_checkpoint_fails_before_signature_acceptance(tmp_path):
    signed = copy.deepcopy(_signed(tmp_path))
    signed["checkpoint"]["reason"] = "rewritten"
    assert verify_signed_provider_audit_checkpoint(
        signed, verifier=FakeVerifier(),
    )["reason"] == "checkpoint_integrity_failure"


def test_unknown_or_revoked_key_fails_closed(tmp_path):
    signed = _signed(tmp_path)
    assert verify_signed_provider_audit_checkpoint(
        signed, verifier=FakeVerifier(revoked=True),
    )["valid"] is False


def test_invalid_signature_encoding_fails_closed(tmp_path):
    signed = _signed(tmp_path)
    signed["signature_base64"] = "not base64!"
    assert verify_signed_provider_audit_checkpoint(
        signed, verifier=FakeVerifier(),
    )["reason"] == "invalid_signature_encoding"


def test_unsupported_algorithm_fails_closed(tmp_path):
    signed = _signed(tmp_path)
    signed["algorithm"] = "RSA-NONE"
    assert verify_signed_provider_audit_checkpoint(
        signed, verifier=FakeVerifier(),
    )["reason"] == "unsupported_algorithm"


def test_missing_verifier_fails_closed(tmp_path):
    assert verify_signed_provider_audit_checkpoint(
        _signed(tmp_path), verifier=None,
    )["reason"] == "verifier_unavailable"


def test_signing_rejects_tampered_unsigned_envelope(tmp_path):
    signed = _signed(tmp_path)
    bad = copy.deepcopy(signed["checkpoint"])
    bad["reason"] = "tampered"
    try:
        sign_exported_provider_audit_checkpoint(
            bad, signer=FakeSigner(), key_id="test-key-1",
        )
    except ValueError as exc:
        assert "valid exported checkpoint" in str(exc)
    else:
        raise AssertionError("tampered envelope must not be signed")
