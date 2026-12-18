from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from omegaplus_engine.data.ingest_evidence import QuarantineReason
from omegaplus_engine.data.ingestion_boundary import inspect_provider_response
from omegaplus_engine.data.provider_contract import (
    AuthenticationMode,
    ProviderContract,
    ProviderLifecycle,
    TimestampSemantics,
)


NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def contract(lifecycle=ProviderLifecycle.APPROVED):
    return ProviderContract(
        provider_id="fixture-feed",
        display_name="Synthetic fixture feed",
        lifecycle=lifecycle,
        official_documentation_url="https://example.invalid/docs",
        terms_url="https://example.invalid/terms",
        authentication=AuthenticationMode.NONE,
        timestamp_semantics=TimestampSemantics.UTC_TIMESTAMP,
        schema_version="v1",
        canonicalization_profile="payload-json-v1",
        rate_limit_requests=10,
        rate_limit_window_seconds=60,
        max_pages=2,
        max_records_per_page=100,
        max_staleness_seconds=3600,
        approval_reference="TEST-APPROVAL" if lifecycle is ProviderLifecycle.APPROVED else None,
    )


def test_boundary_captures_raw_evidence_and_checks_declared_publication():
    result = inspect_provider_response(
        contract=contract(),
        adapter=SimpleNamespace(source_id="fixture-feed"),
        request_correlation_id="corr-1",
        retrieved_at_utc=NOW,
        raw_body=b'{"status":"final"}',
        published_timestamp="2026-12-18T11:59:00Z",
        require_publication=True,
    )
    assert result.evidence.source_id == "fixture-feed"
    assert result.chronology.accepted


def test_boundary_quarantines_bad_timestamp_but_retains_raw_evidence():
    result = inspect_provider_response(
        contract=contract(),
        adapter=SimpleNamespace(source_id="fixture-feed"),
        request_correlation_id="corr-2",
        retrieved_at_utc=NOW,
        raw_body=b'{"status":"final"}',
        published_timestamp="2026-12-18T11:59:00",
        require_publication=True,
    )
    assert result.evidence.raw_body == b'{"status":"final"}'
    assert result.chronology.quarantine_reason is QuarantineReason.INVALID_PROVIDER_TIMESTAMP


def test_boundary_refuses_unapproved_contract_and_wrong_adapter():
    with pytest.raises(PermissionError, match="not approved"):
        inspect_provider_response(
            contract=contract(ProviderLifecycle.PENDING_REVIEW),
            adapter=SimpleNamespace(source_id="fixture-feed"),
            request_correlation_id="corr-3",
            retrieved_at_utc=NOW,
            raw_body=b"x",
        )
    with pytest.raises(PermissionError, match="does not match"):
        inspect_provider_response(
            contract=contract(),
            adapter=SimpleNamespace(source_id="other-feed"),
            request_correlation_id="corr-4",
            retrieved_at_utc=NOW,
            raw_body=b"x",
        )


def test_boundary_redacts_sensitive_headers():
    result = inspect_provider_response(
        contract=contract(),
        adapter=SimpleNamespace(source_id="fixture-feed"),
        request_correlation_id="corr-5",
        retrieved_at_utc=NOW,
        raw_body=b"body",
        response_headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer must-not-persist",
            "Set-Cookie": "session=secret",
            "ETag": '"v1"',
        },
    )
    assert result.evidence.response_headers == (
        ("content-type", "application/json"),
        ("etag", '"v1"'),
    )


def test_contract_rejects_approved_provider_without_approval_reference():
    values = dict(
        provider_id="fixture-feed",
        display_name="Fixture",
        lifecycle=ProviderLifecycle.APPROVED,
        official_documentation_url="https://example.invalid/docs",
        terms_url="https://example.invalid/terms",
        authentication=AuthenticationMode.NONE,
        timestamp_semantics=TimestampSemantics.UTC_TIMESTAMP,
        schema_version="v1",
        canonicalization_profile="payload-json-v1",
        rate_limit_requests=10,
        rate_limit_window_seconds=60,
        max_pages=2,
        max_records_per_page=100,
        max_staleness_seconds=3600,
    )
    with pytest.raises(ValueError, match="approval_reference"):
        ProviderContract(**values)
