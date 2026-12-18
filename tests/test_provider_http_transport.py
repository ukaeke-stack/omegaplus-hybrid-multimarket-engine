from __future__ import annotations

import io
from urllib.error import HTTPError, URLError

import pytest

from omegaplus_engine.markets import http_transport


class FakeResponse:
    status = 200

    def __init__(self, payload: bytes, headers=None):
        self.payload = payload
        self.headers = headers or {}
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, size=-1):
        return self.payload[:size]


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.timeout = None
        self.request = None
    def open(self, request, timeout):
        self.request, self.timeout = request, timeout
        if self.error:
            raise self.error
        return self.response


def test_https_json_passes_finite_timeout_and_returns_json(monkeypatch):
    opener = FakeOpener(FakeResponse(b'{"offers": []}'))
    monkeypatch.setattr(http_transport, "build_opener", lambda *args: opener)
    result = http_transport.fetch_https_json(
        "https://feed.example.test/markets", timeout_seconds=4.5
    )
    assert result == {"offers": []}
    assert opener.timeout == 4.5
    assert opener.request.full_url.startswith("https://")


def test_response_envelope_preserves_exact_bytes_status_and_safe_headers(monkeypatch):
    raw = b'{ "offers" : [] }'
    opener = FakeOpener(FakeResponse(raw, {
        "Content-Type": "application/json",
        "Set-Cookie": "private-cookie",
        "X-Revision": "r7",
    }))
    monkeypatch.setattr(http_transport, "build_opener", lambda *args: opener)
    result = http_transport.fetch_https_json(
        "https://feed.example.test/markets", timeout_seconds=4,
        return_response=True,
    )
    assert isinstance(result, http_transport.ProviderJSONResponse)
    assert result.payload == {"offers": []}
    assert result.raw_body == raw
    assert result.status_code == 200
    assert ("X-Revision", "r7") in result.headers
    assert all(key.lower() != "set-cookie" for key, _ in result.headers)


@pytest.mark.parametrize("url", [
    "http://feed.example.test/data",
    "https://user:secret@feed.example.test/data",
    "https://feed.example.test/data#fragment",
])
def test_rejects_unsafe_provider_urls(url):
    with pytest.raises(ValueError):
        http_transport.fetch_https_json(url, timeout_seconds=2)


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan"), True])
def test_rejects_unbounded_timeouts(timeout):
    with pytest.raises(ValueError):
        http_transport.fetch_https_json(
            "https://feed.example.test/data", timeout_seconds=timeout
        )


def test_rejects_oversized_response(monkeypatch):
    opener = FakeOpener(FakeResponse(b'{"long":"abcdef"}'))
    monkeypatch.setattr(http_transport, "build_opener", lambda *args: opener)
    with pytest.raises(ValueError, match="size limit"):
        http_transport.fetch_https_json(
            "https://feed.example.test/data", timeout_seconds=2,
            max_response_bytes=5,
        )


def test_rejects_invalid_json_without_exposing_body(monkeypatch):
    opener = FakeOpener(FakeResponse(b"secret provider payload"))
    monkeypatch.setattr(http_transport, "build_opener", lambda *args: opener)
    with pytest.raises(ValueError, match="valid UTF-8 JSON") as error:
        http_transport.fetch_https_json(
            "https://feed.example.test/data", timeout_seconds=2
        )
    assert "secret provider payload" not in str(error.value)


def test_maps_http_status_without_response_body(monkeypatch):
    opener = FakeOpener(error=HTTPError(
        "https://feed.example.test/data", 429, "rate limited", {}, io.BytesIO(b"secret")
    ))
    monkeypatch.setattr(http_transport, "build_opener", lambda *args: opener)
    with pytest.raises(http_transport.ProviderHTTPError) as error:
        http_transport.fetch_https_json(
            "https://feed.example.test/data", timeout_seconds=2
        )
    assert error.value.status_code == 429
    assert "secret" not in str(error.value)


def test_maps_socket_timeout_and_connection_failure(monkeypatch):
    opener = FakeOpener(error=URLError(TimeoutError("internal detail")))
    monkeypatch.setattr(http_transport, "build_opener", lambda *args: opener)
    with pytest.raises(TimeoutError, match="timed out"):
        http_transport.fetch_https_json(
            "https://feed.example.test/data", timeout_seconds=2
        )
    opener.error = URLError(OSError("private detail"))
    with pytest.raises(ConnectionError, match="connection failed") as error:
        http_transport.fetch_https_json(
            "https://feed.example.test/data", timeout_seconds=2
        )
    assert "private detail" not in str(error.value)


def test_rejects_redirects_without_following(monkeypatch):
    opener = FakeOpener(error=HTTPError(
        "https://feed.example.test/data", 302, "redirect", {}, io.BytesIO()
    ))
    monkeypatch.setattr(http_transport, "build_opener", lambda *args: opener)
    with pytest.raises(ValueError, match="redirects are not followed"):
        http_transport.fetch_https_json(
            "https://feed.example.test/data", timeout_seconds=2
        )


def test_rejects_header_line_breaks():
    with pytest.raises(ValueError, match="single-line"):
        http_transport.fetch_https_json(
            "https://feed.example.test/data", timeout_seconds=2,
            headers={"Authorization": "Bearer abc\r\nInjected: yes"},
        )
