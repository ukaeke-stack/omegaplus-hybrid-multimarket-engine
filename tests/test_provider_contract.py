from dataclasses import replace

import pytest

from omegaplus_engine.data.provider_contract import (
    AuthenticationMode,
    BoundedRetryPolicy,
    ProviderContract,
    ProviderFailure,
    ProviderLifecycle,
    TimestampSemantics,
)


def contract(**overrides):
    values = dict(
        provider_id="synthetic-demo",
        display_name="Synthetic demo fixture",
        lifecycle=ProviderLifecycle.PENDING_REVIEW,
        official_documentation_url="https://example.invalid/api/docs",
        terms_url="https://example.invalid/terms",
        authentication=AuthenticationMode.API_KEY,
        timestamp_semantics=TimestampSemantics.UTC_TIMESTAMP,
        schema_version="v1",
        canonicalization_profile="json-c14n-v1",
        rate_limit_requests=60,
        rate_limit_window_seconds=60,
        max_pages=10,
        max_records_per_page=500,
        max_staleness_seconds=3600,
    )
    values.update(overrides)
    return ProviderContract(**values)


def test_contract_pending_review_is_not_ingestion_eligible():
    item = contract()
    assert not item.is_eligible_for_ingestion


def test_approved_contract_requires_operator_approval_reference():
    with pytest.raises(ValueError, match="approval_reference"):
        contract(lifecycle=ProviderLifecycle.APPROVED)


def test_approved_contract_with_reference_is_eligible():
    item = contract(
        lifecycle=ProviderLifecycle.APPROVED,
        approval_reference="operator-review-2026-001",
    )
    assert item.is_eligible_for_ingestion


def test_rejects_non_https_documentation():
    with pytest.raises(ValueError, match="HTTPS"):
        contract(official_documentation_url="http://example.invalid/docs")


def test_signed_payload_requires_explicit_supported_algorithm_and_scope():
    with pytest.raises(ValueError, match="Ed25519"):
        contract(authentication=AuthenticationMode.SIGNED_PAYLOAD)
    with pytest.raises(ValueError, match="signature scope"):
        contract(
            authentication=AuthenticationMode.SIGNED_PAYLOAD,
            signature_algorithm="Ed25519",
            signature_scope="auto",
        )


def test_rejects_signature_metadata_for_non_signed_auth():
    with pytest.raises(ValueError, match="only for signed_payload"):
        contract(signature_algorithm="Ed25519", signature_scope="payload-json-v1")


def test_retry_policy_retries_transient_failure_with_bounded_backoff():
    policy = BoundedRetryPolicy(max_attempts=3, base_delay_seconds=2, max_delay_seconds=5)
    assert policy.decide(ProviderFailure.TIMEOUT, attempt=1).delay_seconds == 2
    assert policy.decide(ProviderFailure.UPSTREAM_5XX, attempt=2).delay_seconds == 4
    assert policy.decide(
        ProviderFailure.RATE_LIMITED, attempt=1, retry_after_seconds=99
    ).delay_seconds == 5


@pytest.mark.parametrize("failure", [
    ProviderFailure.AUTHENTICATION,
    ProviderFailure.PERMISSION,
    ProviderFailure.SIGNATURE_INVALID,
    ProviderFailure.UNKNOWN_KEY,
    ProviderFailure.SCHEMA_DRIFT,
    ProviderFailure.CHRONOLOGY_INVALID,
    ProviderFailure.SOURCE_CONFLICT,
    ProviderFailure.MALFORMED_RESPONSE,
])
def test_security_and_data_integrity_failures_are_never_retried(failure):
    decision = BoundedRetryPolicy().decide(failure, attempt=1)
    assert not decision.retry
    assert decision.reason == "non_retryable_failure"


def test_retry_stops_at_attempt_limit():
    decision = BoundedRetryPolicy(max_attempts=2).decide(
        ProviderFailure.TIMEOUT, attempt=2
    )
    assert not decision.retry
    assert decision.reason == "retry_limit_reached"


def test_invalid_attempt_and_retry_after_are_rejected():
    policy = BoundedRetryPolicy()
    with pytest.raises(ValueError, match="1-based"):
        policy.decide(ProviderFailure.TIMEOUT, attempt=0)
    with pytest.raises(ValueError, match="cannot be negative"):
        policy.decide(ProviderFailure.RATE_LIMITED, attempt=1, retry_after_seconds=-1)



def test_adapter_boundary_requires_approved_contract_and_matching_source_id():
    class Adapter:
        source_id = "synthetic-demo"

    pending = contract()
    with pytest.raises(PermissionError, match="not approved"):
        pending.require_adapter_eligibility(Adapter())

    approved = contract(
        lifecycle=ProviderLifecycle.APPROVED,
        approval_reference="operator-review-2026-001",
    )
    approved.require_adapter_eligibility(Adapter())

    class WrongAdapter:
        source_id = "different-provider"

    with pytest.raises(PermissionError, match="does not match"):
        approved.require_adapter_eligibility(WrongAdapter())


def test_adapter_boundary_rejects_adapter_without_source_id():
    approved = contract(
        lifecycle=ProviderLifecycle.APPROVED,
        approval_reference="operator-review-2026-001",
    )
    with pytest.raises(ValueError, match="source_id"):
        approved.require_adapter_eligibility(object())
