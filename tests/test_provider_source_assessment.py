from datetime import datetime, timezone

import pytest

from omegaplus_engine.markets.provider_sources import (
    FailureDisposition,
    ProviderSourceCandidate,
    RightsStatus,
    discover_provider_candidates,
    classify_provider_failure,
)


NOW = datetime(2026, 12, 18, tzinfo=timezone.utc)


def candidate(**changes):
    values = dict(
        provider_id="provider-a",
        display_name="Provider A",
        discovery_reference="https://directory.example/providers/a",
        official_api_documentation="https://provider.example/docs",
        terms_reference="https://provider.example/terms",
    )
    values.update(changes)
    return ProviderSourceCandidate(**values)


def test_discovered_candidate_is_not_authorized_by_public_access():
    assessment = candidate().assessment()
    assert not assessment.eligible_for_live_capture
    assert not assessment.eligible_for_historical_benchmark
    assert "provider_rights_not_approved" in assessment.live_capture_rejection_reasons


def test_rights_and_live_capabilities_do_not_imply_historical_eligibility():
    source = candidate(
        rights_status=RightsStatus.APPROVED,
        api_access_verified=True,
        commercial_use_rights_confirmed=True,
        retention_rights_confirmed=True,
        stable_record_ids=True,
        timezone_aware_kickoff=True,
        approved_by="admin-review",
        reviewed_at=NOW,
    )
    assessment = source.assessment()
    assert assessment.eligible_for_live_capture
    assert not assessment.eligible_for_historical_benchmark
    assert "result_publication_timestamp_unavailable" in assessment.historical_rejection_reasons
    assert "immutable_point_in_time_snapshots_unavailable" in assessment.historical_rejection_reasons


def test_historical_source_requires_publication_snapshot_and_correction_evidence():
    source = candidate(
        rights_status=RightsStatus.APPROVED,
        api_access_verified=True,
        commercial_use_rights_confirmed=True,
        retention_rights_confirmed=True,
        stable_record_ids=True,
        timezone_aware_kickoff=True,
        result_publication_timestamps=True,
        immutable_point_in_time_snapshots=True,
        correction_history=True,
        approved_by="admin-review",
        reviewed_at=NOW,
    )
    assessment = source.assessment()
    assert assessment.eligible_for_live_capture
    assert assessment.eligible_for_historical_benchmark


def test_approved_source_requires_explicit_reviewer_and_timestamp():
    with pytest.raises(ValueError, match="reviewer identity"):
        candidate(rights_status=RightsStatus.APPROVED)


def test_source_references_must_be_https():
    with pytest.raises(ValueError, match="HTTPS"):
        candidate(terms_reference="http://provider.example/terms")


@pytest.mark.parametrize(
    ("error", "disposition", "retryable"),
    [
        (TimeoutError(), FailureDisposition.RETRY, True),
        (ConnectionError(), FailureDisposition.RETRY, True),
        (type("RateLimit", (Exception,), {"status_code": 429})(), FailureDisposition.RETRY, True),
        (type("ServerError", (Exception,), {"status_code": 503})(), FailureDisposition.RETRY, True),
        (type("Unauthorized", (Exception,), {"status_code": 401})(), FailureDisposition.STOP_AND_REVIEW, False),
        (type("Forbidden", (Exception,), {"status_code": 403})(), FailureDisposition.STOP_AND_REVIEW, False),
        (ValueError("bad timestamp"), FailureDisposition.QUARANTINE, False),
        (PermissionError("rights revoked"), FailureDisposition.STOP_AND_REVIEW, False),
    ],
)
def test_provider_failures_are_classified_fail_closed(error, disposition, retryable):
    decision = classify_provider_failure(error)
    assert decision.disposition is disposition
    assert decision.retryable is retryable
    assert decision.exclude_response_from_evidence
    assert "bad timestamp" not in decision.error_code



def test_injected_candidate_discovery_never_auto_approves():
    class SearchAdapter:
        adapter_id = "official-directory"

        def search_candidates(self, query):
            return [candidate()]

    results = discover_provider_candidates(
        [SearchAdapter()], queries=("licensed football data API",)
    )
    assert len(results) == 1
    assert results[0].rights_status is RightsStatus.UNREVIEWED
    assert not results[0].assessment().eligible_for_live_capture


def test_duplicate_search_adapter_is_rejected():
    class SearchAdapter:
        adapter_id = "same-directory"

        def search_candidates(self, query):
            return []

    with pytest.raises(ValueError, match="duplicate"):
        discover_provider_candidates(
            [SearchAdapter(), SearchAdapter()], queries=("football data",)
        )
