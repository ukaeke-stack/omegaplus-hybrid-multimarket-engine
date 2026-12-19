"""Internal attestation for captured API-Football response bytes.

This is an acquisition-boundary attestation, not an API-Football provider
signature. Call only inside the trusted HTTPS ingestion service after capture.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import base64
import hashlib
import hmac
import json

from omegaplus_engine.data.api_football import ApiFootballResponseEvidence


@dataclass(frozen=True, slots=True)
class SignedApiFootballCapture:
    source_id: str
    key_id: str
    timestamp: str
    raw_body: bytes
    signature_hex: str
    body_sha256: str


def sign_api_football_capture(
    evidence: ApiFootballResponseEvidence, *, key_id: str, secret: bytes,
    issued_at_utc: datetime | None = None,
) -> SignedApiFootballCapture:
    """Sign a canonical envelope binding raw bytes to trusted capture metadata.

    The HMAC proves integrity and possession of this internal key only. It does
    not prove API-Football signed the response or that its contents are true.
    """
    if type(evidence) is not ApiFootballResponseEvidence or not evidence.has_valid_capture_seal():
        raise PermissionError("capture evidence must be issued unchanged by the API-Football client")
    if evidence.status_code != 200:
        raise ValueError("only successful HTTP 200 captures can be attested")
    if not evidence.raw_body:
        raise ValueError("empty response bodies cannot be attested")
    from urllib.parse import urlsplit, urlunsplit

    try:
        parsed_url = urlsplit(evidence.request_url)
        port = parsed_url.port
    except (TypeError, ValueError) as exc:
        raise ValueError("capture request URL must be a valid API-Football HTTPS URL") from exc
    if parsed_url.username or parsed_url.password:
        raise ValueError("capture request URL must be credential-free HTTPS")
    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname != "v3.football.api-sports.io"
        or port not in (None, 443)
        or parsed_url.path.rstrip("/") != "/fixtures"
    ):
        raise ValueError("capture request URL must target the API-Football HTTPS fixtures endpoint")
    if (
        not isinstance(evidence.request_correlation_id, str)
        or not evidence.request_correlation_id.strip()
    ):
        raise ValueError("capture request correlation ID must be non-empty")
    if (
        not isinstance(evidence.retrieved_at_utc, datetime)
        or evidence.retrieved_at_utc.tzinfo is None
        or evidence.retrieved_at_utc.utcoffset() is None
    ):
        raise ValueError("capture retrieval timestamp must be timezone-aware")
    # Never persist query parameters or fragments in signed audit evidence.
    safe_request_url = urlunsplit(("https", "v3.football.api-sports.io", "/fixtures", "", ""))
    digest = hashlib.sha256(evidence.raw_body).hexdigest()
    if not hmac.compare_digest(digest, evidence.sha256):
        raise ValueError("captured response digest mismatch")
    if not isinstance(key_id, str) or not key_id.strip():
        raise ValueError("key_id must be non-empty")
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise ValueError("internal HMAC secret must contain at least 32 bytes")
    issued = issued_at_utc or datetime.now(timezone.utc)
    if not isinstance(issued, datetime) or issued.tzinfo is None or issued.utcoffset() is None:
        raise ValueError("issued_at_utc must be timezone-aware")
    issued = issued.astimezone(timezone.utc)
    retrieved = evidence.retrieved_at_utc.astimezone(timezone.utc)
    if issued < retrieved:
        raise ValueError("attestation issue time cannot precede response retrieval time")
    timestamp = str(int(issued.timestamp()))
    envelope = {
        "attestation_schema": "omegaplus.api-football.capture.v1",
        "source_id": "api-football",
        "key_id": key_id.strip(),
        "request_url": safe_request_url,
        "request_correlation_id": evidence.request_correlation_id,
        "http_status": evidence.status_code,
        "retrieved_at_utc": evidence.retrieved_at_utc.astimezone(timezone.utc).isoformat(),
        "response_sha256": digest,
        "response_body_base64": base64.b64encode(evidence.raw_body).decode("ascii"),
    }
    signed_body = json.dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    signature = hmac.new(secret, timestamp.encode("ascii") + b"." + signed_body, hashlib.sha256).hexdigest()
    return SignedApiFootballCapture("api-football", key_id.strip(), timestamp, signed_body, signature, digest)
