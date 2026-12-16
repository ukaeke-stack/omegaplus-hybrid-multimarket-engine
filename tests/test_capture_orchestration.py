from datetime import datetime, timezone

import json
import pytest

from omegaplus_engine.data.capture_orchestration import (
    CaptureAuthorizationError,
    CaptureOrchestrator,
    CaptureRequest,
    CapturedHttpResponse,
    ProviderCaptureGrant,
    ProviderNotRegisteredError,
)
from omegaplus_engine.data.observation_ledger import ObservationLedger

UTC = timezone.utc


def dt(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class StubProvider:
    provider_name = "provider-test"

    def __init__(self, response):
        self.response = response
        self.calls = 0

    def fetch(self, request):
        self.calls += 1
        return self.response


def grant(**overrides):
    values = {
        "provider_name": "provider-test",
        "approval_reference": "approval-record-2026-001",
        "rights_review_reference": "rights-review-2026-001",
        "allowed_hosts": frozenset({"api.example.test"}),
        "permitted_purposes": frozenset({"fixture_observation"}),
        "valid_from_utc": dt("2026-12-01T00:00:00Z"),
        "valid_until_utc": dt("2027-01-01T00:00:00Z"),
    }
    values.update(overrides)
    return ProviderCaptureGrant(**values)


def request(**overrides):
    values = {
        "source_record_id": "fixture-42",
        "endpoint": "https://api.example.test/fixtures/42",
        "purpose": "fixture_observation",
        "kickoff_at_utc": dt("2026-12-20T15:00:00Z"),
    }
    values.update(overrides)
    return CaptureRequest(**values)


def test_registry_starts_empty_and_unknown_provider_is_not_assumed(tmp_path):
    provider = StubProvider(CapturedHttpResponse(200, {}, b'{"status":"scheduled"}'))
    orchestrator = CaptureOrchestrator(
        ObservationLedger(tmp_path / "observations.sqlite"),
        collector_version="collector/test",
        clock=lambda: dt("2026-12-16T10:00:00Z"),
    )

    assert orchestrator.registered_provider_names == ()
    with pytest.raises(ProviderNotRegisteredError, match="not registered"):
        orchestrator.capture(provider.provider_name, request())
    assert provider.calls == 0


def test_rejects_endpoint_outside_grant_before_provider_call(tmp_path):
    provider = StubProvider(CapturedHttpResponse(200, {}, b"{}"))
    orchestrator = CaptureOrchestrator(
        ObservationLedger(tmp_path / "observations.sqlite"),
        collector_version="collector/test",
        clock=lambda: dt("2026-12-16T10:00:00Z"),
    )
    orchestrator.register_provider(provider, grant())

    with pytest.raises(CaptureAuthorizationError, match="host"):
        orchestrator.capture(
            provider.provider_name,
            request(endpoint="https://unapproved.example.test/fixtures/42"),
        )
    assert provider.calls == 0


def test_rejects_unapproved_purpose_before_provider_call(tmp_path):
    provider = StubProvider(CapturedHttpResponse(200, {}, b"{}"))
    orchestrator = CaptureOrchestrator(
        ObservationLedger(tmp_path / "observations.sqlite"),
        collector_version="collector/test",
        clock=lambda: dt("2026-12-16T10:00:00Z"),
    )
    orchestrator.register_provider(provider, grant())

    with pytest.raises(CaptureAuthorizationError, match="purpose"):
        orchestrator.capture(
            provider.provider_name, request(purpose="unapproved_purpose")
        )
    assert provider.calls == 0


def test_persists_raw_response_and_metadata_before_returning_receipt(tmp_path):
    body = b'{ "fixture": "42", "status": "scheduled" }'
    provider = StubProvider(
        CapturedHttpResponse(
            status=200,
            headers={
                "Content-Type": "application/json",
                "ETag": '"rev-3"',
                "Authorization": "must-not-be-stored",
            },
            body=body,
            provider_revision="rev-3",
            result_state="scheduled",
        )
    )
    times = iter(
        [
            dt("2026-12-16T10:00:00Z"),  # request authorization time
            dt("2026-12-16T10:00:02Z"),  # response receipt time
        ]
    )
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    orchestrator = CaptureOrchestrator(
        ledger, collector_version="collector/test", clock=lambda: next(times)
    )
    orchestrator.register_provider(provider, grant())

    receipt = orchestrator.capture(provider.provider_name, request())

    row = ledger.observations_as_of(dt("2026-12-16T10:00:02Z"))[0]
    headers = json.loads(row["response_headers_json"])
    assert provider.calls == 1
    assert receipt.observation_id == row["observation_id"]
    assert receipt.observed_at_utc == dt("2026-12-16T10:00:02Z")
    assert receipt.response_status == 200
    assert row["raw_payload"] == body
    assert row["payload_sha256"] == receipt.payload_sha256
    assert row["provider_revision"] == "rev-3"
    assert headers == {"content-type": "application/json", "etag": '"rev-3"'}
    assert "Authorization" not in row["response_headers_json"]


def test_expired_grant_blocks_provider_call(tmp_path):
    provider = StubProvider(CapturedHttpResponse(200, {}, b"{}"))
    orchestrator = CaptureOrchestrator(
        ObservationLedger(tmp_path / "observations.sqlite"),
        collector_version="collector/test",
        clock=lambda: dt("2027-01-01T00:00:00Z"),
    )
    orchestrator.register_provider(provider, grant())

    with pytest.raises(CaptureAuthorizationError, match="not valid"):
        orchestrator.capture(provider.provider_name, request())
    assert provider.calls == 0



def test_rejects_capture_clock_moving_backwards_without_ledger_append(tmp_path):
    provider = StubProvider(CapturedHttpResponse(200, {}, b'{"status":"scheduled"}'))
    times = iter(
        [
            dt("2026-12-16T10:00:02Z"),
            dt("2026-12-16T10:00:01Z"),
        ]
    )
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    orchestrator = CaptureOrchestrator(
        ledger, collector_version="collector/test", clock=lambda: next(times)
    )
    orchestrator.register_provider(provider, grant())

    with pytest.raises(ValueError, match="cannot precede"):
        orchestrator.capture(provider.provider_name, request())

    assert provider.calls == 1
    assert ledger.observations_as_of(dt("2026-12-16T10:00:03Z")) == []



def test_capture_persists_the_exact_grant_provenance(tmp_path):
    provider = StubProvider(CapturedHttpResponse(200, {}, b'{"status":"scheduled"}'))
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    orchestrator = CaptureOrchestrator(
        ledger,
        collector_version="collector/test",
        clock=lambda: dt("2026-12-16T10:00:00Z"),
    )
    authorization = grant()
    orchestrator.register_provider(provider, authorization)

    receipt = orchestrator.capture(provider.provider_name, request())
    row = ledger.observations_as_of(dt("2026-12-16T10:00:00Z"))[0]

    assert row["observation_id"] == receipt.observation_id
    assert row["approval_reference"] == authorization.approval_reference
    assert row["rights_review_reference"] == authorization.rights_review_reference
    assert row["authorization_valid_from_utc"] == "2026-12-01T00:00:00+00:00"
    assert row["authorization_valid_until_utc"] == "2027-01-01T00:00:00+00:00"
