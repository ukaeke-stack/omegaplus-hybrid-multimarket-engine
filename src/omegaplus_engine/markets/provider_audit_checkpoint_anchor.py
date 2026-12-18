"""External audit checkpoint anchoring through an injected storage adapter."""
from __future__ import annotations
import hashlib
import json
from typing import Protocol
from .provider_audit_checkpoint_signing import verify_signed_provider_audit_checkpoint

class ExternalAnchorStore(Protocol):
    """Use independent immutable storage; put_if_absent must be idempotent."""
    def put_if_absent(self, anchor_id: str, payload: bytes) -> str: ...
    def get(self, reference: str) -> bytes: ...

def _canonical(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

def anchor_signed_provider_audit_checkpoint(signed_envelope: dict, *, store: ExternalAnchorStore, verifier) -> dict:
    """Write and read back a signed checkpoint; write acknowledgement alone is insufficient."""
    verification = verify_signed_provider_audit_checkpoint(signed_envelope, verifier=verifier)
    if not verification.get("valid"):
        return {"status": "rejected", "reason": "signature_verification_failed"}
    if store is None or not callable(getattr(store, "put_if_absent", None)) or not callable(getattr(store, "get", None)):
        return {"status": "failed", "reason": "anchor_store_unavailable"}
    payload = _canonical(signed_envelope)
    digest = hashlib.sha256(payload).hexdigest()
    anchor_id = "omegaplus-audit-" + digest
    try:
        reference = store.put_if_absent(anchor_id, payload)
        if not isinstance(reference, str) or not reference.strip():
            return {"status": "pending", "reason": "missing_external_reference"}
        retrieved = store.get(reference)
    except Exception:
        return {"status": "pending", "reason": "external_store_unavailable"}
    if not isinstance(retrieved, bytes):
        return {"status": "pending", "reason": "invalid_readback_type", "external_reference": reference}
    if retrieved != payload or hashlib.sha256(retrieved).hexdigest() != digest:
        return {"status": "failed", "reason": "readback_mismatch", "external_reference": reference}
    return {"status": "anchored", "anchor_id": anchor_id, "external_reference": reference,
            "payload_sha256": digest, "verification": "signature_and_readback_verified"}

def verify_external_provider_audit_anchor(anchor_receipt: dict, *, store: ExternalAnchorStore, verifier) -> dict:
    """Re-fetch an external object and verify exact bytes and its embedded signature."""
    required = {"status", "anchor_id", "external_reference", "payload_sha256", "verification"}
    if not isinstance(anchor_receipt, dict) or set(anchor_receipt) != required:
        return {"valid": False, "reason": "invalid_anchor_receipt"}
    if anchor_receipt.get("status") != "anchored" or anchor_receipt.get("verification") != "signature_and_readback_verified":
        return {"valid": False, "reason": "anchor_not_confirmed"}
    reference, digest = anchor_receipt.get("external_reference"), anchor_receipt.get("payload_sha256")
    if not isinstance(reference, str) or not reference.strip() or not isinstance(digest, str) or len(digest) != 64:
        return {"valid": False, "reason": "invalid_anchor_metadata"}
    if store is None or not callable(getattr(store, "get", None)):
        return {"valid": False, "reason": "anchor_store_unavailable"}
    try:
        payload = store.get(reference)
        if not isinstance(payload, bytes):
            return {"valid": False, "reason": "invalid_readback_type"}
        if hashlib.sha256(payload).hexdigest() != digest:
            return {"valid": False, "reason": "external_digest_mismatch"}
        signed = json.loads(payload.decode("utf-8"))
    except Exception:
        return {"valid": False, "reason": "external_retrieval_or_parse_failed"}
    signature = verify_signed_provider_audit_checkpoint(signed, verifier=verifier)
    if not signature.get("valid"):
        return {"valid": False, "reason": "signature_verification_failed"}
    if anchor_receipt.get("anchor_id") != "omegaplus-audit-" + digest:
        return {"valid": False, "reason": "anchor_identity_mismatch"}
    return {"valid": True, "reason": "externally_anchored_and_verified",
            "external_reference": reference, "payload_sha256": digest}
