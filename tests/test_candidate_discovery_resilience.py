from datetime import datetime, timezone

import pytest

from omegaplus_engine.markets.candidate_discovery_resilience import (
    discover_provider_candidates_resilient,
)
from omegaplus_engine.markets.provider_sources import (
    FailureDisposition,
    ProviderSourceCandidate,
)


def candidate(provider_id="provider-a"):
    return ProviderSourceCandidate(
        provider_id=provider_id,
        display_name=provider_id,
        discovery_reference=f"https://directory.example/{provider_id}",
        official_api_documentation=f"https://provider.example/{provider_id}/docs",
        terms_reference=f"https://provider.example/{provider_id}/terms",
    )


class Adapter:
    def __init__(self, adapter_id, outcomes):
        self.adapter_id = adapter_id
        self.outcomes = outcomes
        self.calls = []

    def search_candidates(self, query):
        self.calls.append(query)
        outcome = self.outcomes[query]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def test_one_failed_adapter_query_does_not_discard_successful_sources():
    failed = Adapter("directory-a", {"football": TimeoutError("secret token")})
    successful = Adapter("directory-b", {"football": [candidate()]})

    result = discover_provider_candidates_resilient(
        [failed, successful], queries=("football",)
    )

    assert result.candidates == (candidate(),)
    assert len(result.failures) == 1
    assert result.failures[0].adapter_id == "directory-a"
    assert result.failures[0].error_code == "TimeoutError"
    assert result.failures[0].disposition is FailureDisposition.RETRY
    assert "secret" not in repr(result.failures)


def test_all_failed_sources_return_failures_and_no_candidates():
    adapters = [
        Adapter("directory-a", {"football": TimeoutError()}),
        Adapter("directory-b", {"football": PermissionError()}),
    ]
    result = discover_provider_candidates_resilient(adapters, queries=("football",))
    assert result.candidates == ()
    assert [failure.disposition for failure in result.failures] == [
        FailureDisposition.RETRY,
        FailureDisposition.STOP_AND_REVIEW,
    ]


def test_malformed_query_batch_is_discarded_but_next_query_continues():
    adapter = Adapter("directory-a", {
        "bad": [candidate(), object()],
        "good": [candidate("provider-b")],
    })
    result = discover_provider_candidates_resilient(
        [adapter], queries=("bad", "good")
    )
    assert tuple(item.provider_id for item in result.candidates) == ("provider-b",)
    assert len(result.failures) == 1
    assert result.failures[0].error_code == "TypeError"


def test_conflicting_provider_identity_fails_closed_across_sources():
    first = Adapter("directory-a", {"football": [candidate()]})
    conflicting = ProviderSourceCandidate(
        provider_id="provider-a",
        display_name="different claim",
        discovery_reference="https://directory.example/provider-a",
        official_api_documentation="https://provider.example/provider-a/docs",
        terms_reference="https://provider.example/provider-a/terms",
    )
    second = Adapter("directory-b", {"football": [conflicting]})
    with pytest.raises(ValueError, match="conflicting evidence"):
        discover_provider_candidates_resilient(
            [first, second], queries=("football",)
        )
