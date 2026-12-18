import hashlib
from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.provider_audit_integrity import create_provider_audit_integrity_checkpoint
from omegaplus_engine.markets.provider_audit_checkpoint_export import export_provider_audit_checkpoint
from omegaplus_engine.markets.provider_audit_checkpoint_signing import sign_exported_provider_audit_checkpoint
from omegaplus_engine.markets.provider_audit_checkpoint_anchor import anchor_signed_provider_audit_checkpoint, verify_external_provider_audit_anchor

class FakeSigner:
    def sign(self, message):
        return hashlib.sha256(b"anchor-test-key" + message).digest()

class FakeVerifier:
    def verify(self, message, signature, *, key_id, algorithm):
        return key_id == "anchor-test-key" and algorithm == "Ed25519" and signature == hashlib.sha256(b"anchor-test-key" + message).digest()

class MemoryAnchor:
    def __init__(self, corrupt=False, fail_write=False, fail_read=False):
        self.objects, self.corrupt, self.fail_write, self.fail_read = {}, corrupt, fail_write, fail_read
    def put_if_absent(self, anchor_id, payload):
        if self.fail_write: raise OSError("offline")
        if anchor_id in self.objects and self.objects[anchor_id] != payload: raise ValueError("immutable collision")
        self.objects[anchor_id] = payload
        return "archive://" + anchor_id
    def get(self, reference):
        if self.fail_read: raise OSError("unavailable")
        value = self.objects[reference.removeprefix("archive://")]
        return value + b"tampered" if self.corrupt else value

def _signed(tmp_path):
    from datetime import datetime, timezone
    registry = ProviderCandidateRegistry(tmp_path / "anchor.sqlite")
    create_provider_audit_integrity_checkpoint(registry, reviewer_id="human-reviewer",
        reason="external anchor test", created_at_utc=datetime(2026, 12, 18, tzinfo=timezone.utc))
    return sign_exported_provider_audit_checkpoint(export_provider_audit_checkpoint(registry),
        signer=FakeSigner(), key_id="anchor-test-key")

def test_anchor_requires_readback_and_verifies(tmp_path):
    store = MemoryAnchor()
    receipt = anchor_signed_provider_audit_checkpoint(_signed(tmp_path), store=store, verifier=FakeVerifier())
    assert receipt["status"] == "anchored"
    assert verify_external_provider_audit_anchor(receipt, store=store, verifier=FakeVerifier())["valid"] is True

def test_write_failure_is_pending(tmp_path):
    assert anchor_signed_provider_audit_checkpoint(_signed(tmp_path), store=MemoryAnchor(fail_write=True),
        verifier=FakeVerifier()) == {"status": "pending", "reason": "external_store_unavailable"}

def test_readback_failure_is_pending(tmp_path):
    assert anchor_signed_provider_audit_checkpoint(_signed(tmp_path), store=MemoryAnchor(fail_read=True),
        verifier=FakeVerifier())["status"] == "pending"

def test_readback_mismatch_fails_closed(tmp_path):
    result = anchor_signed_provider_audit_checkpoint(_signed(tmp_path), store=MemoryAnchor(corrupt=True),
        verifier=FakeVerifier())
    assert result["status"] == "failed" and result["reason"] == "readback_mismatch"

def test_invalid_signature_is_rejected(tmp_path):
    signed = _signed(tmp_path)
    signed["signature_base64"] = "bad"
    assert anchor_signed_provider_audit_checkpoint(signed, store=MemoryAnchor(),
        verifier=FakeVerifier())["status"] == "rejected"

def test_later_external_tampering_is_detected(tmp_path):
    store = MemoryAnchor()
    receipt = anchor_signed_provider_audit_checkpoint(_signed(tmp_path), store=store, verifier=FakeVerifier())
    store.corrupt = True
    assert verify_external_provider_audit_anchor(receipt, store=store,
        verifier=FakeVerifier())["reason"] == "external_digest_mismatch"

def test_retry_is_idempotent(tmp_path):
    signed, store = _signed(tmp_path), MemoryAnchor()
    first = anchor_signed_provider_audit_checkpoint(signed, store=store, verifier=FakeVerifier())
    second = anchor_signed_provider_audit_checkpoint(signed, store=store, verifier=FakeVerifier())
    assert first == second and len(store.objects) == 1
