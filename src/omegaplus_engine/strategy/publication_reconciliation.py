"""Read-only reconciliation for publication receipts and outbox state.

The stores remain independently committed. This module detects divergence; it
never mutates either store or claims cross-database atomicity.
"""
from __future__ import annotations

from collections.abc import Mapping


class PublicationReconciliationError(ValueError):
    """Invalid inputs to the reconciliation check."""


def reconcile_publication(receipt_store, outbox_store, idempotency_key: str) -> dict:
    """Compare receipt and outbox records correlated by one idempotency key.

    A missing record is reported as a consistency finding rather than repaired.
    """
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise PublicationReconciliationError("idempotency_key must be non-empty")
    key = idempotency_key.strip()
    findings = []
    try:
        receipt = receipt_store.get_by_idempotency_key(key)
    except KeyError:
        receipt = None
        findings.append("receipt_missing")
    try:
        outbox = outbox_store.get_by_idempotency_key(key)
    except KeyError:
        outbox = None
        findings.append("outbox_item_missing")

    if receipt is None or outbox is None:
        return {
            "idempotency_key": key, "consistent": False,
            "receipt_status": receipt["status"] if receipt else None,
            "outbox_state": outbox["state"] if outbox else None,
            "finding_codes": findings,
            "repair_performed": False,
        }

    if not isinstance(receipt.get("payload"), Mapping) or not isinstance(outbox.get("payload"), Mapping):
        findings.append("payload_shape_invalid")
    elif dict(receipt["payload"]) != dict(outbox["payload"]):
        findings.append("payload_mismatch")

    expected = {
        "prepared": {"pending", "leased"},
        "submitted": {"delivered"},
        "failed": {"dead_letter"},
    }
    receipt_status = receipt["status"]
    outbox_state = outbox["state"]
    if outbox_state not in expected.get(receipt_status, set()):
        findings.append("lifecycle_state_mismatch")

    return {
        "idempotency_key": key,
        "consistent": not findings,
        "receipt_id": receipt["receipt_id"],
        "outbox_item_id": outbox["item_id"],
        "receipt_status": receipt_status,
        "outbox_state": outbox_state,
        "payload_match": "payload_mismatch" not in findings and "payload_shape_invalid" not in findings,
        "finding_codes": findings,
        "repair_performed": False,
    }
