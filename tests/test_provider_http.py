from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.provider_http import (
    HttpResult,
    ProviderHttpConfig,
    ProviderHttpError,
    RetryingProviderHttpClient,
)


class FakeTransport:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def get(self, url, *, timeout_seconds):
        self.calls.append((url, timeout_seconds))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def client(outcomes, delays, *, attempts=3):
    transport = FakeTransport(outcomes)
    instance = RetryingProviderHttpClient(
        source_id="approved-demo",
        transport=transport,
        config=ProviderHttpConfig(
            timeout_seconds=4,
            max_attempts=attempts,
            backoff_base_seconds=1,
            backoff_max_seconds=3,
        ),
        sleep=delays.append,
        now=lambda: datetime(2026, 12, 17, tzinfo=timezone.utc),
    )
    return instance, transport


def test_retries_rate_limit_using_bounded_retry_after_and_preserves_bytes():
    delays = []
    instance, transport = client([
        HttpResult(429, b"rate limited", {"Retry-After": "20"}),
        HttpResult(200, b"\x00raw\xff", {"Content-Type": "application/json; charset=utf-8"}),
    ], delays)
    response = instance.fetch_response("https://provider.invalid/feed", capture_id="capture-1")
    assert delays == [3]
    assert response.body == b"\x00raw\xff"
    assert response.content_type == "application/json; charset=utf-8"
    assert response.metadata == {"http_status": 200}
    assert len(transport.calls) == 2
    assert transport.calls[0][1] == 4


def test_retries_server_error_with_exponential_backoff():
    delays = []
    instance, _ = client([
        HttpResult(503, b"unavailable", {}),
        HttpResult(502, b"bad gateway", {}),
        HttpResult(200, b"payload", {}),
    ], delays)
    response = instance.fetch_response("https://provider.invalid/feed", capture_id="capture-2")
    assert delays == [1, 2]
    assert response.body == b"payload"


def test_does_not_retry_permanent_client_error():
    delays = []
    instance, transport = client([HttpResult(401, b"unauthorized", {})], delays)
    with pytest.raises(ProviderHttpError, match="non-retryable HTTP status 401"):
        instance.fetch_response("https://provider.invalid/feed", capture_id="capture-3")
    assert delays == []
    assert len(transport.calls) == 1


def test_exhausted_retryable_statuses_raise_sanitized_error():
    delays = []
    instance, _ = client([
        HttpResult(429, b"secret response", {}),
        HttpResult(429, b"secret response", {}),
        HttpResult(429, b"secret response", {}),
    ], delays)
    with pytest.raises(ProviderHttpError, match="exhausted 3 attempts") as error:
        instance.fetch_response("https://user:password@provider.invalid/feed?token=secret", capture_id="capture-4")
    assert "password" not in str(error.value)
    assert "secret" not in str(error.value)
    assert delays == [1, 2]


def test_timeout_is_retried_and_eventually_returns():
    delays = []
    instance, _ = client([
        TimeoutError("do not leak this detail"),
        HttpResult(200, b"recovered", {}),
    ], delays)
    response = instance.fetch_response("https://provider.invalid/feed", capture_id="capture-5")
    assert delays == [1]
    assert response.body == b"recovered"


def test_exhausted_timeouts_do_not_leak_exception_text():
    delays = []
    instance, _ = client([TimeoutError("token=secret")] * 3, delays)
    with pytest.raises(ProviderHttpError) as error:
        instance.fetch_response("https://provider.invalid/feed", capture_id="capture-6")
    assert "secret" not in str(error.value)


def test_rejects_non_http_urls_and_invalid_config():
    delays = []
    instance, _ = client([HttpResult(200, b"x", {})], delays)
    with pytest.raises(ValueError, match="HTTP or HTTPS"):
        instance.fetch_response("file:///etc/passwd", capture_id="capture-7")
    with pytest.raises(ValueError):
        ProviderHttpConfig(max_attempts=0)
