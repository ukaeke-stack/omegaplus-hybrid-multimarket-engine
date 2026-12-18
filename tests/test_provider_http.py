from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.provider_endpoint_policy import ProviderEndpointPolicy
from omegaplus_engine.data.source_registry import DataSource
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
    policy = ProviderEndpointPolicy({"approved-demo": frozenset({"provider.example"})})
    instance = RetryingProviderHttpClient(
        source=DataSource(source_id="approved-demo", provider_name="Approved Demo", source_type="official_api", enabled=True),
        endpoint_policy=policy,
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
        HttpResult(200, b"\\x00raw\\xff", {"Content-Type": "application/json; charset=utf-8"}),
    ], delays)
    response = instance.fetch_response("https://provider.example/feed", capture_id="capture-1")
    assert delays == [3]
    assert response.body == b"\\x00raw\\xff"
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
    response = instance.fetch_response("https://provider.example/feed", capture_id="capture-2")
    assert delays == [1, 2]
    assert response.body == b"payload"


def test_does_not_retry_permanent_client_error():
    delays = []
    instance, transport = client([HttpResult(401, b"unauthorized", {})], delays)
    with pytest.raises(ProviderHttpError, match="non-retryable HTTP status 401"):
        instance.fetch_response("https://provider.example/feed", capture_id="capture-3")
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
        instance.fetch_response("https://provider.example/feed?token=secret", capture_id="capture-4")
    assert "secret" not in str(error.value)
    assert delays == [1, 2]


def test_timeout_is_retried_and_eventually_returns():
    delays = []
    instance, _ = client([
        TimeoutError("do not leak this detail"),
        HttpResult(200, b"recovered", {}),
    ], delays)
    response = instance.fetch_response("https://provider.example/feed", capture_id="capture-5")
    assert delays == [1]
    assert response.body == b"recovered"


def test_exhausted_timeouts_do_not_leak_exception_text():
    delays = []
    instance, _ = client([TimeoutError("token=secret")] * 3, delays)
    with pytest.raises(ProviderHttpError) as error:
        instance.fetch_response("https://provider.example/feed", capture_id="capture-6")
    assert "secret" not in str(error.value)


@pytest.mark.parametrize("url", [
    "http://provider.example/feed",
    "https://unapproved.example/feed",
    "https://user:password@provider.example/feed",
    "https://provider.example:8443/feed",
    "https://127.0.0.1/private",
    "https://provider.example/feed#fragment",
])
def test_rejects_unapproved_or_unsafe_endpoints_before_transport(url):
    delays = []
    instance, transport = client([HttpResult(200, b"x", {})], delays)
    with pytest.raises((ValueError, PermissionError)):
        instance.fetch_response(url, capture_id="capture-7")
    assert transport.calls == []


def test_redirect_response_is_not_followed_or_retried():
    delays = []
    instance, transport = client([
        HttpResult(302, b"", {"Location": "https://unapproved.example/redirect"})
    ], delays)
    with pytest.raises(ProviderHttpError, match="non-retryable HTTP status 302"):
        instance.fetch_response("https://provider.example/feed", capture_id="capture-8")
    assert len(transport.calls) == 1
    assert delays == []


def test_rejects_non_http_urls_and_invalid_config():
    delays = []
    instance, _ = client([HttpResult(200, b"x", {})], delays)
    with pytest.raises(PermissionError):
        instance.fetch_response("file:///etc/passwd", capture_id="capture-9")
    with pytest.raises(ValueError):
        ProviderHttpConfig(max_attempts=0)


def test_endpoint_policy_rejects_wildcard_and_ip_allowlists():
    with pytest.raises(ValueError):
        ProviderEndpointPolicy({"approved-demo": frozenset({"*.example"})})
    with pytest.raises(ValueError):
        ProviderEndpointPolicy({"approved-demo": frozenset({"127.0.0.1"})})


def test_disabled_registry_source_cannot_use_http_transport():
    policy = ProviderEndpointPolicy({"disabled-demo": frozenset({"provider.example"})})
    with pytest.raises(PermissionError, match="disabled"):
        RetryingProviderHttpClient(
            source=DataSource(source_id="disabled-demo", provider_name="Disabled Demo", source_type="official_api"),
            endpoint_policy=policy,
            transport=FakeTransport([HttpResult(200, b"not fetched", {})]),
        )
