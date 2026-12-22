from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from omegaplus_engine.data.ingest_evidence import QuarantineReason
from omegaplus_engine.data.ingestion_boundary import inspect_provider_response
from omegaplus_engine.data.provider_authorization import ProviderAuthorization
from omegaplus_engine.data.provider_contract import (
    AuthenticationMode,
    ProviderContract,
    ProviderLifecycle,
    TimestampSemantics,
)


NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def authorization(**overrides):
    values = {
        "source_name": "fixture-feed",
        "approval_reference": "TEST-APPROVAL",
        "rights_review_reference": "TEST-RIGHTS-REVIEW",
        "terms_version": "test-v1",
        "effective_from_utc": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "effective_until_utc": datetime(2027, 1, 1, tzinfo=timezone.utc),
        "approved_competitions": frozenset({"test-league"}),
        "permitted_purposes": frozenset({"collection", "retention", "model_training"}),
        "reviewer_id": "test-reviewer",
        "reviewed_at_utc": datetime(2025, 12, 31, tzinfo=timezone.utc),
    }
    values.update(overrides)
    return ProviderAuthorization(**values)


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
        authorization=authorization(), competition="test-league", purpose="collection",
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
        authorization=authorization(), competition="test-league", purpose="collection",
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
            authorization=authorization(), competition="test-league", purpose="collection",
        )
    with pytest.raises(PermissionError, match="does not match"):
        inspect_provider_response(
            contract=contract(),
            adapter=SimpleNamespace(source_id="other-feed"),
            request_correlation_id="corr-4",
            retrieved_at_utc=NOW,
            raw_body=b"x",
        )


def test_boundary_rejects_missing_or_out_of_scope_rights_authorization():
    common = dict(
        contract=contract(),
        adapter=SimpleNamespace(source_id="fixture-feed"),
        request_correlation_id="corr-5",
        retrieved_at_utc=NOW,
        raw_body=b"payload",
        competition="test-league",
        purpose="collection",
    )
    with pytest.raises(PermissionError, match="authorization is required"):
        inspect_provider_response(**common)
    restricted = authorization(permitted_purposes=frozenset({"collection"}))
    with pytest.raises(PermissionError, match="outside the approved rights scope"):
        inspect_provider_response(
            contract=contract(),
            adapter=SimpleNamespace(source_id="fixture-feed"),
            request_correlation_id="corr-5b",
            retrieved_at_utc=NOW,
            raw_body=b"payload",
            authorization=restricted,
            competition="test-league",
            purpose="model_training",
        )


def test_boundary_rejects_approval_reference_mismatch():
    with pytest.raises(PermissionError, match="does not match"):
        inspect_provider_response(
            contract=contract(),
            adapter=SimpleNamespace(source_id="fixture-feed"),
            request_correlation_id="corr-6",
            retrieved_at_utc=NOW,
            raw_body=b"payload",
            authorization=authorization(approval_reference="OTHER-APPROVAL"),
            competition="test-league",
            purpose="collection",
        )
