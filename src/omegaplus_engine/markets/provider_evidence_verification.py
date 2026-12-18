"""Deterministic, fail-closed classification for permitted provider evidence probes.

This module deliberately performs no network requests. A separately approved
transport must enforce access policy and pass a bounded response snapshot here.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from urllib.parse import urlparse


class VerificationOutcome(StrEnum):
    BASELINE_REQUIRED = "baseline_required"
    VERIFIED_UNCHANGED = "verified_unchanged"
    CHANGED = "changed"
    UNAVAILABLE = "unavailable"
    INVALID = "invalid"


@dataclass(frozen=True, slots=True)
class EvidenceProbe:
    registered_url: str
    final_url: str
    status_code: int | None
    content_type: str | None = None
    body: bytes | None = None
    baseline_fingerprint: str | None = None
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class EvidenceVerification:
    outcome: VerificationOutcome
    content_fingerprint: str | None
    failure_code: str | None
    http_status: int | None


def _valid_https_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
        return parsed.scheme == "https" and bool(parsed.hostname) and parsed.username is None and parsed.password is None
    except (TypeError, ValueError):
        return False


def classify_evidence_probe(probe: EvidenceProbe) -> EvidenceVerification:
    """Classify one bounded response without fetching, retrying, or storing its body.

    Only HTML, plain text, JSON, and XML evidence documents are accepted.
    A 304 is meaningful only when a prior content fingerprint is supplied.
    """
    if not isinstance(probe, EvidenceProbe):
        raise TypeError("probe must be EvidenceProbe")
    if not _valid_https_url(probe.registered_url) or not _valid_https_url(probe.final_url):
        return EvidenceVerification(VerificationOutcome.INVALID, None, "invalid_url", probe.status_code)
    if probe.final_url != probe.registered_url:
        return EvidenceVerification(VerificationOutcome.INVALID, None, "unexpected_redirect", probe.status_code)
    if probe.error_code:
        code = probe.error_code.lower()
        if code in {"timeout", "dns_error", "connection_error", "rate_limited", "server_error"}:
            return EvidenceVerification(VerificationOutcome.UNAVAILABLE, None, code, probe.status_code)
        return EvidenceVerification(VerificationOutcome.INVALID, None, "transport_rejected", probe.status_code)
    status = probe.status_code
    if status == 304:
        if probe.baseline_fingerprint:
            return EvidenceVerification(VerificationOutcome.VERIFIED_UNCHANGED, probe.baseline_fingerprint, None, status)
        return EvidenceVerification(VerificationOutcome.BASELINE_REQUIRED, None, "baseline_required", status)
    if status == 429 or (status is not None and 500 <= status <= 599):
        return EvidenceVerification(VerificationOutcome.UNAVAILABLE, None, "http_transient_failure", status)
    if status is None or status < 200 or status >= 300:
        return EvidenceVerification(VerificationOutcome.INVALID, None, "http_response_rejected", status)
    if not probe.content_type:
        return EvidenceVerification(VerificationOutcome.INVALID, None, "missing_content_type", status)
    media_type = probe.content_type.split(";", 1)[0].strip().lower()
    if media_type not in {"text/html", "text/plain", "application/json", "application/xml", "text/xml"}:
        return EvidenceVerification(VerificationOutcome.INVALID, None, "unsupported_content_type", status)
    if not isinstance(probe.body, bytes) or not probe.body:
        return EvidenceVerification(VerificationOutcome.INVALID, None, "empty_or_invalid_body", status)
    fingerprint = sha256(probe.body).hexdigest()
    if not probe.baseline_fingerprint:
        return EvidenceVerification(VerificationOutcome.BASELINE_REQUIRED, fingerprint, "baseline_required", status)
    if fingerprint == probe.baseline_fingerprint:
        return EvidenceVerification(VerificationOutcome.VERIFIED_UNCHANGED, fingerprint, None, status)
    return EvidenceVerification(VerificationOutcome.CHANGED, fingerprint, "content_fingerprint_changed", status)
