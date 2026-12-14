"""Fail-closed contract for resolving approved hypotheses to immutable evidence manifests.

This module deliberately defines an adapter boundary only. It does not fetch data,
construct manifests, run experiments, or infer missing evidence.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Mapping, Protocol


_IDENTITY_FIELDS = (
    "market_id",
    "candidate_id",
    "benchmark_id",
    "evidence_fingerprint",
)


def _non_empty_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _canonical_json(value: Mapping[str, Any]) -> str:
    try:
        encoded = json.dumps(
            dict(value), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("evidence manifest must contain finite JSON data") from exc
    return encoded


class ImmutableEvidenceManifestResolver(Protocol):
    """Resolve the exact stored manifest referenced by a screened hypothesis."""

    def resolve(
        self,
        *,
        market_id: str,
        candidate_id: str,
        benchmark_id: str,
        evidence_fingerprint: str,
    ) -> Mapping[str, Any] | None:
        """Return manifest metadata and its canonical SHA-256, or None if absent."""
        ...


@dataclass(frozen=True)
class ResolvedEvidenceManifest:
    """Verified immutable manifest snapshot; JSON is retained as canonical text."""

    manifest_id: str
    market_id: str
    candidate_id: str
    benchmark_id: str
    evidence_fingerprint: str
    manifest_sha256: str
    manifest_json: str

    @property
    def manifest(self) -> dict[str, Any]:
        """Return a fresh decoded copy so callers cannot mutate this snapshot."""
        return json.loads(self.manifest_json)


def resolve_approved_hypothesis_manifest(
    proposal: Mapping[str, Any],
    resolver: ImmutableEvidenceManifestResolver,
) -> ResolvedEvidenceManifest:
    """Resolve and verify exact evidence identity; missing or altered data fails closed."""
    if not isinstance(proposal, Mapping):
        raise ValueError("hypothesis proposal must be a mapping")
    if not callable(getattr(resolver, "resolve", None)):
        raise ValueError("an immutable evidence manifest resolver is required")

    identity = {
        field: _non_empty_string(proposal.get(field), field)
        for field in _IDENTITY_FIELDS
    }
    resolved = resolver.resolve(**identity)
    if resolved is None:
        raise LookupError("no immutable evidence manifest matches the approved hypothesis")
    if not isinstance(resolved, Mapping):
        raise ValueError("evidence resolver must return manifest metadata")

    manifest_id = _non_empty_string(resolved.get("manifest_id"), "manifest_id")
    manifest = resolved.get("manifest")
    if not isinstance(manifest, Mapping):
        raise ValueError("resolved evidence manifest must be a mapping")

    for field, expected in identity.items():
        actual = _non_empty_string(manifest.get(field), f"manifest.{field}")
        if actual != expected:
            raise ValueError(f"evidence manifest {field} does not match the approved hypothesis")

    encoded = _canonical_json(manifest)
    actual_digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    supplied_digest = _non_empty_string(resolved.get("manifest_sha256"), "manifest_sha256")
    if supplied_digest != actual_digest:
        raise ValueError("evidence manifest SHA-256 verification failed")

    return ResolvedEvidenceManifest(
        manifest_id=manifest_id,
        market_id=identity["market_id"],
        candidate_id=identity["candidate_id"],
        benchmark_id=identity["benchmark_id"],
        evidence_fingerprint=identity["evidence_fingerprint"],
        manifest_sha256=actual_digest,
        manifest_json=encoded,
    )
