from hashlib import sha256

from omegaplus_engine.markets.provider_evidence_verification import (
    EvidenceProbe, VerificationOutcome, classify_evidence_probe,
)

URL = "https://provider.example/terms"
BODY = b"terms version one"
BASELINE = sha256(BODY).hexdigest()


def probe(**changes):
    values = dict(
        registered_url=URL, final_url=URL, status_code=200,
        content_type="text/html; charset=utf-8", body=BODY,
        baseline_fingerprint=BASELINE,
    )
    values.update(changes)
    return EvidenceProbe(**values)


def test_matching_fingerprint_is_unchanged():
    result = classify_evidence_probe(probe())
    assert result.outcome is VerificationOutcome.VERIFIED_UNCHANGED
    assert result.content_fingerprint == BASELINE


def test_changed_fingerprint_blocks_freshness():
    result = classify_evidence_probe(probe(body=b"updated terms"))
    assert result.outcome is VerificationOutcome.CHANGED
    assert result.failure_code == "content_fingerprint_changed"


def test_first_successful_fetch_requires_baseline():
    result = classify_evidence_probe(probe(baseline_fingerprint=None))
    assert result.outcome is VerificationOutcome.BASELINE_REQUIRED
    assert result.content_fingerprint == BASELINE


def test_not_modified_requires_existing_baseline():
    assert classify_evidence_probe(probe(status_code=304, body=None)).outcome is VerificationOutcome.VERIFIED_UNCHANGED
    result = classify_evidence_probe(probe(status_code=304, body=None, baseline_fingerprint=None))
    assert result.outcome is VerificationOutcome.BASELINE_REQUIRED


def test_transient_http_failures_are_unavailable():
    for status in (429, 500, 502, 503):
        assert classify_evidence_probe(probe(status_code=status, body=None)).outcome is VerificationOutcome.UNAVAILABLE


def test_transient_transport_failures_are_unavailable():
    for code in ("timeout", "dns_error", "connection_error", "rate_limited", "server_error"):
        assert classify_evidence_probe(probe(error_code=code, status_code=None)).outcome is VerificationOutcome.UNAVAILABLE


def test_unexpected_redirect_is_invalid():
    result = classify_evidence_probe(probe(final_url="https://other.example/terms"))
    assert result.outcome is VerificationOutcome.INVALID
    assert result.failure_code == "unexpected_redirect"


def test_invalid_url_and_unsupported_content_type_fail_closed():
    assert classify_evidence_probe(probe(registered_url="http://provider.example/terms")).outcome is VerificationOutcome.INVALID
    assert classify_evidence_probe(probe(content_type="application/pdf")).outcome is VerificationOutcome.INVALID


def test_credentials_or_query_url_are_not_silently_rewritten():
    result = classify_evidence_probe(probe(registered_url="https://user:pass@provider.example/terms"))
    assert result.outcome is VerificationOutcome.INVALID


def test_response_body_is_not_returned_or_persisted_by_classifier():
    result = classify_evidence_probe(probe(body=b"secret-token=do-not-store"))
    assert b"secret-token" not in repr(result).encode()
    assert result.content_fingerprint == sha256(b"secret-token=do-not-store").hexdigest()
