from datetime import datetime, timezone

import pytest

from omegaplus_engine.markets.candidate_intake import (
    discover_and_record_provider_candidates,
)
from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.provider_sources import ProviderSourceCandidate, RightsStatus


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def candidate(provider_id="provider-a", **changes):
    values = dict(
        provider_id=provider_id,
        display_name="Provider A",
        discovery_reference="https://directory.example/provider-a",
        official_api_documentation="https://provider.example/docs",
        terms_reference="https://provider.example/terms",
    )
    values.update(changes)
    return ProviderSourceCandidate(**values)


class SearchAdapter:
    adapter_id = "public-provider-directory"

    def __init__(self, candidates):
        self.candidates = tuple(candidates)
        self.calls = []

    def search_candidates(self, query):
        self.calls.append(query)
        return self.candidates


def test_discovery_persists_unreviewed_candidates_and_is_idempotent(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    adapter = SearchAdapter([candidate(), candidate("provider-b")])
    first = discover_and_record_provider_candidates(
        [adapter], registry, queries=("football data API", "sports results API"),
        discovered_at_utc=NOW,
    )
    assert first.discovered_count == 2
    assert first.inserted_count == 2
    assert first.unchanged_count == 0
    assert adapter.calls == ["football data API", "sports results API"]
    assert registry.eligible_providers(purpose="live_capture", now_utc=NOW) == ()

    restarted = ProviderCandidateRegistry(registry.path)
    second = discover_and_record_provider_candidates(
        [SearchAdapter([candidate(), candidate("provider-b")])],
        restarted, queries=("football data API",), discovered_at_utc=NOW,
    )
    assert second.inserted_count == 0
    assert second.unchanged_count == 2
    assert restarted.get_candidate("provider-a")["current_decision"] == "unreviewed"


def test_discovery_rejects_conflicting_same_provider_before_writes(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    conflicting = candidate(display_name="Different identity claim")
    with pytest.raises(ValueError, match="conflicting evidence"):
        discover_and_record_provider_candidates(
            [SearchAdapter([candidate(), conflicting])], registry,
            queries=("football data API",), discovered_at_utc=NOW,
        )
    assert registry.get_candidate("provider-a") is None


def test_discovery_rejects_changed_existing_evidence_without_overwrite(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    registry.record_discovery(candidate(), discovered_at_utc=NOW)
    changed = candidate(display_name="Changed provider name")
    with pytest.raises(ValueError, match="different evidence"):
        discover_and_record_provider_candidates(
            [SearchAdapter([changed])], registry,
            queries=("football data API",), discovered_at_utc=NOW,
        )
    assert registry.get_candidate("provider-a")["display_name"] == "Provider A"


def test_discovery_never_accepts_preapproved_candidate(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    approved = candidate(
        rights_status=RightsStatus.APPROVED,
        approved_by="directory",
        reviewed_at=NOW,
    )
    with pytest.raises(ValueError, match="pre-approved"):
        discover_and_record_provider_candidates(
            [SearchAdapter([approved])], registry,
            queries=("football data API",), discovered_at_utc=NOW,
        )
    assert registry.get_candidate("provider-a") is None


def test_discovery_requires_timezone_aware_intake_time(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    with pytest.raises(ValueError, match="timezone-aware"):
        discover_and_record_provider_candidates(
            [SearchAdapter([candidate()])], registry,
            queries=("football data API",),
            discovered_at_utc=datetime(2026, 12, 18, 12),
        )
    assert registry.get_candidate("provider-a") is None


def test_approved_candidate_remains_idempotently_rediscoverable(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    original = candidate(
        api_access_verified=True,
        commercial_use_rights_confirmed=True,
        retention_rights_confirmed=True,
        stable_record_ids=True,
        timezone_aware_kickoff=True,
    )
    registry.record_discovery(original, discovered_at_utc=NOW)
    registry.review(
        "provider-a", decision="approved", reviewer_id="reviewer-1",
        reason="rights and API access verified",
        evidence_references=("https://provider.example/terms",),
        reviewed_at_utc=NOW, valid_from_utc=NOW,
        valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    result = discover_and_record_provider_candidates(
        [SearchAdapter([original])], registry,
        queries=("football data API",), discovered_at_utc=NOW,
    )
    assert result.inserted_count == 0
    assert result.unchanged_count == 1
    assert registry.eligible_providers(purpose="live_capture", now_utc=NOW) == ("provider-a",)


def test_batch_conflict_with_existing_identity_rolls_back_all_new_candidates(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    registry.record_discovery(candidate("provider-z"), discovered_at_utc=NOW)
    changed_existing = candidate("provider-z", display_name="Changed existing claim")
    new_candidate = candidate("provider-a")

    with pytest.raises(ValueError, match="different evidence"):
        discover_and_record_provider_candidates(
            [SearchAdapter([new_candidate, changed_existing])], registry,
            queries=("football data API",), discovered_at_utc=NOW,
        )

    assert registry.get_candidate("provider-a") is None
    assert registry.get_candidate("provider-z")["display_name"] == "Provider A"


def test_registry_batch_rejects_duplicate_provider_identity(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    repeated = candidate()
    with pytest.raises(ValueError, match="duplicate provider identity"):
        registry.record_discoveries((repeated, repeated), discovered_at_utc=NOW)
    assert registry.get_candidate("provider-a") is None
