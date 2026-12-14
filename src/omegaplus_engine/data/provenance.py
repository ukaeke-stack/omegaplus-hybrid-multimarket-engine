"""Bind import manifests to an explicitly enabled local source registry entry.

This is a local consistency attestation, not a provider signature or proof that
the upstream data is authentic. Cryptographic provider authentication requires
a trusted key-distribution and signature-verification mechanism.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from omegaplus_engine.data.source_registry import DataSource


ATTESTATION_VERSION = 1
ASSURANCE_LEVEL = "local_integrity_only"


def _canonical_sha256(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _source_payload(source: DataSource) -> dict[str, Any]:
    return {
        "source_id": source.source_id,
        "provider_name": source.provider_name,
        "source_type": source.source_type,
        "terms_url": source.terms_url,
        "documentation_url": source.documentation_url,
        "notes": source.notes,
        "enabled": source.enabled,
    }


def build_source_provenance_attestation(
    manifest: dict[str, Any],
    source: DataSource,
) -> dict[str, Any]:
    """Create a reproducible local attestation for a registered source manifest."""
    if not isinstance(source, DataSource):
        raise ValueError("source must be a DataSource registry entry")
    if not source.enabled:
        raise ValueError("source must be enabled before attestation")
    if manifest.get("source_id") != source.source_id:
        raise ValueError("manifest source_id does not match registered source")
    for field in ("source_sha256", "canonical_records_sha256", "row_count"):
        if field not in manifest:
            raise ValueError(f"manifest is missing required field: {field}")
    if not isinstance(manifest["row_count"], int) or isinstance(manifest["row_count"], bool) or manifest["row_count"] < 1:
        raise ValueError("manifest row_count must be a positive integer")

    source_payload = _source_payload(source)
    return {
        "attestation_version": ATTESTATION_VERSION,
        "assurance_level": ASSURANCE_LEVEL,
        "source_id": source.source_id,
        "provider_name": source.provider_name,
        "source_type": source.source_type,
        "registry_entry_sha256": _canonical_sha256(source_payload),
        "import_manifest_sha256": _canonical_sha256(manifest),
    }


def verify_source_provenance_attestation(
    attestation: dict[str, Any],
    manifest: dict[str, Any],
    registry: dict[str, DataSource],
) -> None:
    """Reject changed, disabled, unknown, or mismatched local provenance metadata."""
    if not isinstance(attestation, dict):
        raise ValueError("attestation must be an object")
    source_id = attestation.get("source_id")
    source = registry.get(source_id) if isinstance(source_id, str) else None
    if source is None:
        raise ValueError("attested source is not present in the source registry")
    if not source.enabled:
        raise ValueError("attested source is not enabled")
    expected = build_source_provenance_attestation(manifest, source)
    if attestation != expected:
        raise ValueError("source provenance attestation does not match registry and manifest")
