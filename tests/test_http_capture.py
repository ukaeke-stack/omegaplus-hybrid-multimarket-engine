from datetime import datetime, timedelta, timezone
import json
from email.message import Message
import sqlite3

import pytest

from omegaplus_engine.data.capture_orchestration import (
    CaptureOrchestrator,
    CaptureRequest,
    ProviderCaptureGrant,
)
from omegaplus_engine.data.http_capture import UrllibCaptureProvider, _ApprovedRedirectHandler
from omegaplus_engine.data.observation_ledger import ObservationLedger


UTC = timezone.utc


class FakeResponse:
    def __init__(self, body=b'{"fixtures":[]}', status=200, headers=None):
        self._body = body
        self._status = status
        self.headers = Message()
        for key, value in (headers or {"Content-Type": "application/json", "ETag": '"rev-7"'}).items():
            self.headers[key] = value
        self.closed = False

    def read(self, limit=-1):
        return self._body if limit < 0 else self._body[:limit]

    def getcode(self):
        return self._status

    def close(self):
        self.closed = True


class FakeOpener:
    def __init__(self, response):
        self.response = response
        self.request = None
        self.timeout = None

    def open(self, request, timeout):
        self.request = request
        self.timeout = timeout
        return self.response


def grant(hosts=frozenset({"feed.example"})):
    start = datetime(2026, 12, 16, 6, 0, tzinfo=UTC)
    return ProviderCaptureGrant(
        provider_name="licensed-fixture-feed",
        approval_reference="approval-ref-001",
        rights_review_reference="rights-review-001",
        allowed_hosts=hosts,
        permitted_purposes=frozenset({"fixtures"}),
        valid_from_utc=start,
        valid_until_utc=start + timedelta(hours=3),
    )


def test_real_http_adapter_captures_raw_response_into_append_only_observation_ledger(tmp_path, monkeypatch):
    response = FakeResponse()
    opener = FakeOpener(response)
    monkeypatch.setattr("omegaplus_engine.data.http_capture.build_opener", lambda *handlers: opener)
    monkeypatch.setenv("OMEGAPLUS_FEED_TOKEN", "private-token-value")
    now = datetime(2026, 12, 16, 7, 0, tzinfo=UTC)
    clock_values = iter([now, now + timedelta(seconds=1)])
    database = tmp_path / "observations.sqlite"
    ledger = ObservationLedger(database)
    provider = UrllibCaptureProvider(
        "licensed-fixture-feed",
        allowed_hosts={"feed.example"},
        bearer_token_env="OMEGAPLUS_FEED_TOKEN",
    )
    orchestrator = CaptureOrchestrator(
        ledger, collector_version="capture-test-v1", clock=lambda: next(clock_values)
    )
    orchestrator.register_provider(provider, grant())

    receipt = orchestrator.capture(
        "licensed-fixture-feed",
        CaptureRequest(
            source_record_id="fixtures-2026-12-16",
            endpoint="https://feed.example/v1/fixtures",
            purpose="fixtures",
        ),
    )

    assert receipt.response_status == 200
    assert receipt.payload_sha256
    assert opener.request.get_header("Authorization") == "Bearer private-token-value"
    assert response.closed is True
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT raw_payload, provider_revision, response_headers_json, approval_reference, rights_review_reference "
            "FROM provider_observations WHERE observation_id = ?",
            (receipt.observation_id,),
        ).fetchone()
    assert row[0] == b'{"fixtures":[]}'
    assert row[1] == '"rev-7"'
    assert "private-token-value" not in row[2]
    assert row[3:] == ("approval-ref-001", "rights-review-001")


def test_adapter_rejects_credentials_in_url_query(tmp_path):
    provider = UrllibCaptureProvider("provider", allowed_hosts={"feed.example"})
    request = CaptureRequest(
        source_record_id="one", endpoint="https://feed.example/fixtures?api_key=secret",
        purpose="fixtures",
    )
    with pytest.raises(ValueError, match="URL query parameters"):
        provider.fetch(request)


