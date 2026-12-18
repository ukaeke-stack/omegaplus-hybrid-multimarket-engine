from datetime import datetime, timezone

from omegaplus_engine.markets.controlled_evidence_transport import (
    ControlledEvidenceTransport, EvidenceTransportPolicy, TransportResponse,
)

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
URL = "https://provider.example/terms"
BODY = b"terms"


def policy(**changes):
    values = dict(permitted_hosts=frozenset({"provider.example"}), min_host_interval_seconds=60)
    values.update(changes)
    return EvidenceTransportPolicy(**values)


def test_permitted_one_shot_fetch_passes_bounded_arguments():
    calls = []
    def fetch(url, **kwargs):
        calls.append((url, kwargs))
        return TransportResponse(url, 200, "text/html", BODY)
    transport = ControlledEvidenceTransport(policy(), fetch)
    result = transport.verify_once(URL, baseline_fingerprint=None, now_utc=NOW)
    assert result.verification.outcome.value == "baseline_required"
    assert calls == [(URL, {"timeout_seconds": 8.0, "max_response_bytes": 1_000_000})]


def test_unlisted_host_and_query_credentials_are_rejected_without_fetch():
    calls = []
    transport = ControlledEvidenceTransport(policy(), lambda *a, **k: calls.append(a))
    for url in ("https://other.example/terms", URL + "?token=secret"):
        result = transport.verify_once(url, baseline_fingerprint=None, now_utc=NOW)
        assert result.disposition == "rejected"
    assert calls == []


def test_redirect_is_classified_invalid_and_not_followed():
    transport = ControlledEvidenceTransport(
        policy(), lambda url, **kw: TransportResponse("https://other.example/terms", 200, "text/html", BODY)
    )
    result = transport.verify_once(URL, baseline_fingerprint=None, now_utc=NOW)
    assert result.verification.failure_code == "unexpected_redirect"


def test_host_pacing_defers_second_call():
    calls = []
    transport = ControlledEvidenceTransport(
        policy(), lambda url, **kw: (calls.append(url) or TransportResponse(url, 200, "text/html", BODY))
    )
    transport.verify_once(URL, baseline_fingerprint=None, now_utc=NOW)
    result = transport.verify_once(URL, baseline_fingerprint=None, now_utc=NOW)
    assert result.disposition == "deferred"
    assert len(calls) == 1


def test_transient_failure_returns_bounded_retry_time_without_retry_loop():
    calls = []
    transport = ControlledEvidenceTransport(
        policy(min_host_interval_seconds=1, max_retry_delay_seconds=10),
        lambda url, **kw: (calls.append(url) or TransportResponse(url, 503, None, None)),
    )
    result = transport.verify_once(URL, baseline_fingerprint="a" * 64, now_utc=NOW)
    assert result.disposition == "retry_scheduled"
    assert result.retry_eligible_at_utc == NOW.replace(second=2)
    assert len(calls) == 1


def test_oversized_body_is_rejected():
    transport = ControlledEvidenceTransport(
        policy(max_response_bytes=4),
        lambda url, **kw: TransportResponse(url, 200, "text/html", b"12345"),
    )
    result = transport.verify_once(URL, baseline_fingerprint=None, now_utc=NOW)
    assert result.verification.outcome.value == "invalid"