def test_adapter_requires_configured_environment_credential(monkeypatch):
    monkeypatch.delenv("MISSING_FEED_TOKEN", raising=False)
    provider = UrllibCaptureProvider(
        "provider", allowed_hosts={"feed.example"}, bearer_token_env="MISSING_FEED_TOKEN"
    )
    request = CaptureRequest(
        source_record_id="one", endpoint="https://feed.example/fixtures", purpose="fixtures"
    )
    with pytest.raises(RuntimeError, match="environment variable is missing"):
        provider.fetch(request)


def test_adapter_enforces_response_size_limit(monkeypatch):
    opener = FakeOpener(FakeResponse(body=b"123456"))
    monkeypatch.setattr("omegaplus_engine.data.http_capture.build_opener", lambda *handlers: opener)
    provider = UrllibCaptureProvider(
        "provider", allowed_hosts={"feed.example"}, max_response_bytes=5
    )
    request = CaptureRequest(
        source_record_id="one", endpoint="https://feed.example/fixtures", purpose="fixtures"
    )
    with pytest.raises(ValueError, match="max_response_bytes"):
        provider.fetch(request)


def test_redirect_handler_rejects_unapproved_or_downgraded_redirect():
    handler = _ApprovedRedirectHandler(frozenset({"feed.example"}))
    from urllib.request import Request
    request = Request("https://feed.example/fixtures")
    with pytest.raises(Exception, match="redirect target is outside"):
        handler.redirect_request(
            request, None, 302, "Found", {}, "https://other.example/fixtures"
        )
    with pytest.raises(Exception, match="redirect target is outside"):
        handler.redirect_request(
            request, None, 302, "Found", {}, "http://feed.example/fixtures"
        )


def test_orchestrator_requires_provider_host_allowlist_to_match_grant():
    provider = UrllibCaptureProvider(
        "licensed-fixture-feed", allowed_hosts={"feed.example", "other.example"}
    )
    orchestrator = CaptureOrchestrator(
        ObservationLedger(":memory:"), collector_version="capture-test-v1"
    )
    with pytest.raises(ValueError, match="must exactly match"):
        orchestrator.register_provider(provider, grant())


def test_adapter_rejects_nonstandard_https_ports():
    provider = UrllibCaptureProvider("provider", allowed_hosts={"feed.example"})
    request = CaptureRequest(
        source_record_id="one", endpoint="https://feed.example:8443/fixtures", purpose="fixtures"
    )
    with pytest.raises(ValueError, match="HTTPS host allowlist"):
        provider.fetch(request)


def test_capture_cli_runs_authorized_one_shot_capture(tmp_path, monkeypatch, capsys):
    from datetime import datetime, timedelta, timezone
    from omegaplus_engine.data.capture_cli import main

    opener = FakeOpener(FakeResponse(body=b'{"matches":[{"id":"match-1"}]}'))
    monkeypatch.setattr("omegaplus_engine.data.http_capture.build_opener", lambda *handlers: opener)
    now = datetime.now(timezone.utc)
    result = main([
        "--provider", "licensed-fixture-feed",
        "--endpoint", "https://feed.example/v1/fixtures",
        "--source-record-id", "fixture-batch-2026-12-16",
        "--purpose", "fixtures",
        "--allowed-host", "feed.example",
        "--approval-reference", "approval-ref-cli",
        "--rights-review-reference", "rights-review-cli",
        "--valid-from-utc", (now - timedelta(minutes=1)).isoformat(),
        "--valid-until-utc", (now + timedelta(minutes=5)).isoformat(),
        "--ledger", str(tmp_path / "capture" / "observations.sqlite"),
    ])

    assert result == 0
    output = json.loads(capsys.readouterr().out)
    assert output["response_status"] == 200
    assert output["provider"] == "licensed-fixture-feed"
    assert (tmp_path / "capture" / "observations.sqlite").is_file()
